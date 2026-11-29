"""
services/socratic_audit.py and scripts/socratic_audit.py: measuring how
Bede asks rather than tells, over saved conversations.

Every conversation here is hand-written so each number has a known right
answer. The run-depth tests matter most: they pin that the audit counts a
run exactly as the live `<pacing>` note does, by calling the same function
and reading the same card prefixes.
"""
import importlib.util
import json
from pathlib import Path

import pytest

from services import socratic_audit as sa
from services.ai_service import (
    _CELEBRATION_CARD_PREFIX,
    _HINT_CARD_PREFIX,
    _consecutive_question_turns,
)
from models.schemas import ChatMessage

ROOT = Path(__file__).resolve().parent.parent


def _cli():
    spec = importlib.util.spec_from_file_location("socratic_audit_cli", ROOT / "scripts" / "socratic_audit.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def B(text, **kw):
    return {"role": "assistant", "content": text, **kw}


def C(text, **kw):
    return {"role": "user", "content": text, **kw}


def run(messages, grade=None):
    turns, skipped = sa.normalize_turns(messages)
    return sa.audit_conversation(turns, grade=grade, skipped=skipped)


# ── asks vs. tells ───────────────────────────────────────────────────────────

def test_reply_endings_are_classified():
    a = run([
        B("What do you notice about the frog?"),
        C("It is green."),
        B("Is it? Frogs come in many colors."),
        C("ok"),
        B("Frogs live near ponds."),
    ])
    assert a.bede_replies == 3
    assert (a.ends_with_question, a.question_not_at_end, a.statement_only) == (1, 1, 1)


def test_spanish_questions_count_and_trailing_marks_are_ignored():
    a = run([
        B("¡Muy bien! ¿Qué notas en el dibujo?"),
        C("un árbol"),
        B("¿Y por qué crees que está ahí? 🌳"),
        C("no sé"),
        B('Dime: *"¿qué ves?"*'),
    ])
    assert a.ends_with_question == 3
    assert a.statement_only == 0


def test_a_reply_split_across_a_card_is_one_reply():
    a = run([
        B("Let's think."),
        B(_HINT_CARD_PREFIX + "Let me ask it this way: what floats?"),
        B("Try a leaf."),
    ])
    assert a.bede_replies == 1
    assert a.hint_cards == 1
    assert a.question_not_at_end == 1  # it ends on "Try a leaf."


def test_reply_words():
    a = run([B("One two three?"), C("x"), B("Four five, six seven.")])
    assert a.reply_words == [3, 4]
    assert sa.word_stats(a.reply_words)["max"] == 4


# ── handing over an answer ───────────────────────────────────────────────────

@pytest.mark.parametrize("non_attempt", ["[CONTINUE]", "", "um", "Hmm...", "este", "uh um", "..."])
def test_telling_after_silence_or_filler_is_a_hand_over(non_attempt):
    a = run([B("What is three and four?"), C(non_attempt), B("It is seven.")])
    assert a.question_then_non_attempt == 1
    assert a.handed_over_after_non_attempt == 1


@pytest.mark.parametrize("reply", ["eight", "I don't know", "no sé", "is it seven"])
def test_a_real_reply_is_never_counted_as_a_hand_over(reply):
    a = run([B("What is three and four?"), C(reply), B("It is seven.")])
    assert a.question_then_non_attempt == 0
    assert a.handed_over_after_non_attempt == 0


def test_asking_again_or_hinting_after_silence_is_not_a_hand_over():
    a = run([
        B("What is three and four?"), C("[CONTINUE]"), B("Take your time. What could you count on?"),
        C("[CONTINUE]"), B(_HINT_CARD_PREFIX + "Let me ask it this way: count three fingers, then four more."),
    ])
    assert a.question_then_non_attempt == 2
    assert a.handed_over_after_non_attempt == 0


# ── the run before backing off ───────────────────────────────────────────────

def _five_questions(grade=None):
    msgs = []
    for i in range(5):
        msgs += [B(f"Question {i}?"), C(f"answer {i}")]
    return msgs


def test_run_depth_is_the_live_pacing_count():
    msgs = _five_questions()
    a = run(msgs)
    history = [ChatMessage(role=m["role"], content=m["content"]) for m in msgs]
    assert a.longest_question_run == _consecutive_question_turns(history) == 5
    assert a.runs_past_limit == 1
    assert a.replies_past_limit == 3  # depths 3, 4, 5 exceed 2


def test_k2_uses_the_tighter_limit():
    a = run(_five_questions(), grade="1")
    assert a.follow_up_limit == 1 and a.stage == "foundations"
    assert a.replies_past_limit == 4
    b = run(_five_questions(), grade="5")
    assert b.follow_up_limit == 2 and not b.limit_is_assumed
    c = run(_five_questions())
    assert c.limit_is_assumed


@pytest.mark.parametrize("prefix", [_HINT_CARD_PREFIX, _CELEBRATION_CARD_PREFIX])
def test_a_card_resets_the_run(prefix):
    msgs = [
        B("Q1?"), C("a"), B("Q2?"), C("b"),
        B(prefix + "card text"), C("c"),
        B("Q3?"), C("d"), B("Q4?"), C("e"),
    ]
    a = run(msgs)
    assert a.longest_question_run == 2
    assert a.runs_past_limit == 0
    assert a.hint_cards + a.celebration_cards == 1


def test_a_card_carrying_a_question_still_ends_the_run():
    """The live count stops at a card even when the card asks something,
    and so must the audit (a celebration is followed by a question)."""
    msgs = [B("Q1?"), C("a"), B("Q2?"), C("b"),
            B(_CELEBRATION_CARD_PREFIX + "Wonderful! What made you think of that?"), C("c"),
            B("Q3?")]
    assert run(msgs).longest_question_run == 2


def test_two_runs_past_limit_are_counted_separately():
    msgs = _five_questions()[:6] + [B(_HINT_CARD_PREFIX + "hint"), C("x")] + _five_questions()[:6]
    a = run(msgs)
    assert a.longest_question_run == 3
    assert a.runs_past_limit == 2


def test_a_statement_ends_a_run_like_the_live_count():
    a = run([B("Q1?"), C("a"), B("Q2?"), C("b"), B("Here is the idea."), C("c"), B("Q3?")])
    assert a.longest_question_run == 2


def test_a_subject_change_starts_a_new_run():
    msgs = [B("Q1?", subject="history"), C("a", subject="history"), B("Q2?", subject="history"),
            C("b", subject="history"), B("Q3?", subject="mathematics"), C("c", subject="mathematics"),
            B("Q4?", subject="mathematics")]
    assert run(msgs).longest_question_run == 2
    for m in msgs:
        m.pop("subject")
    assert run(msgs).longest_question_run == 4


# ── input shapes and privacy ─────────────────────────────────────────────────

def test_pilot_roles_and_unknown_roles():
    a = run([{"role": "learner", "content": "why?"}, {"role": "bede", "content": "What do you think?"},
             {"role": "system", "content": "x"}, {"role": "bede"}])
    assert a.bede_replies == 1
    assert a.skipped_messages == 2


def test_summary_and_report_hold_no_message_text():
    secret_child = "MyDogIsNamedPepper"
    secret_bede = "ZanzibarHeron"
    a = run([B(f"Tell me about {secret_bede}?"), C(secret_child), B("Lovely.")])
    summary = sa.summarize([a])
    blob = json.dumps(summary) + sa.render_markdown(summary)
    assert secret_child not in blob
    assert secret_bede not in blob


def _export(student="Pepperina"):
    return {
        "student_name": student,
        "tables": {
            "student_config": [{"config_enc": {"student_name": student, "grade": "2"}}],
            "session_transcripts": [
                {
                    "id": 1, "student_name": student, "session_date": "2026-11-20T15:00:00+00:00",
                    "subjects": "mathematics",
                    "transcript_enc": {
                        "student_name": student, "subjects": ["mathematics"],
                        "messages": [
                            {"role": "assistant", "content": "What is two and two?", "timestamp": "t"},
                            {"role": "user", "content": "[CONTINUE]", "timestamp": "t"},
                            {"role": "assistant", "content": "It is four.", "timestamp": "t"},
                            {"role": "user", "content": "SecretChildWords", "timestamp": "t"},
                            {"role": "assistant", "content": "Q?", "timestamp": "t"},
                            {"role": "user", "content": "b", "timestamp": "t"},
                            {"role": "assistant", "content": "Q again?", "timestamp": "t"},
                        ],
                    },
                },
                {"id": 2, "transcript_enc": {"unreadable": True}},
            ],
        },
    }


def test_cli_reads_a_parent_export_end_to_end(tmp_path, capsys):
    cli = _cli()
    src = tmp_path / "export.json"
    src.write_text(json.dumps(_export()))
    out_json = tmp_path / "summary.json"
    assert cli.main([str(src), "--json-out", str(out_json)]) == 0
    report = capsys.readouterr().out
    summary = json.loads(out_json.read_text())
    assert summary["conversations"] == 1
    assert summary["unreadable_transcripts"] == 1
    conv = summary["per_conversation"][0]
    assert conv["stage"] == "foundations" and conv["follow_up_limit"] == 1  # grade read from the export
    assert conv["handed_over_after_non_attempt"] == 1
    assert conv["longest_question_run"] == 2 and conv["runs_past_limit"] == 1
    assert "#1 2026-11-20 mathematics" in report
    for leaked in ("Pepperina", "SecretChildWords", "two and two"):
        assert leaked not in report and leaked not in out_json.read_text()


def test_cli_reads_jsonl_and_single_transcripts(tmp_path):
    cli = _cli()
    src = tmp_path / "convs.jsonl"
    src.write_text("\n".join([
        json.dumps({"messages": [B("Q?"), C("a"), B("Done.")], "grade": "7"}),
        json.dumps([B("Hello?")]),
    ]))
    md = tmp_path / "r.md"
    out = tmp_path / "s.json"
    assert cli.main([str(src), "--md-out", str(md), "--json-out", str(out)]) == 0
    s = json.loads(out.read_text())
    assert s["conversations"] == 2
    assert s["per_conversation"][0]["stage"] == "independent"
    assert s["totals"]["bede_replies"] == 3
    assert md.read_text().startswith("# Socratic audit")


@pytest.mark.asyncio
async def test_database_reader_decrypts_read_only(demo_db):
    """The --database path, against a real engine and the app's own keys:
    household, pilot and keyless rows all decrypt, and nothing is written."""
    import uuid

    from sqlalchemy import func, select

    from core import student_keys
    from core.database import SessionTranscript, StudentKey
    from core.encryption import encrypt_json, student_aad
    from core.learner_scope import LearnerScope

    pilot = LearnerScope.institutional(str(uuid.uuid4()), str(uuid.uuid4()))
    async with demo_db() as db:
        for subject_key, stored, msgs in (
            ("Wren", "Wren", [B("What do you see?"), C("a bird")]),
            (pilot, pilot.storage_subject,
             [{"role": "learner", "content": "why?"}, {"role": "bede", "content": "Why do you think?"}]),
        ):
            key = await student_keys.get_or_create(db, subject_key)
            db.add(SessionTranscript(
                student_name=stored, subjects="history", duration_minutes=0,
                transcript_enc=encrypt_json(
                    {"messages": msgs}, student_aad("session_transcripts", "transcript_enc", stored), key
                ),
            ))
        # A student with no key row (older data under the deployment key):
        # reading it must not create one.
        db.add(SessionTranscript(
            student_name="Older", subjects="history", duration_minutes=0,
            transcript_enc=encrypt_json(
                {"messages": [B("Hm?")]}, student_aad("session_transcripts", "transcript_enc", "Older")
            ),
        ))
        await db.commit()
    student_keys.clear_cache()

    cli = _cli()
    async with demo_db() as db:
        before = (await db.execute(select(func.count()).select_from(StudentKey))).scalar()
        convs, bad = await cli.conversations_from_database(db)
        assert bad == 0 and len(convs) == 3
        assert not db.new and not db.dirty
        await db.rollback()
        after = (await db.execute(select(func.count()).select_from(StudentKey))).scalar()
    assert before == after == 2
    summary = cli.audit(convs)
    assert summary["totals"]["ends_with_question"] == 3
