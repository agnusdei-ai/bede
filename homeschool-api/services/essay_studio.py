"""Essay Studio: the rules that do not depend on HTTP (docs/ESSAY_STUDIO.md).

Built on classical writing practice: three exercises from the progymnasmata
(narrative, refutation, thesis), a model read first, the opposing view stated
fairly before it is answered, and coaching whose emphasis moves from clarity
and form to reasoning and evidence to audience.

What is code here rather than prompt, and why:

- **Eligibility and stage.** Grades 6-12 only. Whether a student is in the
  logic or the rhetoric stage comes from their saved grade and the
  per-student `essay_rhetoric_from_grade` setting, never from a request, and
  decides which exercises they may start.
- **Criteria** are a closed list, tiered, and limited by exercise and stage.
  Coaching may only name one of them, so the model cannot invent a grade, a
  level or a ranking.
- **Counts** (words, paragraphs, sentences) are worked out here.
- **The reflect questions** are written here, not by a model.
- **Authorship.** `clean_coaching` is the gate between the model's reply and
  the student: one note and one question, each length-capped, the question
  ending in a question mark, and anything quoting words that are not in the
  student's own draft dropped, since that is the shape of a sentence written
  FOR them or an invented quotation. Nothing here can change the draft; the
  draft only changes through the student's own saves.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Optional

from models.schemas import GradeStage, SessionConfig, Subject, grade_to_stage

MAX_TEXT_CHARS = 20_000
MAX_PROMPT_CHARS = 300
MAX_FIELD_CHARS = 1_200
MAX_PLAN_POINTS = 6
MAX_COACHING_PER_DAY = 12
MAX_NOTE_CHARS = 240
DEFAULT_RHETORIC_FROM_GRADE = 9

ESSAY_SUBJECTS = (Subject.language_arts, Subject.living_books)

#: The card's prefix, the same in every locale, so the once-a-session scan of
#: the conversation keys on it rather than on translated words.
CARD_PREFIX = "\U0001F4DD "  # memo

STAGES = ("task", "model", "position", "plan", "draft", "examine", "revise", "reflect")
#: The progymnasmata of grades 6 and up, in order.
EXERCISES = ("narrative", "refutation", "thesis")
#: Grades 3-5, creative composition, in ladder order. Each starts by reading
#: a model; the fable also asks the student to tell the model back first.
#: Narration itself stays in the ordinary lessons and is not an exercise here.
GRAMMAR_EXERCISES = ("fable", "narrative", "description")
#: Every exercise, in the order a student meets them.
ALL_EXERCISES = ("fable", "narrative", "description", "refutation", "thesis")
#: Exercises answering another view; only these have the opposing-view step.
DIALECTIC_EXERCISES = frozenset({"refutation", "thesis"})
#: Exercises offered by stage. Grades 6-12 are unchanged from phase 1 (all of
#: a stage's exercises stay offered); the ladder below suggests where to work.
STAGE_EXERCISES = {
    "grammar": GRAMMAR_EXERCISES,
    "logic": ("narrative", "refutation"),
    "rhetoric": ("narrative", "refutation", "thesis"),
}
#: The placement ladder (owner decision 13): one ordered list of rungs, no
#: prerequisite graph. The grade sets only the starting rung.
LADDER: tuple[tuple[str, str], ...] = (
    ("grammar", "fable"), ("grammar", "narrative"), ("grammar", "description"),
    ("logic", "narrative"), ("logic", "refutation"),
    ("rhetoric", "refutation"), ("rhetoric", "thesis"),
)
LADDER_START = {"grammar": 0, "logic": 3, "rhetoric": 5}

_GRAMMAR_LABELS = {
    "fable": ("Write your own fable (fable)", "Escribe tu propia fábula (fábula)"),
    "narrative": ("Write a story (narrative)", "Escribe un cuento (relato)"),
    "description": ("Describe something (description)", "Describe algo (descripción)"),
}

_EXERCISE_LABELS = {
    # Plain words first: a student picks what they will do, and the
    # exercise's classical name follows in brackets for those who know it.
    "narrative": ("Tell what happened (narrative)", "Cuenta lo que pasó (narración)"),
    "refutation": ("Show why a story or claim doesn't hold up (refutation)",
                   "Muestra por qué una historia o afirmación no se sostiene (refutación)"),
    "thesis": ("Answer a big question (thesis)", "Responde una gran pregunta (tesis)"),
}

#: (id, tier, English, Spanish). The first five are the composition
#: dimensions in services/diagnostic/composition.py, reused by name only.
CRITERIA: tuple[tuple[str, str, str, str], ...] = (
    ("sequence", "form", "The order of your ideas", "El orden de tus ideas"),
    ("language_quality", "form", "Your own voice", "Tu propia voz"),
    ("completeness", "reasoning", "The main ideas", "Las ideas principales"),
    ("detail", "reasoning", "Evidence", "La evidencia"),
    ("synthesis", "reasoning", "Tying it together", "Cómo se une todo"),
    ("position", "reasoning", "What you're arguing", "Lo que defiendes"),
    ("opposing_view", "reasoning", "The other side", "La otra postura"),
    ("audience", "audience", "Your reader", "Tu lector"),
)
#: Grades 3-5: the form tier only (owner decision 32), in plainer words.
GRAMMAR_CRITERIA: tuple[tuple[str, str, str], ...] = (
    ("sequence", "The order of what happens", "El orden de lo que pasa"),
    ("completeness", "A beginning, a middle and an end", "Un principio, una mitad y un final"),
    ("detail", "Details", "Los detalles"),
    ("language_quality", "Your own words", "Tus propias palabras"),
)
#: The existing composition domains, and the argument domains kept in their
#: own "argument" row (owner decision 23) so the composition vector keeps its
#: meaning.
COMPOSITION_DOMAINS = ("completeness", "sequence", "detail", "language_quality", "synthesis")
ARGUMENT_DOMAINS = ("position", "opposing_view", "audience")
_DIALECTIC_ONLY = frozenset({"position", "opposing_view"})
_AUDIENCE_STAGES = frozenset({"examine", "revise"})

_REFLECT = {
    "en": (
        "If the author of your source read your essay, would they say you described their work fairly?",
        "Did every fact and quotation come from your source, and is each quotation copied exactly?",
    ),
    "es": (
        "Si el autor de tu fuente leyera tu ensayo, ¿diría que describiste bien su obra?",
        "¿Cada dato y cada cita vienen de tu fuente, y copiaste cada cita tal como está?",
    ),
}
#: Grades 3-5 "Read it again": read it aloud first, then two or three short
#: questions. Written here, never by a model. The student reads aloud
#: themselves; Bede plays no audio here (owner decision 28).
READ_ALOUD = {
    "en": "Read your writing out loud, slowly, from the start.",
    "es": "Lee en voz alta lo que escribiste, despacio, desde el principio.",
}
_GRAMMAR_CHECKS = {
    "en": {
        "fable": ("Does your fable have a beginning, a middle and an end?", "Is every sentence in your own words?",
                  "What lesson does your fable teach?"),
        "narrative": ("Does your story have a beginning, a middle and an end?",
                      "Is every sentence in your own words?", "Did you put things in the order they happen?"),
        "description": ("Can a reader picture what you describe?", "Is every sentence in your own words?"),
    },
    "es": {
        "fable": ("¿Tu fábula tiene principio, mitad y final?", "¿Cada oración está en tus propias palabras?",
                  "¿Qué enseña tu fábula?"),
        "narrative": ("¿Tu cuento tiene principio, mitad y final?", "¿Cada oración está en tus propias palabras?",
                      "¿Pusiste las cosas en el orden en que pasan?"),
        "description": ("¿Puede un lector imaginar lo que describes?", "¿Cada oración está en tus propias palabras?"),
    },
}
#: The optional reflection after a story (owner decision 5). Never required,
#: and never a request for names, places or family details.
OPTIONAL_FOLLOW_UP = {
    "narrative": {
        "en": "If you like: how will doing something different change how you feel?",
        "es": "Si quieres: ¿cómo cambiará lo que sientes si haces algo diferente?",
    },
}

#: The fable's first step: tell the model back before inventing your own.
TELL_BACK = {
    "en": "Tell the fable you read back in your own words.",
    "es": "Cuenta con tus propias palabras la fábula que leíste.",
}

#: Fixed structure prompts and starting ideas, authored here and the same for
#: every student doing that exercise (owner decision 17). A model never
#: writes them. Shown with more support, hidden when working independently.
STRUCTURE_LABELS = {
    "en": {
        "fable": ("Who is in your fable?", "Where are they?", "What happens first?", "What happens next?",
                  "How does it end?", "What lesson does it teach?"),
        "narrative": ("Who?", "Where?", "When?", "What happens first?", "What happens next?", "How does it end?"),
        "description": ("What will you describe?", "What does it look like?", "What does it sound or feel like?",
                        "What do you notice last?"),
        "refutation": ("What does the story or claim say?", "Is it clear?", "Is it likely?", "Is it possible?",
                       "Does it fit together?", "Is it fitting?", "Is it any use?"),
        "thesis": ("What is the question?", "What do you think, and why?", "What would the other side say?",
                   "How do you answer them?", "What should a reader take away?"),
    },
    "es": {
        "fable": ("¿Quién está en tu fábula?", "¿Dónde están?", "¿Qué pasa primero?", "¿Qué pasa después?",
                  "¿Cómo termina?", "¿Qué enseña?"),
        "narrative": ("¿Quién?", "¿Dónde?", "¿Cuándo?", "¿Qué pasa primero?", "¿Qué pasa después?",
                      "¿Cómo termina?"),
        "description": ("¿Qué vas a describir?", "¿Cómo se ve?", "¿Cómo suena o cómo se siente?",
                        "¿Qué notas al final?"),
        "refutation": ("¿Qué dice la historia o la afirmación?", "¿Es clara?", "¿Es probable?", "¿Es posible?",
                       "¿Tiene sentido de principio a fin?", "¿Es apropiada?", "¿Sirve de algo?"),
        "thesis": ("¿Cuál es la pregunta?", "¿Qué piensas y por qué?", "¿Qué diría la otra postura?",
                   "¿Cómo le respondes?", "¿Qué debe llevarse el lector?"),
    },
}
#: Starting ideas for a story or fable: kinds of idea to choose from, never a
#: plot, a character or a setting. Authored here.
STARTING_IDEAS = {
    "en": {
        "fable": ("An animal who wants something it can't have", "Two animals who must work together",
                  "Someone who learns a lesson the hard way"),
        "narrative": ("A time something went wrong and was put right", "A surprise", "Someone who tries something new"),
        "description": ("Something in your room", "A plant or an animal outside", "Weather you have seen"),
    },
    "es": {
        "fable": ("Un animal que quiere algo que no puede tener", "Dos animales que tienen que trabajar juntos",
                  "Alguien que aprende una lección por las malas"),
        "narrative": ("Una vez que algo salió mal y se arregló", "Una sorpresa", "Alguien que prueba algo nuevo"),
        "description": ("Algo en tu cuarto", "Una planta o un animal afuera", "Un tiempo que hayas visto"),
    },
}

_REFLECT_DIALECTIC = {
    "en": "Would someone on the other side agree that you put their case fairly before you answered it?",
    "es": "¿Alguien de la otra postura diría que presentaste bien sus razones antes de responderlas?",
}


# ── Eligibility and stage ────────────────────────────────────────────────────

def _grade_number(grade: Optional[str]) -> Optional[int]:
    try:
        return int(str(grade).strip())
    except (TypeError, ValueError):
        return None


def stage_band(config: SessionConfig) -> Optional[str]:
    """"logic" or "rhetoric" for grades 6-12, None otherwise."""
    number = _grade_number(config.grade)
    if number is None or grade_to_stage(str(number)) != GradeStage.independent:
        return None
    start = config.essay_rhetoric_from_grade or DEFAULT_RHETORIC_FROM_GRADE
    return "rhetoric" if number >= start else "logic"


def exercises_for(config: SessionConfig) -> tuple[str, ...]:
    band = stage_band(config)
    return STAGE_EXERCISES[band] if band else ()


def is_grammar_grade(config: SessionConfig) -> bool:
    number = _grade_number(config.grade)
    return number is not None and 3 <= number <= 5


def band_for(config: SessionConfig) -> Optional[str]:
    """"grammar", "logic" or "rhetoric", or None when Essay Studio does not
    serve this student. Grades 3-5 are the grammar stage only once the parent
    has confirmed the student is ready to write (`essay_ready_to_write`, the
    readiness gate, owner decision 16); until then they keep to narration in
    the ordinary lessons. Grades 6-12 follow `stage_band`. Read from the
    saved config, never a request."""
    band = stage_band(config)
    if band:
        return band
    if is_grammar_grade(config) and getattr(config, "essay_ready_to_write", False):
        return "grammar"
    return None


def exercise_label(exercise: str, locale: str = "en", band: Optional[str] = None) -> str:
    i = 1 if locale == "es" else 0
    if exercise in _GRAMMAR_LABELS and (band == "grammar" or exercise not in _EXERCISE_LABELS):
        return _GRAMMAR_LABELS[exercise][i]
    return _EXERCISE_LABELS[exercise][i]


def uses_opposing_view(exercise: str) -> bool:
    return exercise in DIALECTIC_EXERCISES


def criteria_for(exercise: str, stage: Optional[str] = None, locale: str = "en",
                 band: Optional[str] = None) -> list[dict]:
    """The criteria coaching may name for this exercise, at this stage when
    one is given: no argument criteria for narrative, audience only once the
    student is examining or revising, and in the grammar stage the form tier
    only (sequence, completeness, detail, language quality)."""
    if band == "grammar" or exercise in ("fable", "description"):
        return [{"id": cid, "tier": "form", "label": es if locale == "es" else en}
                for cid, en, es in GRAMMAR_CRITERIA]
    out = []
    for cid, tier, en, es in CRITERIA:
        if cid in _DIALECTIC_ONLY and not uses_opposing_view(exercise):
            continue
        if tier == "audience" and stage is not None and stage not in _AUDIENCE_STAGES:
            continue
        out.append({"id": cid, "tier": tier, "label": es if locale == "es" else en})
    return out


def reflect_questions(exercise: str, locale: str = "en", band: Optional[str] = None) -> list[str]:
    lang = "es" if locale == "es" else "en"
    if band == "grammar" or exercise in ("fable", "description"):
        return list(_GRAMMAR_CHECKS[lang][exercise])
    questions = list(_REFLECT[lang])
    if uses_opposing_view(exercise):
        questions.insert(1, _REFLECT_DIALECTIC[lang])
    return questions


# ── Placement and support ────────────────────────────────────────────────────
#
# Both are driven ONLY by approved evidence: proposals a parent accepted or
# edited (see `decided` below). Nothing a model proposed, and nothing about a
# draft that was never approved, moves either one. No score is stored; the
# rules run over the decisions each time. The student never sees a level,
# a rung or a label.

SUPPORT_LEVELS = ("modeled", "guided", "independent")
DEFAULT_SUPPORT = {"grammar": "modeled", "logic": "guided", "rhetoric": "independent"}
MAX_SUPPORT_SHIFT = 2
#: Approved pieces on different days needed before a rung is secure.
SECURE_DAYS = 2


def _approved(decisions: list[dict]) -> list[dict]:
    """Accepted or edited decisions, oldest first. Each is
    `{band, exercise, secure, support, day}` with `day` the ISO date."""
    out = [d for d in decisions if d.get("status") in ("approved", "edited")]
    return sorted(out, key=lambda d: (d.get("decided_at") or "", d.get("day") or ""))


def rung_secure(rung: tuple[str, str], decisions: list[dict]) -> bool:
    """Secure: the approver confirmed it secure on two different days."""
    days = {d.get("day") for d in _approved(decisions)
            if (d.get("band"), d.get("exercise")) == rung and d.get("secure")}
    return len(days) >= SECURE_DAYS


def _struggling(rung: tuple[str, str], decisions: list[dict]) -> bool:
    """The two most recent approved decisions at this rung both say not secure."""
    at = [d for d in _approved(decisions) if (d.get("band"), d.get("exercise")) == rung]
    return len(at) >= 2 and not at[-1].get("secure") and not at[-2].get("secure")


def placement(band: str, decisions: list[dict], override: Optional[int] = None) -> int:
    """The ladder index to work at. The grade sets the starting rung; a rung
    approved secure on two days advances; two approved not-secure pieces in
    a row step down one rung at a time, stopping at the upper rung of two
    consecutive secure rungs. A parent's override (a ladder index) always
    wins."""
    if override is not None and 0 <= override < len(LADDER):
        return override
    i = LADDER_START[band]
    last = len(LADDER) - 1
    while i < last and rung_secure(LADDER[i], decisions):
        i += 1
    # Descent stops above two consecutive secure rungs (owner decision 13):
    # the floor is the upper rung of the highest such pair below.
    floor = 0
    for k in range(i):
        if rung_secure(LADDER[k], decisions) and rung_secure(LADDER[k + 1], decisions):
            floor = k + 1
    while i > floor and _struggling(LADDER[i], decisions):
        i -= 1
    return i


def offered_exercises(band: str, index: int) -> tuple[tuple[str, str], ...]:
    """(band, exercise) pairs a student may start. Grades 3-5 climb the
    ladder: every grammar rung up to the current one. Grades 6-12 keep every
    exercise of their stage (phase 1, unchanged) plus any lower rung the
    student has been placed at."""
    if band == "grammar":
        return tuple(LADDER[: max(0, min(index, 2)) + 1])
    pairs = [(band, e) for e in STAGE_EXERCISES[band]]
    if index < LADDER_START[band]:
        placed = LADDER[index]
        pairs = [placed] + [p for p in pairs if p[1] != placed[1]]
    return tuple(pairs)


def support_level(band: str, decisions: list[dict], override: Optional[str] = None) -> str:
    """The parent's override where set; otherwise the support level on the
    most recent approved decision; otherwise the band's default."""
    if override in SUPPORT_LEVELS:
        return override
    approved = [d for d in _approved(decisions) if d.get("support") in SUPPORT_LEVELS]
    return approved[-1]["support"] if approved else DEFAULT_SUPPORT[band]


def shifted(support: str, shift: int) -> str:
    """The student's own "More help" (negative) and "Try it myself"
    (positive), applied to one essay."""
    i = SUPPORT_LEVELS.index(support) + max(-MAX_SUPPORT_SHIFT, min(MAX_SUPPORT_SHIFT, int(shift or 0)))
    return SUPPORT_LEVELS[max(0, min(len(SUPPORT_LEVELS) - 1, i))]


def structure_labels(exercise: str, support: str, locale: str = "en") -> list[str]:
    """The fixed structure prompts for this exercise, shown with more support
    and hidden when the student works independently."""
    if support == "independent":
        return []
    return list(STRUCTURE_LABELS["es" if locale == "es" else "en"][exercise])


def starting_ideas(exercise: str, support: str, locale: str = "en") -> list[str]:
    if support == "independent":
        return []
    return list(STARTING_IDEAS["es" if locale == "es" else "en"].get(exercise, ()))


# ── The proposal (owner decisions 19-26) ─────────────────────────────────────
#
# When a student finishes, Bede reads the draft in its natural parts and
# proposes one rating per domain, whether the exercise looks secure, and a
# support level. It is PENDING until a parent accepts, edits or rejects it;
# it never approves itself and never expires into approval. Only the domain
# ratings of an accepted or edited proposal reach mastery.

#: Ratings are words, never numbers, wherever a person sees them (owner
#: decision 21): in the reading, the decision, the export and the screen.
RATING_WORDS = ("not_yet", "developing", "secure")
#: The only place a rating becomes a number: the existing composition update
#: takes 1-5 (observed = (r - 1) / 4). "Secure" means the stage's expectation
#: is met. Product default, owner ruling pending.
#: Owner refinement R2 (2026-11-29). "Secure" is 4.5, not 4. The existing
#: update normalises a 1-5 score as (score-1)/4, so 4 is 0.75, below the 0.80
#: "secure" cutoff: a run of approved "Secure" pieces settled there and read as
#: "developing". 4.5 is 0.875.
RATING_SCORE = {"not_yet": 2, "developing": 3, "secure": 4.5}


def rating_scores(ratings: dict) -> dict:
    """Words to the numbers the existing mastery update reads. Called only on
    the way into that update; never stored or shown."""
    return {d: RATING_SCORE[w] for d, w in ratings.items() if w in RATING_SCORE}


NARRATIVE_PARTS = ("beginning", "middle", "end")
ARGUMENT_PARTS = ("claim", "test", "reply")


def parts_for(exercise: str) -> tuple[str, ...]:
    return ARGUMENT_PARTS if uses_opposing_view(exercise) else NARRATIVE_PARTS


def proposal_domains(exercise: str, band: str) -> tuple[str, ...]:
    """Grades 3-5 creative work: the first four composition domains, no
    synthesis (which leaves it untouched). Older students: all five, plus the
    argument domains for refutation and thesis."""
    if band == "grammar" or exercise in ("fable", "description"):
        return ("completeness", "sequence", "detail", "language_quality")
    out = COMPOSITION_DOMAINS
    if uses_opposing_view(exercise):
        out = out + ("position", "opposing_view") + (("audience",) if band == "rhetoric" else ())
    return out


_SECURE_CONDITION = {
    "grammar": "orders events, completes a beginning, a middle and an end, adds concrete detail, and uses "
               "their own words, with little help",
    "logic": "states the claim fairly, applies one test with a reason, and stays on the point, with one "
             "question of help",
    "rhetoric": "states the other side fairly before replying, supports the claim with evidence, and revises "
                "a named weakness after one question",
}


def proposal_system_prompt(exercise: str, band: str) -> str:
    """Bede reading a finished piece for the parent. Behaviour-shaping (it
    judges a child's work in Bede's name), so the verified constitution comes
    first, as in `coaching_system_prompt`; the JSON contract that
    `clean_proposal` checks follows unchanged."""
    from services.ai_service import _constitution_preamble

    parts = ", ".join(parts_for(exercise))
    domains = ", ".join(proposal_domains(exercise, band))
    return _constitution_preamble() + "\n\n" + (
        "You read a student's finished piece of writing for their parent. You do not write to the student.\n"
        f"Read it in its natural parts: {parts}. For each part, note in one sentence what the student did, and "
        "copy a short phrase of their own words that shows it, exactly as they wrote it.\n"
        f"Then rate each of these domains in words: {domains}. Use \"secure\" when the piece meets what this "
        "stage of learning expects, \"developing\" when it is on the way, and \"not_yet\" when it is not there "
        "yet. It is not a grade, and it is never shown to the student.\n"
        f"Say whether the piece looks secure: the student {_SECURE_CONDITION[band]}.\n"
        "Suggest a support level: modeled, guided or independent.\n"
        "Never invent words the student did not write. Never judge the piece against a source text.\n"
        'Reply with JSON only: {"parts": [{"part": one of the parts, "quote": the student\'s exact words, '
        '"observation": one sentence}], "ratings": {domain: "not_yet" | "developing" | "secure"}, '
        '"secure": true or false, '
        '"support": "modeled" | "guided" | "independent"}'
    )


def proposal_user_message(draft: dict) -> str:
    return json.dumps({"exercise": draft.get("exercise"), "prompt": draft.get("prompt", ""),
                       "text": draft.get("text", "")}, ensure_ascii=False)


class ProposalUnusable(Exception):
    pass


def clean_proposal(data: dict, *, draft: dict, band: str) -> dict:
    """Keep only what the contract allows: the exercise's parts, each with a
    quote that is the student's own words verbatim; a rating word (not_yet,
    developing, secure) for each allowed domain; a boolean secure; a known support level.
    Anything else is refused whole."""
    if not isinstance(data, dict):
        raise ProposalUnusable("not an object")
    text = draft.get("text") or ""
    allowed_parts = parts_for(draft.get("exercise", ""))
    parts = []
    for p in data.get("parts") or []:
        if not isinstance(p, dict) or p.get("part") not in allowed_parts:
            continue
        quote = _short(p.get("quote"), 200)
        observation = _short(p.get("observation"))
        if not observation or (quote and _norm(quote) not in _norm(text)):
            raise ProposalUnusable("quote not in the student's words")
        if quote_free_invention(observation, text):
            raise ProposalUnusable("observation quotes words the student did not write")
        parts.append({"part": p["part"], "quote": quote, "observation": observation})
    domains = proposal_domains(draft.get("exercise", ""), band)
    raw = data.get("ratings") if isinstance(data.get("ratings"), dict) else {}
    ratings = {}
    for d in domains:
        v = raw.get(d)
        if v not in RATING_WORDS:
            raise ProposalUnusable(f"rating {d}")
        ratings[d] = v
    if not isinstance(data.get("secure"), bool) or data.get("support") not in SUPPORT_LEVELS or not parts:
        raise ProposalUnusable("secure, support or parts")
    return {"parts": parts, "ratings": ratings, "secure": data["secure"], "support": data["support"]}


def quote_free_invention(value: str, own: str) -> bool:
    return quotes_outside(value, own)


# Same simple blend as the existing composition update (a mirror of
# services/diagnostic/mastery.calibration_weight_for and composition.
# apply_assessment), used ONLY for the separate "argument" row so the
# composition vector keeps its meaning (owner decision 23, ruling pending).
ARGUMENT_CALIBRATION_THRESHOLD = 2


def argument_weight(evidence_count: int, threshold: int = ARGUMENT_CALIBRATION_THRESHOLD) -> float:
    return 1.0 if evidence_count >= threshold else 2.0 - (evidence_count / threshold)


def blend_argument(vector: dict, ratings: dict, evidence_count: int) -> dict:
    """`ratings` are the 1-5 numbers (whole or decimal) from `rating_scores`."""
    out = dict(vector)
    w = argument_weight(evidence_count)
    for d in ARGUMENT_DOMAINS:
        raw = ratings.get(d)
        # Whole or decimal scores (Secure is 4.5); a bool is never a score.
        if not isinstance(raw, (int, float)) or isinstance(raw, bool):
            continue
        observed = max(0.0, min(1.0, (raw - 1) / 4))
        prior = out.get(d, 0.5)
        out[d] = max(0.0, min(1.0, prior + w * (observed - prior)))
    return out


# ── Counts and titles ────────────────────────────────────────────────────────

_WORD = re.compile(r"[^\W_]+(?:['’-][^\W_]+)*", re.UNICODE)
_SENTENCE_END = re.compile(r"[.!?]+(?=\s|$)")


def word_count(text: str) -> int:
    return len(_WORD.findall(text or ""))


def paragraph_count(text: str) -> int:
    return len([p for p in re.split(r"\n\s*\n", text or "") if p.strip()])


def sentence_count(text: str) -> int:
    body = (text or "").strip()
    if not body:
        return 0
    return len(_SENTENCE_END.findall(body)) + (0 if re.search(r"[.!?]\s*$", body) else 1)


def analysis(text: str) -> dict:
    return {"word_count": word_count(text), "paragraph_count": paragraph_count(text),
            "sentence_count": sentence_count(text)}


def title_for(prompt: str, exercise: str, locale: str = "en", band: Optional[str] = None) -> str:
    words = (prompt or "").split()
    if not words:
        return exercise_label(exercise, locale, band)
    return " ".join(words[:8]) + ("…" if len(words) > 8 else "")


# ── Coaching: the prompt and the gate ────────────────────────────────────────

_TIER_ORDER = ("form", "reasoning", "audience")


#: What each support level asks of Bede (the brief's own wording).
_SUPPORT_LINES = {
    "modeled": ("Support: work from the model. Ask what the writer of the model passage did, and take one "
                "part of the student's writing at a time."),
    "guided": "Support: ask about the one part of the student's writing that needs the most work.",
    "independent": "Support: name one next step and ask one question.",
}


def coaching_system_prompt(exercise: str, stage: str, band: str, locale: str = "en",
                           learning_support: Optional[list[str]] = None,
                           support: Optional[str] = None, student_band: Optional[str] = None) -> str:
    from services.ai_service import _constitution_preamble, _sanitize_parent_field

    allowed = criteria_for(exercise, stage, band=band)
    tiers = [t for t in _TIER_ORDER if any(c["tier"] == t for c in allowed)]
    # The plain name beside each code, so the model reads what a criterion
    # means; the reply still uses the code.
    by_tier = "; ".join(
        f"{t}: " + ", ".join(f"{c['id']} ({c['label'].lower()})" for c in allowed if c["tier"] == t)
        for t in tiers
    )
    grammar = band == "grammar"
    # The wording follows the STUDENT's grade (a grade 7 student placed on a
    # grades 3-5 rung is still spoken to as a grade 7 student); the criteria
    # follow the rung.
    young = (student_band or band) == "grammar"
    exercise_line = {
        "fable": ("their own fable: after telling back a fable they read, they invent their own, with "
                  "animals or people, a beginning, a middle, an end and a lesson"),
        "description": "a description of something they chose: what it looks, sounds and feels like",
        "narrative": ("a story of their own: one event they invent, told in order, with who, where and when"
                      if grammar else
                      "a narrative: telling one event clearly, briefly and believably, with who did it, what "
                      "was done, where, when, how and why"),
        "refutation": ("a refutation: first telling fairly what a story, or the claim a story makes, says, "
                       "then testing it: is it unclear, unlikely, impossible, inconsistent, unfitting or of "
                       "no use? The student chooses which tests apply"),
        "thesis": ("a thesis: answering a general question, one about no particular person, stating and "
                   "answering the other side fairly"),
    }[exercise]
    dialectic = (
        "- If the student has not yet stated the opposing view fairly, your question asks them to state it, "
        "in their own words, before replying to it. Never argue the opposing side for them and never supply it.\n"
        if uses_opposing_view(exercise) else ""
    )
    supports = [s for s in (_sanitize_parent_field(x, 120) for x in (learning_support or [])) if s]
    support_line = (
        "- What helps this student (from their parent; follow it, never mention it): " + "; ".join(supports) + "\n"
        if supports else ""
    )
    language = "Write the note and the question in Spanish." if locale == "es" else "Write in English."
    support_line = support_line + (f"- {_SUPPORT_LINES[support]}\n" if support in _SUPPORT_LINES else "")
    if young:
        opening = (f"You are Bede, coaching a student in grades 3 to 5 who is writing {exercise_line}.\n"
                   "Use words a child of that age reads easily. Keep every sentence short, with one idea in it.\n"
                   "Never ask for names, places or family details.")
        invention = ("- The ideas are the student's. Never supply a plot, a character, a setting or an idea, and "
                     "never a sentence starter. Ask questions only.\n")
    else:
        opening = f"You are Bede, coaching a student in grades 6 to 12 who is writing {exercise_line}."
        invention = ("- The ideas are the student's. Never supply a plot, a character, a setting or an idea.\n"
                     if grammar else "")
    return _constitution_preamble() + f"""

<essay_studio_coaching>
{opening}
They are at the "{stage}" step. This is FORMATIVE coaching: you name the single most useful
thing to work on next and ask one question. You are a guide who helps the student decide what to work on next.

Rules you must follow:
- The student is the author. Never write any part of their essay: no thesis, topic sentence,
  outline, replacement sentence, model paragraph or example of how it could read. Do not
  rewrite their words. Ask a question that leads the student to write the next part in their own words.
- Never invent a quotation, a source, a fact or evidence. Quote only words that are in the
  student's own draft.
- Never give a grade, score, level or percentage, and never compare the student with anyone.
- Emphasis follows the task: clarity and form first, then reasoning and evidence, then
  audience and persuasion. Choose the earliest tier that still needs work.
  Allowed criteria by tier — {by_tier}.
- Do not impose one template on every essay. Work with how this student is building theirs.
{dialectic}{invention}{support_line}- The note is at most two short sentences. The question is one question.
- Never offer wording to use: no colon before a sample sentence, no "something like", and no
  question that proposes what a sentence or part of the essay should say.
- Sound like a thoughtful teacher talking to one student across a desk: plain, warm, specific
  to what they wrote. Point at their actual words. No dashes, no "this, not that" contrasts,
  no lists of three, no stock praise ("Great job!", "This is a strong start").
- {language}

Reply with ONLY a JSON object:
{{"criterion": one allowed criterion id, "note": "...", "question": "..."}}
</essay_studio_coaching>"""


def coaching_user_message(draft: dict) -> str:
    points = "\n".join(f"- {p}" for p in draft.get("plan") or []) or "(none yet)"
    parts = [
        f"Task: {draft.get('prompt') or '(the student did not give one)'}",
        f"What the student said their model passage does: {draft.get('model_observation') or '(nothing yet)'}",
        f"Position: {draft.get('position') or '(none yet)'}",
    ]
    if uses_opposing_view(draft["exercise"]):
        parts.append(f"Opposing view, as the student stated it: {draft.get('opposing_view') or '(not stated yet)'}")
    parts.append(f"Plan:\n{points}")
    parts.append(f"Draft:\n<<<DRAFT\n{draft.get('text') or ''}\nDRAFT>>>")
    return "\n\n".join(parts)


_QUOTED = re.compile(r"[\"“”«»]([^\"“”«»]{12,})[\"“”«»]")
# Single quotes only count when they open after a space, bracket or colon and
# close before punctuation or the end, so apostrophes ("don't", "it's") never do.
_SINGLE_QUOTED = re.compile(r"(?:^|(?<=[\s(:]))['‘]([^'‘’\n]{12,}?)['’](?=[\s.,;:!?)]|$)")
# The usual ways of handing a student a sentence without quotation marks:
# an instruction followed by a colon, "something like", or a question that
# proposes what a part of the essay should say. English and Spanish.
_HANDOVER = (
    re.compile(r"\b(?:try|write|start|begin|open|end|close|use|say|put|add|maybe)\b[^.?!:\n]{0,60}:\s*\S", re.I),
    re.compile(r"\bsomething (?:like|along the lines)\b", re.I),
    re.compile(r"\b(?:could|might|would|should|what if)\s+(?:your|the)\s+(?:opening|first|last|thesis|topic sentence|"
               r"conclusion|closing|introduction|essay|paragraph|sentence)\b[^.?!\n]{0,30}\b(?:say|state|read|argue|claim)\b",
               re.I),
    re.compile(r"\b(?:prueba|escribe|empieza|comienza|usa|di|pon|agrega|termina)\b[^.?!:\n]{0,60}:\s*\S", re.I),
    re.compile(r"\balgo (?:como|así como)\b", re.I),
    # A sentence starter without quotes or a colon ("Begin your story with
    # Once upon a time"). Pointing at a part ("start with who is in it")
    # stays allowed.
    re.compile(r"\b(?:begin|start|open)\s+(?:your\s+\w+\s+|it\s+)?with\s+(?!who\b|what\b|where\b|when\b|why\b|how\b|"
               r"the\s+part\b|the\s+first\b|the\s+beginning\b|your\s+own\b)\w+(?:\s+\w+){2,}", re.I),
    re.compile(r"\b(?:empieza|comienza|abre)\s+(?:tu\s+\w+\s+)?con\s+(?!qui[eé]n\b|qu[eé]\b|d[oó]nde\b|cu[aá]ndo\b|"
               r"por\s+qu[eé]\b|c[oó]mo\b|la\s+parte\b|lo\s+primero\b)\w+(?:\s+\w+){2,}", re.I),
    re.compile(r"\b(?:tu|la)\s+(?:primera|última|tesis|introducción|conclusión|oración|ensayo|párrafo)\b[^.?!\n]{0,30}"
               r"\b(?:podría|debería|puede)\s+decir\b", re.I),
)


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", (text or "").lower()).split())


def quotes_outside(value: str, own_words: str) -> bool:
    """True when `value` quotes a span of 12+ characters that the student's
    own words do not contain."""
    body = _norm(own_words)
    quoted = _QUOTED.findall(value or "") + _SINGLE_QUOTED.findall(value or "")
    return any(_norm(q) not in body for q in quoted)


def hands_over_wording(value: str) -> bool:
    """True when `value` offers the student wording to use, quoted or not.
    A pattern list, so it catches the common phrasings rather than every one;
    the coaching prompt forbids the rest."""
    return any(p.search(value or "") for p in _HANDOVER)


def _short(value, limit: int = MAX_NOTE_CHARS) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def parse_model_json(raw: str) -> dict:
    if not raw:
        return {}
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        return {}
    try:
        data = json.loads(raw[start:end + 1])
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


class CoachingUnusable(Exception):
    """The model's reply had nothing that passed the gate."""


def own_words(draft: dict) -> str:
    """Everything the student wrote in this draft, for the quotation check."""
    return "\n".join(str(draft.get(k) or "") for k in (
        "prompt", "model_source", "model_observation", "position", "opposing_view", "text", "reflection",
    )) + "\n" + "\n".join(draft.get("plan") or [])


def clean_coaching(data: dict, *, draft: dict, stage: str, draft_version: int,
                   locale: str = "en", now: Optional[datetime] = None) -> dict:
    """Turn the model's reply into what the student sees, or raise
    CoachingUnusable."""
    allowed = {c["id"]: c for c in criteria_for(draft["exercise"], stage, locale, band=draft.get("band"))}
    choice = allowed.get(str(data.get("criterion") or ""))
    note = _short(data.get("note"))
    question = _short(data.get("question"))
    words = own_words(draft)
    if (choice is None or not note or not question.endswith("?")
            or quotes_outside(note, words) or quotes_outside(question, words)
            or hands_over_wording(note) or hands_over_wording(question)):
        raise CoachingUnusable
    return {
        "draft_version": draft_version,
        "created_at": (now or datetime.now(timezone.utc)).isoformat(),
        "stage": stage,
        "formative": True,
        "criterion": choice["id"],
        "label": choice["label"],
        "tier": choice["tier"],
        "note": note,
        "question": question,
        "analysis": analysis(draft.get("text") or ""),
    }


def coaching_used_today(history: list, now: Optional[datetime] = None) -> int:
    today = (now or datetime.now(timezone.utc)).date().isoformat()
    return sum(1 for at in history or [] if str(at)[:10] == today)
