"""Print a one-time sign-in setup link for the parent or school administrator.

Run on the computer that runs Bede:  python -m scripts.adult_enrol_link
Whoever can run this already controls the installation, so it is the local
recovery of last resort. The link works once, for 30 minutes.
"""
import asyncio

from core.database import AsyncSessionLocal
from routers.adult_signin import issue_enrolment_link


async def _main() -> None:
    async with AsyncSessionLocal() as db:
        print(await issue_enrolment_link(db))


if __name__ == "__main__":
    asyncio.run(_main())
