#!/usr/bin/env python3
"""Inspect the production license Worker without reading its configuration."""

import json
import os
import re
import sys
from datetime import datetime
from http.client import HTTPException
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID

PROJECT = "bede-license-server"
DOMAIN = "licensing.agnusdei.ai"
API = "https://api.cloudflare.com/client/v4"
MAX_RESPONSE_BYTES = 1024 * 1024


class Unavailable(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _get(path, token):
    request = Request(API + path, headers={"Authorization": "Bearer " + token})
    try:
        with build_opener(NoRedirect()).open(request, timeout=15) as response:
            data = response.read(MAX_RESPONSE_BYTES + 1)
        if len(data) > MAX_RESPONSE_BYTES:
            raise Unavailable
        envelope = json.loads(data)
        if not isinstance(envelope, dict) or envelope.get("success") is not True:
            raise Unavailable
        return envelope.get("result")
    except (URLError, OSError, HTTPException, ValueError, UnicodeError, RecursionError) as exc:
        raise Unavailable from exc


def inspect(account_id, token):
    if not re.fullmatch(r"[a-fA-F0-9]{32}", account_id or ""):
        raise Unavailable
    if not token or not re.fullmatch(r"[!-~]{1,512}", token):
        raise Unavailable

    account_path = f"/accounts/{account_id}/workers"
    query = urlencode({"hostname": DOMAIN})
    domains = _get(f"{account_path}/domains?{query}", token)
    if not isinstance(domains, list):
        raise Unavailable
    matches = [
        domain for domain in domains
        if isinstance(domain, dict) and domain.get("hostname") == DOMAIN
    ]
    if len(matches) != 1 or any((
        matches[0].get("service") != PROJECT,
        matches[0].get("environment") != "production",
        matches[0].get("enabled") is not True,
    )):
        raise Unavailable

    result = _get(f"{account_path}/scripts/{PROJECT}/deployments", token)
    if not isinstance(result, dict) or not isinstance(result.get("deployments"), list):
        raise Unavailable
    deployments = result["deployments"]
    if not deployments or not isinstance(deployments[0], dict):
        raise Unavailable
    deployment = deployments[0]
    try:
        deployment_id = str(UUID(deployment["id"]))
        timestamp = deployment["created_on"]
        parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise Unavailable from exc
    versions = deployment.get("versions")
    if not isinstance(versions, list) or not versions:
        raise Unavailable

    return {
        "project": PROJECT,
        "domain": DOMAIN,
        "production_deployment_id": deployment_id,
        "source_sha": None,
        "source_provenance": "unavailable",
        "timestamp": parsed.isoformat(),
        "deployment_status": "serving_traffic",
    }


def main():
    try:
        report = inspect(
            os.environ.get("BEDE_CF_ACCOUNT_ID"),
            os.environ.get("BEDE_CF_INSPECTION_TOKEN"),
        )
    except Unavailable:
        print(json.dumps({"status": "credential_or_configuration_unavailable"}))
        return 1
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
