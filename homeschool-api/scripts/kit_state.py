"""The Recovery Kit record, for the backup and restore actions on this computer.

    public   "<public key> <Kit ID>", "old" for a Kit too short to seal
             backups, or nothing when sign-in has no Kit
    export   the stored record (hashes and public key, never the Kit)
    import   read a record on stdin and make it this computer's Kit, so that
             restoring an older backup does not bring back an older Kit
"""
import asyncio
import json
import sys

from core import recovery_kit
from core.database import AsyncSessionLocal
from routers.adult_signin import _KIT, _read, _write


async def run(db, command: str, given: str = "") -> str:
    if command == "import":
        record = json.loads(given)
        if not (isinstance(record, dict) and record.get("hash") and record.get("salt")):
            raise ValueError("not a Recovery Kit record")
        await _write(db, _KIT, record)
        return ""
    record = await _read(db, _KIT)
    if not record:
        return ""
    if command == "export":
        return json.dumps(record)
    public = record.get("public")
    return f"{public} {recovery_kit.kit_id(public)}" if public else "old"


async def _main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command not in ("public", "export", "import"):
        sys.exit("usage: python -m scripts.kit_state public|export|import")
    async with AsyncSessionLocal() as db:
        said = await run(db, command, sys.stdin.read() if command == "import" else "")
    if said:
        print(said)


if __name__ == "__main__":
    asyncio.run(_main())
