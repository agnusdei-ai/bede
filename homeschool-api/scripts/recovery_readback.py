"""Opens every saved learner plan with Bede's own code, for the backup tool's
"Get my records back" final check (scripts/backup_wizard/recovery_core.py,
decision packet D3).

launch.sh runs it INSIDE Bede's running app container
(`docker compose exec -T api python scripts/recovery_readback.py`), so it uses
the app's own settings (DATABASE_URL, MASTER_SECRET), the app's own key
hierarchy and the same decryption `GET /pod/configs` uses. It does not go
through the app's web routes, which need a parent's sign-in.

Read-only: every transaction is opened READ ONLY by the server, so nothing can
be written, and it refuses to run when the encryption rows are missing rather
than let start-up code create new ones. It prints one line,

    BEDE-READBACK {"plans": N, "opened": N, "failed": N}

counts only: never a name, a plan or a key. Exit status 0 when every plan
opened, 1 otherwise.
"""
from __future__ import annotations

import asyncio
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
logging.disable(logging.CRITICAL)   # this line is the only output

MARK = "BEDE-READBACK "


async def readback() -> dict:
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    from core import student_keys
    from core.config import settings
    from core.database import EncryptionConfig, StudentConfig
    from core.encryption import decrypt_json, initialize_encryption, student_aad

    engine = create_async_engine(
        settings.database_url, poolclass=NullPool,
        connect_args={"server_settings": {"default_transaction_read_only": "on"}})
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            present = set((await db.execute(select(EncryptionConfig.key))).scalars())
            if not {"device_salt", "data_key"} <= present:
                return {"plans": 0, "opened": 0, "failed": 0, "error": "no_encryption_rows"}
            await initialize_encryption(settings.master_secret, db)
            rows = (await db.execute(select(StudentConfig.student_name, StudentConfig.config_enc))).all()
            opened = failed = 0
            for name, enc in rows:
                try:
                    key = await student_keys.get_existing(db, name)
                    decrypt_json(enc, student_aad("student_configs", "config_enc", name), key)
                    opened += 1
                except Exception:  # noqa: BLE001 (any failure is a failed plan, never its content)
                    failed += 1
            return {"plans": len(rows), "opened": opened, "failed": failed}
    finally:
        await engine.dispose()


def main() -> int:
    try:
        result = asyncio.run(readback())
    except Exception as exc:  # noqa: BLE001
        result = {"plans": 0, "opened": 0, "failed": 0, "error": type(exc).__name__}
    print(MARK + json.dumps(result, sort_keys=True), flush=True)
    return 0 if not result.get("error") and result["failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
