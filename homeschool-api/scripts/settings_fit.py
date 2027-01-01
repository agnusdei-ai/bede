"""Does this settings file belong to the records on this computer?

    python -m scripts.settings_fit ENV_FILE RECORDS_FILE

Run by the restore action when the installed settings file is missing, damaged
or doubtful, before that file is used. RECORDS_FILE is what the action read from
the database directly (RECORDS_SQL in scripts/snapshot/snapshot.sh), so the
file's MASTER_SECRET is tested even where its database password is refused. It
changes nothing, and prints one word:

    fits      the secret opens this database's own key, the stored learner
              records open with it, and the database accepts the password
    password  the same, but the database refuses the password
    other     the secret does not open the key
    empty     this database has no key and no learner record yet
    refused   Bede does not accept a value in these settings, so it cannot
              start with them, whosever records these are

Anything else (a database that does not answer, a cut-short key, records that no
longer open with their own key) is an error and prints nothing. The caller must
read that as "not known" and stop, never as "other". No secret is printed, not
even when the settings themselves are refused as Bede loads.
"""
import asyncio
import json
import sys
from pathlib import Path

# PostgreSQL's code for a refused password. A connection that fails for any
# other reason says nothing about whose settings these are.
_PASSWORD_REFUSED = "28P01"


def value(text: str, name: str) -> str:
    """The last assignment wins, as it does for docker compose."""
    found = [line[len(name) + 1:] for line in text.splitlines() if line.startswith(name + "=")]
    return found[-1].strip() if found else ""


def password_refused(exc: BaseException | None) -> bool:
    while exc is not None:
        if getattr(exc, "sqlstate", None) == _PASSWORD_REFUSED:
            return True
        exc = getattr(exc, "orig", None) or exc.__cause__
    return False


def verdict(records: dict, master_secret: str) -> str:
    from core import encryption, student_keys

    held = {name: bytes.fromhex(found) for name, found in (records["config"] or {}).items()}
    students = {name: bytes.fromhex(found) for name, found in records["students"] or []}
    keys = {name: bytes.fromhex(found) for name, found in records["keys"] or []}
    salt, wrapped = held.get("device_salt"), held.get("data_key")
    if salt is None and wrapped is None and not students and not keys:
        return "empty"
    # A damaged key row fails to open with any secret, the right one included,
    # so its shape is checked before a failure is allowed to mean "other".
    if (not salt or len(salt) != 32 or not wrapped or len(wrapped) != encryption._HEADER_SIZE + 32
            or wrapped[:4] != encryption._MAGIC or wrapped[4] != encryption._VERSION_LEGACY_NO_AAD):
        raise RuntimeError("the key these records were made with is missing or damaged")
    try:
        # The tag on the wrapped key proves the secret: a wrong one cannot pass.
        encryption._DATA_KEY = encryption._aes_decrypt(wrapped, encryption._derive_kek(master_secret, salt))
    except ValueError:
        return "other"
    opened = 0
    for name, config in students.items():
        try:
            key = encryption.decrypt(keys[name], student_keys._key_aad(name)) if name in keys else None
            encryption.decrypt(config, encryption.student_aad("student_configs", "config_enc", name), key)
            opened += 1
        except ValueError:
            continue  # one damaged record must not cost a family all the others
    if students and not opened:
        raise RuntimeError("the secret opens the key, but the key opens no record")
    return "fits"


async def _password_accepted(password: str) -> bool:
    import asyncpg

    try:
        connection = await asyncpg.connect(
            user="sage", password=password, host="db", port=5432, database="bede", timeout=30,
            server_settings={"default_transaction_read_only": "on"})
    except Exception as exc:
        if password_refused(exc):
            return False
        raise
    await connection.close()
    return True


def settings_refused() -> bool:
    """Compose has given this program the settings in question, as it gives them to Bede."""
    from pydantic import ValidationError
    from pydantic_settings import SettingsError

    try:
        import core.config  # noqa: F401 (Bede's own check of its settings)
    except (ValidationError, SettingsError):
        return True
    return False


def run(env_file: str, records_file: str) -> str:
    if settings_refused():
        return "refused"
    text = Path(env_file).read_text(encoding="utf-8", errors="replace")
    said = verdict(json.loads(Path(records_file).read_text(encoding="utf-8")), value(text, "MASTER_SECRET"))
    if said == "fits" and not asyncio.run(_password_accepted(value(text, "POSTGRES_PASSWORD"))):
        return "password"
    return said


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: python -m scripts.settings_fit ENV_FILE RECORDS_FILE")
    try:
        said = run(*sys.argv[1:])
    except Exception as exc:
        # The type only: the text of an error here can carry the settings.
        sys.exit(f"settings_fit: could not tell ({type(exc).__name__})")
    print(said)
