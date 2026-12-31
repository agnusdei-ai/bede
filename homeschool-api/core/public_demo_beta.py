"""Owner-approved public beta endpoint, independent of paid license terms."""

from datetime import datetime, timedelta, timezone

# Midnight after January 15, 2027 in America/Chicago (CST).
# Extending this requires an explicit reviewed code change, not a client clock.
PUBLIC_DEMO_CLOSES_AT = datetime(2027, 1, 16, 6, tzinfo=timezone.utc)
# The last Central (CST) calendar day the demo is open, for text people read.
_LAST_DAY = PUBLIC_DEMO_CLOSES_AT - timedelta(hours=6, microseconds=1)
PUBLIC_DEMO_LAST_DAY_TEXT = f"{_LAST_DAY:%B} {_LAST_DAY.day}, {_LAST_DAY.year}"
PUBLIC_DEMO_CLOSED_MESSAGE = (
    f"The public demo beta ended {PUBLIC_DEMO_LAST_DAY_TEXT}. "
    "Request onboarding at https://agnusdei.ai/inquire/ or email info@agnusdei.ai."
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def public_demo_closed() -> bool:
    return utc_now() >= PUBLIC_DEMO_CLOSES_AT
