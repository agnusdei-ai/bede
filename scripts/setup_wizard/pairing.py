"""One local wizard session. Neither the host grant nor the license enters HTML."""
import http.client
import json
import os
import re
import secrets
import uuid
from datetime import datetime, timezone
from pathlib import Path

from core.family_profile import STAGING_ORIGIN


class SetupError(Exception):
    pass


def exchange(path, body, grant=None):
    connection = http.client.HTTPSConnection(STAGING_ORIGIN.removeprefix("https://"), timeout=15)
    headers = {"Content-Type": "application/json"}
    if grant:
        headers["Authorization"] = "Bearer " + grant
    try:
        connection.request("POST", path, json.dumps(body).encode(), headers)
        response = connection.getresponse()
        raw = response.read(16385)
        if response.status == 429:
            raise SetupError("Check your staging email address. If you just requested a code, wait five minutes before restarting.")
        if response.status == 409:
            raise SetupError("We couldn’t connect this device. If payment is pending, check again later. Do not purchase again.")
        if response.status == 403:
            raise SetupError("That code or setup session is invalid or expired. Check the code or start again.")
        if response.status == 202 and path == "/v1/pair/start":
            return {}
        if response.status == 200 and len(raw) <= 16384:
            data = json.loads(raw)
            if isinstance(data, dict):
                return data
    except (OSError, ValueError, http.client.HTTPException):
        pass
    finally:
        connection.close()
    raise SetupError("Connect to finish setup. Please try again.")


def device_id(root):
    # Reuse after interrupted setup, including an ambiguous activation result.
    path = Path(root) / ".family-device"
    if not path.exists():
        with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as out:
            out.write(str(uuid.uuid4()))
            out.flush()
            os.fsync(out.fileno())
    if path.is_symlink():
        raise SetupError("Check the local setup folder.")
    return str(uuid.UUID(path.read_text()))


class Pairing:
    def __init__(self):
        self.request = self.device = self.grant = self.license = ""

    def start(self, root, address):
        if len(address) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+", address):
            raise SetupError("Enter your adult email address.")
        device = device_id(root)
        request = secrets.token_hex(32)
        exchange("/v1/pair/start", {"email": address, "device": device, "request": request})
        self.request, self.device = request, device

    def confirm(self, code):
        if not self.request or not re.fullmatch(r"[0-9]{8}", code):
            raise SetupError("Enter the eight digits from your email.")
        result = exchange("/v1/pair/confirm", {"device": self.device, "request": self.request, "code": code})
        token = result.get("token")
        if not isinstance(token, str) or not re.fullmatch(r"pair_[a-f0-9]{64}", token):
            raise SetupError("We couldn’t confirm your email.")
        self.grant = token
        self.request = ""

    def activate(self):
        if not self.grant:
            raise SetupError("Confirm your email first.")
        from core import licensing
        result = exchange("/v1/membership/activate", {}, self.grant)
        try:
            key = result["license_key"]
            if not isinstance(key, str) or not re.fullmatch(r"[\w-]+\.[\w-]+", key, re.ASCII):
                raise ValueError
            info = licensing.verify_license(key)
            if (info.tier != "core" or info.expires_at is not None or result["status"] != "active"
                    or datetime.fromisoformat(result["valid_until"]) <= datetime.now(timezone.utc)):
                raise ValueError
        except (TypeError, ValueError, KeyError, licensing.InvalidLicenseError):
            raise SetupError("We couldn’t verify your membership. Contact support.") from None
        self.license = key
        self.grant = ""
