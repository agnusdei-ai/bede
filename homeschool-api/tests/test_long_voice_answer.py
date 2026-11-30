"""
A spoken answer may run to five minutes (owner direction 2026-11-30: "allow
the user to provide more data in their voice answer"). Every layer between
the microphone and the prompt has to agree on that, so each is pinned here:

- TutorRequest.child_message holds a five-minute transcript;
- the one-shot /voice/transcribe fallback admits five minutes of 16kHz audio;
- a streaming session stays alive through a long recording that produces no
  partial transcript (partials stop past VOICE_PARTIAL_MAX_SECONDS, and a
  metered backend sends none), because idle means "no upload", not "no
  transcript";
- the final pass on a long answer gets a budget that grows with its length.

The clients' own recording ceiling (useHybridVoiceInput.ts) is pinned in the
frontend suites.
"""
import asyncio

import pytest
from pydantic import ValidationError

import routers.voice as voice
import services.streaming_transcription as st
from models.schemas import GradeStage, SessionConfig, Subject, TutorRequest

FIVE_MINUTES = 300
PCM_BYTES_PER_SECOND = 16000 * 2


@pytest.fixture(autouse=True)
def _reset_sessions():
    st._sessions.clear()
    yield
    st._sessions.clear()


def _request(message: str) -> TutorRequest:
    return TutorRequest(
        session_config=SessionConfig(student_name="Sam", grade="4", grade_stage=GradeStage.core_mastery),
        current_subject=Subject.living_books,
        child_message=message,
    )


def test_a_five_minute_transcript_fits_in_one_message():
    assert _request("a" * 5500).child_message


def test_past_the_cap_is_still_refused():
    _request("a" * 6000)
    with pytest.raises(ValidationError):
        _request("a" * 6001)


@pytest.mark.parametrize("hook", [
    "homeschool-tutor/src/hooks/useHybridVoiceInput.ts",
    "demo/src/useHybridVoiceInput.ts",
])
def test_the_clients_and_the_server_agree_on_the_longest_answer(hook):
    import re
    from pathlib import Path

    source = (Path(__file__).resolve().parents[2] / hook).read_text()
    recording_ms = int(re.search(r"const MAX_RECORDING_MS = (\d+)", source).group(1))
    assert recording_ms / 1000 == st.MAX_ANSWER_SECONDS == FIVE_MINUTES


@pytest.mark.asyncio
async def test_the_transcribe_fallback_admits_five_minutes_of_audio():
    wav = st._wav_from_pcm16(b"\x01\x00" * (16000 * FIVE_MINUTES))
    assert len(wav) == FIVE_MINUTES * PCM_BYTES_PER_SECOND + 44
    # The real gate the route runs, not a restatement of its constant.
    await voice._validate_audio(wav, "answer.wav")


def test_the_final_pass_budget_grows_with_the_answer():
    assert st.final_pass_budget_seconds(0) == st.STREAM_STALL_TIMEOUT_SECONDS
    assert st.final_pass_budget_seconds(120) == st.STREAM_STALL_TIMEOUT_SECONDS
    assert st.final_pass_budget_seconds(300) == st.STREAM_STALL_TIMEOUT_SECONDS + 90


@pytest.mark.asyncio
async def test_a_long_recording_with_no_partials_is_not_timed_out(monkeypatch):
    """Scaled down: a 0.3-second idle limit, with chunks every 0.05 seconds
    for a full second, and no partial passes at all (as on a metered
    backend). The reader must wait for the final, not report a timeout."""
    async def fake_transcribe(audio_bytes, language="en"):
        return {"text": "a long answer", "language": language}

    monkeypatch.setattr(st, "transcribe_audio", fake_transcribe)
    monkeypatch.setattr(st, "partial_passes_are_affordable", lambda: False)
    monkeypatch.setattr(st, "_SESSION_TTL_SECONDS", 0.3)

    session_id = st.start_session(language="en")
    gen = st.events(session_id)
    first = asyncio.ensure_future(gen.__anext__())
    for _ in range(20):
        assert st.push_chunk(session_id, b"\x01\x00" * 800) is True
        await asyncio.sleep(0.05)
    assert not first.done(), "the reader gave up while the child was still talking"
    st.finish_session(session_id)
    assert await asyncio.wait_for(first, timeout=2) == {"type": "final", "text": "a long answer"}
    await gen.aclose()


@pytest.mark.asyncio
async def test_a_recording_with_no_uploads_still_times_out(monkeypatch):
    """The other side of the same rule: a session nobody uploads to is still
    abandoned after the idle limit."""
    monkeypatch.setattr(st, "_SESSION_TTL_SECONDS", 0.2)
    session_id = st.start_session(language="en")
    gen = st.events(session_id)
    item = await asyncio.wait_for(gen.__anext__(), timeout=2)
    assert item == {"type": "error", "message": "transcription timed out"}
    await gen.aclose()


@pytest.mark.asyncio
async def test_a_long_answer_gets_a_longer_final_pass(monkeypatch):
    async def slow_transcribe(audio_bytes, language="en"):
        await asyncio.sleep(0.4)
        return {"text": "done", "language": language}

    monkeypatch.setattr(st, "transcribe_audio", slow_transcribe)
    monkeypatch.setattr(st, "STREAM_STALL_TIMEOUT_SECONDS", 0.2)
    monkeypatch.setattr(st.settings, "voice_partial_max_seconds", 1.0)

    async def final_for(seconds: int) -> dict:
        session_id = st.start_session(language="en")
        st.push_chunk(session_id, b"\x01\x00" * (16000 * seconds))
        st.finish_session(session_id)
        gen = st.events(session_id)
        item = await asyncio.wait_for(gen.__anext__(), timeout=3)
        await gen.aclose()
        return item

    # Five minutes of audio: 0.2 + 90 seconds of budget, so the slow pass lands.
    assert await final_for(FIVE_MINUTES) == {"type": "final", "text": "done"}
    # A short answer keeps the plain budget, which this slow pass overruns.
    assert await final_for(2) == {"type": "error", "message": "transcription timed out"}
