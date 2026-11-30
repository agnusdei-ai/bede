"""Shared curriculum routing for every client; no demo-specific content tier.

This describes existing adapters, not a second content engine or a promotion
path. A selectable grade is not evidence of an authored full-year release.
"""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

from models.schemas import VALID_GRADES

CONTRACT_VERSION = 1
CATALOG_DIR = Path(__file__).resolve().parents[1] / "data/catalog"


def normalize_grade(grade: str) -> str:
    value = grade.strip().upper()
    if value == "0":
        value = "K"
    if value not in VALID_GRADES:
        raise ValueError("Unsupported curriculum grade")
    return value


def catalog_year_for_grade(grade: str) -> int | None:
    """One mapping used by tutoring and discovery; never map high school to K–8."""
    value = normalize_grade(grade)
    if value in ("K", "1"):
        return 1
    return int(value) if int(value) <= 8 else None


# What the tutor model is told about a Bede-original lesson's own source
# record. The pinned release data keeps its full authoring provenance (its
# digests must not move); the model is given a plain attribution instead, so
# it cannot repeat release-status wording to a learner (owner direction
# 2026-11-29). Third-party sources pass through unchanged.
BEDE_ORIGINAL_SOURCE = {
    "creator_editor_translator": "Bede",
    "edition": "Bede original instructional text",
    "attribution": "Bede-original explanation, tasks and invented contexts/data",
}


def model_facing_lesson(lesson: dict) -> dict:
    """A copy of ``lesson`` whose Bede-original source records carry a plain
    attribution rather than release-status provenance."""
    out = deepcopy(lesson)
    for source in out.get("sources") or ():
        if isinstance(source, dict) and str(source.get("url", "")).startswith("bede-original:"):
            source.update(BEDE_ORIGINAL_SOURCE)
    return out


def curriculum_availability() -> dict:
    """Public source/version metadata only: no learner plans or adult answers."""
    from services.grade8_curriculum_service import DATA_FILE, MANIFEST_SHA256, RELEASE_ID, enabled, load

    # Use the existing integrity-checked adapter. A missing/tampered accepted
    # release must fail explicitly, not be relabeled as ready or fall back.
    accepted = load()
    digest = sha256(DATA_FILE.read_bytes()).hexdigest()
    if digest != MANIFEST_SHA256:
        raise ValueError("Accepted curriculum manifest changed after verification")
    accepted_release = {
        "release_id": RELEASE_ID,
        "source_sha256": digest,
        "runtime_enabled": enabled(),
        "reviewed_records": accepted["reviewed_records"],
    }
    from services import upper_curriculum_service as upper
    upper_data = upper.load()
    upper_digest = sha256(upper.DATA_FILE.read_bytes()).hexdigest()
    if upper_digest != upper.MANIFEST_SHA256:
        raise ValueError("Reviewed curriculum manifest changed after verification")
    upper_release = {
        "release_id": upper.RELEASE_ID,
        "source_sha256": upper_digest,
        "runtime_enabled": upper.enabled(),
        "reviewed_records": len(upper_data["lessons"]),
        "human_accepted": False,
    }
    grades = []
    for grade in VALID_GRADES:
        year = catalog_year_for_grade(grade)
        catalog = CATALOG_DIR / f"year{year}.json" if year else None
        grades.append({
            "grade": grade,
            "default_route": "catalog_guided" if year else "grade_specific_practice",
            "catalog_year": year,
            "catalog_sha256": sha256(catalog.read_bytes()).hexdigest() if catalog else None,
            "accepted_full_year": accepted_release if grade == "8" else None,
            "reviewed_full_year": upper_release if grade in upper.GRADES else None,
        })
    return {"contract_version": CONTRACT_VERSION, "grades": grades}
