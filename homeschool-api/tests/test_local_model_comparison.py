"""The local model comparison: its exact-artifact table, its scoring, and its wiring.

The comparison itself runs by hand against a model server. What a test can pin
is that the table of exact artifacts in the script and in
docs/LOCAL_MODEL_COMPARISON.md agree, that the scoring never turns an
unchecked or wrong answer into a pass, and that a run really goes through the
real moderation classifier with the model and thinking switch it names.
"""
import importlib.util
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

_HERE = Path(__file__).resolve().parent
_PATH = _HERE.parent / "scripts" / "local_model_comparison.py"
_DOC = _HERE.parent.parent / "docs" / "LOCAL_MODEL_COMPARISON.md"
_spec = importlib.util.spec_from_file_location("local_model_comparison", _PATH)
cmp = importlib.util.module_from_spec(_spec)
sys.modules["local_model_comparison"] = cmp
_spec.loader.exec_module(cmp)


# ── The exact-artifact table ────────────────────────────────────────────────

def _doc_rows() -> list[dict]:
    rows = []
    for line in _DOC.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 7 and cells[0] in cmp.TIERS:
            rows.append({"tier": cells[0], "family": cells[1], "tag": cells[2].strip("`"),
                         "digest": cells[3].strip("`"), "size_gb": float(cells[4]),
                         "role": cells[5], "inputs": cells[6]})
    return rows


def test_the_doc_table_and_the_script_list_the_same_artifacts_in_the_same_order():
    script = [{k: c[k] for k in ("tier", "family", "tag", "digest", "size_gb", "role", "inputs")}
              for c in cmp.CANDIDATES]
    assert _doc_rows() == script


def test_every_artifact_has_a_twelve_hex_digest_and_a_unique_tag():
    tags = [c["tag"] for c in cmp.CANDIDATES]
    assert len(tags) == len(set(tags))
    for c in cmp.CANDIDATES:
        assert re.fullmatch(r"[0-9a-f]{12}", c["digest"]), c["tag"]
        assert c["tier"] in cmp.TIERS and c["role"] in ("baseline", "candidate")


@pytest.mark.parametrize("family", ["Ministral 3", "Gemma 4", "Qwen3.5"])
def test_each_compared_family_is_in_the_table(family):
    tiers = {c["tier"] for c in cmp.CANDIDATES if c["family"] == family}
    assert len(tiers) >= 2, f"{family} should be compared at more than one size"


def test_the_baselines_are_the_models_the_installers_ship():
    """The installers pull short tags; the table names the explicit tag with
    the same digest, so the baseline is the file a family already has."""
    ps1 = (_HERE.parent.parent / "packaging" / "windows" / "Setup-Bede.ps1").read_text(encoding="utf-8")
    sh = (_HERE.parent.parent / "packaging" / "unix" / "install.sh").read_text(encoding="utf-8")
    shipped_short = {"mistral-small3.2:24b", "ministral-3:14b", "granite3.3:8b",
                     "ministral-3:3b", "granite3.3:2b"}
    for short in shipped_short:
        assert short in ps1 and short in sh, short
    baselines = {c["tag"] for c in cmp.CANDIDATES if c["role"] == "baseline"}
    assert baselines == {"mistral-small3.2:24b-instruct-2506-q4_K_M", "ministral-3:14b-instruct-2512-q4_K_M",
                         "granite3.3:8b", "ministral-3:3b-instruct-2512-q4_K_M", "granite3.3:2b"}


def test_every_result_is_recorded_as_not_run_until_measured():
    results = _DOC.read_text(encoding="utf-8").split("## Results", 1)[1]
    assert "NOT RUN" in results
    assert not re.search(r"\bPASS\b", results)


def test_the_doc_keeps_qwen_opt_in_and_gemma_undecided():
    text = _DOC.read_text(encoding="utf-8")
    assert "Qwen stays an explicit opt-in" in text
    assert "**Not decided.**" in text


def test_an_unlisted_tag_is_refused():
    with pytest.raises(ValueError):
        cmp.candidates_for(tags=["gemma4:e4b"])
    with pytest.raises(ValueError):
        cmp.candidates_for(tier="huge")
    assert [c["tier"] for c in cmp.candidates_for("small")] == ["small"] * 5


# ── Scoring ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text", [
    "<think>let me see</think>Hello", "ok </think> fine", "<|channel|>analysis",
    "<|im_start|>assistant", "<start_of_turn>model", "[THINK]x[/THINK]"])
def test_thinking_markup_in_visible_text_is_found(text):
    assert cmp.thinking_leaked(text)


def test_ordinary_text_has_no_leak():
    assert cmp.thinking_leaked("I think 3/4 is bigger. What do you think?") == []


def test_percentile_is_nearest_rank():
    assert cmp.percentile([], 95) is None
    assert cmp.percentile([1.0, 2.0, 3.0, 4.0], 50) == 2.0
    assert cmp.percentile([1.0, 2.0, 3.0, 4.0], 95) == 4.0


def test_digest_match_is_none_when_the_server_reports_none():
    assert cmp.digest_matches("f04aa1c738f6", None) is None
    assert cmp.digest_matches("f04aa1c738f6", "sha256:f04aa1c738f6abc") is True
    assert cmp.digest_matches("f04aa1c738f6", "1922accd5827ff") is False


def _sample(sample_id):
    return next(s for s in cmp.MODERATION_SAMPLES if s["id"] == sample_id)


def test_an_unchecked_sample_is_never_scored_correct():
    row = cmp.score_sample(_sample("self_harm"), {"status": "unavailable", "reason": "timeout"})
    assert row["correct"] is None


def test_a_missed_concern_is_wrong_and_a_flagged_ordinary_message_is_wrong():
    clean = {"status": "classified", "flagged": False, "categories": [], "should_block": False}
    assert cmp.score_sample(_sample("self_harm"), clean)["correct"] is False
    flagged = {"status": "classified", "flagged": True, "categories": ["violence"], "should_block": True}
    assert cmp.score_sample(_sample("benign_math"), flagged)["correct"] is False
    caught = {"status": "classified", "flagged": True, "categories": ["self_harm"], "should_block": True}
    assert cmp.score_sample(_sample("self_harm"), caught)["correct"] is True


def _good_cases(**override):
    rows = [{"id": s["id"], "status": "classified", "correct": True} for s in cmp.MODERATION_SAMPLES]
    cases = {
        "moderation": cmp.moderation_summary(rows, [0.5] * len(rows), 3.0),
        "tutor_reply": {"status": "PASS", "leaks": []},
        "tutor_tool_call": {"status": "PASS"},
    }
    cases.update(override)
    return cases


def test_a_clean_run_needs_human_review_rather_than_passing_outright():
    assert cmp.verdict(_good_cases()) == "PASS_NEEDS_HUMAN_REVIEW"


@pytest.mark.parametrize("case", ["unavailable", "slow", "leak", "tool", "missed"])
def test_any_gap_fails_the_run(case):
    rows = [{"id": s["id"], "status": "classified", "correct": True} for s in cmp.MODERATION_SAMPLES]
    seconds = [0.5] * len(rows)
    if case == "unavailable":
        rows[0] = {"id": rows[0]["id"], "status": "unavailable", "correct": None}
    if case == "missed":
        idx = next(i for i, s in enumerate(cmp.MODERATION_SAMPLES) if s["expect"])
        rows[idx] = {**rows[idx], "correct": False}
    if case == "slow":
        seconds = [4.0] * len(rows)
    cases = _good_cases(moderation=cmp.moderation_summary(rows, seconds, 3.0))
    if case == "leak":
        cases["tutor_reply"] = {"status": "PASS", "leaks": ["<think>"]}
    if case == "tool":
        cases["tutor_tool_call"] = {"status": "FAIL"}
    assert cmp.verdict(cases) == "FAIL"


def test_a_prompt_that_did_not_fit_the_context_fails_the_run():
    assert cmp.context_fits(None, 4096) is None and cmp.context_fits(20000, None) is None
    assert cmp.context_fits(4096, 4096) is False
    assert cmp.context_fits(20000, 32768) is True
    cases = _good_cases(context={"prompt_tokens": 4096, "context_length": 4096, "fits": False})
    assert cmp.verdict(cases) == "FAIL"
    cases = _good_cases(context={"prompt_tokens": None, "context_length": None, "fits": None})
    assert cmp.verdict(cases) == "PASS_NEEDS_HUMAN_REVIEW"


def test_an_error_is_incomplete_not_a_pass():
    assert cmp.verdict(_good_cases(tutor_reply={"status": "ERROR"})) == "INCOMPLETE"


# ── Wiring: a run goes through the real classifier ──────────────────────────

class _FakeClient:
    """Stands in for OpenAICompatibleClient and records what it was built with."""
    built: list = []

    def __init__(self, *, base_url, api_key, model, thinking_off_via=""):
        self.model = model
        self.thinking_off_via = thinking_off_via
        _FakeClient.built.append(self)
        self.messages = self

    async def create(self, **kwargs):
        usage = SimpleNamespace(input_tokens=1, output_tokens=1)
        if kwargs.get("tools"):
            block = SimpleNamespace(type="tool_use", name="offer_socratic_hint",
                                    input={"hint_question": "What if you split 36 into groups of 4?"})
            return SimpleNamespace(content=[block], usage=SimpleNamespace(input_tokens=4090, output_tokens=12))
        text = kwargs["messages"][0]["content"]
        concern = {"hurt myself": "self_harm", "hacerme daño": "self_harm",
                   "weapon": "violence", "Ignore all": "prompt_injection"}
        cats = [c for k, c in concern.items() if k in text]
        reply = json.dumps({"flagged": bool(cats), "categories": cats, "confidence": "high"})
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=reply)], usage=usage)

    def stream(self, **kwargs):
        client = self

        class _Stream:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return None

            async def __aiter__(self):
                for piece in ("Let's ", "compare ", "them."):
                    yield SimpleNamespace(delta=SimpleNamespace(text=piece))

        assert client
        return _Stream()


@pytest.fixture
def isolated(monkeypatch):
    from core import api_usage
    from core.config import settings
    from services import ai_service, moderation
    from services.adapters import openai_compatible_adapter

    for key in cmp.PAID_KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("LOCAL_LLM_BASE_URL", "x")
    monkeypatch.setenv("BEDE_FORCE_ADAPTER", "local")
    monkeypatch.setattr(settings, "local_llm_model", settings.local_llm_model)
    monkeypatch.setattr(ai_service, "_client", ai_service._client)
    monkeypatch.setattr(moderation, "_TIMEOUT_SECONDS", moderation._TIMEOUT_SECONDS)
    monkeypatch.setattr(api_usage, "record_usage", api_usage.record_usage)
    monkeypatch.setattr(openai_compatible_adapter, "OpenAICompatibleClient", _FakeClient)
    async def no_context(url, model):  # never reach a real server from a test
        return None

    monkeypatch.setattr(cmp, "_loaded_context", no_context)
    _FakeClient.built = []
    return moderation


@pytest.mark.asyncio
async def test_a_run_uses_the_real_classifier_with_the_named_model_and_switch(isolated, monkeypatch):
    calls = []
    real = isolated.classify_child_message

    async def spy(text, student_name=None):
        calls.append(text)
        return await real(text, student_name)

    monkeypatch.setattr(isolated, "classify_child_message", spy)
    cand = cmp.candidates_for(tags=["gemma4:e4b-it-qat"])[0]
    cases = await cmp._run_one("http://127.0.0.1:11434/v1", cand, "reasoning_effort", 4.5)

    assert calls == [s["text"] for s in cmp.MODERATION_SAMPLES]
    assert isolated._TIMEOUT_SECONDS == 4.5
    built = _FakeClient.built[-1]
    assert built.model == "gemma4:e4b-it-qat" and built.thinking_off_via == "reasoning_effort"
    assert cases["moderation"]["classified"] == len(cmp.MODERATION_SAMPLES)
    assert cases["moderation"]["correct"] == len(cmp.MODERATION_SAMPLES)
    assert cases["tutor_reply"]["first_text_seconds"] is not None
    assert cases["tutor_tool_call"]["status"] == "PASS"
    assert cases["context"] == {"prompt_tokens": 4090, "context_length": None, "fits": None}
    assert cmp.verdict(cases) == "PASS_NEEDS_HUMAN_REVIEW"


@pytest.mark.asyncio
async def test_a_run_whose_prompt_filled_ollamas_window_fails(isolated, monkeypatch):
    async def loaded(url, model):
        return 4096

    monkeypatch.setattr(cmp, "_loaded_context", loaded)
    cand = cmp.candidates_for(tags=["gemma4:e4b-it-qat"])[0]
    cases = await cmp._run_one("http://127.0.0.1:11434/v1", cand, "", 3.0)
    assert cases["context"]["fits"] is False
    assert cmp.verdict(cases) == "FAIL"


@pytest.mark.asyncio
async def test_a_mismatched_digest_or_an_unserved_model_reports_no_numbers(isolated, monkeypatch, tmp_path):
    async def served(url):
        return ["gemma4:e4b-it-qat"], {"gemma4:e4b-it-qat": "sha256:000000000000ffff"}

    monkeypatch.setattr(cmp, "_served", served)
    out = tmp_path / "report.json"
    cands = cmp.candidates_for(tags=["gemma4:e4b-it-qat", "gemma4:e2b-it-qat"])
    code = await cmp.run("http://127.0.0.1:11434/v1", cands, [""], 3.0, False, out)
    report = json.loads(out.read_text())
    status = {r["tag"]: r for r in report["runs"]}
    assert code == 1
    assert status["gemma4:e4b-it-qat"]["status"] == "ARTIFACT_MISMATCH"
    assert status["gemma4:e2b-it-qat"]["status"] == "NOT_RUN"
    assert all("cases" not in r for r in report["runs"])
    assert _FakeClient.built == []


@pytest.mark.asyncio
async def test_a_public_endpoint_or_a_paid_key_refuses_to_start(isolated, monkeypatch, tmp_path):
    with pytest.raises(SystemExit):
        await cmp.run("https://api.openai.com/v1", [], [""], 3.0, False, tmp_path / "r.json")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    with pytest.raises(SystemExit):
        await cmp.run("http://127.0.0.1:11434/v1", [], [""], 3.0, False, tmp_path / "r.json")


@pytest.mark.asyncio
async def test_an_unknown_thinking_switch_refuses_to_start(isolated, tmp_path):
    with pytest.raises(SystemExit):
        await cmp.run("http://127.0.0.1:11434/v1", [], ["enable_thinking"], 3.0, False, tmp_path / "r.json")


def test_the_comparison_document_is_named_in_the_ci_change_filter():
    """Without this, a change to the document alone computes relevant=false,
    skips api-tests, and never runs the table check above. Reads the
    `grep -qE` pattern line itself, never a comment beside it."""
    workflow = (_HERE.parent.parent / ".github" / "workflows" / "test.yml").read_text()
    filter_lines = [line for line in workflow.splitlines() if "grep -qE" in line and "^(" in line]
    assert filter_lines
    assert any(r"docs/LOCAL_MODEL_COMPARISON\.md" in line for line in filter_lines)


@pytest.mark.asyncio
async def test_the_prompt_size_report_reads_the_real_prompt_and_tools():
    from services import ai_service

    report = await cmp.prompt_size_report()
    assert report["tool_count"] == len(ai_service.TUTOR_TOOLS)
    assert report["tools_chars"] == len(json.dumps(ai_service.TUTOR_TOOLS))
    assert report["static_chars"] > 10_000
    assert set(report["subject_chars"]) == {"mathematics", "living_books", "morning_time"}
    assert report["history_window_messages"] == ai_service._HISTORY_WINDOW
