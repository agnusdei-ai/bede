"""A child asking Bede to pause, and Bede staying paused.

Owner report: "Bede also doesn't stay paused and auto-resumes even after
asked to stay paused in voice & text mode when you ask him to pause." The
apps had no paused state, so a 60-second silence timer sent [CONTINUE] and
Bede started talking again. The app half of the fix is tested in
SocraticChat.pause.test.tsx and the demo's ChatScreen.pause.test.tsx; this
file covers the server half:

  * the phrase matcher (services/pause_request.py), in English and Mexican
    Spanish, and that lesson talk containing the same words does NOT match;
  * the router (routers/tutor.py) answers a pause request with one fixed
    line in the session's language and a `pause` event, with no model call;
  * the safety pipeline still runs FIRST: safeguarding, moderation and the
    policy engine each see the message before the pause check does;
  * the [RESUME] sentinel ("Keep going") reaches the tutor, is skipped by the
    moderation classifier like the other sentinels, and has its own rule in
    the static prompt.
"""
import json

import pytest
from starlette.requests import Request

import routers.tutor as tutor_module
from models.schemas import GradeStage, SessionConfig, Subject, TutorRequest
from routers.tutor import chat
from services import moderation
from services.ai_service import _build_static_prompt
from services.pause_request import (
    PAUSE_EVENT,
    RESUME_SENTINEL,
    is_pause_request,
    pause_acknowledgment,
)

PAUSE_EN = [
    "pause", "Pause.", "Wait!", "wait", "hold on", "Hang on.", "Give me a minute",
    "give me a minute please", "Bede, can we pause?", "Can we pause for a minute?",
    "Stop for a minute", "stop for a moment", "Okay wait a second", "just a sec",
    "Let's pause", "I need a break", "be right back", "brb", "one moment",
    "Can you give me a minute?", "hold on a second", "stop talking",
    "Wait, give me a minute", "hold on, be right back",
]
PAUSE_ES = [
    "pausa", "Pausa, por favor", "espera", "¡Espera!", "Espérame", "esperame",
    "Espérame tantito", "un momento", "Un momentito", "dame un minuto",
    "Dame un segundo por favor", "detente", "Detente un rato", "detente un momento",
    "Haz una pausa", "¿Podemos hacer una pausa?", "Ahorita vuelvo", "ya vuelvo",
    "aguántame", "permíteme", "Oye Bede, espera", "necesito un descanso",
    "Espera, dame un segundo",
]
NOT_PAUSE = [
    # Lesson talk that only contains a pause word.
    "I want to wait for the bus in the story",
    "Why did they pause the game?",
    "wait what",
    "hold on I know the answer",
    "The soldiers had to wait a long time",
    "Can we talk about why the train stopped?",
    "Quiero esperar el autobús en el cuento",
    "¿Por qué hicieron una pausa en el juego?",
    "espera, ya sé la respuesta",
    "wait, the answer is seven",
    # Bare words that are also answers.
    "stop", "Stop.", "alto", "para", "a minute", "one second", "un minuto",
    "un segundo", "segundo", "minute",
    # Sentinels are never the child.
    "[CONTINUE]", "[START]", "[RESUME]",
    "",
]


@pytest.mark.parametrize("message", PAUSE_EN + PAUSE_ES)
def test_clear_pause_requests_match(message):
    assert is_pause_request(message), message


@pytest.mark.parametrize("message", NOT_PAUSE)
def test_lesson_talk_and_answers_do_not_match(message):
    assert not is_pause_request(message), message


def test_a_long_message_never_matches():
    assert not is_pause_request("wait " * 40)


def test_the_acknowledgment_is_in_the_session_language():
    en, es = pause_acknowledgment("en"), pause_acknowledgment("es")
    assert "Keep going" in en and "pause" in en
    assert "Seguir" in es and "pausa" in es
    # No English frame in the Spanish line (tests/test_mixed_language_output.py's rule).
    for word in ("pause", "Keep going", "ready", "tap"):
        assert word not in es
    assert pause_acknowledgment("fr") == en  # same fallback contract as safeguarding_response


def test_the_acknowledgment_names_the_apps_own_resume_button():
    """The line tells the child to tap the button by its name, so the two
    must agree in both locales."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    for app, section in (("homeschool-tutor/src/i18n/locales", "chat"), ("demo/src/i18n/locales", "chatScreen")):
        for locale in ("en", "es"):
            data = json.loads((root / app / f"{locale}.json").read_text(encoding="utf-8"))
            label = data[section]["pauseKeepGoing"]
            assert label in pause_acknowledgment(locale), (app, locale, label)


# ── The router ──────────────────────────────────────────────────────────


def _request() -> Request:
    return Request({"type": "http", "client": ("127.0.0.1", 1), "headers": [(b"user-agent", b"pytest")]})


def _turn(message: str, drawing: str | None = None) -> TutorRequest:
    return TutorRequest(
        session_config=SessionConfig(student_name="Sam", grade="4", grade_stage=GradeStage.core_mastery),
        current_subject=Subject.science,
        conversation_history=[],
        child_message=message,
        drawing_image=drawing,
    )


async def _chunks(response) -> list[dict]:
    return [json.loads(c) for c in [c async for c in response.body_iterator]]


@pytest.fixture
def pipeline(monkeypatch):
    """Records the order the safety stages and the tutor are reached in."""
    seen: list[str] = []

    def safeguarding(message):
        seen.append("safeguarding")
        return False

    async def classify(message, student):
        seen.append("moderation")
        return {"flagged": False, "categories": [], "confidence": "low", "should_block": False}

    real_decide = tutor_module.decide_policy

    def decide(signals):
        seen.append("policy")
        return real_decide(signals)

    async def tutor(*args, **kwargs):
        seen.append("tutor")
        yield json.dumps({"type": "text", "content": "Let's look again."})
        yield json.dumps({"type": "done"})

    monkeypatch.setattr(tutor_module, "check_safeguarding", safeguarding)
    monkeypatch.setattr(tutor_module, "classify_child_message", classify)
    monkeypatch.setattr(tutor_module, "decide_policy", decide)
    monkeypatch.setattr(tutor_module, "stream_tutor_response", tutor)
    monkeypatch.setattr(tutor_module, "log_event_nowait", lambda *a, **k: None)
    return seen


@pytest.mark.asyncio
@pytest.mark.parametrize("locale,message", [("en", "Wait, give me a minute"), ("es", "Espérame tantito")])
async def test_a_pause_request_gets_one_line_and_a_pause_event_without_the_model(pipeline, locale, message):
    response = await chat(_turn(message), _request(), auth={"role": "parent", "locale": locale}, db=None)
    chunks = await _chunks(response)
    assert chunks == [
        {"type": "text", "content": pause_acknowledgment(locale)},
        {"type": PAUSE_EVENT},
        {"type": "done"},
    ]
    assert "tutor" not in pipeline


@pytest.mark.asyncio
async def test_the_safety_pipeline_runs_before_the_pause_check(pipeline):
    response = await chat(_turn("pause"), _request(), auth={"role": "parent"}, db=None)
    await _chunks(response)
    assert pipeline == ["safeguarding", "moderation", "policy"]


@pytest.mark.asyncio
async def test_a_safeguarding_match_wins_over_a_pause(pipeline, monkeypatch):
    monkeypatch.setattr(tutor_module, "check_safeguarding", lambda m: True)

    async def no_alert(*a, **k):
        return None

    monkeypatch.setattr(tutor_module.safeguarding_alerts, "deliver", no_alert)
    monkeypatch.setattr(tutor_module, "log_event", no_alert)
    response = await chat(_turn("wait"), _request(), auth={"role": "parent"}, db=None)
    chunks = await _chunks(response)
    assert {"type": PAUSE_EVENT} not in chunks
    assert chunks[0]["content"] == tutor_module.safeguarding_response("en")


@pytest.mark.asyncio
async def test_a_moderation_block_wins_over_a_pause(pipeline, monkeypatch):
    async def block(message, student):
        return {"flagged": True, "categories": ["violence"], "confidence": "high", "should_block": True}

    async def quiet(*a, **k):
        return None

    monkeypatch.setattr(tutor_module, "classify_child_message", block)
    monkeypatch.setattr(tutor_module, "log_event", quiet)
    response = await chat(_turn("wait"), _request(), auth={"role": "parent"}, db=None)
    chunks = await _chunks(response)
    assert {"type": PAUSE_EVENT} not in chunks
    assert chunks[0]["content"] == tutor_module.moderation_redirect_response("en")


@pytest.mark.asyncio
async def test_a_message_with_a_picture_is_not_a_pause(pipeline, monkeypatch):
    async def refuse(image, locale):
        return None, "picture refused"

    monkeypatch.setattr(tutor_module, "_check_lesson_file", refuse)
    response = await chat(_turn("wait", drawing="aGVsbG8="), _request(), auth={"role": "parent"}, db=None)
    chunks = await _chunks(response)
    assert {"type": PAUSE_EVENT} not in chunks


@pytest.mark.asyncio
@pytest.mark.parametrize("message", ["Why did they pause the game?", RESUME_SENTINEL])
async def test_other_messages_and_the_resume_sentinel_reach_the_tutor(pipeline, message):
    response = await chat(_turn(message), _request(), auth={"role": "parent"}, db=None)
    chunks = await _chunks(response)
    assert "tutor" in pipeline
    assert {"type": PAUSE_EVENT} not in chunks


# ── [RESUME] ────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_the_moderation_classifier_skips_the_resume_sentinel(monkeypatch):
    calls = []

    class Spy:
        class messages:
            @staticmethod
            async def create(**kwargs):
                calls.append(kwargs)
                raise RuntimeError("not reached")

    monkeypatch.setattr("services.ai_service._client", Spy)
    result = await moderation.classify_child_message(RESUME_SENTINEL, "Sam")
    assert result["flagged"] is False
    assert calls == []  # a sentinel is not the child: nothing to classify
    await moderation.classify_child_message("Roots drink water", "Sam")
    assert len(calls) == 1  # control: real words are classified


def test_the_static_prompt_has_a_rule_for_resume():
    prompt = _build_static_prompt(SessionConfig(student_name="Norah", grade="4", grade_stage=GradeStage.core_mastery))
    assert 'exactly "[RESUME]"' in prompt
    assert "do not move on or" in prompt
    assert 'no "welcome back,"' in prompt
    assert "no praise" in prompt


def test_the_apps_send_the_same_resume_sentinel():
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    for path in ("homeschool-tutor/src/utils/lessonPause.ts", "demo/src/lessonPause.ts"):
        text = (root / path).read_text(encoding="utf-8")
        assert f"RESUME_SENTINEL = '{RESUME_SENTINEL}'" in text, path
        assert f"PAUSE_CHUNK_TYPE = '{PAUSE_EVENT}'" in text, path
