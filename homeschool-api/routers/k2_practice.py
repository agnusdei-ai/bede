"""K-2 practice routes: phonics (services/k2_practice/phonics.py,
docs/K2_PRACTICE.md §5.1), handwriting (services/k2_practice/handwriting.py,
§5.2) and practical math (services/k2_practice/practical_math.py, §5.3).
Modelled on routers/map_practice.py.

    GET  /k2-practice/{student}/phonics/lesson                 a new lesson
    POST /k2-practice/{student}/phonics/lessons/{id}/answers   check one answer
    GET  /k2-practice/{student}/spelling/lesson                Sound Time's spelling step
    POST /k2-practice/{student}/spelling/lessons/{id}/answers  check one spelling
    GET  /k2-practice/{student}/handwriting/lesson             a new lesson
    POST /k2-practice/{student}/handwriting/lessons/{id}/done  the round was finished
    GET  /k2-practice/{student}/math/lesson                    a new lesson
    POST /k2-practice/{student}/math/lessons/{id}/answers      check one answer

Handwriting has no answers to check: Bede never checks, scores or judges a
child's writing, and the writing never reaches the server. Its one route
after the lesson says only that the round was finished, which writes one
work-ledger row (unaided, source "practice_round"), once per sign-in, and
nothing else: no mastery estimate, no quality score, no skill id.

The two areas share everything but the builder and the record they write:
the signed lesson id (each area signs with its own key, so a phonics id can
never be answered as a math one), the saved-grade level, the per-child
setting, one recorded round per area per sign-in, and the weights below.

Nothing about a lesson is stored. A lesson id names the level, domain, seed
and day and is signed for one learner, so the server rebuilds the same
lesson to check an answer and a made-up id is refused. The level comes from
the learner's SAVED grade, and the domain from their saved phonics record;
nothing in a request chooses either.

What a "Your turn" question records (decision 40(b), owner ruling
2026-11-16; the weights are product defaults, not research values):

    right on the first try    one ledger row (unaided), and a phonics
                              observation at QUIZ_EVIDENCE_WEIGHT (0.5);
                              for math, an observation for the topic's
                              skill at `confidence` 0.5
    right on the second try   one ledger row (with a hint), and an
                              observation at half that (0.25)

Each observation moves the estimate by its weight alone, without the
early-evidence boost other check-ins get (owner ruling 2026-11-16), so from a
fresh record no single practice answer can make a domain secure.
    answer shown              nothing at all, the ledger's standing rule
                              for work that was not completed

Each question records once, however often it is retried. Watching and
Together record nothing. No call here reaches an AI provider.

Sound Time's spelling step (kindergarten to grade 2, services/k2_practice/phonics.py's
``build_spelling_*``) keeps the same rules and weights, with its own round
per sign-in, and writes to the reading-and-spelling record's K-2 spelling
domain (``literacy``/``k2_spelling``) instead of the phonics record. Its
answer is a list of tile positions, never typed or spoken text.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import time
from datetime import date, datetime
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from core import consent, student_keys
from core import lesson_id as lesson_signing
from core.config import settings
from core.database import StudentConfig, get_db
from core.demo_code_session import get_personalization
from core.deps import (
    require_demo_practice_preview,
    require_family_data_write,
    require_learner_access,
    require_real_user,
)
from core.encryption import decrypt_json
from core.log_redaction import learner_ref
from models.schemas import GradeStage, SessionConfig
from services import diagnostic as math_record
from services.diagnostic import literacy as literacy_record
from services.diagnostic import phonics as phonics_record
from services.diagnostic.activity import record_activity
from services.k2_practice import handwriting, phonics, practical_math
from services.k2_practice import demo_math, demo_rounds
from services.practice.evidence import QUIZ_EVIDENCE_WEIGHT

log = logging.getLogger("sage.k2_practice")

router = APIRouter(prefix="/k2-practice", tags=["k2-practice"])

NOT_FOUND = "Practice is not available."
#: Misses allowed on a "Your turn" question before the answer is shown.
YOUR_TURN_TRIES = 2

#: How far a "Your turn" answer moves the phonics estimate, by try. Owner
#: product defaults (decision 40(b), 2026-11-16), not research-backed values.
FIRST_TRY_WEIGHT = QUIZ_EVIDENCE_WEIGHT
SECOND_TRY_WEIGHT = QUIZ_EVIDENCE_WEIGHT / 2

_PROGRESS_TTL_SECONDS = 6 * 60 * 60
_MAX_PROGRESS = 4096

#: One recorded round per area per sign-in, and at most this many recorded
#: answers in it (owner ruling 2026-11-16, a product default). Later rounds
#: ("Another one") still work and record nothing.
MAX_RECORDED_ANSWERS = 3
AREA = "phonics"

#: (student, area, sign-in) -> {"at", "lesson_id", "count"}. The round is the
#: lesson whose answer was the first one recorded in that sign-in. Keyed on the
#: SIGN-IN (a digest of the authenticated token's own claims), never on the
#: client's session id, which a page reload re-mints: a reload or a fresh
#: lesson id must not open a second recorded round, and a new sign-in does.
#: In memory, like `_progress`: a server restart forgets it, so at most one
#: more round could record after a restart.
_rounds: dict[tuple[str, str, str], dict] = {}

#: (student, lesson id) -> {"at": monotonic, "misses": {index: n}, "done": set}.
#: In memory only, like map practice: a restart forgets misses, never a record.
_progress: dict[tuple[str, str], dict] = {}


#: What a lesson id's middle number indexes, per area: phonics domains, math
#: topics, handwriting styles (so the style a lesson was built in is signed
#: into its id).
_AREA_ITEMS = {
    "phonics": phonics.DOMAINS, "math": practical_math.TOPICS, "handwriting": handwriting.SCRIPTS,
    "spelling": (phonics.SPELLING_DOMAIN,),
}


def _mac(student_name: str, body: str, area: str = "phonics") -> str:
    # Each area signs with its own prefix, so an id minted for one area is a
    # forgery to the other.
    return lesson_signing.lesson_mac(f"k2-practice-{area}", student_name, body)


def _today() -> datetime:
    return lesson_signing.utc_now()


def mint_lesson_id(student_name: str, level: str, domain: str, seed: int, audio: bool = True,
                   area: str = "phonics") -> str:
    """`domain` is the area's item: a phonics domain or a math topic."""
    body = f"{level}-{_AREA_ITEMS[area].index(domain)}-{seed}-{_today():%Y%m%d}-{1 if audio else 0}"
    return f"{body}-{_mac(student_name, body, area)}"


def read_lesson_id(student_name: str, lesson_id: str, area: str = "phonics") -> tuple[str, str, int, bool]:
    """(level, domain or topic, seed, audio) for an id this server signed for
    this learner and this area, today or yesterday. Anything else is the same
    404. `audio` is signed in, so a lesson built without sound cannot be
    answered as one with it."""
    try:
        level, domain_index, seed, day, audio, mac = lesson_id.split("-")
        body = f"{level}-{domain_index}-{seed}-{day}-{audio}"
        if not hmac.compare_digest(mac, _mac(student_name, body, area)):
            raise ValueError
        if day not in lesson_signing.valid_days(_today()) or level not in phonics.LEVELS or audio not in ("0", "1"):
            raise ValueError
        return level, _AREA_ITEMS[area][int(domain_index)], int(seed), audio == "1"
    except (ValueError, IndexError):
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None


def sign_in_key(auth: dict) -> str:
    """A stable digest of one sign-in: the token's own claims, which survive a
    page reload and change with a new sign-in. Never a credential."""
    parts = [str(auth.get(k, "")) for k in ("role", "sub", "learner", "device_id", "iat", "exp")]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:24]


def _round(student_name: str, auth: dict, area: str = AREA) -> dict:
    now = time.monotonic()
    if len(_rounds) >= _MAX_PROGRESS:
        for key in [k for k, v in _rounds.items() if now - v["at"] > _PROGRESS_TTL_SECONDS]:
            _rounds.pop(key, None)
        while len(_rounds) >= _MAX_PROGRESS:
            _rounds.pop(next(iter(_rounds)))
    entry = _rounds.setdefault((student_name, area, sign_in_key(auth)),
                               {"at": now, "lesson_id": None, "count": 0})
    entry["at"] = now
    return entry


def _state(student_name: str, lesson_id: str) -> dict:
    now = time.monotonic()
    if len(_progress) >= _MAX_PROGRESS:
        for key in [k for k, v in _progress.items() if now - v["at"] > _PROGRESS_TTL_SECONDS]:
            _progress.pop(key, None)
        while len(_progress) >= _MAX_PROGRESS:
            _progress.pop(next(iter(_progress)))
    state = _progress.setdefault((student_name, lesson_id), {"at": now, "misses": {}, "done": set()})
    state["at"] = now
    return state


async def _saved_config(db: AsyncSession, student_name: str) -> SessionConfig:
    row = await db.get(StudentConfig, student_name)
    if row is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    from routers.pod import _config_aad

    config = SessionConfig(**decrypt_json(
        row.config_enc, _config_aad(student_name), await student_keys.get_existing(db, student_name)
    ))
    # A subject added for today can open its practice round too.
    return config.with_today_subjects_added(date.today())


async def saved_today(db: AsyncSession, student_name: str):
    """Today's plan as the parent saved it, never the copy a tablet sent. Any
    failure is no plan."""
    try:
        return (await _saved_config(db, student_name)).today
    except Exception:
        return None


async def saved_practice_offers(db: AsyncSession, student_name: str) -> str:
    """The per-child practice setting as the parent last SAVED it, never the
    copy a tablet sent with a turn. A tablet holds the config it loaded at the
    start of the session, so a parent switching a child to "off" or "only
    sets I approved" mid-session would otherwise not reach the offer gate.
    Fails closed: no saved row, or one that cannot be read, is "off"."""
    try:
        return (await _saved_config(db, student_name)).practice_offers
    except Exception:
        return "off"


async def _level_for(db: AsyncSession, student_name: str) -> str:
    """The learner's level from their SAVED grade, never from the request.
    Only "todays_subjects" serves a round: with "off" there is no practice,
    and with "only sets I approved" there is no approved phonics, handwriting
    or math set yet, so none may build a lesson or record anything. The areas
    share the K, 1, 2 levels (a test keeps the lists equal)."""
    return _level_from(await _saved_config(db, student_name))


def _level_from(config: SessionConfig) -> str:
    level = phonics.level_for_grade(config.grade)
    if (level is None or config.grade_stage != GradeStage.foundations
            or config.practice_offers != "todays_subjects"):
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return level


async def _saved_phonics_vector(db: AsyncSession, student_name: str) -> Optional[dict]:
    summary = await phonics_record.get_phonics_summary(db, student_name)
    if not summary:
        return None
    return {d["skills"][0]["skill_id"].split(".", 1)[1]: d["average_probability"] for d in summary["domains"]}


# Demo Sound Time and Map Practice (decision 40(g) as amended 2026-11-19).
# Fixed /demo/... paths come before the household /{student_name}/phonics/...
# paths, which would otherwise catch them.
class DemoRoundAnswer(BaseModel):
    """One demo Sound Time or Map Practice answer: a tapped choice or, on a
    map, a tapped square. Nothing typed or spoken is accepted."""
    model_config = ConfigDict(extra="forbid")

    phase: Literal["together", "your_turn"]
    index: int = Field(ge=0, le=9)
    choice: Optional[str] = Field(default=None, min_length=1, max_length=24)
    cell: Optional[tuple[int, int]] = None

    @model_validator(mode="after")
    def _one_answer(self) -> "DemoRoundAnswer":
        if (self.choice is None) == (self.cell is None):
            raise ValueError("send exactly one of choice or cell")
        return self


@router.get("/demo/phonics/lesson")
async def new_demo_phonics_lesson(
    audio: bool = True,
    auth: dict = Depends(require_demo_practice_preview),
) -> dict:
    """A temporary Sound Time round for a live demo. Nothing is recorded."""
    level = await _demo_math_level(auth)
    return demo_rounds.create_lesson(auth, "phonics", level, audio=audio)


@router.get("/demo/maps/lesson")
async def new_demo_map_lesson(auth: dict = Depends(require_demo_practice_preview)) -> dict:
    """A temporary Map Practice round for a live demo. Nothing is recorded."""
    level = await _demo_math_level(auth)
    return demo_rounds.create_lesson(auth, "maps", level)


async def _demo_answer(area: str, lesson_id: str, body: DemoRoundAnswer, auth: dict) -> dict:
    level = await _demo_math_level(auth)
    return demo_rounds.answer(
        auth, area, lesson_id, body.phase, body.index,
        current_level=level, choice=body.choice, cell=body.cell,
    )


@router.post("/demo/phonics/lessons/{lesson_id}/answers")
async def answer_demo_phonics(
    lesson_id: str, body: DemoRoundAnswer, auth: dict = Depends(require_demo_practice_preview),
) -> dict:
    """Check a demo Sound Time answer without reading or writing learner records."""
    return await _demo_answer("phonics", lesson_id, body, auth)


@router.post("/demo/maps/lessons/{lesson_id}/answers")
async def answer_demo_map(
    lesson_id: str, body: DemoRoundAnswer, auth: dict = Depends(require_demo_practice_preview),
) -> dict:
    """Check a demo Map Practice answer without reading or writing learner records."""
    return await _demo_answer("maps", lesson_id, body, auth)


@router.get("/{student_name}/phonics/lesson")
async def new_lesson(
    student_name: str,
    audio: bool = True,
    auth: dict = Depends(require_real_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """`audio=false` means the child's device cannot speak this round. It may
    only remove questions that work only by ear; the level and domain still
    come from the saved grade and the saved phonics record."""
    await require_learner_access(auth, student_name, db)
    await consent.require_collection(db, student_name)
    level = await _level_for(db, student_name)
    domain = phonics.domain_for(level, await _saved_phonics_vector(db, student_name))
    seed = secrets.randbelow(1_000_000)
    lesson = phonics.build_lesson(level, seed, domain, audio=audio)
    lesson["lesson_id"] = mint_lesson_id(student_name, level, domain, seed, audio)
    lesson["your_turn_tries"] = YOUR_TURN_TRIES
    # Whether the finish screen may offer the spelling step: grades K-2, a
    # device that can speak.
    lesson["spelling_offered"] = _spelling_open(level) and audio
    return lesson


class PhonicsAnswer(BaseModel):
    """One answer: a tapped choice or spoken words, never anything else, so
    nothing a child types or says is kept."""
    model_config = ConfigDict(extra="forbid")

    phase: Literal["together", "your_turn"]
    index: int = Field(ge=0, le=9)
    choice: Optional[str] = Field(default=None, max_length=24)
    spoken: Optional[str] = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _one_answer(self) -> "PhonicsAnswer":
        if (self.choice is None) == (self.spoken is None):
            raise ValueError("send exactly one of choice or spoken")
        return self


async def _record(db: AsyncSession, student_name: str, domain: str, first_try: bool) -> bool:
    """One completed question: a ledger row, then the weighted observation.
    Both best-effort, as every diagnostic write is. The observation moves the
    estimate by its weight alone and does not count toward the early-evidence
    window Bede's in-lesson check-ins use (owner rulings 2026-11-16)."""
    recorded = await record_activity(
        db, student_name, phonics.LEDGER_SUBJECT_AREA, domain, phonics.DOMAIN_LABELS[domain],
        "correct" if first_try else "partial",
        source="practice_round",
    )
    if settings.retain_mastery_profiles:
        await phonics_record.process_evidence(
            db, student_name, domain, "correct",
            weight=FIRST_TRY_WEIGHT if first_try else SECOND_TRY_WEIGHT,
            # Practice moves the estimate by its weight alone, never the
            # early-evidence boost, and does not use up that window for
            # Bede's own check-ins (owner rulings 2026-11-16).
            skip_calibration_boost=True,
            count_toward_calibration=False,
        )
    return recorded


@router.post("/{student_name}/phonics/lessons/{lesson_id}/answers")
async def answer(
    student_name: str,
    lesson_id: str,
    body: PhonicsAnswer,
    auth: dict = Depends(require_family_data_write),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await require_learner_access(auth, student_name, db)
    await consent.require_collection(db, student_name)
    await _level_for(db, student_name)
    level, domain, seed, audio = read_lesson_id(student_name, lesson_id)
    if not audio and domain in phonics.AUDIO_ONLY_DOMAINS:
        # A lesson built without sound has no questions that work only by ear.
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    try:
        task = phonics.build_task(level, domain, seed, body.phase, body.index)
    except ValueError:
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None

    return await _settle(db, student_name, lesson_id, body, auth, task, AREA,
                         lambda text: phonics.match_spoken(task, text),
                         lambda first_try: _record(db, student_name, domain, first_try=first_try))


async def _settle(db, student_name: str, lesson_id: str, body: "PhonicsAnswer", auth: dict, task,
                  area: str, match, record) -> dict:
    """Check one answer to an area's task and, for a right "Your turn"
    answer in the sign-in's recorded round, write it once through `record`.
    Shared by phonics and math, so the two keep one set of rules."""
    choice = body.choice
    if body.spoken is not None:
        choice = match(body.spoken)
        if choice is None:
            # Not understood is not a miss and not an answer: ask again.
            return {"understood": False, "correct": False}
    if choice not in task.choices:
        raise HTTPException(status_code=422, detail="That is not one of the choices.")
    return await _settle_checked(student_name, lesson_id, body.phase, body.index, auth,
                                 task.is_right(choice), task.reveal(), area, record)


async def _settle_checked(student_name: str, lesson_id: str, phase: str, index: int, auth: dict,
                          right: bool, reveal: dict, area: str, record) -> dict:
    """The rules every area's checked answer follows once it is known to be
    right or not: Together records nothing, "Your turn" allows two tries,
    each question records once, and only the sign-in's first recorded round
    records at all. Shared by phonics, spelling and math."""
    if phase == "together":
        # Guided: a miss shows the answer straight away. Nothing is recorded.
        return {"understood": True, "correct": right, **({} if right else {"reveal": reveal})}

    state = _state(student_name, lesson_id)
    misses = state["misses"].get(index, 0)
    if index in state["done"]:
        # Already settled: a retry never records a second time.
        return {"understood": True, "correct": right, "recorded": False}
    if not right:
        misses += 1
        state["misses"][index] = misses
        if misses >= YOUR_TURN_TRIES:
            # The answer is shown and the question is over. Nothing is recorded.
            state["done"].add(index)
            return {"understood": True, "correct": False, "tries_left": 0, "reveal": reveal}
        return {"understood": True, "correct": False, "tries_left": YOUR_TURN_TRIES - misses}

    # Claimed before the first await, so two overlapping retries cannot both record.
    state["done"].add(index)
    # The round is claimed by its first RECORDED answer, never by serving a
    # lesson: opening a round and leaving, a lost response and "Try again", or
    # a no-sound lesson with nothing to answer leave the round unused. The
    # check and the claim run with no await between them, so two lessons
    # answered at once in one sign-in cannot both become the recorded round.
    entry = _round(student_name, auth, area)
    if entry["lesson_id"] is None:
        entry["lesson_id"] = lesson_id
    if entry["lesson_id"] != lesson_id or entry["count"] >= MAX_RECORDED_ANSWERS:
        # "Another one": practice only. Nothing is written anywhere.
        return {"understood": True, "correct": True, "recorded": False, "practice_only": True}
    entry["count"] += 1
    recorded = await record(misses == 0)
    if not recorded:
        log.info("K-2 %s practice answer not recorded for %s", area, learner_ref(student_name))
    return {"understood": True, "correct": True, "recorded": recorded}


# ── Spelling, Sound Time's last step for kindergarten to grade 2 ──────────────────────

SPELLING_AREA = "spelling"


def _spelling_open(level: Optional[str]) -> bool:
    """The spelling step exists for kindergarten to grade 2 (kindergarten's is
    sound-to-letter, never conventional spelling). It is code-checked,
    so NEW_EVIDENCE_ENGINES_ENABLED (which switches model-judged check-ins)
    does not gate it; the per-child practice setting does, as for every
    Sound Time round."""
    return level in phonics.SPELLING_LEVELS


@router.get("/{student_name}/spelling/lesson")
async def new_spelling_lesson(
    student_name: str,
    audio: bool = True,
    auth: dict = Depends(require_real_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Sound Time's spelling step: the level from the saved grade (K to 2
    only), the words from the authored lists, nothing from the request.
    Every question works by ear (the word is spoken), so a device that cannot
    speak gets no spelling step at all."""
    await require_learner_access(auth, student_name, db)
    await consent.require_collection(db, student_name)
    config = await _saved_config(db, student_name)
    _level_from(config)
    level = phonics.spelling_level_for_grade(config.grade)
    if not _spelling_open(level) or not audio:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    seed = secrets.randbelow(1_000_000)
    lesson = phonics.build_spelling_lesson(level, seed)
    lesson["lesson_id"] = mint_lesson_id(student_name, level, phonics.SPELLING_DOMAIN, seed, True,
                                         area=SPELLING_AREA)
    lesson["your_turn_tries"] = YOUR_TURN_TRIES
    return lesson


class SpellingAnswer(BaseModel):
    """One spelling: the tile positions the child tapped, in order. Never
    letters, typed text or speech, so nothing a child writes is kept."""
    model_config = ConfigDict(extra="forbid")

    phase: Literal["together", "your_turn"]
    index: int = Field(ge=0, le=9)
    tiles: list[int] = Field(min_length=1, max_length=12)


async def _record_spelling(db: AsyncSession, student_name: str, grade: str, first_try: bool) -> bool:
    """One spelled word: a ledger row, then the weighted observation in the
    reading-and-spelling record's K-2 spelling domain. Practice moves the
    estimate by its weight alone and does not count toward calibration,
    exactly as phonics practice does (owner rulings 2026-11-16). Both
    best-effort."""
    recorded = await record_activity(
        db, student_name, phonics.SPELLING_SUBJECT_AREA, phonics.SPELLING_DOMAIN, phonics.SPELLING_LABEL,
        "correct" if first_try else "partial",
        source="practice_round",
    )
    if settings.retain_mastery_profiles:
        await literacy_record.process_evidence(
            db, student_name, phonics.SPELLING_DOMAIN, "correct",
            weight=FIRST_TRY_WEIGHT if first_try else SECOND_TRY_WEIGHT,
            grade=grade,
            skip_calibration_boost=True,
            count_toward_calibration=False,
        )
    return recorded


@router.post("/{student_name}/spelling/lessons/{lesson_id}/answers")
async def answer_spelling(
    student_name: str,
    lesson_id: str,
    body: SpellingAnswer,
    auth: dict = Depends(require_family_data_write),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await require_learner_access(auth, student_name, db)
    await consent.require_collection(db, student_name)
    config = await _saved_config(db, student_name)
    _level_from(config)
    if not _spelling_open(phonics.spelling_level_for_grade(config.grade)):
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    level, _domain, seed, _audio = read_lesson_id(student_name, lesson_id, area=SPELLING_AREA)
    try:
        task = phonics.build_spelling_task(level, seed, body.phase, body.index)
    except ValueError:
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None
    if any(not 0 <= i < len(task.tiles) for i in body.tiles):
        raise HTTPException(status_code=422, detail="That is not one of the tiles.")
    return await _settle_checked(
        student_name, lesson_id, body.phase, body.index, auth,
        task.is_right(body.tiles), task.reveal(), SPELLING_AREA,
        lambda first_try: _record_spelling(db, student_name, config.grade.strip(), first_try=first_try),
    )


# ── Handwriting (docs/K2_PRACTICE.md §5.2) ───────────────────────────────────

HANDWRITING_AREA = "handwriting"


@router.get("/{student_name}/handwriting/lesson")
async def new_handwriting_lesson(
    student_name: str,
    audio: bool = True,
    auth: dict = Depends(require_real_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """A letter-formation lesson: the level from the saved grade and the
    letter shapes from the saved handwriting style, nothing from the request.
    No question works only by ear, so `audio` changes nothing but the id."""
    await require_learner_access(auth, student_name, db)
    await consent.require_collection(db, student_name)
    config = await _saved_config(db, student_name)
    level = _level_from(config)
    script = handwriting.script_for(config.handwriting_script)
    seed = secrets.randbelow(1_000_000)
    # Grade 2's words follow the session's own language, chosen at sign-in
    # (the token's locale claim), so a Spanish round never writes English words.
    locale = "es" if (auth.get("locale") or settings.locale) == "es" else "en"
    lesson = handwriting.build_lesson(level, script, seed, locale)
    lesson["lesson_id"] = mint_lesson_id(student_name, level, script, seed, audio, area=HANDWRITING_AREA)
    return lesson


class HandwritingDone(BaseModel):
    """That a round was finished, and how many "Your turn" items the child
    said they wrote. Nothing else is accepted: no drawing, no stroke, no
    picture, no words, so nothing the child wrote can reach the server."""
    model_config = ConfigDict(extra="forbid")

    written: int = Field(ge=0, le=9)


@router.post("/{student_name}/handwriting/lessons/{lesson_id}/done")
async def finish_handwriting(
    student_name: str,
    lesson_id: str,
    body: HandwritingDone,
    auth: dict = Depends(require_family_data_write),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Record that a handwriting round was finished: one work-ledger row,
    unaided, once. Only the sign-in's first finished round is recorded (the
    same one-round rule as the other areas); a retry of it, or any later
    round, writes nothing. Bede checks nothing about the writing, because it
    never sees it."""
    await require_learner_access(auth, student_name, db)
    await consent.require_collection(db, student_name)
    await _level_for(db, student_name)
    read_lesson_id(student_name, lesson_id, area=HANDWRITING_AREA)
    if body.written != handwriting.YOUR_TURN_TASKS:
        # Only a round walked to its end is a finished round.
        raise HTTPException(status_code=422, detail="The round is not finished.")
    # The check and the claim run with no await between them, so two
    # overlapping requests cannot both record.
    entry = _round(student_name, auth, HANDWRITING_AREA)
    if entry["lesson_id"] is None:
        entry["lesson_id"] = lesson_id
    if entry["lesson_id"] != lesson_id:
        return {"recorded": False, "practice_only": True}
    if entry["count"] >= 1:
        return {"recorded": False}
    entry["count"] = 1
    recorded = await record_activity(
        db, student_name, handwriting.LEDGER_SUBJECT_AREA, handwriting.LEDGER_SKILL,
        handwriting.LEDGER_LABEL, "correct", source="practice_round",
    )
    if not recorded:
        log.info("K-2 handwriting round not recorded for %s", learner_ref(student_name))
    return {"recorded": recorded}


# ── Practical math (docs/K2_PRACTICE.md §5.3) ────────────────────────────────

MATH_AREA = "math"


async def _demo_math_level(auth: dict) -> str:
    """Resolve the public-demo grade from its live, server-held session data."""
    code = auth.get("code")
    if not isinstance(code, str) or not code:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    _name, grade = await get_personalization(code)
    level = practical_math.level_for_grade(grade or settings.demo_grade)
    if level is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return level


class DemoMathAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phase: Literal["together", "your_turn"]
    index: int = Field(ge=0, le=9)
    choice: str = Field(min_length=1, max_length=24)
    submission_id: str = Field(min_length=16, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


# Register fixed demo paths before household paths with a leading
# {student_name}; otherwise FastAPI routes /demo/... through the family guard.
@router.get("/demo/math/lesson")
async def new_demo_math_lesson(
    topic: Optional[str] = Query(default=None, min_length=1, max_length=16),
    auth: dict = Depends(require_demo_practice_preview),
) -> dict:
    """Build a temporary, deterministic Number Time round for a live demo."""
    level = await _demo_math_level(auth)
    return demo_math.create_lesson(auth, level, topic)


@router.post("/demo/math/lessons/{lesson_id}/answers")
async def answer_demo_math(
    lesson_id: str,
    body: DemoMathAnswer,
    auth: dict = Depends(require_demo_practice_preview),
) -> dict:
    """Check a demo answer without reading or writing learner records."""
    level = await _demo_math_level(auth)
    return demo_math.answer(
        auth,
        lesson_id,
        body.phase,
        body.index,
        body.choice,
        body.submission_id,
        current_level=level,
    )


async def _saved_math_vector(db: AsyncSession, student_name: str) -> Optional[dict]:
    """The child's saved math record (skill id -> probability), or None when
    there is none or it cannot be read; then a lesson starts at the level's
    first topic."""
    from sqlalchemy import select

    from core.database import MasteryProfile
    from core.encryption import student_aad

    try:
        row = (await db.execute(select(MasteryProfile).where(
            MasteryProfile.student_name == student_name, MasteryProfile.subject_area == "mathematics",
        ))).scalar_one_or_none()
        if row is None:
            return None
        return decrypt_json(row.profile_enc, student_aad("mastery_profiles", "profile_enc", student_name,
                                                         "mathematics"),
                            await student_keys.get_existing(db, student_name))
    except Exception:
        return None


@router.get("/{student_name}/math/lesson")
async def new_math_lesson(
    student_name: str,
    audio: bool = True,
    auth: dict = Depends(require_real_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """A practical-math lesson: the level from the saved grade, the topic
    from the saved math record, nothing from the request. `audio=false` may
    only remove questions that work only by ear; no math question does, so
    the lesson is the same either way."""
    await require_learner_access(auth, student_name, db)
    await consent.require_collection(db, student_name)
    level = await _level_for(db, student_name)
    seed = secrets.randbelow(1_000_000)
    topic = practical_math.topic_for(level, await _saved_math_vector(db, student_name), seed)
    lesson = practical_math.build_lesson(level, seed, topic, audio=audio)
    lesson["lesson_id"] = mint_lesson_id(student_name, level, topic, seed, audio, area=MATH_AREA)
    lesson["your_turn_tries"] = YOUR_TURN_TRIES
    return lesson


class MathAnswer(PhonicsAnswer):
    """One answer to a math question: a tapped choice (a number, or which row
    has more), the number of counters on a ten-frame after the child dragged
    or tapped them (sent as that number, itself one of the choices), or
    spoken words. Never typed text: anything off the choices is refused, and
    nothing a child says is kept."""


async def _record_math(db: AsyncSession, student_name: str, skill: str, first_try: bool) -> bool:
    """One completed question: a ledger row naming `skill`, then the
    observation for it at its weight, through the math engine's own evidence
    path (services/diagnostic's process_evidence `confidence`). `skill` is
    practical_math.recorded_skill(task): counting for any building question
    (owner ruling 2026-11-16), the topic's skill when the child picked the
    answer. Practice skips the early-evidence boost and does not advance
    evidence_count, exactly as phonics practice does (owner rulings
    2026-11-16). Both best-effort."""
    from services.diagnostic.skill_map import get_skill

    recorded = await record_activity(
        db, student_name, practical_math.LEDGER_SUBJECT_AREA, skill, get_skill(skill).label,
        "correct" if first_try else "partial",
        source="practice_round",
    )
    if settings.retain_mastery_profiles:
        await math_record.process_evidence(
            db, student_name, f"probe.{skill}", "correct",
            FIRST_TRY_WEIGHT if first_try else SECOND_TRY_WEIGHT,
            GradeStage.foundations.value,
            skip_calibration_boost=True,
            count_toward_calibration=False,
        )
    return recorded


@router.post("/{student_name}/math/lessons/{lesson_id}/answers")
async def answer_math(
    student_name: str,
    lesson_id: str,
    body: MathAnswer,
    auth: dict = Depends(require_family_data_write),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await require_learner_access(auth, student_name, db)
    await consent.require_collection(db, student_name)
    await _level_for(db, student_name)
    level, topic, seed, _audio = read_lesson_id(student_name, lesson_id, area=MATH_AREA)
    try:
        task = practical_math.build_task(level, topic, seed, body.phase, body.index)
    except ValueError:
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None
    return await _settle(db, student_name, lesson_id, body, auth, task, MATH_AREA,
                         lambda text: practical_math.match_spoken(task, text),
                         lambda first_try: _record_math(db, student_name, practical_math.recorded_skill(task),
                                                        first_try=first_try))
