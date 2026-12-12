#!/usr/bin/env python3
"""
How much of Bede's curriculum produces evidence about learning, computed from
the code rather than written down by hand. See docs/ASSESSMENT_METHODS.md for
what each route measures and how.

    cd homeschool-api
    python3 scripts/evidence_coverage.py           # plain text
    python3 scripts/evidence_coverage.py --json    # the same numbers as JSON

Every number is printed with its denominator ("4 of 17 subjects"), because a
count without one reads as more than it is.

ADDING AN EVIDENCE ROUTE NEEDS ONE LINE HERE. Append a `Route(...)` to
`ROUTES` below, pointing at the real constants your route reads (the subjects
it is gated to, the grades it records for, the skills or domains it tracks).
If the route covers a subject listed in `NOT_YET_ASSESSED`, delete that line
too. tests/test_evidence_coverage.py fails, and says exactly what to add, when
a new engine, ledger area, `_record_*_evidence` function, prompt loader or
`record_activity` call site appears that no Route accounts for, and when a
subject is neither covered nor listed with a reason. docs/ASSESSMENT_METHODS.md
then needs a section with the route's key (tests/test_assessment_methods_doc.py).

Like every backend script, run it in the backend's own environment (its .env):
it imports the engines and the tutor service so their own constants are used.
It reads no database and makes no network call. Not run in CI; its
computation is pinned by tests/test_evidence_coverage.py.
"""
from __future__ import annotations

import argparse
import inspect
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Callable, Iterable, Optional, Sequence

API_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(API_ROOT))

from models.schemas import (  # noqa: E402
    DEMO_UPPER_GRADES,
    VALID_GRADES,
    GradeStage,
    Subject,
    grade_to_stage,
)

#: The four grade bands the grid reports, each a tuple of real grade labels.
BANDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("K-2", ("K", "1", "2")),
    ("3-5", ("3", "4", "5")),
    ("6-8", ("6", "7", "8")),
    ("9-12", tuple(DEMO_UPPER_GRADES)),
)

#: What kind of evidence a route produces.
#:   estimate  updates a mastery estimate (a MasteryProfile row)
#:   ledger    writes only to the work record (what was done, never a level)
#:   entered   holds results an adult typed in; Bede computes nothing from them
KINDS = ("estimate", "ledger", "entered")


def _ai():
    from services import ai_service
    return ai_service


def _all_grades(_grade: str, subject: Optional[Subject] = None) -> bool:
    return True


def _k2(grade: str, subject: Optional[Subject] = None) -> bool:
    return grade_to_stage(grade) == GradeStage.foundations


def _below_upper(grade: str, subject: Optional[Subject] = None) -> bool:
    return grade not in DEMO_UPPER_GRADES


def _literacy_grades(grade: str, subject: Optional[Subject] = None) -> bool:
    """Grades 3-12 by stage, and K-2 by its own band while Bede's
    model-judged check-ins are on (the same test as
    ai_service._literacy_band_open)."""
    from core.config import settings
    from services.diagnostic import literacy
    stage = grade_to_stage(grade)
    band_open = stage in _ai()._LITERACY_STAGES or (
        stage == GradeStage.foundations and bool(literacy.early_domains(grade))
        and bool(settings.new_evidence_engines_enabled))
    return band_open and bool(literacy.recordable_domains(grade))


def _science_grades(grade: str, subject: Optional[Subject] = None) -> bool:
    from services.diagnostic import science
    return bool(science.recordable_domains(grade))


def _nature_grades(grade: str, subject: Optional[Subject] = None) -> bool:
    from services.diagnostic import nature_study
    return bool(nature_study.recordable_domains(grade))


def _logic_grades(grade: str, subject: Optional[Subject] = None) -> bool:
    from services.diagnostic import logic
    return bool(logic.recordable_domains(grade))


def _ear_training_grades(grade: str, subject: Optional[Subject] = None) -> bool:
    from services import ear_training
    return ear_training.level_for_grade(grade) is not None


def _music_grades(grade: str, subject: Optional[Subject] = None) -> bool:
    from services.diagnostic import music
    return bool(music.recordable_domains(grade))


def _music_practice_grades(grade: str, subject: Optional[Subject] = None) -> bool:
    from services import music_practice
    return bool(music_practice.available_domains(grade))


def _instrument_grades(grade: str, subject: Optional[Subject] = None) -> bool:
    from services import instrument_practice
    return instrument_practice.available(grade)


def _picture_grades(grade: str, subject: Optional[Subject] = None) -> bool:
    from services.diagnostic import picture_study
    return bool(picture_study.recordable_domains(grade))


def _grade8_course_grades(module: str) -> Callable[..., bool]:
    """The Grade 8 course engines record only where their scope answers
    domains: grade 8, and nowhere else."""
    def records_at(grade: str, subject: Optional[Subject] = None) -> bool:
        import importlib
        return bool(importlib.import_module(module).recordable_domains(grade))
    return records_at


def _argument_grades(grade: str, subject: Optional[Subject] = None) -> bool:
    from services import essay_studio
    return essay_studio.stage_band(SimpleNamespace(grade=grade, essay_rhetoric_from_grade=None)) is not None


def _recitation_grades(grade: str, subject: Optional[Subject] = None) -> bool:
    from services import shakespeare_catalog
    return bool(shakespeare_catalog.passages_for_grade(grade))


def _orator_grades(grade: str, subject: Optional[Subject] = None) -> bool:
    from services import orators_studio
    return orators_studio.grade_allows(grade)


def _map_grades(grade: str, subject: Optional[Subject] = None) -> bool:
    """K-2 Map Practice, the work-record-only levels. Grades 3-12 Map
    Practice is the geography route."""
    from services import map_practice
    return map_practice.level_for_grade(grade) in map_practice.K2_LEVELS


def _history_grades(grade: str, subject: Optional[Subject] = None) -> bool:
    from services.diagnostic import history
    return bool(history.recordable_domains(grade))


def _geography_grades(grade: str, subject: Optional[Subject] = None) -> bool:
    from services.diagnostic import geography
    return bool(geography.recordable_domains(grade))


def _dibels_grades(grade: str, subject: Optional[Subject] = None) -> bool:
    from services import assessment_interop
    return grade in assessment_interop.DIBELS_GRADES


def _narration_subjects() -> Iterable[Subject]:
    return tuple(s for s in Subject if _ai().narration_is_scored(s))


def _recitation_passages() -> Sequence[str]:
    from services import shakespeare_catalog
    return tuple(p.id for p in shakespeare_catalog.PASSAGES)


def _marked_quiz_grades(grade: str, subject: Optional[Subject] = None) -> bool:
    """Math quizzes count at every grade; reading and spelling quizzes only
    where services/practice/evidence.py lets them: grade stages 3-5 and 6-8,
    the K-2 band (literacy.early_domains), and never 9-12."""
    from services.diagnostic import literacy
    from services.practice import evidence
    if subject == Subject.mathematics:
        return True
    if grade_to_stage(grade).value == evidence._EARLY_STAGE:
        return bool(literacy.early_domains(grade))
    return grade_to_stage(grade).value in evidence._LITERACY_STAGES and grade not in DEMO_UPPER_GRADES


def _k2_round_subjects() -> Iterable[Subject]:
    from services import k2_practice
    for area in sorted(k2_practice.ENABLED_AREAS):
        yield from k2_practice.AREA_SUBJECTS[area]


def _language_subjects() -> Iterable[Subject]:
    ai = _ai()
    return (*ai._LANGUAGE_CHECKIN_SUBJECTS, *ai._CLASSICAL_LANGUAGE_SUBJECTS)


def _classical_grades(language: str) -> Callable[..., bool]:
    def records_at(grade: str, subject: Optional[Subject] = None) -> bool:
        from services.diagnostic import classical_languages
        return bool(classical_languages.recordable_domains(language, grade))
    return records_at


def _classical_domains(language: str) -> Callable[[], Sequence[str]]:
    def get() -> Sequence[str]:
        from services.diagnostic import classical_languages
        return tuple(classical_languages.DOMAINS[language])
    return get


def _map_skills() -> Sequence[str]:
    from services import map_practice
    seen: list[str] = []
    for level in map_practice.K2_LEVELS:
        seen.extend(s for s in map_practice.SKILLS[level] if s not in seen)
    return tuple(seen)


@dataclass(frozen=True)
class Route:
    """One way evidence about learning is produced.

    key          unique id; docs/ASSESSMENT_METHODS.md has a section for it
    label        what a parent would call it
    kind         one of KINDS
    areas        the subject_area values it writes (MasteryProfile rows or
                 work-record rows); empty for "entered"
    subjects     the Subject members it is gated to, read from the real gate
    records_at   (grade label, subject) -> whether it records there; the
                 subject is None when asking about the route as a whole
    tracked      its own skills or domains, or None when it feeds another
                 engine's (then `feeds` names which)
    any_subject  True when it runs in nearly every lesson rather than in a few
                 subjects (narration), so it is counted apart from the rest
    recorders    ai_service `_record_*_evidence` functions it owns
    call_sites   files (from homeschool-api/) whose record_activity calls it owns
    prompt_loader  the ai_service loader that reads its estimate back into the
                 lesson prompt, or None when it is write-only
    """
    key: str
    label: str
    kind: str
    areas: tuple[str, ...]
    subjects: Callable[[], Iterable[Subject]]
    records_at: Callable[..., bool]
    tracked: Optional[Callable[[], Sequence[str]]] = None
    feeds: tuple[str, ...] = ()
    any_subject: bool = False
    recorders: tuple[str, ...] = ()
    call_sites: tuple[str, ...] = ()
    prompt_loader: Optional[str] = None


def _skill_map_ids() -> Sequence[str]:
    from services.diagnostic import skill_map
    return skill_map.all_skill_ids()


def _domains(module: str, name: str) -> Callable[[], Sequence[str]]:
    def get() -> Sequence[str]:
        import importlib
        return tuple(getattr(importlib.import_module(module), name))
    return get


def _const(module: str, name: str) -> Callable[[], Iterable[Subject]]:
    def get() -> Iterable[Subject]:
        import importlib
        return tuple(getattr(importlib.import_module(module), name))
    return get


_AI = "services.ai_service"
_SESSION = "services/ai_service.py"

#: ONE LINE PER EVIDENCE ROUTE. Order is the order docs/ASSESSMENT_METHODS.md
#: and the report use.
ROUTES: tuple[Route, ...] = (
    # Gate: _record_skill_evidence returns early unless subject is Mathematics.
    Route("mathematics", "Mathematics", "estimate", ("mathematics",),
          lambda: (Subject.mathematics,), _all_grades, _skill_map_ids,
          recorders=("_record_skill_evidence",), call_sites=(_SESSION,),
          prompt_loader="_load_mastery_vector_readonly"),
    # Gate: _record_phonics_evidence returns early unless K-2 Language Arts.
    Route("phonics", "Reading foundations (K-2)", "estimate", ("phonics",),
          lambda: (Subject.language_arts,), _k2,
          _domains("services.diagnostic.phonics", "DOMAINS"),
          recorders=("_record_phonics_evidence",), call_sites=(_SESSION,)),
    Route("literacy", "Reading and spelling (K-12)", "estimate", ("literacy",),
          _const(_AI, "_LITERACY_CHECKIN_SUBJECTS"), _literacy_grades,
          _domains("services.diagnostic.literacy", "ALL_DOMAINS"),
          recorders=("_record_literacy_evidence",), call_sites=(_SESSION,)),
    # assess_narration is scored in every subject except the faith subjects
    # (ai_service.NARRATION_UNSCORED_SUBJECTS, owner ruling 2026-12-08).
    Route("composition", "Writing and narration", "estimate", ("composition",),
          _narration_subjects, _all_grades,
          _domains("services.diagnostic.composition", "DOMAINS"),
          any_subject=True, call_sites=(_SESSION,)),
    Route("argument", "Essay Studio argument", "estimate", ("argument",),
          _const("services.essay_studio", "ESSAY_SUBJECTS"), _argument_grades,
          _domains("services.essay_studio", "ARGUMENT_DOMAINS")),
    Route("science", "Science", "estimate", ("science",),
          _const(_AI, "_SCIENCE_CHECKIN_SUBJECTS"), _science_grades,
          _domains("services.diagnostic.science", "ALL_DOMAINS"),
          recorders=("_record_science_evidence", "_record_observational_evidence"),
          call_sites=(_SESSION,)),
    Route("nature_study", "Nature Study", "estimate", ("nature_study",),
          _const(_AI, "_NATURE_CHECKIN_SUBJECTS"), _nature_grades,
          _domains("services.diagnostic.nature_study", "ALL_DOMAINS"),
          recorders=("_record_nature_study_evidence",), call_sites=(_SESSION,)),
    # The three Grade 8 course subjects share _record_course_evidence
    # (services/diagnostic/course_engine.py); it is listed on Spanish's line.
    Route("spanish_course", "Spanish (grade 8 course)", "estimate", ("spanish_course",),
          _const(_AI, "_SPANISH_COURSE_CHECKIN_SUBJECTS"),
          _grade8_course_grades("services.diagnostic.spanish_course"),
          _domains("services.diagnostic.spanish_course", "DOMAINS"),
          recorders=("_record_spanish_course_evidence", "_record_course_evidence"),
          call_sites=(_SESSION,)),
    Route("computing", "Computing & Research (grade 8 course)", "estimate", ("computing",),
          _const(_AI, "_COMPUTING_CHECKIN_SUBJECTS"),
          _grade8_course_grades("services.diagnostic.computing"),
          _domains("services.diagnostic.computing", "DOMAINS"),
          recorders=("_record_computing_evidence",), call_sites=(_SESSION,)),
    Route("health_literacy", "Health knowledge (grade 8 Movement & Health Literacy)", "estimate",
          ("health_literacy",),
          _const(_AI, "_HEALTH_LITERACY_CHECKIN_SUBJECTS"),
          _grade8_course_grades("services.diagnostic.health_literacy"),
          _domains("services.diagnostic.health_literacy", "DOMAINS"),
          recorders=("_record_health_literacy_evidence",), call_sites=(_SESSION,)),
    Route("music_knowledge", "Music knowledge", "estimate", ("music_knowledge",),
          _const(_AI, "_MUSIC_CHECKIN_SUBJECTS"), _music_grades,
          _domains("services.diagnostic.music", "ALL_DOMAINS"),
          recorders=("_record_music_evidence",), call_sites=(_SESSION,),
          prompt_loader="_load_music_vector_readonly"),
    Route("picture_study", "Picture study", "estimate", ("picture_study",),
          _const(_AI, "_PICTURE_STUDY_CHECKIN_SUBJECTS"), _picture_grades,
          _domains("services.diagnostic.picture_study", "ALL_DOMAINS"),
          recorders=("_record_picture_study_evidence",), call_sites=(_SESSION,),
          prompt_loader="_load_picture_study_vector_readonly"),
    Route("language_exposure", "Language exposure", "estimate", ("language_exposure",),
          _language_subjects, _below_upper,
          _domains("services.diagnostic.language_exposure", "LANGUAGES"),
          recorders=("_record_language_evidence",), call_sites=(_SESSION,)),
    # Gate: _record_logic_evidence returns early unless a Logic lesson and a
    # domain of the grade's band (3-5 informal, 6-12 formal; K-2 has none).
    Route("logic", "Logic", "estimate", ("logic",),
          lambda: (Subject.logic,), _logic_grades,
          _domains("services.diagnostic.logic", "ALL_DOMAINS"),
          recorders=("_record_logic_evidence",), call_sites=(_SESSION,)),
    Route("logic_practice", "Reasoning Practice (Logic, grades 3-12)", "estimate", ("logic",),
          lambda: (Subject.logic,), _logic_grades,
          feeds=("logic",), call_sites=("routers/logic_practice.py",)),
    # Gate: `_music_practice_allowed` (an Art & Music lesson in today's plan,
    # grades 3-12, and for 9-12 only the high-school domains the grade's
    # course teaches). Code-checked; it feeds the music_knowledge estimate.
    Route("music_practice", "Music Practice (Art & Music, grades 3-12)", "estimate", ("music_knowledge",),
          _const(_AI, "_MUSIC_CHECKIN_SUBJECTS"), _music_practice_grades,
          feeds=("music_knowledge",), call_sites=("routers/music_practice.py",)),
    # Ear Training writes the work record ONLY ("a listening round was
    # finished"): never a mastery estimate and never an answer. A listening
    # question is not a measure of a child's ear (the music refusal).
    Route("ear_training", "Ear Training (Art & Music, grades 3-12)", "ledger", ("ear_training",),
          _const(_AI, "_MUSIC_CHECKIN_SUBJECTS"), _ear_training_grades,
          call_sites=("routers/ear_training.py",)),
    # The two classical languages: one engine module, one MasteryProfile row
    # each. The lesson check-in and the Latin/Greek practice round write both.
    Route("latin", "Latin", "estimate", ("latin",),
          lambda: (Subject.latin,), _classical_grades("latin"), _classical_domains("latin"),
          recorders=("_record_classical_language_evidence",),
          call_sites=(_SESSION, "routers/classical_practice.py")),
    Route("greek", "Greek", "estimate", ("greek",),
          lambda: (Subject.greek,), _classical_grades("greek"), _classical_domains("greek"),
          recorders=("_record_classical_language_evidence",),
          call_sites=(_SESSION, "routers/classical_practice.py")),
    # Sound Time's spelling step (kindergarten to grade 2) feeds literacy's k2_spelling.
    Route("k2_rounds", "K-2 practice rounds (Sound Time and its spelling step, Number Time, Letter Time)",
          "estimate", ("phonics", "literacy", "mathematics", "handwriting"), _k2_round_subjects, _k2,
          feeds=("phonics", "literacy", "mathematics"), call_sites=("routers/k2_practice.py",)),
    Route("map_practice", "Map Practice", "ledger", ("map_skills",),
          _const(_AI, "_MAP_PRACTICE_SUBJECTS"), _map_grades, _map_skills,
          call_sites=("routers/map_practice.py",)),
    # Grades 3-12 Map Practice: code-checked rounds feed the geography
    # estimate (services/diagnostic/geography.py); no model tool.
    Route("geography", "Geography (Map Practice, grades 3-12)", "estimate", ("geography",),
          _const(_AI, "_UPPER_MAP_PRACTICE_SUBJECTS"), _geography_grades,
          _domains("services.diagnostic.geography", "DOMAINS"),
          call_sites=("routers/map_practice.py",)),
    # Gate: _record_history_evidence returns early unless History, grades 3-12.
    Route("history", "History", "estimate", ("history",),
          _const(_AI, "_HISTORY_CHECKIN_SUBJECTS"), _history_grades,
          _domains("services.diagnostic.history", "ALL_DOMAINS"),
          recorders=("_record_history_evidence",), call_sites=(_SESSION,)),
    # Practice Coach packs are not lesson subjects; math and the reading and
    # spelling packs land in these two.
    Route("marked_quiz", "Marked quizzes (Practice Coach)", "estimate", ("mathematics", "literacy"),
          lambda: (Subject.mathematics, Subject.language_arts), _marked_quiz_grades,
          feeds=("mathematics", "literacy"), call_sites=("services/practice/evidence.py",)),
    # Shakespeare recitation is the Art & Music strand.
    Route("recitation", "Shakespeare recitation", "ledger", ("shakespeare_recitation",),
          lambda: (Subject.art_music,), _recitation_grades,
          _recitation_passages,
          call_sites=("routers/recitation.py",)),
    # Gate: `_instrument_practice_allowed` (an Art & Music lesson in today's
    # plan, kindergarten to grade 12, and for 9-12 only a grade whose fine arts
    # course teaches notation). Work record only: no estimate, no score.
    Route("instrument_practice", "Instrument Practice (Art & Music, kindergarten to grade 12)", "ledger",
          ("instrument_practice",), lambda: (Subject.art_music,), _instrument_grades,
          call_sites=("routers/instrument_practice.py",)),
    Route("orators_studio", "Orator's Studio rehearsals", "ledger", ("orators_studio",),
          _const("services.orators_studio", "STUDIO_SUBJECTS"), _orator_grades,
          call_sites=("routers/orators_studio.py",)),
    # Entered by an adult from a printed report; reading, so Language Arts.
    Route("dibels", "DIBELS 8 results entered by an adult", "entered", (),
          lambda: (Subject.language_arts,), _dibels_grades,
          _domains("services.assessment_interop", "DIBELS_MEASURES")),
)

#: Subjects whose own content Bede deliberately never measures, with the
#: reason. A subject here may still appear in a route that records something
#: else in its lessons (a Latin word in a Saints lesson).
INTENTIONALLY_NOT_ASSESSED: dict[Subject, str] = {
    Subject.morning_time: "Prayer, hymn and poetry together; Morning Time is not a mastery subject.",
    Subject.scripture: "Faith formation is never scored (CLAUDE.md, Bede's Constitution).",
    Subject.saints: "Faith formation is never scored (CLAUDE.md, Bede's Constitution).",
    Subject.free_study: "Child-directed exploration; nothing is set to measure.",
}

#: Subjects with no evidence route of their own yet. Delete a line when a
#: route covering the subject is added to ROUTES; the test fails if you don't.
NOT_YET_ASSESSED: dict[Subject, str] = {
}


# ── The computation ──────────────────────────────────────────────────────────

def route_subjects(route: Route) -> tuple[Subject, ...]:
    seen: list[Subject] = []
    for s in route.subjects():
        if s not in seen:
            seen.append(s)
    return tuple(seen)


def route_grades(route: Route) -> tuple[str, ...]:
    """Grades the route records for in at least one of its subjects."""
    subjects = route_subjects(route)
    return tuple(g for g in VALID_GRADES if any(route.records_at(g, s) for s in subjects))


def subjects_with_route(*, include_any_subject: bool = False) -> list[Subject]:
    """Subjects at least one route is gated to. A route that runs in nearly
    every subject (narration, everywhere but the faith subjects) is left out
    unless asked, since counting it would make almost every subject "covered"
    by one rubric."""
    covered = set()
    for route in ROUTES:
        if route.any_subject and not include_any_subject:
            continue
        covered.update(route_subjects(route))
    return [s for s in Subject if s in covered]


def unclassified_subjects() -> list[Subject]:
    covered = set(subjects_with_route())
    return [s for s in Subject
            if s not in covered and s not in INTENTIONALLY_NOT_ASSESSED and s not in NOT_YET_ASSESSED]


def tracked_counts() -> dict[str, Optional[int]]:
    return {r.key: (len(tuple(r.tracked())) if r.tracked else None) for r in ROUTES}


def prompt_loaders_in_code() -> list[str]:
    source = inspect.getsource(_ai())
    return sorted(set(re.findall(r"^async def (_load_\w+_vector_readonly)\(", source, re.M)))


def engines_reaching_prompt() -> list[str]:
    return [r.key for r in ROUTES if r.prompt_loader]


def estimate_engines() -> list[str]:
    """Routes with their own estimate (those that feed another engine's
    estimate are not separate engines)."""
    return [r.key for r in ROUTES if r.kind == "estimate" and not r.feeds]


#: Spelling is assessed at every grade from kindergarten to 8 and, by owner
#: decision (2026-12-08), not at all for grades 9-12: the upper courses teach
#: no spelling, so a parent would be shown a record for material the year
#: never covers.
SPELLING_NOT_ASSESSED_REASON = (
    "Intentionally not assessed: the upper-school courses teach no spelling (owner decision 2026-12-08).")


def spelling_coverage() -> dict[str, dict]:
    """grade -> how spelling is taught and recorded there, computed from the
    code. `round` is Sound Time's code-checked spelling step (kindergarten to
    grade 2), `check_in` Bede's lesson check-in (a spelling domain the grade
    records, in Language Arts or Living Books), `marked_quiz` a teacher's
    marks on a Practice Coach spelling quiz. A grade 9-12 has no route and
    says why."""
    from services.diagnostic import literacy
    from services.k2_practice import phonics

    spelling_domains = {literacy.EARLY_SPELLING_DOMAIN, "spelling_patterns", "spelling_homophones"}
    out: dict[str, dict] = {}
    for grade in VALID_GRADES:
        if grade in DEMO_UPPER_GRADES:
            out[grade] = {"routes": [], "status": "intentionally not assessed",
                          "reason": SPELLING_NOT_ASSESSED_REASON}
            continue
        routes = []
        if phonics.spelling_level_for_grade(grade):
            routes.append("round")
        if _literacy_grades(grade) and spelling_domains & set(literacy.recordable_domains(grade)):
            routes.append("check_in")
        if _marked_quiz_grades(grade, Subject.language_arts) and \
                spelling_domains & set(literacy.recordable_domains(grade)):
            routes.append("marked_quiz")
        out[grade] = {"routes": routes, "status": "covered" if routes else "NOT COVERED"}
    return out


def grid() -> dict[str, dict[str, list[str]]]:
    """subject value -> band name -> keys of the subject-gated routes that
    record for some grade in that band."""
    out: dict[str, dict[str, list[str]]] = {}
    for subject in Subject:
        row: dict[str, list[str]] = {}
        for band, grades in BANDS:
            row[band] = [
                r.key for r in ROUTES
                if not r.any_subject and subject in route_subjects(r)
                and any(r.records_at(g, subject) for g in grades)
            ]
        out[subject.value] = row
    return out


def compute() -> dict:
    total = len(Subject)
    covered = subjects_with_route()
    engines = estimate_engines()
    reaching = engines_reaching_prompt()
    g = grid()
    band_cover = {
        band: sum(1 for s in Subject if g[s.value][band]) for band, _ in BANDS
    }
    return {
        "subjects_total": total,
        "subjects_with_route": [s.value for s in covered],
        "subjects_with_route_count": len(covered),
        "any_subject_routes": [r.key for r in ROUTES if r.any_subject],
        "intentionally_not_assessed": {s.value: why for s, why in INTENTIONALLY_NOT_ASSESSED.items()},
        "not_yet_assessed": {s.value: why for s, why in NOT_YET_ASSESSED.items()},
        "unclassified": [s.value for s in unclassified_subjects()],
        "routes_total": len(ROUTES),
        "engines_total": len(engines),
        "tracked": tracked_counts(),
        "engines_reaching_prompt": reaching,
        "engines_reaching_prompt_count": len(reaching),
        "grid": g,
        "spelling_by_grade": spelling_coverage(),
        "band_subjects_with_route": band_cover,
        "routes": {
            r.key: {
                "label": r.label, "kind": r.kind, "areas": list(r.areas), "feeds": list(r.feeds),
                "subjects": [s.value for s in route_subjects(r)], "grades": list(route_grades(r)),
                "any_subject": r.any_subject, "prompt_loader": r.prompt_loader,
            }
            for r in ROUTES
        },
    }


def render_text(data: dict) -> str:
    n = data["subjects_total"]
    lines = [
        "Evidence coverage (computed from the code)",
        "",
        f"Subjects with at least one subject-specific evidence route: "
        f"{data['subjects_with_route_count']} of {n}",
        f"  {', '.join(data['subjects_with_route'])}",
        f"Routes that run in nearly every subject (counted separately): "
        f"{', '.join(data['any_subject_routes']) or 'none'}",
        f"Intentionally not assessed: {len(data['intentionally_not_assessed'])} of {n}",
    ]
    lines += [f"  {s}: {why}" for s, why in data["intentionally_not_assessed"].items()]
    lines.append(f"Not yet assessed: {len(data['not_yet_assessed'])} of {n}")
    lines += [f"  {s}: {why}" for s, why in data["not_yet_assessed"].items()]
    if data["unclassified"]:
        lines.append(f"UNCLASSIFIED: {len(data['unclassified'])} of {n}: {', '.join(data['unclassified'])}")
    lines += [
        "",
        f"Evidence routes: {data['routes_total']}; engines with their own estimate: {data['engines_total']}",
        f"Engines whose estimate reaches the lesson prompt: "
        f"{data['engines_reaching_prompt_count']} of {data['engines_total']} "
        f"({', '.join(data['engines_reaching_prompt'])})",
        "",
        "Skills or domains tracked per route:",
    ]
    for key, count in data["tracked"].items():
        route = data["routes"][key]
        if count is None:
            what = f"feeds {', '.join(route['feeds'])}" if route["feeds"] else "no fixed list (one per passage)"
        else:
            what = str(count)
        lines.append(f"  {key}: {what}")
    lines += ["", "Grade band x subject (subject-specific routes that record there):"]
    bands = [b for b, _ in BANDS]
    width = max(len(s.value) for s in Subject)
    lines.append("  " + "subject".ljust(width) + " | " + " | ".join(bands))
    for subject, row in data["grid"].items():
        cells = [",".join(row[b]) or "-" for b in bands]
        lines.append("  " + subject.ljust(width) + " | " + " | ".join(cells))
    lines.append("  " + "with a route".ljust(width) + " | " + " | ".join(
        f"{data['band_subjects_with_route'][b]} of {n}" for b in bands))
    lines += ["", "Spelling by grade (how it is taught and recorded):"]
    for grade, row in data["spelling_by_grade"].items():
        lines.append(f"  {grade}: " + (", ".join(row["routes"]) or row["status"]) +
                     (f" ({row['reason']})" if row.get("reason") else ""))
    lines.append("")
    lines.append("Narration (composition) is scored in every subject except Morning Time, Scripture and "
                 "Saints & Catechism, and is not in the grid.")
    return "\n".join(lines) + "\n"


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")
    args = parser.parse_args(argv)
    data = compute()
    sys.stdout.write(json.dumps(data, indent=2) + "\n" if args.json else render_text(data))
    return 0 if not data["unclassified"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
