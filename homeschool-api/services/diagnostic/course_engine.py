"""
The shared body of the three Grade 8 course engines: Spanish
(services/diagnostic/spanish_course.py), Computing & Research
(services/diagnostic/computing.py) and Movement & Health Literacy
(services/diagnostic/health_literacy.py).

Each engine is the same light, calibrated blend every non-math engine uses
(`mastery._blend`, the one copy, pinned by
tests/diagnostic/test_shared_blend.py), stored as one MasteryProfile row
under its own subject_area, with the same load/update/store and render-only
summary contract as services/diagnostic/nature_study.py. What differs between
the three is only their vocabulary (domains, labels, hints, refusals), so the
behaviour lives here once and the three modules hold the words.

Three properties hold for all of them and are why this is one module:

* **Grade 8 only, and only what the course teaches.** Each course subject
  exists only in the accepted Grade 8 release, and
  data/curriculum/grade8-course-scope.json cites, for every domain, the
  course weeks that teach it (read through
  catalog_service.get_grade8_course_scope). A grade other than 8 records
  nothing; a domain the scope does not cite records nothing; an unreadable
  scope records nothing rather than everything.
* **No developmental order is invented.** The domains are strands of one
  course rather than steps of a ladder (vocabulary is not finished before
  listening begins), so `next_steps` names the least secure unsecured
  domains, the composition and language-exposure rule, never a fixed walk.
* **Refusals are data.** Each engine names the words its domains, tool
  fields and summary may never contain (`forbidden`); the tests scan all
  three surfaces for them.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from core.log_redaction import exc_text, learner_ref
from services.diagnostic.mastery import _blend, calibration_weight_for, classify_level

log = logging.getLogger(__name__)

MasteryVector = dict[str, float]


def engines_enabled() -> bool:
    """`NEW_EVIDENCE_ENGINES_ENABLED` (core/config.py), the one switch for
    Bede-judged evidence engines, on by default (owner ruling 2026-12-10).
    Turned off, these engines give no check-in note, the tool is refused at
    dispatch, nothing is written, and no summary is served. Read live, so a
    test or an operator change takes effect without re-importing anything."""
    from core.config import settings
    return bool(settings.new_evidence_engines_enabled)


_OUTCOME_SCORES: dict[str, float] = {
    "correct": 1.0,
    "partial": 0.65,
    "hint_dependent": 0.35,
    "incorrect": 0.0,
}


@dataclass
class CourseUpdate:
    domain: str
    prior: float
    posterior: float
    observed_at: str


@dataclass(frozen=True)
class CourseEngine:
    subject_area: str
    domains: tuple[str, ...]
    labels: dict
    hints: dict
    forbidden: frozenset
    #: Each engine module declares its own CALIBRATION_THRESHOLD and passes it.
    calibration_threshold: int

    # ── What may be recorded ────────────────────────────────────────────

    def taught_domains(self, grade: Optional[str]) -> frozenset[str]:
        """The domains the grade 8 course teaches, per the scope file. Empty
        for any other grade, and empty (never everything) when the scope
        cannot be read."""
        from services.catalog_service import get_grade8_course_scope

        return frozenset(get_grade8_course_scope(self.subject_area, grade) or ())

    def recordable_domains(self, grade: Optional[str]) -> tuple[str, ...]:
        """In DOMAINS order, the domains evidence may be recorded for at this
        grade. The check-in note lists exactly these and the recorder
        accepts exactly these."""
        taught = self.taught_domains(grade)
        return tuple(d for d in self.domains if d in taught)

    def is_taught(self, grade: Optional[str], domain: str) -> bool:
        return domain in self.recordable_domains(grade)

    # ── The estimate ────────────────────────────────────────────────────

    def new_vector(self) -> MasteryVector:
        return {domain: 0.5 for domain in self.domains}

    def apply_evidence(
        self, vector: MasteryVector, domain: str, outcome: str,
        calibration_weight: float = 1.0,
    ) -> tuple[MasteryVector, list[CourseUpdate]]:
        """One check-in's evidence for exactly one domain. An unrecognised
        domain or outcome is a true no-op and never raises."""
        if domain not in self.domains or outcome not in _OUTCOME_SCORES:
            return dict(vector), []
        prior = vector.get(domain, 0.5)
        blended = _blend(prior, _OUTCOME_SCORES[outcome], calibration_weight)
        updated = dict(vector)
        updated[domain] = blended
        return updated, [CourseUpdate(
            domain=domain, prior=prior, posterior=blended,
            observed_at=datetime.now(timezone.utc).isoformat(),
        )]

    def build_summary_view(
        self, vector: MasteryVector, student_name: str, evidence_count: int, updated_at: str,
    ) -> dict:
        """MasteryProfileSummary-shaped dict, the same contract as every
        sibling engine. next_steps: the least secure unsecured domains."""
        domains = []
        gaps = []
        for domain in self.domains:
            probability = vector.get(domain, 0.5)
            level = classify_level(probability)
            label = self.labels[domain]
            skill_view = {
                "skill_id": f"{self.subject_area}.{domain}",
                "label": label,
                "domain": label,
                "grade_band": "",
                "probability": probability,
                "level": level,
            }
            domains.append({
                "domain": label,
                "average_probability": probability,
                "level": level,
                "skills": [skill_view],
            })
            if level == "gap":
                gaps.append(skill_view)

        unsecured = [d["skills"][0] for d in domains if d["skills"][0]["level"] != "secure"]
        next_steps = sorted(unsecured, key=lambda s: s["probability"])[:3]

        return {
            "student_name": student_name,
            "subject_area": self.subject_area,
            "evidence_count": evidence_count,
            "calibration": evidence_count < self.calibration_threshold,
            "domains": domains,
            "gaps": gaps,
            "next_steps": next_steps,
            "updated_at": updated_at,
        }

    # ── Persistence ─────────────────────────────────────────────────────

    async def process_evidence(
        self, db, student_name: str, domain: str, outcome: str, grade: Optional[str] = None,
    ) -> Optional[MasteryVector]:
        """Load/update/store against MasteryProfile(subject_area=...),
        mirroring nature_study.process_evidence. Refuses (None, nothing
        written) a grade other than 8 or a domain the course does not teach.
        Best-effort: every exception is caught and logged, never raised."""
        if not engines_enabled() or not self.is_taught(grade, domain) or outcome not in _OUTCOME_SCORES:
            return None
        from sqlalchemy import select

        from core import student_keys
        from core.database import MasteryProfile
        from core.encryption import decrypt_json, encrypt_json, student_aad

        row = None
        cold = False
        aad = student_aad("mastery_profiles", "profile_enc", student_name, self.subject_area)
        try:
            result = await db.execute(
                select(MasteryProfile).where(
                    MasteryProfile.student_name == student_name,
                    MasteryProfile.subject_area == self.subject_area,
                )
            )
            row = result.scalar_one_or_none()
            if row is None:
                vector = self.new_vector()
                cold = True
            else:
                vector = decrypt_json(
                    row.profile_enc, aad, await student_keys.get_existing(db, student_name),
                )
                for d in self.domains:
                    vector.setdefault(d, 0.5)
        except Exception as exc:
            log.warning("%s mastery load failed for %s, treating as cold-start: %s",
                        self.subject_area, learner_ref(student_name), exc_text(exc, student_name))
            vector = self.new_vector()
            cold = True

        count_before = 0 if cold else row.evidence_count
        updated, updates = self.apply_evidence(
            vector, domain, outcome,
            calibration_weight=calibration_weight_for(count_before, self.calibration_threshold),
        )
        if not updates:
            await db.rollback()
            return None

        try:
            profile_enc = encrypt_json(
                updated, aad, await student_keys.get_or_create(db, student_name),
            )
            if row is None:
                db.add(MasteryProfile(
                    student_name=student_name,
                    subject_area=self.subject_area,
                    evidence_count=1,
                    profile_enc=profile_enc,
                ))
            else:
                row.profile_enc = profile_enc
                row.evidence_count += 1
            await db.commit()
        except Exception as exc:
            await db.rollback()
            log.warning("%s mastery persist failed for %s: %s",
                        self.subject_area, learner_ref(student_name), exc_text(exc, student_name))
            return None
        return updated

    async def get_summary(self, db, student_name: str) -> Optional[dict]:
        """Render-only parent summary; None when nothing has been recorded,
        and None while the engines are switched off (engines_enabled)."""
        if not engines_enabled():
            return None
        from sqlalchemy import select

        from core import student_keys
        from core.database import MasteryProfile
        from core.encryption import decrypt_json, student_aad

        try:
            result = await db.execute(
                select(MasteryProfile).where(
                    MasteryProfile.student_name == student_name,
                    MasteryProfile.subject_area == self.subject_area,
                )
            )
            row = result.scalar_one_or_none()
            if row is None:
                return None
            vector = decrypt_json(
                row.profile_enc,
                student_aad("mastery_profiles", "profile_enc", student_name, self.subject_area),
                await student_keys.get_existing(db, student_name),
            )
        except Exception as exc:
            log.warning("%s mastery summary load failed for %s: %s",
                        self.subject_area, learner_ref(student_name), exc_text(exc, student_name))
            return None
        return self.build_summary_view(
            vector, student_name, row.evidence_count,
            row.updated_at.replace(microsecond=0).isoformat(),
        )
