"""
Shakespeare recitation (part of Art & Music): a child says a Shakespeare passage back from memory
and the words they remembered are counted for their parent.

  GET  /recitation/passages?grade=     what a parent picks from (parent only)
  GET  /recitation/{student}/passage   the passage the parent picked, in full
  POST /recitation/{student}/attempts  check one attempt; "your_turn" records
  GET  /recitation/{student}/history   recorded attempts (parent only)

WHAT IS KEPT. One work-ledger row per "Your turn" attempt, holding which
passage, and how many of its words were said back. Never the child's words:
the attempt text is checked in memory and dropped. A "together" attempt is
practice with the text visible and records nothing, as K-2 practice's
Together step does. An attempt with no words recalled records nothing, since
the ledger records completed work and never failures.

NOT A SCORE. The count is reported as "38 of 44 words", never as a percent, a
grade or a level, and a child is never shown a history or compared with
anyone (services/diagnostic/activity.py).
"""
from __future__ import annotations

import logging
import re
import time
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core import consent, student_keys, trace_state
from core.database import SkillActivityLog, get_db
from core.deps import (
    require_family_data_write,
    require_learner_access,
    require_parent,
    require_real_user,
)
from core.encryption import decrypt_json, student_aad
from core.session_ref import trace_ref
from models.schemas import VALID_GRADES
from services import recitation, shakespeare_catalog
from services import recitation_observations as observations
from services.diagnostic.activity import record_activity

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/recitation", tags=["recitation"])

#: Its own ledger area, so recitation stays apart from picture and composer study.
LEDGER_SUBJECT_AREA = "shakespeare_recitation"
#: Recorded attempts per passage per sign-in; later attempts are checked and
#: shown but write nothing, so a child repeating a line cannot flood the ledger.
MAX_RECORDED_PER_SIGN_IN = 5
_SIGN_IN_TTL = 6 * 3600
_recorded: dict[tuple[str, str, str], tuple[int, float]] = {}


#: Attempts already answered in a sign-in, by their attempt id: whether that
#: first answer recorded. A repeat gets the same answer and records nothing.
_seen_attempts: dict[str, tuple[bool, float]] = {}
_MAX_SEEN_ATTEMPTS = 20_000


def _attempt_key(student_name: str, auth: dict, attempt_id: str) -> str:
    from routers.k2_practice import sign_in_key

    return f"{student_name}|{sign_in_key(auth)}|{attempt_id}"


def _seen(key: str) -> Optional[bool]:
    now = time.monotonic()
    if len(_seen_attempts) >= _MAX_SEEN_ATTEMPTS:
        for k, (_, at) in list(_seen_attempts.items()):
            if now - at > _SIGN_IN_TTL:
                del _seen_attempts[k]
        while len(_seen_attempts) >= _MAX_SEEN_ATTEMPTS:
            del _seen_attempts[next(iter(_seen_attempts))]
    hit = _seen_attempts.get(key)
    return hit[0] if hit is not None else None


def _take_slot(student_name: str, auth: dict, passage_id: str) -> bool:
    from routers.k2_practice import sign_in_key

    now = time.monotonic()
    for k, (_, at) in list(_recorded.items()):
        if now - at > _SIGN_IN_TTL:
            del _recorded[k]
    key = (student_name, sign_in_key(auth), passage_id)
    n, _ = _recorded.get(key, (0, now))
    if n >= MAX_RECORDED_PER_SIGN_IN:
        return False
    _recorded[key] = (n + 1, now)
    return True


async def _passage_for(db: AsyncSession, student_name: str) -> shakespeare_catalog.Passage:
    from routers.k2_practice import _saved_config

    config = await _saved_config(db, student_name)
    return shakespeare_catalog.chosen(config.recitation_passage, config.grade)


@router.get("/passages")
async def list_passages(
    grade: str = Query(...),
    _auth: dict = Depends(require_parent),
) -> dict:
    if grade not in VALID_GRADES:
        raise HTTPException(status_code=422, detail="Unknown grade")
    return {
        "default": shakespeare_catalog.default_for_grade(grade).id,
        "passages": [shakespeare_catalog.summary(p)
                     for p in shakespeare_catalog.passages_for_grade(grade)],
    }


@router.get("/{student_name}/passage")
async def get_passage(
    student_name: str,
    auth: dict = Depends(require_real_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await require_learner_access(auth, student_name, db)
    return shakespeare_catalog.full(await _passage_for(db, student_name))


class Attempt(BaseModel):
    model_config = ConfigDict(extra="forbid")

    passage_id: str = Field(max_length=40)
    phase: Literal["together", "your_turn"]
    text: str = Field(max_length=recitation.MAX_ATTEMPT_CHARS)
    #: One id per attempt, made by the screen and reused on its retries, so a
    #: repeated request records nothing twice (entry 56). Optional: an older
    #: client sends none and is answered as before. Shakespeare practice is
    #: typed recall only; there is no mode and no voice input here.
    attempt_id: Optional[str] = Field(default=None, min_length=8, max_length=64, pattern=r"^[A-Za-z0-9-]+$")


@router.post("/{student_name}/attempts")
async def check_attempt(
    student_name: str,
    body: Attempt,
    auth: dict = Depends(require_family_data_write),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await require_learner_access(auth, student_name, db)
    await consent.require_collection(db, student_name)
    passage = await _passage_for(db, student_name)
    if body.passage_id != passage.id:
        # The parent changed the passage since this screen opened.
        raise HTTPException(status_code=409, detail={"code": "passage_changed"})
    result = recitation.recall(passage.lines, passage.variants, body.text)
    # A retried attempt answers as the first did and records nothing. The
    # check and the claim run with no await between them, so two retries in
    # flight cannot both record; a failed write hands the claim back.
    key = _attempt_key(student_name, auth, body.attempt_id) if body.attempt_id else None
    if key is not None:
        earlier = _seen(key)
        if earlier is not None:
            return {**result, "recorded": earlier}
        _seen_attempts[key] = (False, time.monotonic())
    recorded = attempted = False
    if body.phase == "your_turn" and result["recalled"] > 0 and _take_slot(student_name, auth, passage.id):
        attempted = True
        recorded = await record_activity(
            db, student_name, LEDGER_SUBJECT_AREA, f"recitation.{passage.id}",
            f"Recited \"{passage.title}\"", "correct",
            source="recitation",
            words_recalled=result["recalled"], words_total=result["total"],
            session_ref=trace_ref(auth),
        )
        if recorded and trace_state.enabled():
            # "Your turn" shows no text, so the attempt is unaided. Only the
            # passage's own words and their marks are kept, never the attempt.
            await observations.store(db, student_name, observations.Observation(
                area=LEDGER_SUBJECT_AREA, passage_id=passage.id, title=passage.title, turn=0,
                marks=observations.marks_from_recall(
                    [_display_words(line) for line in passage.lines], result["lines"]),
                aid="hidden", lines_shown=0, mode="typed", checked_all=True,
                session_ref=trace_ref(auth),
            ))
    if key is not None:
        if attempted and not recorded:
            _seen_attempts.pop(key, None)  # the write failed: a retry may record
        else:
            _seen_attempts[key] = (recorded, time.monotonic())
    return {**result, "recorded": recorded}


def _display_words(line: str) -> list[str]:
    """The passage's words as printed, one for each word recall() counts."""
    return [w for w in recitation._WORD.findall(line or "") if re.sub(r"[^a-z]", "", w.lower())]


@router.get("/{student_name}/history")
async def history(
    student_name: str,
    _auth: dict = Depends(require_parent),
    db: AsyncSession = Depends(get_db),
) -> dict:
    rows = (await db.execute(
        select(SkillActivityLog).where(
            SkillActivityLog.student_name == student_name,
            SkillActivityLog.subject_area == LEDGER_SUBJECT_AREA,
        ).order_by(SkillActivityLog.completed_at.desc()).limit(50)
    )).scalars().all()
    key = await student_keys.get_existing(db, student_name)
    out = []
    for row in rows:
        try:
            d = decrypt_json(row.detail_enc, student_aad(
                "skill_activity_log", "detail_enc", student_name, row.subject_area, row.skill_id), key)
        except Exception:
            # A row that will not decrypt is left out of the history; the
            # type is logged, never the row's content.
            logger.warning("recitation history row unreadable (%s)", row.skill_id)
            continue
        p = shakespeare_catalog.get(row.skill_id.removeprefix("recitation."))
        out.append({
            "passage_id": p.id if p else None,
            "title": p.title if p else d.get("label"),
            "play": p.play if p else None,
            "words_recalled": d.get("words_recalled"),
            "words_total": d.get("words_total"),
            "at": row.completed_at.replace(microsecond=0).isoformat(),
        })
    return {"attempts": out}
