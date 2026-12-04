"""A child asking Bede to pause, recognized without a model.

Reported by the owner: a child told Bede to pause, by voice or by typing,
Bede answered, and about a minute later Bede picked the lesson back up on
its own. Nothing in either app had a paused state. Both run a 60-second
silence timer that sends the hidden ``[CONTINUE]`` sentinel, and a reply
that merely *says* "okay, let's pause" stops nothing.

The fix is a real paused state in both apps (see
``homeschool-tutor/src/utils/lessonPause.ts`` and its demo mirror). This
module is the server half: it decides whether one message is a clear
request to pause, and gives the one short line Bede says when it is. The
router (``routers/tutor.py``) asks it only AFTER safeguarding, moderation and
the policy engine have all passed the message, so a pause request can never
skip the safety pipeline. When it matches, the router sends that line and a
``{"type": "pause"}`` event instead of calling the model, and the app enters
its paused state on that event.

**Bounded on purpose.** This is a fixed phrase list over the whole message,
not language understanding. A message counts only when, after punctuation
and a few filler words ("okay", "Bede", "please", "por favor") are set
aside, what is left is exactly one of the phrases below. "Why did they pause
the game?" and "I want to wait for the bus in the story" are lesson talk
and do not match. A false pause is worse than a missed one: a child who did
not ask to stop would find Bede silent with no idea why, while a missed
request still has the Pause button, which never depends on understanding
words at all.

**Both languages, whatever the session's language.** A child in a Spanish
session may say "wait", and one in an English session may say "espera".
The line Bede says back follows the session's language, like every other
server-composed line (``tests/test_mixed_language_output.py``).

**Resuming.** The pause ends only by the child's own action: tapping
Resume (the same button that paused), sending a message, or pressing the
mic. Resume sends nothing to the server and Bede says nothing on its own:
the lesson is simply there again, and the child's next words or press start
the next turn. (An earlier draft sent a hidden ``[RESUME]`` message so Bede
would speak first; the owner ruled on 2026-12-02 that Resume must not make
Bede speak or listen by itself, so that message and its prompt rule were
removed.)
"""
from __future__ import annotations

import re
import unicodedata

#: The SSE event type the router sends after the acknowledgment.
PAUSE_EVENT = "pause"

# Words that may stand before or after the request without changing what it
# asks for. Kept to forms of address and politeness. Anything carrying
# meaning ("why", "the", "story") is deliberately absent, so a sentence that
# merely contains a pause word never reduces to a bare request.
_LEADING = {
    "bede", "hey", "ok", "okay", "um", "uh", "oh", "so", "please", "pls",
    "oye", "este", "bueno", "porfa", "porfavor", "ay",
}
_TRAILING = {
    "please", "pls", "bede", "ok", "okay", "thanks", "thank you",
    "porfa", "por favor", "porfavor", "gracias",
}

_TIME_EN = ("minute", "min", "moment", "second", "sec", "bit", "little bit", "while")
_TIME_ES = ("momento", "momentito", "minuto", "minutito", "segundo", "segundito",
            "rato", "ratito", "poquito", "tantito")


def _en_phrases() -> set[str]:
    out = {
        # Bare "stop" is left out on purpose: it is also an answer ("What
        # does a red light mean?"). "Stop for a minute" and the like are in.
        "pause", "pause it", "wait", "hold on", "hang on",
        "brb", "be right back", "ill be right back", "i will be right back",
        "i need a break", "can we take a break", "lets take a break",
        "take a break", "i need a pause",
        "can we pause", "could we pause", "can you pause", "could you pause",
        "lets pause", "please pause", "pause now", "pause the lesson",
        "can we stop", "lets stop", "stop talking",
        "wait up", "hold up", "hold it",
        # Standing alone, only forms that cannot be an answer. "A minute" or
        # "one second" can answer "How long is sixty seconds?", so those
        # count only after a verb ("wait a minute", "give me a second").
        "just a minute", "just a moment", "just a second", "just a sec",
        "one moment", "a moment", "one sec", "just a little bit",
    }
    for t in _TIME_EN:
        for a in ("a", "one", "just a"):
            out |= {
                f"wait {a} {t}", f"hold on {a} {t}", f"hang on {a} {t}",
                f"give me {a} {t}", f"i need {a} {t}",
                f"pause for {a} {t}", f"stop for {a} {t}",
                f"can we pause for {a} {t}", f"can we stop for {a} {t}",
                f"lets pause for {a} {t}", f"lets stop for {a} {t}",
                f"can you wait {a} {t}", f"can you give me {a} {t}",
            }
    return out


def _es_phrases() -> set[str]:
    out = {
        "pausa", "pausa ahi", "pausa ahorita",
        "espera", "esperame", "esperate", "espere", "esperen",
        "detente", "detente ahi", "para ahi",
        "haz una pausa", "hagamos una pausa", "hacemos una pausa",
        "podemos hacer una pausa", "puedes hacer una pausa",
        "podemos parar", "podemos pausar", "puedes pausar", "pausalo",
        "aguanta", "aguantame", "permiteme", "permitame",
        "ahorita vuelvo", "ahorita regreso", "ya vuelvo", "ya regreso",
        "ahora vuelvo", "ahora regreso",
        "necesito un descanso", "necesito una pausa",
        # Standing alone, only forms that cannot be an answer: "un minuto"
        # can answer "¿Cuánto son sesenta segundos?", so it counts only
        # after a verb ("dame un minuto").
        "un momento", "un momentito", "momentito",
    }
    # After a verb, the bare diminutive is natural too ("esperame tantito").
    heads = {f"un {t}" for t in _TIME_ES} | {t for t in _TIME_ES}
    for head in heads:
        out |= {
            f"espera {head}", f"esperame {head}", f"esperate {head}",
            f"dame {head}", f"deme {head}", f"necesito {head}",
            f"detente {head}", f"para {head}", f"aguanta {head}",
            f"aguantame {head}", f"permiteme {head}",
            f"pausa {head}", f"pausa por {head}",
            f"haz una pausa {head}", f"haz una pausa por {head}",
            f"podemos parar {head}", f"podemos parar por {head}",
        }
    return out


_PHRASES = frozenset(_en_phrases() | _es_phrases())

# Long messages are never bare requests; this bounds the normalizing work too.
_MAX_CHARS = 80

_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)
_SPACE = re.compile(r"\s+")


def _normalize(message: str) -> str:
    text = unicodedata.normalize("NFKD", message.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.replace("'", "").replace("’", "")
    text = _PUNCT.sub(" ", text)
    return _SPACE.sub(" ", text).strip()


def _strip_fillers(text: str) -> str:
    changed = True
    while changed and text:
        changed = False
        for word in _LEADING:
            if text == word:
                break
            if text.startswith(word + " "):
                text = text[len(word) + 1:]
                changed = True
                break
        for word in sorted(_TRAILING, key=len, reverse=True):
            if text.endswith(" " + word):
                text = text[: -len(word) - 1]
                changed = True
                break
    return text


def is_pause_request(message: str) -> bool:
    """True only when the whole message is a clear request to pause."""
    if not message or len(message) > _MAX_CHARS:
        return False
    stripped = message.strip()
    if stripped.startswith("[") and stripped.endswith("]"):
        return False  # a sentinel such as [START] or [CONTINUE], never the child
    text = _strip_fillers(_normalize(stripped))
    if text in _PHRASES:
        return True
    # Two requests in a row ("wait, give me a minute", "espera, dame un
    # segundo"). Both halves must be requests themselves, so nothing else can
    # ride along.
    words = text.split(" ")
    for i in range(1, len(words)):
        head = _strip_fillers(" ".join(words[:i]))
        tail = _strip_fillers(" ".join(words[i:]))
        if head in _PHRASES and tail in _PHRASES:
            return True
    return False


_PAUSE_ACKS = {
    "en": (
        "Of course. We'll pause right here. When you're ready, tap "
        "“Resume,” or just talk or type to me."
    ),
    "es": (
        "Claro. Hacemos una pausa aquí. Cuando quieras seguir, toca "
        "«Continuar», o simplemente háblame o escríbeme."
    ),
}


def pause_acknowledgment(locale: str = "en") -> str:
    """The one line Bede says when it pauses. Falls back to English for a
    locale without one, the same contract as ``safeguarding_response``."""
    return _PAUSE_ACKS.get(locale, _PAUSE_ACKS["en"])
