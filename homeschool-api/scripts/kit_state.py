"""The Recovery Kit record, for the backup and restore actions on this computer.

    public   "<public key> <Kit ID>", "old" for a Kit too short to seal
             backups, or nothing when sign-in has no Kit
    export   the stored record (hashes and public key, never the Kit)
    set_up   "yes" when an adult has set up passwordless sign-in, which is
             known without the Kit record (so a missing or damaged record on
             such a computer is not mistaken for a fresh install)
    import   read a record on stdin and make it this computer's Kit, so that
             restoring an older backup does not bring back an older Kit
    backed_up AT [KIT_ID]
             note a backup that is complete and checked (core/backup_state.py):
             when it was started, and the ID of the Kit the adult typed back

An error names its type only. Bede's own modules are loaded inside run() and
_main() so that this covers a settings file refused as they load too.
"""
import asyncio
import json
import sys


async def run(db, command: str, given: str = "") -> str:
    from core import backup_state, recovery_kit
    from routers import adult_signin
    from routers.adult_signin import _KIT, _read, _write

    if command == "backed_up":
        at, _, confirmed_kit = given.partition(" ")
        await backup_state.record(db, int(at), confirmed_kit)
        return ""
    if command == "mark_set_up":
        # Restore replaces the database; this carries "sign-in was set up" across it,
        # as the Kit record is carried, so an older backup cannot reopen the password.
        await adult_signin._write(db, adult_signin._CLOSED, {"closed": True})
        return ""
    if command == "set_up":
        return "yes" if await adult_signin.enrolled(db) else ""
    if command == "import":
        # Windows PowerShell 5.1 starts what it pipes in with a byte-order mark.
        record = json.loads(given.lstrip("\ufeff"))
        if not (isinstance(record, dict) and record.get("hash") and record.get("salt")):
            raise ValueError("not a Recovery Kit record")
        await _write(db, _KIT, record)
        return ""
    record = await _read(db, _KIT)
    if record is None:
        return ""
    if not (isinstance(record, dict) and record.get("hash") and record.get("salt")):
        # A record is there but is not a Kit: report it, never treat it as "no Kit".
        raise ValueError("the stored Recovery Kit record is damaged")
    if command == "export":
        return json.dumps(record)
    public = record.get("public")
    return f"{public} {recovery_kit.kit_id(public)}" if public else "old"


async def _main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command not in ("public", "export", "import", "set_up", "mark_set_up", "backed_up"):
        sys.exit("usage: python -m scripts.kit_state public|export|import|set_up|mark_set_up|backed_up")
    from core.database import AsyncSessionLocal

    given = sys.stdin.read() if command == "import" else " ".join(sys.argv[2:])
    async with AsyncSessionLocal() as db:
        said = await run(db, command, given)
    if said:
        print(said)


if __name__ == "__main__":
    try:
        asyncio.run(_main())
    except Exception as exc:
        # The type only: this goes to snapshot.log, and the text of an error
        # here can carry the settings or the Kit's record.
        sys.exit(f"kit_state: did not work ({type(exc).__name__})")
