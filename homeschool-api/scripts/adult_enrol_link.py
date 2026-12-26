"""Print a one-time sign-in setup link for the parent or school administrator.

Run on the computer that runs Bede:  python -m scripts.adult_enrol_link
Whoever can run this already controls the installation, so it is the local
recovery of last resort. The link works once, for 30 minutes.

--if-needed prints nothing when sign-in is already set up, so a setup re-run
does not open a reset link nobody asked for.
"""
import asyncio
import sys

from core.database import AsyncSessionLocal
from routers.adult_signin import enrolled, issue_enrolment_link


async def _main() -> None:
    async with AsyncSessionLocal() as db:
        if "--if-needed" in sys.argv[1:] and await enrolled(db):
            return
        print(await issue_enrolment_link(db))


if __name__ == "__main__":
    asyncio.run(_main())
