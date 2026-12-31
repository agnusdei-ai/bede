"""What the parent wants in the weekly report: which parts, in what order.

One household-wide layout. It holds no child's data: only the ids of report
sections, from a closed list. Stored like the other single-row parent settings.
"""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from core.database import ReportSettings
from core.encryption import aad_for, decrypt_json, encrypt_json

# The order here is the default order.
SECTIONS = ("waiting", "done", "standout", "held", "not_reached", "coming_up")

_KEY = "weekly_report"


def clean_sections(value: object) -> list[str]:
    """Known sections only, once each, in the order given. Nothing usable means
    every section: a report can't be emptied by accident."""
    kept: list[str] = []
    for item in value if isinstance(value, list) else []:
        if isinstance(item, str) and item in SECTIONS and item not in kept:
            kept.append(item)
    return kept or list(SECTIONS)


def _aad() -> bytes:
    return aad_for("report_settings", "settings_enc", _KEY)


async def get_sections(db: AsyncSession) -> list[str]:
    row = await db.get(ReportSettings, _KEY)
    if row is None:
        return list(SECTIONS)
    return clean_sections((decrypt_json(row.settings_enc, _aad()) or {}).get("sections"))


async def set_sections(db: AsyncSession, value: object) -> list[str]:
    sections = clean_sections(value)
    blob = encrypt_json({"sections": sections}, _aad())
    row = await db.get(ReportSettings, _KEY)
    if row is None:
        db.add(ReportSettings(key=_KEY, settings_enc=blob))
    else:
        row.settings_enc = blob
    await db.commit()
    return sections
