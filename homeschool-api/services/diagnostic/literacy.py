"""
Reading & spelling mastery for grades 3-8 — the half of literacy Bede
could not see at all.

THE GAP THIS CLOSES. Before this module, literacy measurement stopped dead
at the end of 2nd grade. services/diagnostic/phonics.py covers decoding
(phonological awareness → letter sounds → CVC blending → blends and
digraphs → long vowel patterns → sight words) and is gated to
GradeStage.foundations in both the prompt and the recording code.
services/diagnostic/composition.py measures WRITING quality from narration
rubrics. Between them there was nothing at all for reading in grades 3-8 —
no fluency, no vocabulary, no morphology, no comprehension — and **no
spelling anywhere in the codebase at any grade**. A 5th grader could work
with Bede for a year and produce zero evidence about how they read.

DOMAINS IS A DEVELOPMENTAL SEQUENCE, NOT A CHECKLIST. Same choice
phonics.py made and for the same reason: reading has a real order, so
next_steps walks DOMAINS in that order rather than sorting by probability
the way composition.py and language_exposure.py do. Word-level work
(decoding longer words, spelling patterns, morphology) comes before
fluency, fluency before the comprehension strands, because a child who is
still sounding out `disappointment` has no attention left over for
inferring why a character said it.

The structure follows the Simple View of Reading and Scarborough's Reading
Rope — the international consensus model — with both strands represented:
word recognition (domains 1-5) and language comprehension (domains 6-10).
Spelling is explicit rather than assumed, across three of the ten domains,
because English is the reason it has to be.

WHY NOT SIMPLY COPY A HIGH-RANKING SYSTEM'S READING APPROACH. Finland is
the usual reference, and it is a poor template for English specifically —
not because its schools are weak, but because Finnish orthography is very
nearly transparent (close to one letter, one sound), so Finnish children
decode fluently within months and their curriculum can move to
comprehension almost immediately. English is deeply opaque: the same
letters say different things in `though`, `through`, `tough`, and meaning
is carried by morphology (`sign` → `signature`) that pronunciation
actively hides. A curriculum for English needs MORE explicit word study
than a Finnish one, not less — which is why morphology and spelling
patterns are load-bearing domains here rather than afterthoughts.

Worth recording plainly: Finland's own PISA reading score has fallen from
546 (2006) to 490 (2022), its lowest on record and the second-largest
decline in the OECD, though still above the OECD average of 476. Current
Finnish outcomes are not the benchmark to chase; the reading science is.

CALIBRATION_THRESHOLD matches phonics' 3 rather than mathematics' 5. Each
observation here is a genuine, deliberate check on one domain during
Language Arts or Living Books, not an incidental moment — so evidence is
scarcer per session than math's but individually more informative.

GRADES 9-12. High-school reading is measured against its own domains
(`UPPER_DOMAINS`, every id prefixed ``hs_`` so it can never collide with, or
be read as, a K-8 id; MasteryProfile stores the ids with no migration path,
so the K-8 ids are untouched). They come from what the reviewed 36-week
courses Bede teaches actually ask a student to do as a reader
(data/curriculum/upper-student/g9..g12-literature.json, -composition.json,
and -logic_rhetoric.json where it teaches argument): read closely and ground
a claim in the text, use a discipline's terms precisely, analyze how a work
is built, recognize its figures and rhetorical devices, judge an argument
someone else made, place a work in its purpose and context, read texts
against each other, and work across sources. Decoding, fluency and spelling
are K-8 domains and are not repeated.

**Only what the grade's courses teach is recorded.**
data/curriculum/upper-observational-scope.json's "literacy" section cites,
for every domain, the course weeks that teach it in each grade, and
`taught_domains()` reads it, the same source Science and Nature Study
record against. If that file cannot be read, a grade 9-12 learner records
nothing rather than everything.

**Reading, never writing.** A student's own essay (thesis, structure,
counterargument, revision) is Essay Studio's to record, on the composition
and argument rows; this engine records how the student reads. Composition
weeks that teach only writing are not cited, and the argument-analysis
domain is about an argument in the reading, never the student's own.

**Never what the student believes.** The courses read Homer, the Analects,
the Bhagavad-Gita, Dante, Milton and the founding documents. Evidence is
about how well a text was read, never whether the student agrees with its
moral or religious claims, and nothing here measures faith or character.

The band is read from the GRADE (`is_upper_school_grade`), never from
grade_stage, which files grades 9-12 under "6-8". A K-8 vector never
carries an ``hs_`` domain; a 9-12 vector holds the high-school domains its
grades have taught, and any K-8 values already stored from an earlier
grade are kept and never dropped. next_steps walks UPPER_DOMAINS in the
same developmental spirit as DOMAINS: reading the words accurately and in
their precise sense comes first, then how a single work is built and what
its figures do, then judging its argument and placing it in context, and
only then reading several works, and finally many sources, together.

KINDERGARTEN TO GRADE 2. Until this band existed, nothing recorded whether a
K-2 child understood a story read to them: phonics.py measures decoding (can
the child turn letters into sounds), and this module began at grade 3. A
young child's comprehension is LISTENING comprehension, so the K-2 band
(`EARLY_DOMAINS`, every id prefixed ``k2_`` so it never collides with, or is
read as, a K-8 or 9-12 id) is about a story heard, never one the child had to
decode. It is a band of this module rather than a new engine because it is
the same thing measured younger: the same Simple View of Reading, the same
blend, the same calibration and ledger, the same parent row. A separate
engine would have put two reading rows on a K-2 child's Progress page that a
parent would have to reconcile, and a second copy of the load/blend/store
code to drift. It shares nothing with phonics.py's six decoding domains, so
the two never write two pictures of the same skill.

The comprehension domains are the four things a young child can show about a
story in an ordinary lesson, in the order they build on each other:

1. ``k2_story_details`` (who, what and where): naming single facts the
   story gave. It asks the least: one fact at a time, held in mind.
2. ``k2_retelling_sequence`` (retelling in order): many facts, held and put
   in the order they happened. Narration, the centre of this pedagogy, is
   exactly this act at this age.
3. ``k2_story_vocabulary`` (words from the story): a word the story used
   that the child did not know, understood or used in their own words.
4. ``k2_story_connections`` (connecting a story): the story linked to
   something outside it (their own life, another story, the world) in a way
   that fits what the story said. It needs the first three.

Spelling has one domain, ``k2_spelling`` (spelling short words): whether each
sound in a short word got its letter or letters, in order. It is recorded from
kindergarten (owner requirement 2026-12-10: "an early spelling foundation is
key there as well for 5 yr olds"). At kindergarten the evidence is
sound-to-letter ENCODING, never conventional spelling: choosing the letter for
a sound heard, for the sound a pictured word starts or ends with, or for each
sound of a three-sound word in sound boxes (Sound Time's kindergarten spelling
step), and Bede's check-in noticing a child give a sound its letter. Nothing
is held against an invented spelling: a kindergartner's measure is only the
code-checked, tap-only tasks and the same plain observation as grades 1 and
2, never the messiness of early writing. One id for K, 1 and 2 on purpose:
the three grades' tasks are steps on one line (sound to letter, then sounds
to a word), so a child who moves up keeps one spelling row rather than two
for a parent to reconcile (decision 40(e)'s 2026-12-10 amendment). The
kindergarten letter-sound work that is READING stays the phonics record's.
Spelling is listed first, as the word strand comes first in the K-8 domains,
since a child still working out how to write ``ship`` is helped first there.

The band is read from the GRADE (``is_early_grade``), never from grade_stage,
which files an unrecognised grade under K-2. A K-2 vector holds only ``k2_``
ids. When a child moves up, the K-2 values are kept and the next band's
domains are added; the summary then shows the band the child is in now.

Never the child, their faith, or their enjoyment. Evidence is about what the
child understood of the story or how a word was spelled, never whether they
liked the story, agreed with it, how hard they tried, or anything about
their faith; ``FORBIDDEN_DOMAIN_SUBSTRINGS`` is checked against every K-2 id,
label and hint by test.
"""
from __future__ import annotations

from core.log_redaction import exc_text, learner_ref
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from services.diagnostic.mastery import _blend, calibration_weight_for, classify_level
from core.grades import EARLY_SPELLING_GRADES, is_early_grade, is_upper_school_grade

log = logging.getLogger(__name__)

MasteryVector = dict[str, float]

SUBJECT_AREA = "literacy"

# Same reasoning as phonics.CALIBRATION_THRESHOLD — see the module
# docstring. Also a placeholder pending real-session tuning, exactly like
# mastery.CALIBRATION_THRESHOLD's own documented "[to verify final N]".
CALIBRATION_THRESHOLD = 3

# Same outcome vocabulary and scores as every other diagnostic in this
# package, so a "partial" means the same thing to a parent everywhere.
_OUTCOME_SCORES: dict[str, float] = {
    "correct": 1.0,
    "partial": 0.65,
    "hint_dependent": 0.35,
    "incorrect": 0.0,
}

# Developmental order. next_steps walks this sequence — see the docstring.
DOMAINS: tuple[str, ...] = (
    # ── Word recognition (Scarborough's lower strand) ──────────────────
    "decoding_multisyllable",
    "spelling_patterns",
    "morphology",
    "spelling_homophones",
    "fluency",
    # ── Language comprehension (upper strand) ──────────────────────────
    "vocabulary",
    "literal_comprehension",
    "inference",
    "text_structure",
    "author_craft",
)

#: Grades 9-12, in developmental order (see the module docstring). Every id
#: is prefixed ``hs_`` and none is a K-8 id.
UPPER_DOMAINS: tuple[str, ...] = (
    "hs_close_reading",
    "hs_academic_vocabulary",
    "hs_literary_analysis",
    "hs_figurative_and_rhetorical_devices",
    "hs_argument_analysis",
    "hs_purpose_and_context",
    "hs_comparative_reading",
    "hs_research_and_synthesis",
)

#: Kindergarten to grade 2, in developmental order (see the module
#: docstring). Every id is prefixed ``k2_`` and none is a K-8 or 9-12 id.
EARLY_DOMAINS: tuple[str, ...] = (
    "k2_spelling",
    "k2_story_details",
    "k2_retelling_sequence",
    "k2_story_vocabulary",
    "k2_story_connections",
)

#: The K-2 spelling domain, recorded from kindergarten (grades K, 1 and 2).
EARLY_SPELLING_DOMAIN = "k2_spelling"

#: The K-2 listening-comprehension domains, recorded from kindergarten.
EARLY_COMPREHENSION_DOMAINS: tuple[str, ...] = tuple(
    d for d in EARLY_DOMAINS if d != EARLY_SPELLING_DOMAIN
)

#: Every domain the tool may name. Each grade accepts only its own. The K-8
#: ids come first, then 9-12, then K-2, so adding a band never reorders one
#: that came before it.
ALL_DOMAINS: tuple[str, ...] = DOMAINS + UPPER_DOMAINS + EARLY_DOMAINS

#: Words no K-2 domain id, label or hint may contain: the band records what
#: a child understood or spelled, never their enjoyment, effort, character
#: or faith.
FORBIDDEN_DOMAIN_SUBSTRINGS: tuple[str, ...] = (
    "enjoy", "liked", "favorite", "favourite", "love", "effort", "tries hard",
    "attitude", "behavio", "character trait", "faith", "prayer", "devotion",
    "spiritual", "piety", "obedien", "good child", "talent", "smart", "clever",
)

DOMAIN_LABELS: dict[str, str] = {
    "decoding_multisyllable": "Reading Longer Words",
    "spelling_patterns": "Spelling Patterns & Rules",
    "morphology": "Prefixes, Suffixes & Word Roots",
    "spelling_homophones": "Homophones & Tricky Spellings",
    "fluency": "Reading Smoothly & With Expression",
    "vocabulary": "Word Meanings",
    "literal_comprehension": "Retelling What the Text Said",
    "inference": "Reading Between the Lines",
    "text_structure": "How a Text Is Built",
    "author_craft": "The Author's Craft & Purpose",
    "hs_close_reading": "Close reading and textual evidence",
    "hs_academic_vocabulary": "Academic vocabulary and etymology",
    "hs_literary_analysis": "Literary analysis",
    "hs_figurative_and_rhetorical_devices": "Figurative language and rhetorical devices",
    "hs_argument_analysis": "Argument analysis",
    "hs_purpose_and_context": "Author's purpose and context",
    "hs_comparative_reading": "Comparative reading",
    "hs_research_and_synthesis": "Research and synthesis",
    "k2_spelling": "Spelling short words",
    "k2_story_details": "Who, what and where in a story",
    "k2_retelling_sequence": "Retelling a story in order",
    "k2_story_vocabulary": "Words from the story",
    "k2_story_connections": "Connecting a story to other things",
}

# Bede-facing description of what a genuine observation in each domain
# looks like, threaded into the prompt (ai_service.py's
# _literacy_checkin_note) so Bede recognizes real evidence in ordinary
# conversation instead of inventing a test.
DOMAIN_CHECKIN_HINTS: dict[str, str] = {
    "decoding_multisyllable":
        "the child reads a long unfamiliar word aloud — whether they break it into syllables or stall",
    "spelling_patterns":
        "a spelling comes up in their writing or copywork — whether the pattern (dropping the e, doubling, ie/ei) held",
    "morphology":
        "a word's parts are noticed — what `un-`, `-tion`, or a root like `port` does to the meaning",
    "spelling_homophones":
        "their/there, its/it's, to/too and similar pairs — whether the right one was chosen and why",
    "fluency":
        "the child reads a passage aloud — pace, accuracy, and whether the phrasing carries the sense",
    "vocabulary":
        "an unfamiliar word in the reading — whether they can work out or already hold its meaning",
    "literal_comprehension":
        "a narration or retelling — whether the actual events, order, and details are accurate",
    "inference":
        "something the text implies but never states — a character's motive, an unspoken cause",
    "text_structure":
        "how the piece is organized — story shape, sequence, compare/contrast, cause and effect",
    "author_craft":
        "why the author chose a word, an image, or an ending — tone, purpose, figurative language",
    "hs_close_reading":
        "a claim about the reading grounded in the exact words of a passage or quotation, kept to "
        "what the text actually says rather than what it was assumed to say",
    "hs_academic_vocabulary":
        "a term the reading or the course depends on used in its precise sense (a literary or "
        "rhetorical term, a key word an author defines, a meaning that shifts or is ambiguous), or "
        "a borrowed term worked out from its origin (nostos, katabasis, u-topia, exordium)",
    "hs_literary_analysis":
        "how a work is built: narrator and perspective, characters and their motives, structure, "
        "genre, and theme, argued from the work rather than summarized",
    "hs_figurative_and_rhetorical_devices":
        "what a figure or device does in the reading: imagery, symbol, irony, paradox, allusion, "
        "satire, diction, and the appeals to the speaker's credibility, emotion and reason",
    "hs_argument_analysis":
        "an argument in the reading taken apart and judged: its claim, premises, evidence and "
        "assumptions, its validity, and any fallacy (never the student's own essay, which Essay "
        "Studio records)",
    "hs_purpose_and_context":
        "why a work was written, for whom, and in what historical or cultural setting, without "
        "reading the present back into the past",
    "hs_comparative_reading":
        "two or more works read against each other, naming real likenesses and differences "
        "without flattening either",
    "hs_research_and_synthesis":
        "sources found, judged for credibility and purpose, and drawn together into one picture "
        "of what several voices say",
    "k2_spelling":
        "the child gives a sound its letter or spells a short word aloud or on the writing pad "
        "(`hat`, `ship`, `frog`): whether each sound got its letter or letters, in order. For a "
        "kindergartner this is only a sound and its letter, never a conventional spelling. Help warmly, "
        "and never let a correction stop the child's telling",
    "k2_story_details":
        "after a story was read aloud, the child names who was in it, what happened, or where it "
        "happened, and gets it right",
    "k2_retelling_sequence":
        "the child tells the story back and the events come in the order they happened: beginning, "
        "middle and end",
    "k2_story_vocabulary":
        "a word from the story the child did not know before, understood from the story or used in "
        "their own words",
    "k2_story_connections":
        "the child links the story to something outside it (their own day, another story, something "
        "in the world) and the link fits what the story said",
}


def taught_domains(grade: Optional[str]) -> Optional[frozenset[str]]:
    """The high-school domains a grade 9-12 learner's courses teach, read
    from data/curriculum/upper-observational-scope.json
    (catalog_service.get_upper_school_scope), failing closed: an unreadable
    scope answers the empty set, never None. None for any other grade,
    whose K-8 domains are all open, exactly as before grades 9-12 were
    measured."""
    if not is_upper_school_grade(grade):
        return None
    from services.catalog_service import get_upper_school_scope

    return frozenset(get_upper_school_scope(SUBJECT_AREA, grade) or ())


def early_domains(grade: Optional[str]) -> tuple[str, ...]:
    """The K-2 domains a kindergarten-to-grade-2 learner records, in order:
    spelling (sounds to letters at kindergarten, short words from grade 1)
    and the four comprehension domains. Empty for any other grade. Only Bede's model-judged
    lesson check-in is switched by NEW_EVIDENCE_ENGINES_ENABLED
    (ai_service._literacy_band_open); code-checked spelling and a teacher's
    marks record either way."""
    if not is_early_grade(grade):
        return ()
    spelling = (grade or "").strip().upper() in EARLY_SPELLING_GRADES
    return tuple(d for d in EARLY_DOMAINS if spelling or d != EARLY_SPELLING_DOMAIN)


def recordable_domains(grade: Optional[str]) -> tuple[str, ...]:
    """The domains evidence may be recorded for at this grade, in order:
    a K-2 grade's own K-2 domains, a 9-12 grade's taught high-school
    domains, and every K-8 domain for any other grade (or none). The
    check-in note lists exactly these and the recorder accepts exactly
    these."""
    if is_early_grade(grade):
        return early_domains(grade)
    taught = taught_domains(grade)
    if taught is None:
        return DOMAINS
    return tuple(d for d in UPPER_DOMAINS if d in taught)


def is_taught(grade: Optional[str], domain: str) -> bool:
    """Whether evidence for `domain` may be recorded for a learner in
    `grade`. A domain from the other band is never open."""
    return domain in recordable_domains(grade)


def new_vector(grade: Optional[str] = None) -> MasteryVector:
    """Cold start: flat 0.5. No prior data exists to justify weighting
    toward any one domain — that would presume something about a child
    before observing anything. K-8 (or no grade): all ten K-8 domains,
    exactly as before grades 9-12 were measured. Grades 9-12: the
    high-school domains that grade's courses teach, never a K-8 domain.
    K-2: that grade's own K-2 domains, never a K-8 or 9-12 domain."""
    if is_upper_school_grade(grade) or is_early_grade(grade):
        return {domain: 0.5 for domain in recordable_domains(grade)}
    return {domain: 0.5 for domain in DOMAINS}


def _restored(stored: dict) -> MasteryVector:
    """A stored vector made current. A K-8 vector is backfilled against the
    current K-8 domain list, same reasoning as mastery.ensure_complete: a
    vector stored before a domain was added would otherwise never report or
    offer it. A vector holding any high-school domain keeps exactly what it
    holds (its K-8 values from an earlier grade included). Ids from neither
    list are dropped either way. A vector holding K-2 domains keeps them;
    if it also holds K-8 values (a child who has moved up), the K-8 domains
    are backfilled as for any K-8 vector."""
    if any(d in stored for d in UPPER_DOMAINS):
        return {d: p for d, p in stored.items() if d in ALL_DOMAINS}
    if any(d in stored for d in EARLY_DOMAINS):
        kept = {d: p for d, p in stored.items() if d in ALL_DOMAINS}
        if any(d in stored for d in DOMAINS):
            for domain in DOMAINS:
                kept.setdefault(domain, 0.5)
        return kept
    vector = new_vector()
    for domain_id, probability in stored.items():
        if domain_id in vector:
            vector[domain_id] = probability
    return vector


@dataclass
class LiteracyUpdate:
    domain: str
    prior: float
    posterior: float
    observed_at: str


def apply_evidence(
    vector: MasteryVector,
    domain: str,
    outcome: str,
    calibration_weight: float = 1.0,
    allowed: tuple[str, ...] = DOMAINS,
) -> tuple[MasteryVector, list[LiteracyUpdate]]:
    """
    One check-in's evidence for exactly one domain — mirrors
    phonics.apply_evidence's single-domain-per-call shape. Same blend
    formula as every other diagnostic here: prior + weight*(observed -
    prior), clamped to [0,1]. An unrecognized domain or outcome, or one
    outside `allowed` (the K-8 domains unless the caller passes a 9-12
    grade's), is a true no-op, never a raise — hallucinated model output
    must not break a child's turn, nor give a K-8 vector a high-school
    domain.
    """
    if domain not in allowed or outcome not in _OUTCOME_SCORES:
        return dict(vector), []

    observed = _OUTCOME_SCORES[outcome]
    prior = vector.get(domain, 0.5)
    blended = _blend(prior, observed, calibration_weight)

    updated = dict(vector)
    updated[domain] = blended
    return updated, [LiteracyUpdate(
        domain=domain, prior=prior, posterior=blended,
        observed_at=datetime.now(timezone.utc).isoformat(),
    )]


def build_summary_view(
    vector: MasteryVector,
    student_name: str,
    evidence_count: int,
    updated_at: str,
) -> dict:
    """
    MasteryProfileSummary-shaped dict — same contract as the sibling
    modules'. next_steps walks DOMAINS in developmental order (phonics'
    approach) rather than sorting by probability: the earliest unsecured
    domain is the honest next thing to work on, because the later ones
    depend on it. A child weak in decoding is not helped by being pointed
    at author's craft, however low that number happens to be.
    """
    if any(d in vector for d in UPPER_DOMAINS):
        # A learner measured in grades 9-12 sees the high-school domains
        # their vector holds, in the same developmental order; any other
        # vector renders exactly as it did before 9-12 were measured.
        shown = tuple(d for d in UPPER_DOMAINS if d in vector)
    elif any(d in vector for d in EARLY_DOMAINS) and not any(d in vector for d in DOMAINS):
        # A K-2 learner sees the K-2 domains their vector holds (spelling
        # from kindergarten), in developmental order. Once K-8 values exist
        # the child has moved up, and the K-8 rows are shown as before.
        shown = tuple(d for d in EARLY_DOMAINS if d in vector)
    else:
        shown = DOMAINS
    domains = []
    gaps = []
    for domain in shown:
        probability = vector.get(domain, 0.5)
        level = classify_level(probability)
        label = DOMAIN_LABELS[domain]
        skill_view = {
            "skill_id": f"literacy.{domain}",
            "label": label,
            "domain": label,
            "grade_band": (
                "9-12" if domain in UPPER_DOMAINS else "K-2" if domain in EARLY_DOMAINS else ""
            ),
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

    next_steps = [
        d["skills"][0] for d in domains if d["skills"][0]["level"] != "secure"
    ][:3]

    return {
        "student_name": student_name,
        "subject_area": SUBJECT_AREA,
        "evidence_count": evidence_count,
        "calibration": evidence_count < CALIBRATION_THRESHOLD,
        "domains": domains,
        "gaps": gaps,
        "next_steps": next_steps,
        "updated_at": updated_at,
    }


async def process_evidence(
    db, student_name: str, domain: str, outcome: str, weight: float = 1.0,
    grade: Optional[str] = None,
    skip_calibration_boost: bool = False,
    count_toward_calibration: bool = True,
) -> Optional[MasteryVector]:
    """
    K-2 grades accept only that grade's K-2 domains (spelling from kindergarten),
    and a K-2 write adds them to whatever is stored, keeping every value.

    `skip_calibration_boost` and `count_toward_calibration` mean exactly what
    they mean in phonics.process_evidence, and only K-2 practice (Sound
    Time's spelling step, routers/k2_practice.py) passes them: a practice
    answer moves the estimate by its weight alone and does not count toward
    calibration. Every other caller passes nothing and behaves as before.

    `grade` picks the band. Omitted or K-8, only the K-8 domains are
    accepted, exactly as before grades 9-12 were measured. Grades 9-12
    accept only the high-school domains that grade's courses teach, and a
    9-12 write adds those domains to a vector stored at an earlier grade,
    keeping every value already there.

    `weight` (0 < weight <= 1) scales how far this one observation moves the
    estimate. A live check-in is 1.0; evidence Bede did not watch being
    produced, such as a teacher's mark on a paper quiz, passes less
    (services/practice/evidence.py). Anything outside that range is refused
    rather than clamped, since a malformed weight must not become a
    full-strength observation.

    Persistence-backed entry point — mirrors phonics.process_evidence and
    language_exposure.process_evidence's load/update/store shape exactly,
    against MasteryProfile(subject_area="literacy"). Called from
    ai_service.py's _record_literacy_evidence. Best-effort: every exception
    is caught and logged, never raised, so a diagnostic hiccup never breaks
    the child's tutoring turn.
    """
    from sqlalchemy import select

    from core.database import MasteryProfile
    from core import student_keys
    from core.encryption import decrypt_json, encrypt_json, student_aad

    allowed = recordable_domains(grade)
    row = None
    vector_is_cold_start = False

    try:
        result = await db.execute(
            select(MasteryProfile).where(
                MasteryProfile.student_name == student_name,
                MasteryProfile.subject_area == SUBJECT_AREA,
            )
        )
        row = result.scalar_one_or_none()
        if row is None:
            vector = new_vector(grade)
            vector_is_cold_start = True
        else:
            stored = decrypt_json(
                row.profile_enc,
                student_aad("mastery_profiles", "profile_enc", student_name, SUBJECT_AREA),
                await student_keys.get_existing(db, student_name),
            )
            vector = _restored(stored)
            # A learner who has moved into a new band keeps every value
            # already stored and gains this band's domains (a no-op for a
            # K-8 vector, which _restored already completes).
            for d in allowed:
                vector.setdefault(d, 0.5)
    except Exception as exc:
        log.warning("Literacy mastery load failed for %s, treating as cold-start: %s", learner_ref(student_name), exc_text(exc, student_name))
        vector = new_vector(grade)
        vector_is_cold_start = True

    if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not 0.0 < weight <= 1.0:
        await db.rollback()
        return None
    evidence_count_before = 0 if vector_is_cold_start else row.evidence_count
    updated_vector, updates = apply_evidence(
        vector, domain, outcome,
        calibration_weight=weight * (
            1.0 if skip_calibration_boost
            else calibration_weight_for(evidence_count_before, CALIBRATION_THRESHOLD)
        ),
        allowed=allowed,
    )

    if not updates:
        await db.rollback()
        return None

    try:
        profile_enc = encrypt_json(
            updated_vector,
            student_aad("mastery_profiles", "profile_enc", student_name, SUBJECT_AREA),
            await student_keys.get_or_create(db, student_name),
        )
        if row is None:
            db.add(MasteryProfile(
                student_name=student_name,
                subject_area=SUBJECT_AREA,
                evidence_count=1 if count_toward_calibration else 0,
                profile_enc=profile_enc,
            ))
        else:
            row.profile_enc = profile_enc
            if count_toward_calibration:
                row.evidence_count += 1
        await db.commit()
    except Exception as exc:
        await db.rollback()
        log.warning("Literacy mastery persist failed for %s: %s", learner_ref(student_name), exc_text(exc, student_name))
        return None

    return updated_vector


async def get_literacy_summary(db, student_name: str) -> Optional[dict]:
    """Render-only parent summary — same defensive load/None-on-missing
    contract as the sibling get_*_summary functions."""
    from sqlalchemy import select

    from core.database import MasteryProfile
    from core import student_keys
    from core.encryption import decrypt_json, student_aad

    try:
        result = await db.execute(
            select(MasteryProfile).where(
                MasteryProfile.student_name == student_name,
                MasteryProfile.subject_area == SUBJECT_AREA,
            )
        )
        row = result.scalar_one_or_none()
        if row is None:
            return None
        stored = decrypt_json(
            row.profile_enc,
            student_aad("mastery_profiles", "profile_enc", student_name, SUBJECT_AREA),
            await student_keys.get_existing(db, student_name),
        )
        vector = _restored(stored)
    except Exception as exc:
        log.warning("Literacy mastery summary load failed for %s: %s", learner_ref(student_name), exc_text(exc, student_name))
        return None

    view = build_summary_view(
        vector, student_name, row.evidence_count,
        row.updated_at.replace(microsecond=0).isoformat(),
    )
    if any(d["skills"][0]["skill_id"].split(".", 1)[1] in EARLY_DOMAINS for d in view["domains"]):
        # Sound Time's spelling answers move a K-2 picture but are not Bede's
        # check-ins and do not count toward calibration, the same rule as
        # phonics practice; reported so a "still getting to know" line never
        # reads as though nothing had been recorded.
        from services.diagnostic.activity import count_from_source
        view["practice_answers"] = await count_from_source(db, student_name, SUBJECT_AREA, "practice_round")
    return view
