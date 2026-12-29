"""Does this settings file belong to the records on this computer?

    python -m scripts.settings_fit FILE

Run by the restore action when the installed settings file is missing, damaged
or doubtful, before that file is used. It only reads, and prints one word:

    fits    the database password is accepted, the file's MASTER_SECRET opens
            this database's own key, and the stored learner records open with it
    other   the password is refused, or the secret does not open the key
    empty   the password is accepted, but this database has no key yet, so it
            holds nothing encrypted to test

Anything else (the database does not answer, records that no longer open with
their own key) is an error and prints nothing. The caller must read that as
"not known" and stop, never as "other". No secret is printed.
"""
import asyncio
import sys
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from core import encryption, student_keys
from core.database import EncryptionConfig, StudentConfig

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


async def verdict(db: AsyncSession, master_secret: str) -> str:
    salt = await db.scalar(select(EncryptionConfig.value).where(EncryptionConfig.key == "device_salt"))
    wrapped = await db.scalar(select(EncryptionConfig.value).where(EncryptionConfig.key == "data_key"))
    rows = (await db.execute(select(StudentConfig.student_name, StudentConfig.config_enc))).all()
    if salt is None or wrapped is None:
        if rows:
            raise RuntimeError("records are here but the key they were made with is not")
        return "empty"
    try:
        # The tag on the wrapped key proves the secret: a wrong one cannot pass.
        encryption._DATA_KEY = encryption._aes_decrypt(
            wrapped, encryption._derive_kek(master_secret, salt))
    except ValueError:
        return "other"
    opened = 0
    for name, config in rows:
        try:
            key = await student_keys.get_existing(db, name)
            encryption.decrypt(config, encryption.student_aad("student_configs", "config_enc", name), key)
            opened += 1
        except ValueError:
            continue  # one damaged record must not cost a family all the others
    if rows and not opened:
        raise RuntimeError("the secret opens the key, but the key opens no record")
    return "fits"


async def _main(path: str) -> str:
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    engine = create_async_engine(
        URL.create("postgresql+asyncpg", username="sage", password=value(text, "POSTGRES_PASSWORD"),
                   host="db", port=5432, database="bede"),
        poolclass=NullPool,
        connect_args={"server_settings": {"default_transaction_read_only": "on"}, "timeout": 30},
    )
    try:
        async with AsyncSession(engine) as db:
            return await verdict(db, value(text, "MASTER_SECRET"))
    except Exception as exc:
        if password_refused(exc):
            return "other"
        raise
    finally:
        await engine.dispose()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python -m scripts.settings_fit FILE")
    try:
        said = asyncio.run(_main(sys.argv[1]))
    except Exception as exc:
        # The type only: a connection error's text can carry the settings.
        sys.exit(f"settings_fit: could not tell ({type(exc).__name__})")
    print(said)
