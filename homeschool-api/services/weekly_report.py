"""
The parent's weekly report: one child's last seven days, from records Bede
already keeps.

The report is put together by this code; no model writes any of it. It holds no
score, percentage, ranking or time on screen, nothing about faith beyond which
formation sessions were held, and none of a child's own words. "Coming up" is
the parent's own lesson notes, never a place-marker the AI wrote.

The one model call here reads a parent's request to rearrange the report and
answers with section ids from a closed list, which the parent then confirms.
"""
from __future__ import annotations

import json
import logging

from sqlalchemy import func, select

from core import report_settings, student_keys
from core.config import settings
from core.database import (
    EssayProposal,
    PracticeAssessment,
    PracticeSetRecord,
    StudentConfig,
)
from core.encryption import decrypt_json
from models.schemas import SessionConfig
from services import formation_record
from services.diagnostic import activity
from services.subject_coverage import coverage_for_student

log = logging.getLogger(__name__)

DAYS = 7


async def _count(db, model, student_name: str, status: str) -> int:
    return (await db.execute(
        select(func.count()).select_from(model).where(
            model.student_name == student_name, model.status == status)
    )).scalar_one()


async def _waiting(db, student_name: str) -> dict:
    return {
        "quiz_readings": await _count(db, PracticeAssessment, student_name, "needs_review"),
        "practice_sets": await _count(db, PracticeSetRecord, student_name, "draft"),
        "essay_readings": await _count(db, EssayProposal, student_name, "pending"),
    }


def _done(summary: dict) -> list[dict]:
    keys = ("label", "subject_area", "completed", "unaided", "with_a_hint", "with_help")
    return [{k: skill[k] for k in keys} for skill in summary["skills"]]


def _standout(summary: dict) -> list[str]:
    """Work that went past what was asked. Labels only; absent means nothing."""
    return [
        skill["label"] for skill in summary["skills"]
        if skill["distinction"].get("noteworthy") or skill["distinction"].get("original")
        or skill["quality"].get("exemplary")
    ][:3]


def _coming_up(config: SessionConfig) -> list[dict]:
    """The parent's own notes for what comes next, and nothing else."""
    notes = [
        {"subject": r.subject.value, "note": r.next_step or r.stopped_at}
        for r in config.lesson_resume
    ]
    focus = (config.lesson_focus or config.current_unit or "").strip()
    if focus:
        notes.insert(0, {"subject": None, "note": focus})
    return notes


async def _saved_config(db, student_name: str) -> SessionConfig | None:
    from routers.pod import _config_aad

    row = (await db.execute(
        select(StudentConfig).where(StudentConfig.student_name == student_name)
    )).scalar_one_or_none()
    if row is None:
        return None
    return SessionConfig(**decrypt_json(
        row.config_enc, _config_aad(student_name), await student_keys.get_existing(db, student_name)
    ))


async def build(db, student_name: str) -> dict | None:
    """The report in the parent's chosen order, or None when there is no saved plan."""
    config = await _saved_config(db, student_name)
    if config is None:
        return None
    order = await report_settings.get_sections(db)
    summary = await activity.summarize(db, student_name, since_days=DAYS)
    content: dict = {}
    for section in order:
        if section == "waiting":
            content[section] = await _waiting(db, student_name)
        elif section == "done":
            content[section] = _done(summary)
        elif section == "standout":
            content[section] = _standout(summary)
        elif section == "held":
            held = await formation_record.summarize(db, student_name, since_days=DAYS)
            content[section] = [
                {"subject": s["subject"], "days_held": s["days_held"]} for s in held["subjects"]
            ]
        elif section == "not_reached":
            coverage = await coverage_for_student(db, student_name, config.subjects)
            content[section] = [
                {"subject": c.subject.value, "days_since": c.days_since} for c in coverage if c.needs_attention
            ]
        elif section == "coming_up":
            content[section] = _coming_up(config)
    return {"days": DAYS, "sections": order, "content": content}


_LAYOUT_RULES = """
A parent is changing how their weekly report is laid out. The only parts are:
waiting (things for the parent to check), done (work finished), standout (one
piece of work to show), held (prayer, scripture and language sessions held),
not_reached (planned subjects not taught lately), coming_up (the parent's own
next-lesson notes).

The current order is: {current}.

Reply with ONLY one JSON object: {{"sections": [ids to show, in order]}}.
Change only what the parent asked for. Never add any other id."""


class LayoutUnclear(ValueError):
    pass


async def propose_layout(client, request: str, current: list[str]) -> list[str]:
    """What the parent's request would change the layout to. Saves nothing."""
    from services.ai_service import _constitution_preamble

    response = await client.messages.create(
        model=settings.tutor_model,
        max_tokens=200,
        temperature=0,
        system=_constitution_preamble() + _LAYOUT_RULES.format(current=", ".join(current)),
        messages=[{"role": "user", "content": request}],
    )
    text = "".join(getattr(b, "text", "") or "" for b in response.content)
    start, end = text.find("{"), text.rfind("}")
    try:
        asked = json.loads(text[start:end + 1])["sections"]
        known = [s for s in asked if s in report_settings.SECTIONS]
    except (ValueError, KeyError, TypeError):
        raise LayoutUnclear() from None
    if not known:
        raise LayoutUnclear()
    return report_settings.clean_sections(known)
