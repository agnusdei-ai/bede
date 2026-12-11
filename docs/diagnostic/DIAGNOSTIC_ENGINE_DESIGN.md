# Bede Diagnostic Engine — Design Document

**Status:** Design only. No implementation code lands with this document.
**Scope of first build:** K–8 Mathematics (extended to grades 9-12 on 2026-11-29; see "Upper-school scope" below).
**Author's note on citations:** Every file path, function, class, and signature below was read from the actual `bede` source at design time. Anything asserted but *not* directly verified in source is marked **[to verify]**.

---

## 1. Executive Summary, Goals, Locked Decisions, Privacy Constraints

### 1.1 Executive summary

Bede today runs a Socratic tutoring loop (`services/ai_service.py::stream_tutor_response`) with agentic tools, one of which — `assess_narration` — is **silent and server-side only**: it scores a child's narration, persists the result AES-256-GCM-encrypted (`_save_assessment` → `NarrationAssessment` ORM + `core.encryption.encrypt_json`), and emits only a minimal non-content event the child UI deliberately ignores (`SocraticChat.tsx` line 122–123: *"Silent server-side narration score — no UI change for child"*).

The **Diagnostic Engine** generalizes that pattern into a continuous, psychometrically-grounded **mastery profile**: a per-student `{skill_id → mastery_probability ∈ [0,1]}` vector over a K–8 math skill map, updated silently after tutoring interactions using open-standard CDM/IRT/KST algorithms implemented from scratch in pure Python (no external runtime dependency, no copyleft contamination of the proprietary codebase). It plugs into the existing streaming loop via a **new silent tool `record_skill_evidence`**, reuses the existing encryption hierarchy and `require_parent` gating, and surfaces to the parent through a **render-only** dashboard — no export, download, or print, fully compatible with the existing `ExfiltrationGuard`.

### 1.2 Goals

- **G1 — Embedded, not a test.** Diagnostic probes flow inside normal Socratic tutoring. No separate "assessment session," no standalone artifact.
- **G2 — Continuous mastery vector.** Maintain a Bayesian-updated per-skill probability vector per student, over a K–8 math skill map.
- **G3 — Open standards, proprietary implementation.** Implement IRT (1PL/2PL/3PL), CDM (DINA/DINO/G-DINA), KST (surmise relations), Q-matrix, and CAT item selection from published algorithms, in pure Python.
- **G4 — Privacy by construction.** Store derived probabilities only; never raw probe transcripts. Parent-confidential; invisible to the child.
- **G5 — Zero architectural drift.** Mirror existing bede patterns (encryption, ORM, routers, deps, SSE tool dispatch, prompt blocks) exactly. Extensible to reading/ELA and science.

### 1.3 Locked decisions (from the design brief)

1. **Loop model: Embedded / Interwoven.** Extends the `assess_narration` silent server-side pattern; no separate test session.
2. **CDM/KST core: pure-Python, from scratch.** No EduCAT/mycaas/Concerto vendoring (GPL/copyleft). Full IP ownership, no supply-chain risk, serializes cleanly to encrypted BYTEA.
3. **Scope: K-8 math first.** Extensible to reading/ELA and science later.
4. **Deliverable now: design doc only.**

### 1.4 Privacy constraints (HARD) → satisfied by (forward reference to §11)

| # | Constraint | Bede control |
|---|-----------|--------------|
| P1 | Mastery profile is parent-confidential, never shown to child | `require_parent` on all read endpoints; new tool emits **no** SSE event to the child stream |
| P2 | Store only derived probabilities as AES-256-GCM BYTEA | `core.encryption.encrypt_json` → `LargeBinary` columns, same DATA_KEY hierarchy |
| P3 | Never persist raw probe transcripts / child responses | Evidence processed in-memory during the stream, only the resulting probability delta persisted (§5) |
| P4 | Parent view render-only: no download/export/print | Reuse `ExfiltrationGuard` (blocks `/export /download /dump /backup /debug`, 2 MB cap, strips `content-disposition`); no new export endpoint |
| P5 | All endpoints behind `require_parent` (JWT + IP/UA fingerprint) | `core.deps.require_parent` |
| P6 | No new export/download endpoint of any kind | Only `GET /diagnostic/{student}/summary` (+ optional detail GET), both render-only JSON |

---

## 2. K–8 Math Skill Map

The skill map is a **directed acyclic graph (DAG)**: `domain → skill → sub-skill`, with **prerequisite (surmise) edges** between sub-skills for KST. The engine treats *sub-skills* as the atomic "attributes" of the CDM Q-matrix; domains and skills are aggregation layers for the parent view only.

### 2.1 Structure

```
Domain              (e.g. "Number & Operations")
  └─ Skill          (e.g. "Multiplication")
       └─ Sub-skill (atomic attribute, appears in Q-matrix, has mastery prob)
```

Each sub-skill node carries: `id`, `domain`, `skill`, `label`, `grade_band` (`K-2` | `3-5` | `6-8`, mirroring `GradeStage` in `models/schemas.py`, plus `9-12`, which has no `GradeStage` of its own and is reached through `skill_map.band_for_grade`), and `prerequisites: list[skill_id]` (the surmise relation — "mastering X is presumed before Y").

> **Grade-band note (verified):** `models/schemas.py::GradeStage` = `foundations="K-2"`, `core_mastery="3-5"`, `independent="6-8"`. The frontend `utils/gradeTimer.ts` separately uses `grade<=3` as "younger" for *timer* purposes only. The skill map uses the **GradeStage** K-2 / 3-5 / 6-8 banding, not the timer's K-3 split, to stay consistent with `grade_to_stage()`. **[design choice — flagged so the user can override]**

### 2.2 Domains (K–8 math, CCSS-aligned vocabulary, kept internal per brief)

1. **Counting & Cardinality** (K)
2. **Number & Operations in Base Ten**
3. **Operations & Algebraic Thinking**
4. **Number & Operations — Fractions**
5. **Measurement & Data**
6. **Geometry**
7. **Ratios & Proportional Relationships** (6-7)
8. **The Number System** (6-8: integers, rationals)
9. **Expressions & Equations** (6-8)
10. **Statistics & Probability** (6-8)
11. **Functions** (8)

### 2.3 Representative skeleton (extensible)

```
Counting & Cardinality [K-2]
  count_sequence
    cc.rote_count_20            (prereq: —)
    cc.count_objects_20         (prereq: cc.rote_count_20)
    cc.compare_quantities       (prereq: cc.count_objects_20)

Number & Operations in Base Ten [K-2 → 3-5]
  place_value
    nbt.place_value_tens        (prereq: cc.count_objects_20)
    nbt.place_value_hundreds    (prereq: nbt.place_value_tens)
    nbt.place_value_decimals    (prereq: nbt.place_value_hundreds, fr.equivalent_fractions)
  multi_digit_arithmetic
    nbt.add_within_100          (prereq: oa.add_within_20, nbt.place_value_tens)
    nbt.subtract_within_100     (prereq: oa.subtract_within_20, nbt.place_value_tens)
    nbt.standard_multiplication (prereq: oa.multiplication_facts, nbt.place_value_hundreds)
    nbt.long_division           (prereq: nbt.standard_multiplication)

Operations & Algebraic Thinking [K-2 → 6-8]
  addition_subtraction
    oa.add_within_20            (prereq: cc.count_objects_20)
    oa.subtract_within_20       (prereq: oa.add_within_20)
  multiplication_division
    oa.multiplication_facts     (prereq: oa.add_within_20)
    oa.division_facts           (prereq: oa.multiplication_facts)
  patterns_expressions
    oa.numeric_patterns         (prereq: oa.multiplication_facts)

Number & Operations — Fractions [3-5]
  fr.unit_fractions            (prereq: oa.division_facts)
  fr.equivalent_fractions      (prereq: fr.unit_fractions)
  fr.add_subtract_fractions    (prereq: fr.equivalent_fractions)
  fr.multiply_fractions        (prereq: fr.add_subtract_fractions)

Ratios & Proportional Relationships [6-7]
  rp.ratio_concept             (prereq: fr.equivalent_fractions)
  rp.unit_rate                 (prereq: rp.ratio_concept)
  rp.percent                   (prereq: rp.unit_rate, fr.multiply_fractions)

The Number System [6-8]
  ns.integers                  (prereq: nbt.subtract_within_100)
  ns.rational_operations       (prereq: ns.integers, fr.multiply_fractions)

Expressions & Equations [6-8]
  ee.evaluate_expressions      (prereq: oa.numeric_patterns, ns.rational_operations)
  ee.one_step_equations        (prereq: ee.evaluate_expressions)
  ee.two_step_equations        (prereq: ee.one_step_equations)

Functions [8]
  fn.function_concept          (prereq: ee.two_step_equations, rp.unit_rate)
  fn.linear_functions          (prereq: fn.function_concept)
```

The prerequisite edges are exactly the **KST surmise relation** `≺`: `a ≺ b` means "a child who has mastered `b` is presumed to have mastered `a`." This drives both prerequisite chaining (a low prob on `b` implies re-probing `a`) and next-probe selection.

This skeleton lives in `services/diagnostic/skill_map.py` as data (§4), not code branches, so the user can extend it without touching engine logic.

---

## 3. Q-Matrix Design

### 3.1 What the Q-matrix maps

The **Q-matrix** `Q` is a binary matrix of shape `(num_items, num_skills)` where `Q[i][k] = 1` iff item/interaction `i` requires sub-skill `k`. In bede there is no item bank of multiple-choice questions; the "items" are **tutoring interactions** — a reasoning exchange, a narration, a worked math problem — classified by Bede in the moment.

We therefore define an **interaction-typed Q-matrix**: each *diagnostic probe archetype* is a row, tagged with the sub-skills it exercises. Bede, when it invokes the silent tool (§7), reports **which probe archetype** the interaction matched and **the observed outcome**, and the engine looks up that archetype's Q-row.

### 3.2 Probe archetypes → skills

Example rows (stored in `qmatrix.py` as data):

| probe_id | description | skills probed (Q-row = 1) |
|----------|-------------|---------------------------|
| `probe.frac_add_reasoning` | Child reasons through adding unlike fractions | `fr.equivalent_fractions`, `fr.add_subtract_fractions` |
| `probe.long_div_steps` | Child walks through a long-division problem | `nbt.long_division`, `nbt.standard_multiplication` |
| `probe.place_value_decompose` | Child decomposes a number by place value | `nbt.place_value_tens`, `nbt.place_value_hundreds` |
| `probe.ratio_word_problem` | Child sets up a ratio from a story problem | `rp.ratio_concept`, `rp.unit_rate` |

### 3.3 Mapping the existing `assess_narration` rubric into evidence

`assess_narration` already yields a rich rubric (`completeness/sequence/detail/language_quality/synthesis` each 1–5, plus `concepts_demonstrated`, `misconceptions`, `adaptive_signal`). For math specifically, that rubric becomes **secondary evidence**: `misconceptions` strings can be fuzzy-matched to sub-skill ids, and `adaptive_signal ∈ {advance, repeat, review_prerequisite}` maps to a coarse mastery nudge. The **primary** math evidence comes from the new dedicated tool (§7), which reports a discrete outcome (`correct` / `partial` / `incorrect` / `hint_dependent`) against a named `probe_id` — far cleaner for CDM inference than free-text rubric scores.

### 3.4 Evidence record shape (in-memory only, never persisted raw)

```python
# services/diagnostic/qmatrix.py
EvidenceObservation = TypedDict("EvidenceObservation", {
    "probe_id": str,           # row key into the Q-matrix
    "outcome": Literal["correct", "partial", "incorrect", "hint_dependent"],
    "confidence": float,       # 0..1, Bede's certainty this interaction was diagnostic
})
```

Only the *derived per-skill probability contribution* survives this record (§5); the `EvidenceObservation` itself is discarded after the Bayesian update.

---

## 4. Pure-Python CDM/KST Core — `services/diagnostic/`

A new package alongside the existing `services/` modules (`ai_service.py`, `voice_auth.py`, etc.). **No external runtime dependency** beyond what bede already ships (Python stdlib + `numpy` **[to verify: numpy is not currently imported anywhere in `services/`; if not present, implement with pure `math`/`list` to honor the "no new dependency" rule — see §4.8]**).

```
homeschool-api/services/diagnostic/
  __init__.py      Public façade: process_evidence(), get_next_probe_hint()
  skill_map.py     The DAG data (domains/skills/sub-skills/prereqs) + lookups
  qmatrix.py       Probe archetypes, Q-rows, EvidenceObservation type
  irt.py           1PL/2PL/3PL item response + ability (theta) estimation
  cdm.py           DINA / DINO / G-DINA attribute-mastery inference
  kst.py           Surmise relations, knowledge-state closure, prereq chaining
  cat.py           Item/probe selection (max Fisher info) + stopping rule
  mastery.py       Bayesian update of the mastery vector; MasteryVector type
```

### 4.1 `skill_map.py`

```python
@dataclass(frozen=True)
class SubSkill:
    id: str
    domain: str
    skill: str
    label: str
    grade_band: str            # "K-2" | "3-5" | "6-8"  (mirrors GradeStage)
    prerequisites: tuple[str, ...]

SKILL_MAP: dict[str, SubSkill]          # keyed by SubSkill.id, the §2.3 data

def all_skill_ids() -> list[str]: ...
def prerequisites_of(skill_id: str) -> list[str]: ...
def dependents_of(skill_id: str) -> list[str]: ...
def skills_for_grade_band(band: str) -> list[str]: ...
def domain_of(skill_id: str) -> str: ...
```

### 4.2 `qmatrix.py`

```python
@dataclass(frozen=True)
class ProbeArchetype:
    id: str
    description: str
    skills: tuple[str, ...]    # sub-skill ids this probe exercises

Q_MATRIX: dict[str, ProbeArchetype]     # keyed by probe_id

def q_row(probe_id: str) -> list[str]:              # skills required by a probe
def probes_for_skill(skill_id: str) -> list[str]:   # inverse lookup
def outcome_to_score(outcome: str) -> float:        # correct=1.0 ... incorrect=0.0
```

### 4.3 `irt.py`

Logistic IRT. `theta` = latent ability; `a` discrimination, `b` difficulty, `c` guessing.

```python
def p_1pl(theta: float, b: float) -> float: ...                       # Rasch
def p_2pl(theta: float, a: float, b: float) -> float: ...
def p_3pl(theta: float, a: float, b: float, c: float) -> float: ...

def fisher_information(theta: float, a: float, b: float, c: float = 0.0) -> float: ...

def estimate_theta_mle(
    responses: list[tuple[float, ...]],   # (a,b,c) params paired with outcomes
    outcomes: list[float],                # 0/1 (or graded) observed
    prior_mean: float = 0.0,
    prior_sd: float = 1.0,
) -> tuple[float, float]:                 # (theta_hat, standard_error) — EAP/MAP
```

IRT provides a *within-skill continuous ability* estimate feeding the calibration weighting (§8.3) and the CAT information calculation (§4.6). CDM provides the *per-skill mastery classification*.

### 4.4 `cdm.py` — DINA / DINO / G-DINA

Attribute mastery vector `alpha ∈ {0,1}^K`; the engine tracks the **posterior probability** of mastery per attribute rather than a hard 0/1.

```python
def dina_likelihood(alpha, q_row, slip: float, guess: float) -> float:
    """Conjunctive: all required skills needed. P(correct) = (1-slip) if all mastered else guess."""

def dino_likelihood(alpha, q_row, slip: float, guess: float) -> float:
    """Disjunctive: any one required skill suffices."""

def gdina_likelihood(alpha, q_row, delta: dict) -> float:
    """General: saturated interaction terms `delta` over required-skill subsets."""

def update_attribute_posteriors(
    prior: dict[str, float],              # skill_id -> P(mastery) before
    observation: EvidenceObservation,
    model: Literal["dina", "dino", "gdina"] = "dina",
    params: CdmParams | None = None,
) -> dict[str, float]:                    # posterior P(mastery) for the probed skills
```

Baseline ships **DINA** (simplest, most robust with sparse evidence — appropriate for a single-family, low-volume deployment). DINO and G-DINA are implemented for later opt-in; the `model` parameter selects. `CdmParams` carries per-probe slip/guess (default slip=0.1, guess=0.2 — conservative literature priors, **[to verify: final defaults during scaffolding]**).

### 4.5 `kst.py` — surmise relations

```python
def surmise_closure(mastered: set[str]) -> set[str]:
    """Add all prerequisites of every mastered skill (downward closure)."""

def is_valid_knowledge_state(state: set[str]) -> bool:
    """A state is valid iff it is closed under the surmise relation."""

def propagate_prerequisites(vector: dict[str, float], threshold: float = 0.8) -> dict[str, float]:
    """If P(skill) >= threshold, gently raise floor on its prerequisites' probs
    (a child demonstrably doing X almost certainly has its prereqs)."""

def fringe(vector: dict[str, float], lo: float = 0.2, hi: float = 0.8) -> list[str]:
    """The 'outer fringe' — skills whose prerequisites are (mostly) mastered but
    which are not yet mastered themselves: the ideal next things to probe."""
```

`fringe()` is the KST-driven learning-path selector: it names the skills at the edge of the child's current knowledge state.

### 4.6 `cat.py` — item selection + stopping rule

```python
def select_next_probe(
    vector: dict[str, float],
    theta: dict[str, float],              # per-skill ability estimates
    grade_band: str,
    calibration: bool,
) -> list[str]:
    """Return a ranked list of probe_ids to prefer next turn. Combines:
       - KST fringe() (which skills are learnable now)
       - maximum Fisher information (which probe most reduces uncertainty)
       - calibration widening (§8.3) when calibration=True."""

def should_stop_probing(vector: dict[str, float], skill_ids: list[str],
                        se_threshold: float = 0.15) -> bool:
    """Stopping rule: stop diagnostically pressing a skill once its posterior
    is confident (near 0 or 1) or its standard error < se_threshold. Bede then
    stops steering probes toward it and tutors normally."""
```

Note: `cat.py` does not *ask* questions — it produces **prompt hints** (a short ranked list of skills/probe archetypes) injected into the subject prompt so Bede naturally weaves them into Socratic dialogue (§8). This is "CAT expressed through prompting," per the brief.

### 4.7 `mastery.py` — Bayesian update + vector

```python
MasteryVector = dict[str, float]          # skill_id -> P(mastery) in [0,1]

@dataclass
class MasteryUpdate:
    skill_id: str
    prior: float
    posterior: float
    probe_id: str
    model_used: str
    observed_at: str                      # ISO8601

def new_vector(grade_band: str) -> MasteryVector:
    """Cold-start: prior 0.5 for on-band skills, lower for above-band."""

def bayesian_update(
    vector: MasteryVector,
    observation: EvidenceObservation,
    calibration_weight: float = 1.0,
    model: str = "dina",
) -> tuple[MasteryVector, list[MasteryUpdate]]:
    """1. Look up q_row(probe_id).
       2. cdm.update_attribute_posteriors() for those skills.
       3. Blend posterior into vector with calibration_weight (higher early).
       4. kst.propagate_prerequisites().
       Returns the new vector + a list of per-skill MasteryUpdate deltas
       (the ONLY thing that may optionally be persisted — §5)."""

def aggregate_for_parent(vector: MasteryVector) -> dict:
    """Roll sub-skill probs up to skill/domain averages + classify each as
    'secure' (>=0.8) / 'developing' (0.4-0.8) / 'gap' (<0.4); compute
    'next steps' from kst.fringe(). Render-only summary payload (§9/§10)."""
```

### 4.8 `__init__.py` façade

```python
async def process_evidence(
    db, student_name: str, probe_id: str, outcome: str,
    confidence: float, grade_band: str,
) -> None:
    """Load+decrypt vector -> bayesian_update -> encrypt+persist. All in-memory
    between load and store; the raw outcome is never written."""

def get_next_probe_hint(vector, theta, grade_band, calibration) -> str:
    """Human-readable one-liner for the subject prompt (§8)."""
```

**Dependency rule:** if `numpy` is not already a bede dependency (**[to verify]** — it is not imported by any current `services/*.py`), the entire package is implemented with the standard library `math` module only. Matrices are `list[list[float]]`; the DINA update is a handful of scalar operations per probe, so this is cheap and keeps the "no new runtime dependency / no copyleft" rule intact.

---

## 5. Data Models — new encrypted SQLAlchemy ORM

New models added to `homeschool-api/core/database.py`, mirroring the **exact** pattern of `NarrationAssessment` / `LearnerProfile` (verified: `Base` / `Mapped` / `mapped_column`, `LargeBinary` for every `_enc` column, `String(100)` PK on `student_name`, timezone-aware `DateTime`). They are created idempotently by the existing `create_tables()` (`Base.metadata.create_all`) — no migration tooling needed, matching current practice.

### 5.1 `MasteryProfile` (one row per student — the vector)

```python
class MasteryProfile(Base):
    """Per-student CDM mastery vector for the K-8 math skill map.
    profile_enc holds encrypt_json({skill_id: prob, ...}) plus metadata
    (grade_band, calibration_count, updated skills). Never any transcript."""
    __tablename__ = "mastery_profiles"

    student_name: Mapped[str] = mapped_column(String(100), primary_key=True)
    subject_area: Mapped[str] = mapped_column(String(30), primary_key=True, default="mathematics")
    evidence_count: Mapped[int] = mapped_column(nullable=False, default=0)
    profile_enc: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)   # AES-256-GCM
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
```

Composite PK `(student_name, subject_area)` future-proofs the same table for reading/ELA/science vectors (§13) without schema change.

### 5.2 `SkillMastery` — optional denormalized per-skill rows (design decision below)

**Decision: do NOT ship `SkillMastery` as a separate table in Phase 1.** The full vector already lives in `MasteryProfile.profile_enc` as one encrypted JSON object; splitting it into one row per skill would (a) multiply encrypted-blob overhead, (b) create a plaintext `skill_id` column that leaks *which* skills are tracked, and (c) add nothing the parent view needs that `aggregate_for_parent()` can't compute on read. If a future feature needs per-skill history/time-series, add it then as `SkillMasteryHistory` with encrypted value + plaintext skill_id justified explicitly. This is called out because the brief listed `SkillMastery` as a candidate — we're consciously folding it into the encrypted vector instead.

### 5.3 `DiagnosticEvidenceLog` — **argue for NOT persisting raw evidence**

The brief allows either "store only skill_id + inferred probability contribution + timestamp + model used" **or** "argue for not persisting evidence at all."

**Decision: persist a minimal, transcript-free evidence *delta* log, opt-in and off by default.**

Rationale:
- **Not persisting anything** loses the parent's ability to see *why* a mastery estimate moved (auditability of the AI's inferences — a genuine parent-trust concern for an AI tutor).
- **Persisting transcripts** violates P3 outright and is forbidden.
- The middle path — logging only `MasteryUpdate` deltas (skill_id, prior→posterior, probe_id, model_used, timestamp) — carries **no child utterance, no probe text, no rubric free-text**. It is the same privacy class as the existing `NarrationAssessment` (which already stores derived scores, not transcripts).

```python
class DiagnosticEvidenceLog(Base):
    """One row per mastery update. Contains ONLY derived deltas — never a
    transcript, never the child's words, never probe prose. delta_enc holds
    encrypt_json([{skill_id, prior, posterior, probe_id, model_used}, ...])."""
    __tablename__ = "diagnostic_evidence_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    student_name: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    subject_area: Mapped[str] = mapped_column(String(30), nullable=False, default="mathematics")
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc), index=True, nullable=False,
    )
    delta_enc: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)   # AES-256-GCM
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc), nullable=False,
    )
```

A config flag (`settings.diagnostic_evidence_log_enabled`) governs whether this table is written at all; when off, only `MasteryProfile` is updated and the deltas are discarded — the strictest reading of P3. **Update:** shipped `False` for Phase 1-4 per the reasoning above; flipped to default `True` once the end-of-session before/after "Math Skill Growth" report (`services.diagnostic.get_session_growth`, called from `services/ai_service.py`'s `generate_session_summary`) needed real deltas to read back — that report is exactly the auditability payoff this section argued the middle path was for. Still opt-out via the same flag, and still never a transcript.

> **The ORM docstring lagged this decision by four phases.** `DiagnosticEvidenceLog` in `core/database.py` still described itself as "opt-in and off by default" long after the flip recorded above, so a deployer reading the model to decide what their database actually holds would have concluded the table stayed empty. Corrected, with the history kept in the docstring rather than silently overwritten. Worth noting as a pattern: a decision recorded in a design doc but not carried into the code it describes is invisible exactly where someone goes looking for it.

> **A further position on retention is specified but not built** — see [EPHEMERAL_DIAGNOSTIC_SPEC.md](EPHEMERAL_DIAGNOSTIC_SPEC.md), which proposes retiring the retained *psychometric claim* (`MasteryProfile` and this table) while keeping the work ledger's *events*, on the grounds that the first is the kind of record that follows a person and the second is not. It also documents what that costs: a session-scoped estimate lands close to `CALIBRATION_THRESHOLD`, so the privacy position is bought with statistical power. Nothing in it is live.

### 5.4 How they fit alongside `StudentConfig`

`StudentConfig` (verified: `String(100)` PK `student_name`, `config_enc` BYTEA) is the per-student config keyed by name. `MasteryProfile` keys on the *same* `student_name` string (no FK — the codebase uses none; single-family app, `student_name` is the natural key everywhere: `VoiceProfile`, `NarrationAssessment`, `LearnerProfile`, `SessionTranscript` all do this). The diagnostic tables sit as peers, exactly like `NarrationAssessment`/`LearnerProfile` do today.

---

## 6. Pydantic Schemas — additions to `models/schemas.py`

Written to mirror the `NarrationAssessmentData` / `LearnerProfileData` block that then sat at the end of `schemas.py`. Those two Python models were never used and were removed in 2026-11; the frontend types of the same names in `homeschool-tutor/src/types/index.ts` are what the Progress page reads.

```python
# ── Diagnostic engine (mastery profile) ──────────────────────────────────────

class MasteryLevel(str, Enum):
    gap        = "gap"          # P(mastery) < 0.4
    developing = "developing"   # 0.4 <= P < 0.8
    secure     = "secure"       # P >= 0.8

class SkillMasteryView(BaseModel):
    """One sub-skill's rolled-up view for the parent dashboard."""
    skill_id:     str
    label:        str
    domain:       str
    skill:        str
    grade_band:   str
    probability:  float = Field(..., ge=0.0, le=1.0)
    level:        MasteryLevel

class DomainMasteryView(BaseModel):
    domain:            str
    average_probability: float = Field(..., ge=0.0, le=1.0)
    level:             MasteryLevel
    skills:            List[SkillMasteryView]

class MasteryProfileSummary(BaseModel):
    """Render-only parent summary. No raw evidence, no transcript."""
    student_name:   str
    subject_area:   str = "mathematics"
    evidence_count: int
    calibration:    bool                       # still in cold-start widening phase
    domains:        List[DomainMasteryView]
    gaps:           List[SkillMasteryView]     # level == gap, worst first
    next_steps:     List[SkillMasteryView]     # KST fringe — learnable now
    updated_at:     str

class RecordSkillEvidenceInput(BaseModel):
    """Server-side validation of the silent tool's input (§7). Never leaves
    the server; not part of any response body."""
    probe_id:   str = Field(..., max_length=80)
    outcome:    Literal["correct", "partial", "incorrect", "hint_dependent"]
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
```

No changes to `Subject`, `SessionConfig`, or `TutorRequest` are required — the diagnostic tool operates on the existing `session_config.student_name` + `current_subject` already threaded through `stream_tutor_response`.

---

## 7. New Silent Agentic Tool — `record_skill_evidence`

### 7.1 Design (mirrors `assess_narration`, but *stricter* on silence)

`assess_narration` today emits a minimal `{'type':'assessment', 'data': summary}` SSE event which the child UI ignores (`SocraticChat.tsx:122`). The brief requires the diagnostic tool be **silent — never emitted to the child's client as structured data**. We therefore make `record_skill_evidence` emit **nothing at all** to the stream (returns `(None, None)` from the dispatcher), which is even stricter than `assess_narration` and requires no frontend change.

Tool definition, appended to `TUTOR_TOOLS` in `services/ai_service.py`:

```python
{
    "name": "record_skill_evidence",
    "description": (
        "SILENTLY record diagnostic evidence about a specific MATH sub-skill after a "
        "reasoning exchange reveals how well the child understands it. The child never "
        "sees this. Call it when a Socratic exchange has genuinely surfaced the child's "
        "grasp (or gap) on one of the math skills listed in this subject's context — not "
        "after every turn, only when you have real signal. Choose probe_id ONLY from the "
        "list provided in the subject context; never invent one."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "probe_id": {"type": "string",
                "description": "The exact probe archetype id from this subject's context list"},
            "outcome": {"type": "string",
                "enum": ["correct", "partial", "incorrect", "hint_dependent"],
                "description": "How the child performed: correct=solid unaided, partial=some grasp, "
                               "incorrect=misconception, hint_dependent=only after heavy scaffolding"},
            "confidence": {"type": "number", "minimum": 0, "maximum": 1,
                "description": "Your certainty this exchange was genuinely diagnostic (default 1.0)"},
        },
        "required": ["probe_id", "outcome"],
    },
}
```

### 7.2 Hooking into the streaming state machine

The tool-call plumbing is already provider-agnostic and centralized in `_dispatch_completed_tool_call(tool_name, tool_input, db, config, subject) -> (chunk, ends_on_questionless)` (verified: shared by both the Anthropic path `_stream_tutor_events` and the OpenAI path `_stream_tutor_events_openai`). We add one branch, modeled on the `assess_narration` branch:

```python
# inside _dispatch_completed_tool_call, alongside the assess_narration branch
if tool_name == "record_skill_evidence":
    # Server-side, fully silent. No SSE chunk to the child. Second value None
    # so it leaves ends_on_questionless_tool untouched (same convention the
    # assess_narration / show_visual_aid branches already use).
    await _record_skill_evidence(db, config, subject, tool_input)
    return None, None
```

New helper next to `_save_assessment` (which it structurally mirrors — `db is None` guard for the demo role, try/except that logs and swallows so a diagnostic failure never breaks the child's stream):

```python
async def _record_skill_evidence(db, config, subject, tool_input) -> None:
    if db is None:                       # demo role passes db=None (verified, tutor.py:92)
        return
    if subject != Subject.mathematics:   # Phase 1 scope: math only
        return
    try:
        from models.schemas import RecordSkillEvidenceInput
        from services.diagnostic import process_evidence
        ev = RecordSkillEvidenceInput(**tool_input)     # validate/clamp
        await process_evidence(
            db, config.student_name, ev.probe_id, ev.outcome,
            ev.confidence, config.grade_stage.value,
        )
    except Exception as exc:
        log.warning("Skill-evidence record failed for %s: %s", config.student_name, exc)
```

Because it returns `None, None`, the `content_block_stop` handler in `_stream_tutor_events` (verified lines 1033–1047) yields no chunk and leaves `ends_on_questionless_tool` alone — identical to how `assess_narration`/`show_visual_aid` behave. The child stream is byte-for-byte unchanged. The OpenAI path routes through the same dispatcher, so it's covered for free.

### 7.3 Why not overload `assess_narration`

Kept separate deliberately (same reasoning bede applies to `stream_sandbox_response` vs `stream_tutor_response`): `assess_narration` scores *narration quality* across all subjects and *does* emit a (child-ignored) event; `record_skill_evidence` records *math skill outcomes*, must be *fully* silent, and feeds a different persistence path. Conflating them would risk math-diagnostic logic leaking into every narration and vice-versa.

---

## 8. Prompt Changes

Bede's system prompt is two cached blocks (verified in `_stream_tutor_events`, lines 886–902): static block `_build_static_prompt(config)` with `cache_control: ephemeral`, subject block `_build_subject_prompt(config, subject)` sent fresh, and the tools block cached on its last element (`TUTOR_TOOLS[-1]` gets `cache_control`).

### 8.1 Static block additions (`_build_static_prompt`)

Add a new XML-tagged section (consistent with the existing `<tools_guidance>` / `<ai_literacy_guardrails>` structure), describing *how* to diagnose — subject-agnostic, so it stays in the cached static block:

```
<diagnostic_guidance>
As you tutor, you quietly notice how well {student_name} grasps specific skills. When a
Socratic exchange genuinely reveals their understanding of a math skill — not a guess, real
signal — call `record_skill_evidence` with the matching probe_id from the subject context and
an honest outcome. This is silent; {student_name} never sees it and it never interrupts the
lesson. Never turn the conversation into a test to generate evidence: evidence is a by-product
of good Socratic dialogue, never its goal. Probe a skill at most as often as natural
conversation warrants, and prefer skills the subject context flags as "still needs evidence"
or "next up."
</diagnostic_guidance>
```

**Cache safety:** this text depends only on `config.student_name` (already in the static block) — it does **not** vary per turn, so the static block stays cacheable exactly as today. Per-turn mastery state goes in the *subject* block (§8.2), which is already sent fresh.

### 8.2 Subject block additions (`_build_subject_prompt`) — math only

`_build_subject_prompt` currently composes `_SUBJECT_CONTEXT[subject]` + sanitized parent notes + catalog/visual-aid/session-position notes (verified lines 691–704). We add a **diagnostic context note**, only when `subject == Subject.mathematics`, built from the live mastery vector:

```python
def _diagnostic_context(config, subject, db) -> str:
    if subject != Subject.mathematics:
        return ""
    # Load+decrypt the vector, compute the CAT/KST hint. Falls back to "" on any
    # failure so a missing profile never breaks a math lesson.
    ...
    return (
        "\n\nMATH SKILL DIAGNOSTIC (silent — for your own probing choices only):"
        "\nProbe archetypes available (use exact ids with record_skill_evidence):"
        "\n- probe.frac_add_reasoning — adding unlike fractions"
        "\n- probe.long_div_steps — long division steps"
        "  ...(the grade-band-relevant subset)..."
        "\nStill needs evidence / next up (weave these in naturally): "
        "fr.add_subtract_fractions, nbt.long_division"
        "\nAlready secure (no need to keep probing): oa.multiplication_facts"
    )
```

This is `cat.select_next_probe()` + `kst.fringe()` output rendered as prose — the adaptive/CAT selection expressed through prompting, exactly as the brief requires. It's injected into the **non-cached** subject block, so it can change every turn without breaking the static-block cache.

> **Integration point (verified):** `_build_subject_prompt(config, subject)` is called synchronously inside `_stream_tutor_events` while building `system`. To inject *live* per-turn state we either (a) pass the loaded vector into `_build_subject_prompt` (add a param, load the vector once in `stream_tutor_response` before building `system`), or (b) load it inside a small async pre-step. Recommended: load the decrypted vector in `stream_tutor_response` (which already has `db`) and thread it into `_build_subject_prompt` as an optional arg — keeps the DB read off the hot per-delta path and out of the sync prompt builder. **[implementation detail for scaffolding PR]**

### 8.3 Calibration-phase behavior

`MasteryProfile.evidence_count` tracks how much evidence exists. While `evidence_count < CALIBRATION_THRESHOLD` (e.g. per-skill first N=3 observations, **[to verify final N]**):

- `mastery.bayesian_update` applies a **higher `calibration_weight`** (early evidence moves the posterior more — faster cold-start convergence).
- That larger step is clamped to `[POSTERIOR_FLOOR, POSTERIOR_CEILING]` (0.02 to 0.98), never to `[0, 1]`. Clamping to exactly 0 or 1 made an estimate permanent: one lucky first answer was reported as mastered through four wrong answers that followed, because a probability of 1.0 cannot move under Bayes' rule. `tests/diagnostic/test_grade2_math_sample_journey.py`'s contradictory-evidence test pins this.
- `cat.select_next_probe(..., calibration=True)` **widens** the probe spread: instead of drilling the single highest-information skill, it returns a broader slate across the grade band, so Bede surfaces a wider variety of skills in early sessions.
- The subject-prompt note appends: *"You are still getting to know how {student_name} thinks about math — let your questions roam a little more widely across topics than usual, still as natural conversation, never a test."*

Crucially this stays **woven into Socratic tutoring** — it changes *which* skills Bede gravitates toward, never the format. No separate calibration test.

---

## 9. New Backend Router — `routers/diagnostic.py`

Modeled directly on `routers/narration.py` (verified: `require_parent` dependency, `select().where(student_name==...)`, `decrypt_json(row.*_enc)`, 404 when absent). Registered in `main.py` via `app.include_router(diagnostic.router)` alongside the others.

```python
router = APIRouter(prefix="/diagnostic", tags=["diagnostic"])

@router.get("/{student_name}/summary")
async def get_mastery_summary(
    student_name: str,
    subject_area: str = Query(default="mathematics"),
    _: dict = Depends(require_parent),          # PARENT ONLY (P1, P5)
    db: AsyncSession = Depends(get_db),
) -> MasteryProfileSummary:
    """Render-only parent view: rolled-up domain/skill mastery, gaps, next steps.
    No raw evidence, no transcript, no downloadable artifact."""
    row = (await db.execute(
        select(MasteryProfile).where(
            MasteryProfile.student_name == student_name,
            MasteryProfile.subject_area == subject_area,
        )
    )).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, "No mastery profile yet — complete some math sessions to build one.")
    vector = decrypt_json(row.profile_enc)
    return aggregate_for_parent_summary(student_name, subject_area, vector, row.evidence_count)
```

**No POST/PUT/DELETE, no `/export`, `/download`, `/print`.** The profile is built *only* as a side effect of tutoring (the silent tool), never via a client-triggered endpoint — so there is nothing to export and no write surface to abuse. Optionally a second **render-only** GET for detail (`GET /diagnostic/{student}/skills`) returning `List[SkillMasteryView]` — same gating, still no export.

### 9.1 ExfiltrationGuard compatibility (verified)

`ExfiltrationGuard.dispatch` (verified `core/middleware.py`) does three relevant things:
1. **Blocks path substrings** `/export /download /dump /backup /debug`. Our paths (`/diagnostic/{name}/summary`, `/skills`) contain none. ✅
2. **2 MB response cap.** A mastery summary is a few KB of JSON. ✅
3. **Scans JSON bodies** for `"embedding":[`, `"data_key"`, `"device_salt"`, and the `SAGE` magic. Our `MasteryProfileSummary` uses keys `probability`, `level`, `skill_id`, `domain`, etc. — **none of the blocked tokens**. ⚠️ **Design rule:** never name a field `embedding`, `data_key`, or `device_salt`, and never echo raw ciphertext. The summary is fully decrypted, plain floats/strings — safe. ✅

Because these are plain buffered JSON responses (not `text/event-stream`), they go through the normal buffer-and-scan path and also get `content-disposition: inline` forced — reinforcing "render-only, no attachment download."

---

## 10. Frontend — parent-only render-only Mastery Dashboard

The child UI shows **nothing** (the tool emits no SSE event; `SocraticChat.tsx` needs no change). Everything is on the parent side.

### 10.1 `types/index.ts` additions

```ts
export type MasteryLevel = 'gap' | 'developing' | 'secure'

export interface SkillMasteryView {
  skill_id: string; label: string; domain: string; skill: string
  grade_band: string; probability: number; level: MasteryLevel
}
export interface DomainMasteryView {
  domain: string; average_probability: number; level: MasteryLevel
  skills: SkillMasteryView[]
}
export interface MasteryProfileSummary {
  student_name: string; subject_area: string; evidence_count: number
  calibration: boolean; domains: DomainMasteryView[]
  gaps: SkillMasteryView[]; next_steps: SkillMasteryView[]; updated_at: string
}
```

### 10.2 `services/api.ts` addition (mirrors `fetchLearnerProfile`)

```ts
export async function fetchMasterySummary(
  token: string, studentName: string, subjectArea = 'mathematics'
): Promise<MasteryProfileSummary | null> {
  const res = await fetch(
    `${BASE}/diagnostic/${encodeURIComponent(studentName)}/summary?subject_area=${subjectArea}`,
    { headers: { Authorization: `Bearer ${token}` } })
  if (res.status === 404) return null
  if (!res.ok) throw new Error(`Failed to load mastery profile for ${studentName}`)
  return res.json()
}
```

### 10.3 `pages/MasteryDashboard.tsx` (new, render-only)

A read-only page structured like the existing `pages/Progress.tsx` (verified: reads `useSessionStore` token, fetches via api.ts, renders cards, no download controls). It renders:
- Per-domain progress bars (probability → colored bar, `level` badge reusing the emerald/amber/red badge style already in `Progress.tsx`).
- A **"Gaps"** list (skills at `level==='gap'`).
- A **"Next steps"** list (KST fringe).
- A **calibration banner** when `calibration===true` ("Bede is still getting to know how {name} thinks about math — early estimates").
- **No** print/export/download button anywhere (P4).

### 10.4 `App.tsx` wiring (mirrors the `/progress` route, verified present)

```tsx
import MasteryDashboard from './pages/MasteryDashboard'
// ...
<Route path="/mastery" element={
  <RequireAuth allowedRole="parent"><MasteryDashboard /></RequireAuth>
} />
```

`RequireAuth allowedRole="parent"` (verified pattern) enforces P1/P5 client-side; the server's `require_parent` is the real gate.

---

## 11. Security & Privacy — constraint → control mapping

| Constraint | Exact bede control satisfying it (verified) |
|-----------|---------------------------------------------|
| **P1** Parent-confidential, never shown to child | Silent tool returns `(None,None)` → no SSE event reaches `SocraticChat.tsx`; `GET` endpoints use `Depends(require_parent)` (`core/deps.py:145`); route guard `RequireAuth allowedRole="parent"` (`App.tsx`) |
| **P2** Derived probs as AES-256-GCM BYTEA | `MasteryProfile.profile_enc: LargeBinary` via `core.encryption.encrypt_json`; same DATA_KEY (MASTER_SECRET→PBKDF2/KEK→DATA_KEY) hierarchy in `core/encryption.py` — no new key material |
| **P3** Never persist raw transcripts | `_record_skill_evidence` receives only a `{probe_id, outcome, confidence}` tuple; `process_evidence` persists only the resulting probability vector (+ optional `MasteryUpdate` deltas). No child utterance is ever passed to the diagnostic package. Evidence-delta log itself is off by default (§5.3) |
| **P4** Render-only, no download/export/print | No write/export endpoint exists; `ExfiltrationGuard` blocks `/export /download /dump /backup /debug`, caps 2 MB, forces `content-disposition: inline` (`core/middleware.py`); no download button in `MasteryDashboard.tsx` |
| **P5** All endpoints behind `require_parent` (JWT+IP/UA) | `require_parent` → `require_auth` → `_validate_token` verifies JWT signature/expiry + device fingerprint (`compute_fingerprint`, `validate_fingerprint`) |
| **P6** No new export/download endpoint | Router exposes only `GET .../summary` (+ optional `.../skills`); both render-only JSON |
| Demo isolation | `chat()` sets `db=None` for the demo role (`routers/tutor.py:92`); `_record_skill_evidence` short-circuits on `db is None` — demo visitors never write a mastery profile |
| Prompt-injection of probe ids | `probe_id` validated against `Q_MATRIX` keys server-side (`RecordSkillEvidenceInput` + `q_row` lookup); an invented id resolves to nothing and is dropped — same defense pattern as `_lookup_visual_aid` (`ai_service.py:737`) |
| Parent free-text safety | Existing `_sanitize_parent_field` / `_INJECTION_PATTERN` already strip injection from parent notes before they reach the prompt; the diagnostic subject-note text is machine-generated from the vector, not free text |
| Audit trail | Reuse `core.audit.log_event` for a new `AuditEvent.DIAGNOSTIC_VIEW` on summary reads **[to verify: add enum member]**, matching how `narration`/`tutor` routes audit access |

---

## 12. File-by-File Change List

### New files

| File | Purpose |
|------|---------|
| `homeschool-api/services/diagnostic/__init__.py` | Façade: `process_evidence`, `get_next_probe_hint` |
| `homeschool-api/services/diagnostic/skill_map.py` | K-12 math DAG data + lookups |
| `homeschool-api/services/diagnostic/qmatrix.py` | Probe archetypes, Q-rows, `EvidenceObservation` |
| `homeschool-api/services/diagnostic/irt.py` | 1PL/2PL/3PL, Fisher info, theta estimation |
| `homeschool-api/services/diagnostic/cdm.py` | DINA/DINO/G-DINA posteriors |
| `homeschool-api/services/diagnostic/kst.py` | Surmise closure, knowledge states, fringe |
| `homeschool-api/services/diagnostic/cat.py` | Probe selection (max Fisher info) + stopping rule |
| `homeschool-api/services/diagnostic/mastery.py` | `MasteryVector`, `bayesian_update`, `aggregate_for_parent` |
| `homeschool-api/routers/diagnostic.py` | `GET /diagnostic/{student}/summary` (parent, render-only) |
| `homeschool-tutor/src/pages/MasteryDashboard.tsx` | Parent render-only dashboard |

### Modified files

| File | Change |
|------|--------|
| `homeschool-api/core/database.py` | Add `MasteryProfile` (+ optional `DiagnosticEvidenceLog`) ORM models |
| `homeschool-api/models/schemas.py` | Add `MasteryLevel`, `SkillMasteryView`, `DomainMasteryView`, `MasteryProfileSummary`, `RecordSkillEvidenceInput` |
| `homeschool-api/services/ai_service.py` | Append `record_skill_evidence` to `TUTOR_TOOLS`; add `_record_skill_evidence`; add branch in `_dispatch_completed_tool_call`; add `<diagnostic_guidance>` to `_build_static_prompt`; add math diagnostic note to `_build_subject_prompt` (thread decrypted vector through) |
| `homeschool-api/main.py` | `app.include_router(diagnostic.router)` |
| `homeschool-api/core/config.py` | Add `diagnostic_evidence_log_enabled: bool = False` **[to verify]** |
| `homeschool-api/core/audit.py` | Add `AuditEvent.DIAGNOSTIC_VIEW` **[to verify]** |
| `homeschool-tutor/src/types/index.ts` | Add mastery view types |
| `homeschool-tutor/src/services/api.ts` | Add `fetchMasterySummary` |
| `homeschool-tutor/src/App.tsx` | Add `/mastery` parent route |
| `homeschool-tutor/src/pages/PodDashboard.tsx` (or `Progress.tsx`) | Add a "Math Mastery" link/tab to reach the dashboard **[to verify best host page]** |

### Explicitly unchanged

- `SocraticChat.tsx` — the tool emits no event; the child stream is untouched.
- `ExfiltrationGuard` / `middleware.py` — no new filtering needed; the design fits the existing guard.
- Encryption hierarchy — reused as-is, no new keys.

---

## 13. Extensibility — reading/ELA, science later

The engine is subject-generic below the skill map. Adding a domain later:

1. **New skill-map module** — `services/diagnostic/skill_map_ela.py` (or a `subject_area`-keyed registry inside `skill_map.py`). Add its Q-matrix rows to `qmatrix.py`.
2. **No new ORM** — `MasteryProfile` composite PK `(student_name, subject_area)` already stores multiple vectors per child; `subject_area="reading"` is a new row, not a new table.
3. **Tool** — either broaden `record_skill_evidence` to accept a `subject_area` (defaulting from `current_subject`) or add a sibling tool; the dispatcher branch is one line either way.
4. **Prompt** — extend the `subject != Subject.mathematics` guard in `_build_subject_prompt`/`_record_skill_evidence` to the new subject; add its probe list to the subject context.
5. **Frontend** — `MasteryDashboard.tsx` already takes `subject_area`; add a subject switcher.
6. **CDM reuse** — DINA/DINO/G-DINA and KST are subject-agnostic; only the skill map + Q-matrix data change. Reading might favor DINO (disjunctive — multiple sub-skills can each satisfy a comprehension item); the `model` param already supports this.

This mirrors bede's documented "Adding a New Subject" flow (CLAUDE.md) — data-driven, not logic-driven.

### 13.1 Composition — a lighter-weight extension (implemented)

Composition mastery (`services/diagnostic/composition.py`) is the first
subject actually built on top of `MasteryProfile`'s composite PK since this
document was written — but it deliberately does **not** follow the §13
recipe above. That recipe assumes a skill-DAG subject (discrete,
prerequisite-ordered skills probed indirectly, needing CDM/IRT/KST to
interpret) — reading comprehension or science concepts might genuinely fit
that shape. Composition doesn't: its five dimensions (completeness,
sequence, detail, language_quality, synthesis — `assess_narration`'s
existing rubric, `services/ai_service.py`'s `TUTOR_TOOLS`) aren't
prerequisite-ordered ("sequence" isn't a prerequisite of "synthesis"), and
every `assess_narration` call already reports a **direct** 1-5 rating per
dimension — a far more direct signal than math's binary/partial-credit
probe outcomes, which is exactly what CDM's latent-trait modeling exists to
interpret in the first place.

So composition reuses only the pieces of this design that are genuinely
subject-agnostic:

- **Persistence** — `MasteryProfile`/`DiagnosticEvidenceLog`,
  `subject_area="composition"`, exactly per §13's point 2 (no schema
  change).
- **Calibration decay** — `mastery.calibration_weight_for()`, imported
  directly, with its own threshold (`composition.CALIBRATION_THRESHOLD =
  2`, versus math's 5) — defensible on its own terms since one
  `assess_narration` call already carries five dimensions of evidence at
  once, not one probe per skill.
- **Parent-facing shape** — the same `MasteryProfileSummary` Pydantic model
  and the same `domains`/`gaps`/`next_steps` rollup shape math's
  `build_summary_view` produces, so `routers/diagnostic.py` and the
  frontend need no composition-specific response shape, just a
  `subject_area` query param dispatching to whichever builder function
  applies.

It does **not** use `skill_map.py`, `qmatrix.py`, `cdm.py`, or `kst.py` at
all — no skill DAG, no Q-matrix indirection (every assessment is direct
evidence for all five domains at once), no CDM slip/guess modeling, no KST
prerequisite propagation. The update rule is a simple calibrated blend
toward each dimension's normalized 1-5 score, clamped to [0,1] — the same
blend *formula* `mastery.bayesian_update` uses, just without the
math-specific machinery around it.

Fed from every `assess_narration` call, not gated to `invite_handwriting`
submissions specifically — oral and written narration are one continuous
skill in this app's own pedagogy (`_STAGE_GUIDANCE`: "the child who has
learned to render a thing aloud now begins the transition to written
narration"), and gating on written-only would both misrepresent that
pedagogy and starve the evidence stream of the frequency needed to reach a
usable read quickly. Deliberately does not score handwriting/drawing
mechanics (letter formation, penmanship) — per the nature-study subject
context's own rule ("never correct the drawing"), only the thinking behind
a narration is ever assessed here, spoken or written alike.

A future reading/ELA/science extension should re-evaluate, subject by
subject, whether it's shaped more like math (→ follow §13's recipe) or more
like composition (→ a lighter direct-rating blend) rather than assuming one
pattern fits every subject.

### 13.2 Phonics / reading foundations — a third shape (implemented)

Phonics (`services/diagnostic/phonics.py`, K-2/`GradeStage.foundations`
only) is the second lighter-weight extension on `MasteryProfile`, and it
fits neither §13's full-DAG recipe nor §13.1's composition model cleanly —
it needed a genuinely third shape:

- **Like math, not composition**: each `record_phonics_evidence` call is
  evidence for exactly **one** domain, not all of them at once (a single
  check-in — "what sound does /sh/ make?" — says nothing about sight-word
  recall). `apply_evidence(vector, domain, outcome, ...)` updates one key
  in the vector per call, the same per-probe shape math's
  `bayesian_update` has, not composition's `apply_assessment`
  simultaneous five-dimension blend.
- **Unlike both math and composition**: `DOMAINS` (`phonological_awareness`
  → `letter_sound` → `cvc_blending` → `blends_digraphs` →
  `long_vowel_patterns` → `sight_words`) is a real, fixed developmental
  sequence — a standard systematic-phonics scope and sequence, not
  independent rubric dimensions (composition) and not a prerequisite DAG
  discovered via Q-matrix/CDM (math). `build_summary_view`'s `next_steps`
  exploits this directly: it walks `DOMAINS` in that fixed order and
  returns the first ones that aren't yet `"secure"`, rather than sorting by
  probability the way composition's (and math's) `next_steps` do — a child
  who hasn't secured letter-sound correspondence should see that before
  blends and digraphs, even if a lucky guess left blends_digraphs reading
  higher. No skill-DAG/Q-matrix/CDM/KST machinery is used to encode that
  order; it's just the fixed tuple `DOMAINS` is defined in.
- **A real pedagogical change, not just a passive rollup**: composition's
  evidence is a byproduct of something Bede already does on every subject
  (`assess_narration`). Phonics evidence isn't a byproduct of anything —
  Bede's own bundled curriculum content deliberately excludes direct
  phonics instruction (`data/catalog/year1.json`'s language_arts guidance:
  "Phonemic awareness and reading practice happen alongside, not through
  this tutoring session"), so before this module the only Bede-generated
  phonics signal was whatever a parent's own free-text
  `CORE_AREAS`/`term_mastery_topics` entry happened to mention in passing.
  This module is paired with `_phonics_checkin_note`
  (`services/ai_service.py`) — a light, occasional, never-announced
  reinforcement check woven into K-2 Language Arts specifically, never a
  drill and never the family's primary phonics instruction. That check-in
  is what actually produces the evidence this engine rolls up; without it,
  the engine would have nothing to calibrate on.
- **Gated twice, not once**: `_phonics_checkin_note` gates the prompt-level
  nudge to K-2 Language Arts; `_record_phonics_evidence` independently
  re-checks the same `subject != Subject.language_arts or grade_stage !=
  foundations` condition before ever calling `phonics.process_evidence` — a
  defensive backstop, since `record_phonics_evidence` is a fully silent
  tool with no visible card to cap frequency against the way
  `_composition_note` scans `invite_handwriting`'s rendered title for a
  once-per-session limit. The "at most once per session" limit itself is
  prompt-instruction-only for the same reason.
- **Calibration threshold** — `CALIBRATION_THRESHOLD = 3`, its own
  placeholder in the same unvalidated spirit as math's 5 and composition's
  2: fewer check-ins are needed to settle than math's per-skill probes, but
  each is scarcer than composition's (gated to one subject/stage, not every
  `assess_narration` call anywhere).
- **No demo-mode backend** — like composition, scoped to real (parent/child)
  sessions only; the demo has no persistent per-student history across
  sessions for a calibrated read to build on.

As with composition, this reuses only `MasteryProfile`/
`calibration_weight_for`/`classify_level`/the `MasteryProfileSummary` shape
— no skill-DAG, Q-matrix, CDM, or KST. Three purpose-built shapes now exist
on top of the same composite-PK table (math's full DAG, composition's flat
simultaneous-domain blend, phonics' single-domain-per-call blend with an
ordered rather than probability-sorted `next_steps`) — a future extension
should keep asking which of the three actual shapes fits, rather than
assuming a fourth is needed by default.

### 13.3 Language exposure — a fourth shape, deliberately NOT a language app (implemented)

Language exposure (`services/diagnostic/language_exposure.py`) is the third
lighter-weight extension on `MasteryProfile`. It is explicitly **not** a
foreign-language-instruction subject or a Duolingo-style vocabulary trainer
— see that module's own docstring for the "setting the stage, not
Duolingo" framing. It exists to build a coarse, honest, per-language-family
signal from brief foreign-language moments Bede already has natural
openings for in History, Saints, and Art & Music content, so a parent has
real evidence — not a guess — about how readily their child picks up and
recalls a foreign word or phrase, useful later if they're weighing whether
and when to start formal instruction in a particular language.

Structurally, this borrows phonics' single-domain-per-call update shape
(`apply_evidence(vector, language, outcome, ...)` touches exactly one of
six languages per call, mirroring one teach-then-recall moment being
evidence for one language, not all of them) but composition's `next_steps`
ordering (sorted by probability, least-confident first) rather than
phonics' fixed developmental walk — **languages have no real prerequisite
order** the way phonics' phonemic-awareness-before-blending sequence does,
so sorting by confidence is the honest choice here, not an oversight.

- **`LANGUAGES`** — `latin`, `greek`, `french`, `italian`, `german`,
  `spanish`. Not arbitrary: grounded in what the bundled Mater Amabilis
  curriculum (`data/catalog/year1-8.json`) actually surfaces — Latin/Greek
  from Roman/Greek history and myth, French from the Year 7 French
  Revolution unit and French artists/composers (Delacroix, Monet), Italian
  from Renaissance art and Italian composers (Vivaldi), German from the
  Austro-German composer sequence running through nearly every year
  (Mozart, Haydn, Bach, Schubert, Beethoven), and Spanish from the app's
  own existing Guadalupe/Juan Diego saints content (`_guadalupe_note`,
  `services/ai_service.py`) and the many Spanish-speaking saints in the CM
  saints rotation.
- **Three subjects, every grade stage** — `_language_checkin_note` gates on
  `subject in (Subject.history, Subject.saints, Subject.art_music)` with
  **no** grade-stage restriction, the opposite gating shape from phonics'
  single-subject/K-2-only gate. This was a deliberate scope decision (not
  Morning Time, where the existing prayer/poetry catalogs already own
  verbatim-text fidelity for a different reason) made explicitly with the
  product owner before implementation, alongside the "tied to whatever the
  lesson is studying" language strategy and the "all grade stages, K-8"
  decision — CM tradition often starts language work younger than the
  Logic stage, and light exposure carries none of formal instruction's
  cognitive-load concerns.
- **Genuinely opportunistic, unlike phonics' guaranteed check-in** —
  phonics' prompt picks one of six always-available domains every
  session; a language moment depends entirely on whether today's actual
  content offers one (a Rome-focused History session does, a Reformation
  one studied without a composer/artist tie-in might not). The prompt
  (`_language_checkin_note`) is explicit that Bede must never invent an
  opening that isn't genuinely there — a stricter honesty requirement
  than any other check-in note in this codebase.
- **Gated twice, not once** — the same defensive belt-and-braces pattern as
  phonics: `_record_language_evidence` independently re-checks `subject in
  (history, saints, art_music)` before ever calling
  `language_exposure.process_evidence`, a code-level backstop to the
  prompt-level gate, not a substitute for it.
- **Calibration threshold** — `CALIBRATION_THRESHOLD = 3`, phonics' value
  reused rather than composition's lower one: evidence here is
  opportunistic across three subjects (potentially faster than phonics'
  single-subject gate in practice) but each individual moment is still as
  content-dependent as phonics', never guaranteed.
- **No demo-mode backend** — same reasoning as composition/phonics: the
  demo has no persistent per-student history across sessions to build a
  calibrated read from.

Four purpose-built shapes now exist on top of the same composite-PK table:
math's full DAG, composition's flat simultaneous-domain blend sorted by
probability, phonics' single-domain-per-call blend with a fixed
developmental `next_steps` order, and language exposure's single-domain-
per-call blend sorted by probability (composition's ordering rule, applied
to phonics' update shape) — genuinely a hybrid of the two prior lighter
engines, not a wholly new fourth pattern. A future extension should keep
asking which of these shapes — or which combination of their two
independent axes (update-call shape × next_steps ordering rule) — actually
fits, rather than assuming something new is needed by default.

---

### 13.4 Music knowledge — a fifth shape, and the first engine defined by what it refuses (implemented)

Music knowledge (`services/diagnostic/music.py`, `subject_area="music_knowledge"`)
is the fourth lighter-weight extension on `MasteryProfile`, structurally a
sibling of phonics: single-domain-per-call updates, the shared
`prior + weight*(observed-prior)` blend, and a `next_steps` that walks
`DOMAINS` in a fixed developmental order rather than sorting by probability.

**Why the fixed walk rather than language exposure's probability sort.**
Language exposure sorts because its six languages have no prerequisite
order — a child is not supposed to secure Latin before German. Music is the
other kind. Hearing that a piece is fast or slow precedes naming its form,
which precedes placing it in a period, which precedes connecting it to the
history around it. That is not an opinion introduced here: it is the same
progression every entry's own `stage_notes` already encodes for K-2, 3-5 and
6-8, so sorting by score would contradict the content.

Domains, in that order: `musical_elements`, `instrumentation`,
`composer_knowledge`, `form`, `period_placement`, `historical_connection`.

**What makes this engine unlike the other four: it is defined as much by its
refusal as by its measure.** There are two quite different things one could
score in a listening lesson, and only one is ours.

*Knowledge is measurable.* That a largo is slow, that a concerto sets a
soloist against an ensemble, that Vivaldi worked in Venice, that the Baroque
ran to about 1750 — facts a child either has or is still gathering, and a
parent choosing what to teach next is genuinely helped by knowing which.

*A child's response is not.* Whether they found a piece beautiful, whether
they loved it, how deeply they felt it, whether they would choose it again.
`_SUBJECT_CONTEXT[Subject.art_music]` describes this subject as "the
contemplation of the beautiful … appreciation, not technical critique", and
a number standing for a child's appreciation would be false precision about
the one part of the subject that is entirely theirs. This is the same
refusal the repository already makes twice — a child's spiritual engagement
is governed qualitatively and never counted, and `_character_virtues_note`
has no `record_virtue_evidence` tool and must never grow one. Aesthetic
response belongs in that company.

**The refusal is enforced rather than documented.**
`FORBIDDEN_DOMAIN_SUBSTRINGS` lists the words someone would reach for
(`enjoy`, `prefer`, `taste`, `emotion`, `appreciat`, `beauty`, `reaction`
and others), and `tests/diagnostic/test_music.py` fails if any domain name,
any tool input field, or the rendered summary payload contains one. A
second test checks that vocabulary is wide enough to catch the synonyms,
because a guard whose word list is too narrow passes while the thing it
forbids walks in under another name. The `record_music_evidence` tool
description carries the refusal in the text the *model* reads, not only in
a docstring, and a test pins that too. The reason this needs tests rather
than a comment is that the forbidden field is the easy thing to add later:
"how much did they enjoy it" looks like richer data and reads, to a
reviewer skimming a diff, exactly like the fields beside it.

The honest consequence, worth stating where a parent-facing writer will see
it: this profile can report that a child reliably hears which instrument
carries a tune, and it can never report whether they like Bach. The second
is a better question. It is answered by asking the child.

**Calibration is the sparsest of any engine, and says so.**
`CALIBRATION_THRESHOLD` is 3, matching phonics and language exposure, but
the evidence rate is lower than either: one listening lesson a week inside
one subject, at most one check-in per session. Three observations is
therefore roughly three weeks of Art & Music, and a family will honestly see
"still getting to know your learner" on this row for the first fortnight.
The threshold was not lowered to flatter the card. The Progress row's own
calibration copy names the weekly cadence as the reason.

**Demo and production both work, and differently on purpose** — the same
split phonics, literacy and language exposure already carry.
`_record_music_evidence` writes the mastery profile only when `db is not
None`, so a `demo_code` session never accumulates an estimate it has no
history to support. The work ledger takes the write either way, because it
records an event rather than an estimate: its first entry is as true as its
two-hundredth, so a demo visitor's listening lesson lands in the real
ledger and shows on the real card. A test asserts both halves.

**Music Practice, a code-checked way into this row (2026-12-11).** Alongside
Bede's own listening check-in, an Art & Music lesson can open a short
Watch, Together, Your turn round for grades 3-12
(`services/music_practice.py`, `routers/music_practice.py`), Logic Practice's
shape. Every question asks what can be known from the page (note and rest
lengths, whether a bar adds up, a time signature, a tempo or dynamic word, a
note's letter on the staff or a keyboard; for 9-12 intervals, key signatures
and form), is filed under an existing domain id (`musical_elements` for 3-8,
`hs_notation_and_theory` and `hs_musical_form` for 9-12, only those
`recordable_domains(grade)` returns), and is answered in code. It plays no
sound and asks for no tapped rhythm, because a timed tap measures a tablet's
touch delay and a child's dexterity, which is talent by another name, the
refusal this section is built on. `hs_analytical_listening` is never asked.
A right answer records at the practice weights (0.5 first try, 0.25 second,
nothing when shown) through `process_evidence`'s `weight`,
`skip_calibration_boost` and `count_toward_calibration` arguments, which
default to the check-in's behaviour, and the summary reports
`practice_answers`. The music tables are standard theory not yet checked
against a published source.

### 13.5 Science and Nature Study — the two subjects the guarantee named and nothing measured (implemented)

Owner ruling 2026-11-29: the five subjects the site calls "tracked toward a
mastery outcome" are Mathematics, Language Arts, Living Books, Science and
Nature Study, and the last two had no engine. `services/diagnostic/science.py`
(`subject_area="science"`) and `services/diagnostic/nature_study.py`
(`subject_area="nature_study"`) are the sixth and seventh lighter-weight
extensions on `MasteryProfile`, built on music's template (§13.4): one
domain per call, the shared blend, `CALIBRATION_THRESHOLD` 3, a silent tool
gated to the one subject, ledger in the demo and mastery plus ledger in real
sessions.

**Science domains, and why its `next_steps` is a hybrid.** Four practices —
observing and asking, measuring and reading data, fair tests, explaining
with evidence — have a real order (the year scopes introduce them one at a
time: observing from kindergarten, measuring from grade 2, fair tests from
grade 3, explaining with evidence from grade 4; measuring precedes a fair
test because keeping conditions the same needs a way to tell), so they are
walked in order, phonics' rule. Three content strands — living things, earth and sky,
matter and forces — have no prerequisite order among themselves, so they
are sorted by probability, language exposure's rule. `next_steps` reports
the first unsecured practice and then the weakest unsecured content strands,
so a parent sees one way of working and the knowledge most worth building.

**Nature Study domains walk in order.** Looking closely, naming living
things, keeping a record, comparing and sorting, seasons and life cycles,
habitats and relationships: the order the nature notebook builds, since
patterns over time need a record kept over weeks and relationships need
several named things to relate.

**What neither measures.** Wonder, awe, delight, love of the subject,
curiosity as a trait, the quality or beauty of a drawing, and anything
about faith or how a child thinks about creation. The same refusal music
makes for aesthetic response and the constitution makes for spiritual
engagement; each module's `FORBIDDEN_DOMAIN_SUBSTRINGS` is checked against
the domains, the tool schema and the summary payload. Nature study's
`recording_observations` is the record kept, never the drawing.

**How evidence arrives.** From ordinary conversation only. The check-in note
forbids inventing an experiment, an outing or a quiz to produce evidence and
leaves every hands-on idea to `_physical_safety_guardrails()`.

**Not built.** Music's read-back calibration note. It exists because
composer study revisits one small repertoire on purpose; science and nature
study move on through new material, so like phonics, literacy and language
exposure these two are write-only for now. Calibration is sparse for the same
reason as music's: one check-in a session at most.

**Only what the year teaches (the taught-domains gate).** An engine that
records any domain for any grade records evidence about material the year
may never have taught, and reports the shortfall to a parent as the child's.
Each catalog year from 1 to 8 (kindergarten through grade 8) therefore
declares a `science_scope` in `data/catalog/yearN.json`: the practices the
year has introduced and the content strands it covers, in this engine's
domain ids. That block is the only copy of the map.
`science.taught_domains(grade)` reads it through
`catalog_service.get_science_scope`; `_science_checkin_note` lists only
those domains, and `_record_science_evidence` refuses any other before
either the profile or the ledger is written, in real and demo sessions
alike. Every year covers all three content strands (through Year 7 one
per term; Year 8 in the order of the reviewed 36-week Grade 8 science
course, which governs grade 8), so the gate's work today is the practices:
a kindergartner is never recorded on a fair test, nor a second grader on
explaining with evidence. Grades 9-12 have no catalog year and read their
own scope instead (below). `tests/test_science_spine.py`
holds the scope to the year's plan (each taught domain named by its label,
no untaught one named) and books (each science book's `science_domains`
inside the scope, every strand book-backed from grade 6), and drives a real
kindergarten turn through `stream_tutor_response` to show an untaught
domain is dropped and a taught one recorded, and a grade 8 turn to show a
living-things observation is offered and recorded; it also holds Year 8's
plan to the course's strand order. `docs/SCIENCE_SPINE.md` is the
year-by-year contract the weekly lessons follow.

**Grades 9-12 (owner ruling 2026-11-29).** Both engines gained a high-school
band, mirroring mathematics' 9-12 band (`skill_map.band_for_grade`): additive ids,
every one prefixed `hs_` (`UPPER_DOMAINS`; `ALL_DOMAINS = DOMAINS +
UPPER_DOMAINS` is the tool enum), so no K-8 id is renamed and no stored
vector needs migrating. The band is read from the GRADE
(`is_upper_school_grade`), never from `grade_stage`, which files 9-12 under
"6-8". **The domains come from the courses Bede teaches**, the reviewed,
hash-pinned 36-week courses in `data/curriculum/upper-student/`. Science has
three high-school practices in order (`hs_measurement_and_data` →
`hs_investigation_design` → `hs_models_and_evidence`) and nineteen content
strands following the four courses' own units (Biology in grade 9: cells,
genetics, evolution, organism systems, ecology; Chemistry in 10: atoms and
bonding, stoichiometry, gases/solutions/acids, reaction energy and
equilibrium; Physics in 11: motion and forces, energy and momentum, waves and
light, electricity and magnetism, modern physics; nuclear processes in both
10 and 11; Earth and environmental science in 12: earth materials,
water/atmosphere/climate, Earth in space, resources and human impact, plus
the course's ecology and evolution weeks). The same hybrid `next_steps`
holds. Nature study has five, walked in order: `hs_field_observation_and_record`
→ `hs_identification` → `hs_change_over_time` → `hs_ecology_of_place` →
`hs_stewardship`; the field record is judged on accuracy, never on how it
looks as a picture. **The taught-domains gate extends to 9-12 through one
file**, `data/curriculum/upper-observational-scope.json`, which cites for
every domain the course weeks that teach it in each grade (Nature Study draws
on the practical arts course, which the release files under Nature Study,
and the science courses' field weeks). `catalog_service.get_upper_school_scope`
reads it; `taught_domains`/`recordable_domains` answer from it and fail
CLOSED (an unreadable file records nothing); the check-in note lists exactly
those domains with a line to judge at the learner's exact grade, and the
recorder refuses any other before either write. Practices follow what each
course actually teaches: designing an investigation is taught in grade 9
only, so grades 10-12 never record it, and grade 11's Nature Study is
stewardship alone. A cold-start 9-12 vector holds only that grade's domains,
a promoted learner keeps every K-8 value and gains the grade's domains, and
a summary of a vector with any `hs_` domain shows the high-school rows. The
public demo still declines 9-12 (no note, no record). The static
`_diagnostic_guidance` names Mathematics, Science and Nature Study (and, since
§13.6, reading) as the areas with high-school evidence, and `GRADE_FOCI` (the grade's Science
and Nature Study lines) is held to the scope file.
`tests/diagnostic/test_upper_school_science_nature.py` reads every cited week
from the pinned courses and checks its own teaching text names the domain,
that every science week is cited or is a review week, that no domain is
taught nowhere, the per-grade scopes, the band split, the real record path
and a real `stream_tutor_response` turn, the prompt, the focus lines and the
demo; each guard was verified by breaking it.

### 13.6 Reading for grades 9-12 — the literacy engine's high-school band (implemented)

**Owner ruling 2026-11-29: Language Arts and Living Books are tracked K-12.**
`services/diagnostic/literacy.py` covered grades 3-8, and its recorder and the
Progress row declined 9-12. It now carries a second, additive band,
`UPPER_DOMAINS`, built exactly as §13.5's science and nature-study bands are:
every id prefixed `hs_` (none collides with a K-8 id or with Essay Studio's
`argument` row), the band read from the grade (`is_upper_school_grade`) and
never from `grade_stage`, and one source of truth for what each grade may
record, the `literacy` section of
`data/curriculum/upper-observational-scope.json`.

The eight domains, in the order `next_steps` walks them:
`hs_close_reading` → `hs_academic_vocabulary` → `hs_literary_analysis` →
`hs_figurative_and_rhetorical_devices` → `hs_argument_analysis` →
`hs_purpose_and_context` → `hs_comparative_reading` →
`hs_research_and_synthesis`. The order is the same developmental argument
§13's literacy section makes for K-8 (word level before comprehension):
reading the words accurately and in their precise sense comes first, then
how one work is built and what its figures do, then judging its argument and
placing it in context, then reading works against each other, and finally
drawing many sources together. Decoding and fluency stay K-8.

**Spelling is intentionally not assessed for grades 9-12** (owner decision
2026-12-08): the upper courses teach no spelling, so the per-grade scope gate has nothing to cite, and a parent would be shown a record for material the year never covers. There is no `hs_` spelling domain, no
scope-file entry for one, and nothing in the check-in note, the summary or
Progress asks for it. A marked 9-12 spelling quiz records nothing (below).

**Derived from the courses, cited by week.** Each domain's entry lists, per
grade, the literature, composition and logic and rhetoric weeks whose own
teaching text teaches it (and its `evidence_terms`). Grade 9 reads Homer,
Sophocles, Confucius, the Bhagavad-Gita and Virgil, with formal logic; grade 10
medieval and Renaissance literature with Machiavelli, More and Descartes and
informal logic; grade 11 American literature with the founding documents and
classical rhetoric; grade 12 British and world literature with Locke, Smith,
Mill and the Federalist. Every grade's courses teach all eight domains, so the
recordable sets agree across grades and the citations differ; the gate is
still per grade (remove a grade's citations for a domain and that grade alone
stops recording it). Composition weeks that only teach writing (drafting,
revising, citation format, presenting) are never cited: the student's own
essay is Essay Studio's to record, and the argument-analysis domain is about
an argument in the reading. Evidence is about how well a text was read, never
agreement with its moral or religious claims, and nothing measures faith or
character.

**Behavior.** `recordable_domains(grade)` answers the K-8 domains outside 9-12
and the grade's cited `hs_` domains inside it, failing CLOSED (an unreadable
scope, or one without a `literacy` section, records nothing for 9-12).
`process_evidence(..., grade=)` accepts only those; a cold-start 9-12 vector
holds only the grade's domains, a promoted learner keeps every K-8 value
(`_restored`) and gains the grade's, and a summary of a vector with any `hs_`
id shows the high-school rows with `grade_band` "9-12". The upper-school
subject prompt carries a `<literacy_checkin>` note in Language Arts and Living
Books listing exactly the grade's domains, with a line to judge at the exact
grade and rules that leave the essay to Essay Studio; `_record_literacy_evidence`
refuses any other domain before either write (for K-8 too, which stops a
hallucinated domain from leaving a ledger row). The static
`_diagnostic_guidance` names reading beside Mathematics, Science and Nature
Study, and `GRADE_FOCI` gains a per-grade "Reading (...)" line held to the
scope and a separate "Writing:" line. The public demo declines 9-12 reading
(no note, no record). **Marked quizzes (2026-12-08):**
`services/practice/evidence.py`'s `evidence_from(assessment, grade_stage,
grade)` reads the band from the GRADE. For 9-12 a reading question maps to
`hs_literary_analysis` (a judgement about the work, checked first, so "what
does Homer mean by" is analysis), `hs_academic_vocabulary` (what a word means)
or `hs_close_reading` (what the passage says), each kept only when
`literacy.is_taught` admits it for that grade; `count_quiz` (whose
`_grade_stage` now also returns the grade) passes the grade to the engine and
drops any literacy observation the grade does not record before either write.
A 9-12 spelling question records nothing, by the decision above. K-8 quizzes
map exactly as before.
`tests/diagnostic/test_upper_school_reading.py` reads every cited week from
the pinned courses and checks its teaching text names the domain, that no
writing-only composition week is cited, the per-grade gate and fail-closed
behavior, the band split, the real record path and a real
`stream_tutor_response` turn, the prompt, the focus lines and the demo; each
guard was verified by breaking it.

### 13.7 Logic — reasoning, never belief (implemented)

**Before this, Logic was taught at grades 3-12 and recorded nothing at any
grade.** `services/diagnostic/logic.py` is the ninth `MasteryProfile` area
(`subject_area="logic"`), music's shape end to end: the shared `_blend`,
`CALIBRATION_THRESHOLD` 3, a silent tool (`record_logic_evidence`), a
check-in note, `_work_label`, `_SUMMARY_BUILDERS`, `known_skill_ids`,
`outcomes_evidence.CALIBRATION_THRESHOLDS`, and a Progress row for grades 3-12.

**The domains are the catalog's own content** (`services/logic_catalog.py`),
in two bands read from the grade (`grade_to_stage`), as the catalog reads it:

  * grades 3-5, the informal moves (`_MOVES`; every move maps to exactly one
    domain, `MOVE_DOMAIN`): `reasons_and_claims` → `generalizations` →
    `cause_and_sequence` → `contradiction` → `testing_a_claim` →
    `the_other_side`;
  * grades 6-12, the formal material (`_SYLLOGISMS`, `_FALLACIES`,
    `_SUMMA_ARTICLES`): `categorical_syllogisms` → `conditional_arguments` →
    `validity_and_truth` → `informal_fallacies` → `disputed_question_form`.

`next_steps` walks the band in that taught order (phonics' and music's rule),
and K-2 has no band at all: `recordable_domains` is empty, so the engine, the
recorder and the check-in note all refuse a K-2 learner, after the config
validator, Parent Setup and the catalog. A 3-5 vector never carries a formal
domain; a promoted learner keeps every 3-5 value and gains the formal band.

**The refusal.** Logic is the one subject where a score could quietly become
a score of what a student believes. The engine records reasoning knowledge
and skill and never whether a student agrees with a conclusion, was
convinced, holds any belief, or how charitable or humble they are; the Summa
article (the subject's one religious item) is recorded only as knowledge of
its five-part shape. `FORBIDDEN_DOMAIN_SUBSTRINGS` (agree, belief, convince,
persuade, faith, prayer, church, charity, kindness, humility, virtue,
character, moral, politics, parent, obedience, and others) is scanned against
the domains, the tool's input schema and the summary payload, with a breadth
test against the synonyms someone would reach for (it caught "belief" slipping
past "believ" on its first run).

**The practice round is the stronger evidence, and it is rule-checked.**
`services/logic_practice.py` (`routers/logic_practice.py`) is a short round a
Logic lesson can open with `invite_logic_practice`: Watch one worked question,
one Together, three Your turn, every question drawn from the catalog (plus
three practice-only arguments and twelve 3-5 move questions added to the
catalog under its own rules) and every answer worked out in code. Validity is
computed from each argument's structured `form`: a truth table over P and Q for
if-then arguments, and every model of the terms for all/no/is arguments (with
one-place terms a model is fixed by which combinations of terms are inhabited
and each named thing's combination, so the check is a complete proof). Tests
hold each catalog verdict to what the checker computes. A fallacy answer is
the example's own fallacy, a Summa answer the next part in the catalog's order,
a 3-5 answer its fixed reviewed key. Records follow the K-2 rounds exactly
(shared `k2_practice._settle`): 0.5 first try, 0.25 after a hint, nothing when
shown, without the early-evidence boost and outside `evidence_count`, ledger
`source="practice_round"`, one recorded round per sign-in. The summary reports
`practice_answers` apart from Bede's check-ins.
**Release state (owner ruling 2026-12-10):** the round and the Bede-judged
check-in both ship on. `NEW_EVIDENCE_ENGINES_ENABLED` (default true) is the one
off-switch for the check-in: set false, it removes the note from both prompt
paths and refuses the tool before any write; the round records either way. The
demo gets the same paths with the work record only (no mastery estimate).
`tests/diagnostic/test_logic.py` and `tests/test_logic_practice.py`; each guard
was verified by breaking it.
### 13.8 Kindergarten to grade 2 — stories heard and short words spelled (implemented)

**2026-12-10 amendment: spelling from kindergarten (owner requirement: "an
early spelling foundation is key there as well for 5 yr olds").** `k2_spelling`
is now recorded for grades K, 1 and 2 (`core/grades.EARLY_SPELLING_GRADES`),
one id for all three on purpose: kindergarten's tasks (the letter for a sound
heard; the letter a pictured word starts or ends with; sound boxes, one box per
sound of a three-sound word) are encoding, the first step of the same line
whose next step is spelling a whole short word, so a child who moves up keeps
one row rather than two a parent must reconcile, and a skill id is permanent
once stored, so no second id was minted. Kindergarten's measure is only the
code-checked, tap-only tasks and Bede's plain check-in observation of a sound
given its letter: an invented spelling is never held against a child and early
writing is never scored. Grade 2's spelling words widened to include the common
long-vowel patterns. Marked kindergarten spelling quizzes now record here too.
Spelling across the grades: K and 1-2 by Sound Time's code-checked step, Bede's
check-in and marked quizzes; 3-8 by Bede's check-in (each grade's own level
line, `ai_service._SPELLING_LEVEL_LINES`) and marked quizzes, with no round of
their own; 9-12 intentionally not assessed. `scripts/evidence_coverage.py`'s
`spelling_coverage()` computes it per grade.

**What the setting switches.** Only the model-judged check-in is behind `NEW_EVIDENCE_ENGINES_ENABLED` (`core/config.py`, on by default by owner ruling 2026-12-10, passed through compose, in both `.env.example` files, shared with every engine from the learning-evidence coverage work). Off: `ai_service._literacy_band_open` closes K-2, so no K-2 check-in note reaches the prompt and `_record_literacy_evidence` refuses before any write. Sound Time's code-checked spelling step and a teacher's marked K-2 quiz record either way, and the Progress row stays. A parent stops the spelling step for one child with the per-child practice setting, as for any Sound Time round. Both states are tested.

**The gap.** `phonics.py` (§13.2) measures decoding, and the literacy engine
began at grade 3. Nothing recorded whether a K-2 child understood a story read
aloud, and nothing recorded a young child's spelling. A marked K-2 reading or
spelling quiz also recorded nothing.

**A band of the literacy engine, not a new engine.** It is the same thing
measured younger (the Simple View of Reading's comprehension strand plus
encoding), so it reuses the engine's blend, calibration threshold, ledger
and parent row. A separate engine would have put two reading rows on a K-2
child's Progress page and a second copy of the load/blend/store code. The
band is `literacy.EARLY_DOMAINS`, every id prefixed `k2_`; none collides with
a K-8, 9-12 or phonics id, so decoding stays phonics' alone. The band is read
from the GRADE (`core/grades.py`'s `is_early_grade`), never `grade_stage`,
which files an unrecognised grade under K-2: such a learner gets no note and
records nothing.

**Domains, in the order `next_steps` walks them:** `k2_spelling` (spelling
short words, grades 1 and 2 only) → `k2_story_details` (who, what and where)
→ `k2_retelling_sequence` (retelling in order) → `k2_story_vocabulary` (words
from the story) → `k2_story_connections` (linking the story to something
outside it in a way that fits what it said). The comprehension order is from
one fact held, to many facts held in order (narration at this age), to a
word's meaning, to integrating the story with what lies outside it. Spelling
comes first, as the word strand does in the K-8 domains. Kindergarten
records the four comprehension domains only: a kindergartner's letter-sound
work is the phonics record's, and a five-year-old's invented spelling is not
scored.

**Three routes in.** (1) Bede's check-in: in Language Arts and Living Books
for K-2, the subject prompt carries a `<literacy_checkin>` note listing
exactly the grade's K-2 domains, observational (never a string of questions),
at most one domain a session, and refusing enjoyment, effort and faith in the
words the model reads; `_record_literacy_evidence` refuses any other domain
before either write. The demo writes the ledger only. (2) Sound Time's
spelling step (grades 1 and 2, `services/k2_practice/phonics.py`'s
`build_spelling_*`, `routers/k2_practice.py`'s `/spelling/` routes): the
child hears a word from the authored decodable lists and taps letter tiles
(the word's own graphemes plus authored distractor letters that share no
letter with it) into order; the answer is a list of tile positions checked
in code, never typed or spoken text. It follows Sound Time's rules exactly:
Watch and Together record nothing, two tries, 0.5 on the first try and 0.25
on the second (`skip_calibration_boost`, `count_toward_calibration=False`,
now accepted by `literacy.process_evidence`), nothing when the answer was
shown, its own one recorded round per sign-in, no model call, Bede's voice
only, and no step without a voice, since a picture alone can name two words.
(3) Marked quizzes (`services/practice/evidence.py`): at K-2 a spelling
question is `k2_spelling` (grades 1 and 2), a word-meaning question
`k2_story_vocabulary`, a who/what/where question `k2_story_details`, and a
judgement ("why do you think") question records nothing, since no K-2
domain fits it. Grades 3-8 are unchanged.

**Behavior.** A K-2 vector holds only `k2_` ids; moving up keeps them and
adds the next band's domains, and the summary shows the band the child is in
now. A summary with K-2 rows carries `grade_band` "K-2" and `practice_answers`
(the spelling step's rows). Progress shows the row as "Stories & spelling"
beside "Reading foundations". `FORBIDDEN_DOMAIN_SUBSTRINGS` is scanned against
every K-2 id, label, hint and summary. `tests/diagnostic/test_k2_literacy.py`
(including a real `stream_tutor_response` turn that records a K-2
observation and one that drops a 3-8 domain for a kindergartner),
`tests/test_k2_spelling.py` (the builder, and the routes over real HTTP) and
`tests/test_practice_quiz_evidence.py`; each guard was verified by breaking
it.

### 13.9 History and Geography, grades 3-12 (implemented)

Owner direction 2026-12-08: History & Geography recorded nothing after
grade 2 (only K-2 Map Practice wrote ledger rows). Two more lighter-weight
extensions on `MasteryProfile`, each its own `subject_area`, each with its
own instrument.

**History (`services/diagnostic/history.py`, `subject_area="history"`).** **Ships on** behind
`NEW_EVIDENCE_ENGINES_ENABLED` (owner ruling 2026-12-10: judged engines are on by default, and can be turned off); when it is off, no note, the tool is
refused at dispatch before any write, no summary and no Progress row.
Recorded by the silent `record_history_evidence` tool in History lessons,
grades 3-12, through `_record_observational_evidence` (the science and
nature study recorder body), with a `<history_checkin>` note listing exactly
the grade's domains. Observational, never probing: at most one domain a
session, no invented quiz. Grades 3-8 record five K-8 domains, walked in
order by `next_steps` (people and places of the period, chronology, cause
and consequence, change and continuity, reading an old account as a
source). Every one is taught in every catalog year 3-8, and the test holds
each of `data/catalog/year3..8.json` to the evidence: a narrative history
book (the story of people and places in time) and Plutarch's Lives (an
ancient account read as a source). K-2 records nothing here. Grades 9-12
record seven `hs_` domains (chronology and context, geography and exchange,
causation, change and continuity, how institutions and economies work,
sourcing and corroboration, interpretation and historiography), gated per
grade by the `history` section of
`data/curriculum/upper-observational-scope.json`, which cites the weeks of
each grade's pinned history course whose teaching text names the domain;
fail closed as the science gate is. `CALIBRATION_THRESHOLD` 3; demo ledger
only for 3-8, declined for 9-12.

**What history never measures.** A history lesson invites the child's own
view ("why do you think they chose that?", "what would you have done?"), and
those answers are the child's. No domain, tool field or summary measures
which side, ruler, party or cause they favour, whether they agree with a
source or admire a person, a moral verdict, patriotism or love of country,
or faith. `FORBIDDEN_DOMAIN_SUBSTRINGS` states it, the tool description and
the check-in note tell the model, and
`tests/diagnostic/test_history_and_geography.py` scans the domains, labels,
tool schema and summary, with a breadth test for the synonyms someone would
reach for. `hs_institutions_and_economies` is knowing how a government, law
or market works, never which policy is right.

**Geography (`services/diagnostic/geography.py`, `subject_area="geography"`).**
No model tool at all: the only instrument is Map Practice at grades 3-12
(`services/map_practice.py` levels 3, 6 and 9, see `docs/MAP_PRACTICE.md`),
where code draws each map and checks each answer. The domains are those
levels' map skills, and a grade records only its own band's. Weights and
round rules are the K-2 practice rounds' (decision 40(b)): 0.5 first try,
0.25 second, nothing when shown, no early boost, one recorded round of at
most three answers per sign-in. One deliberate difference: geography has no
check-in to protect, so its practice answers DO count toward
`evidence_count`, and `CALIBRATION_THRESHOLD` is 6 (two rounds). K-2 Map
Practice is unchanged: ledger rows under `map_skills`, no estimate.

Both are in `routers/diagnostic.py`'s `_SUMMARY_BUILDERS`, `_work_label`,
`content_curation.known_skill_ids()`, `outcomes_evidence.CALIBRATION_THRESHOLDS`
and the Progress page (rows "History" and "Geography" for grades 3-12, after
Nature Study). The 9-12 `_diagnostic_guidance` names History beside
Mathematics, Science, Nature Study and reading.

### 13.10 Latin and Greek — the two classical-language subjects, K-12 (implemented)

**Gap closed.** Latin & Christian Foundations and Greek & New Testament
Foundations recorded one number each, the `latin` and `greek` rows of
language exposure (§13.3), an instrument built for a word met in passing in
History. A child could study Greek every week from kindergarten and the
parent learned nothing about whether they read the alphabet.

**Shape.** `services/diagnostic/classical_languages.py`, one module serving
two `MasteryProfile` rows (`subject_area="latin"` and `"greek"`). Two rows,
because families choose the subjects independently and a child taking both
should see two pictures; one module, because the domain order, band gating,
refusals, blend and practice weights are one set of rules. Same calibrated
blend as every light engine (`mastery._blend`), `CALIBRATION_THRESHOLD` 3.

**Domains, in developmental order, gated by band** (`DOMAIN_MIN_BAND`, read
from each catalog's own `_STAGE_METHOD`):

| Domain | Latin from | Greek from |
| --- | --- | --- |
| `alphabet` (letter names and sounds) | — | K-2 |
| `pronunciation` | K-2 | K-2 |
| `vocabulary` | K-2 | K-2 |
| `foundational_terms` (the six catalog terms) | K-2 | K-2 |
| `transliteration` | — | 3-5 |
| `derivatives` | 3-5 | 3-5 |
| `grammar_forms` | 3-5 (noticing endings) | 6-8 (the article and cases) |
| `translation` (a known line) | 6-8 | 6-8 |
| `hs_parsing` | 9-12 | 9-12 |
| `hs_translation_comparison` | 9-12 | 9-12 |

The band comes from the GRADE (`band_for_grade`), so grades 9-12 are their
own band though `grade_to_stage` files them under 6-8. `next_steps` walks
the order (phonics' rule). A stored vector gains a newly reached band's
domains at 0.5 and keeps every value already there.

**Recorded by** `record_classical_language_evidence` (silent), only in a
Latin or Greek lesson, only for that lesson's own language, only for a
domain the grade's band reaches; the `<classical_language_record>` note
lists exactly those domains (K-8 prompt and the 9-12 prompt alike). The
demo writes the ledger only and declines grades 9-12. Language exposure
keeps its History, Saints and Art & Music moments unchanged.

**Ships on, can be turned off.** The lesson check-in (note and recorder)
is behind `NEW_EVIDENCE_ENGINES_ENABLED`, default true (owner ruling
2026-12-10); set false, it is off, and the practice round below records
either way.

**Never faith.** `FORBIDDEN_DOMAIN_SUBSTRINGS` is scanned against the
domains, labels, hints, the tool schema and the rendered summary, with a
breadth test for synonyms; the tool description and the note say the same.

**Practice round** (`services/classical_practice.py`,
`routers/classical_practice.py`, any grade): Watch, Together, Your turn,
built only from the verbatim catalogs (letter to name or sound at K-2 Greek,
word or term to meaning, Greek word to transliteration, and from grade 6 in
English a Vulgate or Greek New Testament line to its catalog English). The
K-2 practice rules apply as they are: two tries, one recorded round per
language per sign-in of at most three answers, 0.5 and 0.25 weights with
no early boost and no `evidence_count`. The voice is never handed Greek.
Offered by `invite_classical_practice` only in Latin or Greek, when the
subject is in today's plan and the practice setting is "todays_subjects".
The public demo gets the same round (owner ruling 2026-12-10), recording
right answers to the demo session's work record only, never an estimate.

Tests: `tests/diagnostic/test_classical_languages.py` and
`tests/test_classical_practice.py`; each of 19 guards was verified by
breaking it.

### 13.11 Picture study, and music for grades 9-12 — Art & Music measured in full (implemented, on by default)

**On by default; a family can switch them off (owner ruling 2026-12-10).**
Both are newer, Bede-estimated engines, so they sit behind one shared
setting, `NEW_EVIDENCE_ENGINES_ENABLED` (`core/config.py`'s
`new_evidence_engines_enabled`, default true, passed through compose,
documented in both `.env.example` files). Switched off: `picture_study.recordable_domains`
and music's 9-12 band answer nothing, so no check-in note renders and
nothing is written; the tutor loop refuses `record_picture_study_evidence`
at dispatch before the recorder; the picture-study read-back is not loaded;
the 9-12 static guidance does not name Art & Music; and the summary route
answers 404 `area_switched_off`, which the Progress page reads to leave the
row (and the upper-school Art & Music sentence) out. Music for K-8 is not
behind the flag. `tests/diagnostic/test_new_evidence_engines_flag.py`
drives a real turn each way.

**Picture study** (`services/diagnostic/picture_study.py`,
`subject_area="picture_study"`) is music's sibling and is built the same way:
a new `MasteryProfile` row, the shared blend, `CALIBRATION_THRESHOLD` 3, a
silent `record_picture_study_evidence` tool gated to Art & Music (ungated by
stage), a check-in note in the subject block, `_work_label`, a
`_SUMMARY_BUILDERS` entry, `content_curation.known_skill_ids()`, the outcomes
report's thresholds and a Progress row. Before it, composer study had an
engine and picture study, the other half of the same subject, had none.

K-8 domains, walked in this order by `next_steps`:
`what_the_picture_shows` → `artist_and_life` → `medium_and_technique` →
`period_and_place` → `comparing_works`. Looking comes first (a child who
cannot yet tell back what is in the picture is not helped by being pointed at
its period); the artist's story is told from the first lessons; how a work
was made (paint, fresco, a print, bronze or marble, since the rotation
reaches Rodin) is seen before it can be placed in time; and comparing works
needs several held in memory.

**The refusals are music's, widened.** Knowledge is measured; a child's
response is not, and neither is their taste, their own drawing, or anything
about faith, though much of this art is sacred.
`FORBIDDEN_DOMAIN_SUBSTRINGS` (liking, preference, taste, beauty, aesthetic,
opinion, being moved, wonder, delight, talent, drawing, sketching, faith and
devotion words) is scanned against the domains, the labels, the tool's input
schema and the summary payload, and a breadth test checks it catches the
synonyms someone would reach for. The tool description and the note say the
same to the model, and still tell Bede to delight in the picture with the
child.

**It reads back, as music does.** Picture study revisits one artist a term
and features one work a week on purpose ("compare it with last week's" is the
method), which is the exact reason `_music_calibration_note` exists, so
`_load_picture_study_vector_readonly` and `_picture_study_calibration_note`
mirror it: silent below the threshold, phrased as what to build on, never
said to the child. The two loaders and notes share one body
(`_read_area_vector_for_prompt`, `_knowledge_so_far_note`), and the new cache
is in `_PROMPT_CACHES`, so `evict_learner` reaches it.

**Demo and production split as music does**: mastery only with a database,
the work ledger in the demo too. Music's recorder now uses the shared
`_record_observational_evidence` body, so the four observational engines
share one gate and one demo/production split.

**Grades 9-12, for both engines.** Each gains an additive `hs_` band read
from the grade, never `grade_stage`, with one source of truth per grade: the
`music_knowledge` and `picture_study` sections of
`data/curriculum/upper-observational-scope.json`, citing the weeks of the
reviewed fine arts courses (`g9..g12-fine_arts.json`: theory and design with
world art in grade 9, medieval to Baroque in 10, Neoclassical to American
traditions and early photography in 11, modernism to the present in 12).

- Music: `hs_notation_and_theory` → `hs_analytical_listening` →
  `hs_musical_form` → `hs_styles_and_periods` → `hs_music_in_its_time`.
  Grade 9 teaches all but styles and periods; 10 all five; 11 all but
  analytical listening; 12 listening, styles and context.
- Picture study: `hs_visual_analysis` → `hs_media_and_technique` →
  `hs_movements_and_periods` → `hs_art_in_context` → `hs_comparing_works`.
  Grade 9 teaches all but movements; 10 and 12 all five; 11 all but visual
  analysis.

**Every fine arts week is accounted for.** A week is either cited by a domain
or listed in the scope file's `fine_arts_not_recorded` section as a review
week, the student's own studio work (songwriting, drawing studies, portfolio,
exhibition, curation), or literature (grade 12's *Waste Land* weeks). The
studio weeks are excluded on principle: what a student makes is their own
creative work, and judging it would be judging taste and talent; the
knowledge those weeks use (meter, form, light) is recorded where it is
taught. A K-8 vector never gains an `hs_` id, a promoted learner keeps every
K-8 value, the read-back notes read only the domains of the learner's band,
the 9-12 static guidance names music knowledge and picture study, and the
public demo still declines grades 9-12 for both.

`tests/diagnostic/test_picture_study.py` and
`tests/diagnostic/test_upper_school_art_music.py` pin all of it, including
real `stream_tutor_response` turns (picture study at kindergarten and grade
10, music at grades 10 and 12); each guard was verified by breaking it.
### 13.12 The Grade 8 course subjects — Spanish, Computing & Research, Movement & Health Literacy (implemented)

The accepted Grade 8 release added three course subjects (`Subject.spanish`,
`Subject.computing`, `Subject.movement_health`) that recorded no evidence at
all. Three engines now do, as new `MasteryProfile` rows, not new tables:
`subject_area="spanish_course"` (deliberately not `"spanish"`, which is a
language id inside `language_exposure`), `"computing"` and
`"health_literacy"`. They share one body, `services/diagnostic/course_engine.py`
(the shared `mastery._blend`, `CALIBRATION_THRESHOLD` 3, the nature-study
load/update/store and render-only summary contract), and each module
(`spanish_course.py`, `computing.py`, `health_literacy.py`) holds only its
words: domains, labels, hints and refusals.

**Grade 8 only, and only what the course teaches.**
`data/curriculum/grade8-course-scope.json` cites, per domain, the course weeks
that teach it (read by `catalog_service.get_grade8_course_scope`, never the
hash-pinned course files themselves, which are not edited). Any grade but 8
gets no domains, so no note and no record; an unreadable scope records
nothing rather than everything. `tests/diagnostic/test_grade8_course_engines.py`
reads every cited week from the pinned course and checks its title or
explicit teaching carries one of the domain's evidence terms.

**Domains.** Spanish: words and meaning, sounds and spelling, grammar and
agreement, verbs and tenses, listening, speaking and interaction, reading,
writing, kept apart as the course keeps its modes apart (a read script is
never listening). Computing & Research: algorithms and programs (the course's
computational thinking), data and records, testing and debugging, searching
and ranking, evaluating sources, citing and permissions, privacy and security,
explaining the work. Movement & Health Literacy: stop and pause rules, rest
as part of a plan, a clear space and usual support, cues and agreed signals,
asking a responsible adult. None of the three courses is a ladder across
these strands, so `next_steps` names the least secure unsecured domains
(composition's rule), never an invented order.

**Health KNOWLEDGE only (owner ruling 2026-12-08).** Bede never sees any
movement, and the course itself forbids personal health metrics and inferring
movement or fitness from conversation, so `health_literacy` records only what
the learner can explain. Never fitness, the body, weight, appearance, effort,
physical performance, or anything about the learner's own body or habits
(eating, sleep, exercise, pain, conditions). `FORBIDDEN_DOMAIN_SUBSTRINGS`
names those words and the tests scan the domains, labels, hints, tool fields
and enum values, the note's domain lines and the summary payload, with a
breadth test for synonyms. The check-in note tells Bede never to ask about or
record the learner's own body, weight, appearance, eating, sleep or exercise.
None of the three tools offers the `speed` work score (for health it would be
an effort judgment, and neither other course sets a speed);
`RecordGrade8CourseEvidenceInput` drops one sent anyway.

Wiring: three silent tools (`record_spanish_course_evidence`,
`record_computing_evidence`, `record_health_literacy_evidence`), check-in
notes in the subject prompt, recorders through `_record_observational_evidence`
(mastery with a database, ledger either way), `_work_label`,
`_SUMMARY_BUILDERS`, `content_curation.known_skill_ids()`,
`outcomes_evidence.CALIBRATION_THRESHOLDS`, and grade 8 Progress rows.

**On by default, with one off switch** (owner ruling 2026-12-10):
`NEW_EVIDENCE_ENGINES_ENABLED` (`core/config.py`, default true, shared with Logic). Turned off, there is
no check-in note, the recorder refuses before any write, `process_evidence`
writes nothing and no summary is served (`course_engine.engines_enabled()`).
Grades 9-12 also offer these course subjects through the upper release; they
record nothing here, since no 9-12 scope has been written for them.

## 14. Open-Standards Appendix

Standards implemented from scratch (proprietary implementation of open, published algorithms):

- **Q-matrix** — Tatsuoka, K. K. (1983). *Rule space: an approach for dealing with misconceptions based on item response theory.* Journal of Educational Measurement, 20(4). The binary item×attribute incidence matrix.
- **Item Response Theory (IRT)**
  - **1PL / Rasch** — Rasch, G. (1960). *Probabilistic Models for Some Intelligence and Attainment Tests.*
  - **2PL** — Birnbaum, A. (1968), in Lord & Novick, *Statistical Theories of Mental Test Scores.*
  - **3PL** — Birnbaum (1968); guessing parameter `c`.
  - **Fisher information & MLE/EAP ability estimation** — Lord, F. M. (1980). *Applications of Item Response Theory to Practical Testing Problems.*
- **Cognitive Diagnostic Models (CDM)**
  - **DINA** (Deterministic Inputs, Noisy "And") — Junker, B. W. & Sijtsma, K. (2001). *Cognitive assessment models with few assumptions…* Applied Psychological Measurement, 25(3); de la Torre, J. (2009).
  - **DINO** (Deterministic Inputs, Noisy "Or") — Templin, J. & Henson, R. (2006). *Measurement of psychological disorders using cognitive diagnosis models.* Psychological Methods, 11(3).
  - **G-DINA** (Generalized DINA) — de la Torre, J. (2011). *The generalized DINA model framework.* Psychometrika, 76(2).
- **Knowledge Space Theory (KST) / surmise relations** — Doignon, J.-P. & Falmagne, J.-C. (1985). *Spaces for the assessment of knowledge.* International Journal of Man-Machine Studies, 23; and Falmagne & Doignon (2011), *Learning Spaces.* (Basis for the surmise relation, knowledge states, inner/outer fringe.)
- **Computerized Adaptive Testing (CAT)**
  - **Maximum Fisher Information item selection** — Lord (1980); van der Linden, W. J. & Glas, C. A. W. (2000). *Computerized Adaptive Testing: Theory and Practice.*
  - **Cognitive-diagnostic CAT (CD-CAT) selection** — Cheng, Y. (2009). *When cognitive diagnosis meets CAT: The modified maximum global discrimination index method.* Psychometrika, 74(4).
  - **Stopping rules** — standard error / posterior-confidence threshold (van der Linden & Glas, 2000).
- **Bayesian attribute updating** — standard posterior update `P(α|X) ∝ P(X|α)P(α)`, applied incrementally per observation.

All references are to published methods; no third-party code (EduCAT, mirt, CDM R package, mycaas, Concerto) is used or vendored.

---

## 15. Phased Implementation Roadmap (follow-up scaffolding PR)

**Phase 0 — Approval (this doc).** User reviews and signs off on skill map, model choices, and privacy posture.

**Phase 1 — Core package + data (no wiring).**
- `services/diagnostic/skill_map.py` (full K-8 math DAG), `qmatrix.py` (probe archetypes).
- `irt.py`, `cdm.py` (DINA first), `kst.py`, `cat.py`, `mastery.py`.
- Pure-Python, unit-tested in isolation (no DB, no LLM). Deliverable: `pytest` proving a sample evidence stream converges the vector sensibly and respects prerequisites.

**Phase 2 — Persistence.**
- `MasteryProfile` ORM (+ config-gated `DiagnosticEvidenceLog`), `create_tables()` picks them up.
- `process_evidence` load→update→encrypt→store round-trip test.
- Pydantic schemas in `schemas.py`.

**Phase 3 — Loop integration.**
- Append `record_skill_evidence` to `TUTOR_TOOLS`; add `_record_skill_evidence` + dispatcher branch (verify child SSE stream unchanged, demo role writes nothing).
- Static-block `<diagnostic_guidance>` + math subject-note injection (thread decrypted vector into `_build_subject_prompt`).
- Calibration weighting + widening.

**Phase 4 — Parent surface.**
- `routers/diagnostic.py` (`GET .../summary`), registered in `main.py`; confirm `ExfiltrationGuard` passes.
- `MasteryDashboard.tsx`, `types`, `api.ts`, `/mastery` route; render-only, no export.

**Phase 5 — Validation & tuning.**
- End-to-end: run real math tutoring sessions, confirm evidence flows and the vector moves; parent view renders; child sees nothing.
- Tune slip/guess, calibration N, mastery thresholds. Optionally enable DINO/G-DINA.

**Per the repo's Standing Workflow (CLAUDE.md):** each phase's fix/feature is verified with a real check (unit tests for the pure core; an actual math session for loop integration) before its PR is opened, and merged once confirmed.

---

### Appendix A — Verified source anchors

**Note (added post-design, see DIAGNOSTIC_BUILD_PROGRESS.md decisions log):** the line numbers below were accurate at design time but have since drifted due to unrelated same-day edits to `ai_service.py`/`core/database.py` (the previous-lesson-context and learner-profile-history work). Function/class names and the overall architecture remain accurate; re-verify exact line numbers before any Phase 3 unit relies on them.

- Silent tool pattern & dispatcher: `services/ai_service.py` — `assess_narration` (lines 190–243), `_dispatch_completed_tool_call` (924–963), `_save_assessment` (764–812), `_stream_tutor_events` `content_block_stop` (1033–1052).
- Two-block cached prompt: `_stream_tutor_events` (886–902); `_build_static_prompt` (523–593); `_build_subject_prompt` (691–704).
- Prompt-injection defense: `_sanitize_parent_field` / `_INJECTION_PATTERN` (375–397).
- Encryption: `core/encryption.py` — `encrypt_json`/`decrypt_json` (164–171), DATA_KEY hierarchy header (1–14).
- ORM patterns: `core/database.py` — `NarrationAssessment` (121–139), `LearnerProfile` (142–154), `create_tables` (223–226).
- Auth gating: `core/deps.py` — `require_parent` (145–158), `require_auth`/`_validate_token` (24–92).
- ExfiltrationGuard: `core/middleware.py` — blocked endpoints/patterns (49–60), SSE pass-through (84–87), 2 MB cap & scan (89–128).
- Router registration: `main.py` (74–84). Parent router precedent: `routers/narration.py` (whole file).
- SSE child consumer ignoring silent events: `homeschool-tutor/src/components/SocraticChat.tsx:122–123`.
- Frontend precedents: `App.tsx` `/progress` route (83–90), `services/api.ts` `fetchLearnerProfile` (422–432), `pages/Progress.tsx`.
- Grade bands: `models/schemas.py::GradeStage` (7–11), `grade_to_stage` (18–31); timer split `utils/gradeTimer.ts::getTimerConfig` (38–44).
- Demo `db=None`: `routers/tutor.py::chat` (92).

### Correction: `fringe`'s prerequisite threshold (found by live session run)

`kst.fringe` originally required every prerequisite at `hi` (0.8) — the same
floor `mastery._MASTERY_LEVELS` uses for "secure". That silently broke next-step
selection for every student above K-2: `new_vector` cold-starts a below-band
skill at 0.7 on the stated presumption that earlier bands are "very likely
already mastered", and 0.7 < 0.8, so every unprobed lower-band prerequisite
blocked its dependents. A 3-5 student's entire fringe was the two K-2 skills
with no prerequisites at all, and no amount of 3-5 evidence could change it.

`prereq_hi` (0.65) now answers "is the ground solid enough to build on"
separately from `hi`'s "is this mastered". It sits between the same-band prior
(0.5, still gates — that is KST's whole point) and the below-band prior (0.7,
presumed solid). A lower-band skill actually probed and missed falls well under
it and still blocks.

`cat.py`'s adaptive probe selection consumes the same `fringe()`, so this was
steering probe choice as well as the parent report. Regression coverage:
`tests/diagnostic/test_next_steps_band_leak.py`.

### Preparatory-school scope (skill map 42 → 95)

The original map tracked a conventional public-school K-8 scope. Measured against
what an independent/classical preparatory school expects, the top of the map
stopped at two-step equations and a first look at linear functions — while a
prep-school 8th grader is normally **finishing Algebra I** (Singapore's Dimensions
Math 7-8, common in classical and prep schools, covers pre-algebra plus Algebra I
with an introduction to geometry across those two years).

Bands now target:

| Band | Scope |
|---|---|
| K-2 (24) | Number sense deep enough to carry multiplication later — number bonds, skip counting, equal groups/arrays, money, halves and fourths — not counting and adding alone. |
| 3-5 (28) | What pre-algebra assumes is already finished — order of operations, factors/multiples/primes, all four decimal operations, dividing fractions, mixed numbers, angle measure, volume of a prism. |
| 6-8 (43) | Genuine Algebra I — multi-step, literal and both-sides equations; inequalities; systems; exponent laws; radicals; scientific notation; irrationals; polynomial arithmetic; factoring; quadratics by factoring; slope and slope-intercept form; Pythagorean theorem; transformations, similarity and surface area; scatter plots and line of best fit. |

**The extension is strictly additive.** No existing skill id, label, band, or
prerequisite tuple changed. `MasteryProfile` stores `encrypt_json({skill_id:
probability})`, so those ids are the only link to a family's accumulated history
and there is no migration path for an encrypted blob — renaming one would orphan
real data silently. `tests/diagnostic/test_prep_school_scope.py` pins all 42
original ids.

**`mastery.ensure_complete()` is what makes growing the map safe.** Every stored
vector predates the new ids. Nothing crashed on that, which is the danger:
`aggregate_for_parent`, `build_summary_view` and `kst.fringe` all iterate the
VECTOR rather than the map, so the new skills would simply have been invisible —
never rolled up, never offered as a next step, never probed — for exactly the
families who had used Bede longest. Both load paths now backfill against the
current map (band-aware on the write path, neutral 0.5 on the render path, which
has no grade to hand). Skills retired from the map are dropped rather than
lingering in a rollup.

### Upper-school scope (skill map 95 → 148, grades 9-12)

Owner ruling 2026-11-29: mastery measurement for grades 9-12 starts with
mathematics. A fourth band, `GradeBand.NINE_12` (`"9-12"`), adds 53 skills in
four course domains, every one built on the 6-8 band's Algebra I year:

| Domain | Skills | Scope |
|---|---|---|
| Geometry (high school) | 14 | Proof from definitions and postulates, parallel lines, triangle congruence and similarity, quadrilateral proofs, right-triangle trigonometry and special right triangles, circle angles and arcs, arc length and sector area, distance and midpoint, coordinate proof, the equation of a circle, volume of solids, how area and volume scale. |
| Algebra II | 22 | Domain and range, function transformations, piecewise and absolute-value functions, completing the square, the quadratic formula and discriminant, quadratic graphs, complex numbers, polynomial division, zeros and graphs, rational expressions and equations, rational exponents and radical equations, exponential functions, logarithms, exponential and logarithmic equations, sequences and series, nonlinear and three-variable systems, systems of inequalities. |
| Precalculus | 9 | Composition, inverse functions, rational-function graphs, radian measure, the unit circle, trigonometric graphs and identities, inverse trigonometric functions, the laws of sines and cosines. |
| Statistics & Probability (high school) | 8 | Standard deviation, the normal distribution and z-scores, study design and bias, sampling and margin of error, correlation and causation, conditional probability and independence, counting methods, expected value. |

Calculus is deliberately absent: it is a course a family chooses rather than one
every 12th grader takes, and every skill in a band is a row on every summary for
that band. The reviewed grades 9-12 lesson release
(`data/curriculum/upper-student/`) teaches more than the band measures (vectors,
parametric and polar equations, limits and derivatives in grade 12); the map
measures a subset of what is taught, never the reverse.

**Strictly additive, again.** No existing id, label, band, or prerequisite
changed, and the new ids use their own namespaces (`hsg.`, `alg2.`, `pc.`,
`hsp.`), so nothing can collide with an id already inside a stored vector.

**The band is reached through `band_for_grade`, never `grade_stage`.**
`grade_to_stage` files grades 9-12 under the `independent` stage, whose stored
value is `"6-8"`. Every caller that hands a band to the engine
(`_record_skill_evidence`'s three backends, `_diagnostic_context`,
`select_instruction`, the marked-quiz path in `services/practice/evidence.py`)
goes through `skill_map.band_for_grade(grade, grade_stage)`; reading the band
off `grade_stage` would measure a 10th grader against Algebra I with every unit
test still green. `tests/diagnostic/test_upper_school_math.py` asserts the band
at each call site.

**A K-8 vector does not carry the 9-12 band** (`mastery.vector_skill_ids`).
An above-band skill seeds below the 0.40 gap floor, so carrying 53 high-school
skills in a 3rd grader's vector would have put Algebra II at the top of that
child's "gaps to focus on" the day the map grew. `new_vector` and
`ensure_complete` therefore backfill the 9-12 band only for a 9-12 grade band;
the render path (no band) keeps high-school rows already stored and adds none. A
learner whose grade moves from 8 to 9 picks the band up on the next write. A
9-12 learner seeds the band at 0.5 and everything beneath at the flat
below-band prior (0.70).

**Convergence, measured** (`tests/diagnostic/test_convergence.py`, the same
DINA simulator, 40 students, 30 observations, seed 7). The K-8 cohorts give
exactly the same numbers as before the extension; the 9-12 band clears every bar the
other bands are held to:

| Band | Cohort | False-secure | Right where decided | Decided | Messy world false-secure / right |
|---|---|---|---|---|---|
| 6-8 | struggling | 2.71% | 90.9% | 38.3% | 3.97% / 85.0% |
| 9-12 | struggling | 1.84% | 93.7% | 38.1% | 3.02% / 88.7% |
| 9-12 | middle | 0.39% | 97.0% | 40.6% | 0.93% / 92.1% |
| 9-12 | advanced | 0.08% | 97.9% | 43.0% | 0.08% / 93.7% |

The 9-12 numbers look better than 6-8's partly because the simulator only draws
evidence for reachable skills and a 9-12 student has more of the map beneath
them at a solid prior; it measures the estimator, not whether real high-school
tutoring produces this evidence volume.

**Still K-8, and declining for 9-12:** the K-8 reading and spelling domains
(`literacy.py`'s `DOMAINS`, including marked reading and spelling quizzes;
9-12 reading has its own band and marked 9-12 reading quizzes record against
it, while 9-12 spelling is intentionally not assessed, §13.6), phonics, music,
language exposure, DIBELS, the yearN catalog plans, and the public demo's
diagnostic preview (opening the demo is the owner's call).
