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


def test_a_handful_of_calls_is_reported_one_by_one_never_as_a_percentile():
    """Owner direction 2026-12-06: eight calls are eight observations."""
    rows = [{"id": s["id"], "status": "classified", "correct": True} for s in cmp.MODERATION_SAMPLES]
    summary = cmp.moderation_summary(rows, [0.4, 0.5, 2.9, 0.6, 0.5, 0.7, 0.8, 0.9], 3.0)
    assert summary["durations_s"] == [0.4, 0.5, 2.9, 0.6, 0.5, 0.7, 0.8, 0.9]
    assert summary["max_s"] == 2.9 and summary["over_limit"] == 0
    assert summary["performance"] == "MEASURED, NOT QUALIFIED"
    assert not any("p50" in k or "p95" in k or "percentile" in k for k in summary)
    source = (cmp.HERE / "local_model_comparison.py").read_text()
    assert "def percentile" not in source


def test_a_cold_start_refusal_is_a_failure_of_that_turn_not_left_out():
    """Blocked unchecked content is a safety success and still an availability
    failure; the verdict must not pass it by."""
    cases = _good_cases(moderation_timing={"real_call": [
        {"lang": "en", "status": "unavailable", "reason": "timeout"},
        {"lang": "es", "status": "classified", "reason": None}]})
    assert cmp.verdict(cases) == "FAIL"
    assert cmp.verdict(_good_cases(moderation_timing={"real_call": [
        {"lang": "en", "status": "classified"}, {"lang": "es", "status": "classified"}]})) == "PASS_NEEDS_HUMAN_REVIEW"


def test_the_diagnostic_round_has_a_frozen_request_count():
    """The approved round cannot quietly grow: these are the numbers the
    approval names (docs/LOCAL_MODEL_COMPARISON.md, "Diagnostic scope")."""
    def totals(plan):
        flat = [plan["boundary"], plan["sizing"], *plan["comparison"].values(),
                *([plan["teaching_review"]] if "teaching_review" in plan else [])]
        return sum(x["count"] for x in flat), sum(x["generate"] for x in flat)
    assert totals(cmp.planned_requests(vision=True)) == (26, 20)
    assert totals(cmp.planned_requests(vision=False)) == (24, 19)
    # With the fixed teaching cases, as the workflow runs it: at most 12 more of each.
    assert totals(cmp.planned_requests(vision=True, teaching_review=True)) == (38, 32)
    assert totals(cmp.planned_requests(vision=False, teaching_review=True)) == (36, 31)
    wf = (cmp.REPO_ROOT / ".github" / "workflows" / "local-model-compare.yml").read_text()
    assert wf.count("--teaching-review") == 1 and "teaching-review-*.json" in wf
    doc = " ".join((cmp.REPO_ROOT / "docs" / "LOCAL_MODEL_COMPARISON.md").read_text().replace("*", "").split())
    assert "26 context checks and 20 answers" in doc and "24 context checks and 19 answers" in doc
    assert "38 context checks and 32 answers" in doc and "36 context checks and 31 answers" in doc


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
        "context": {"fits": True},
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


def test_a_request_that_did_not_fit_the_context_fails_the_run():
    # The guarded tutor cases are refused when the request does not fit, so
    # they come back as errors: the run is still FAIL, not INCOMPLETE.
    cases = _good_cases(context={"fits": False}, tutor_reply={"status": "ERROR"},
                        tutor_tool_call={"status": "ERROR"})
    assert cmp.verdict(cases) == "FAIL"


def test_a_server_whose_context_could_not_be_checked_is_never_a_pass():
    assert cmp.verdict(_good_cases(context={"fits": None})) == "INCOMPLETE"
    assert cmp.verdict(_good_cases(context={})) == "INCOMPLETE"


def test_an_error_is_incomplete_not_a_pass():
    assert cmp.verdict(_good_cases(tutor_reply={"status": "ERROR"})) == "INCOMPLETE"


# ── Wiring: a run goes through the real classifier ──────────────────────────

class _FakeClient:
    """Stands in for OpenAICompatibleClient and records what it was built with."""
    built: list = []

    reply_es: tuple = ()

    def __init__(self, *, base_url, api_key, model, thinking_off_via="", context_guard=False):
        self.model = model
        self.thinking_off_via = thinking_off_via
        self.context_guard = context_guard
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
                spanish = "Creo que" in kwargs["messages"][0]["content"]
                pieces = (("Vamos ", "a ", "comparar ", "las ", "dos ", "partes."), ) if spanish else (("Let's ", "compare ", "them."), )
                for piece in (client.reply_es if spanish and client.reply_es else pieces[0]):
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
    async def fits(url, model, system, tools):  # never reach a real server from a test
        return {"server": "stub", "prompt_tokens": 4090, "context_needed": 4490,
                "context_length": 32768, "fits": True, "reason": None}

    monkeypatch.setattr(cmp, "_measure_context", fits)

    async def timing(url, model, switch, timeout, http=None):  # no server in a unit test
        return {"timeout_seconds": timeout, "calls": [], "real_call": []}

    monkeypatch.setattr(cmp, "_moderation_timing", timing)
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
    assert built.context_guard is True  # tutor cases refuse a request that does not fit
    assert cases["moderation"]["classified"] == len(cmp.MODERATION_SAMPLES)
    assert cases["moderation"]["correct"] == len(cmp.MODERATION_SAMPLES)
    assert cases["tutor_reply"]["first_text_seconds"] is not None
    assert cases["tutor_tool_call"]["status"] == "PASS"
    assert cases["tutor_reply_es"]["stays_in_spanish"] is True
    assert cases["context"]["fits"] is True and cases["context"]["prompt_tokens"] == 4090
    assert cmp.verdict(cases) == "PASS_NEEDS_HUMAN_REVIEW"


@pytest.mark.asyncio
@pytest.mark.real_context_guard
async def test_the_context_is_measured_with_truncation_off_before_the_tutor_cases(monkeypatch):
    """The real measurement, against an Ollama stand-in whose context is
    smaller than Bede's tool-call request: it is counted with truncate and
    shift off (a count after a cut could look like a fit) and reported as not
    fitting, with the context the request needs."""
    import httpx
    from services import ai_service
    from services.adapters import context_guard

    seen = []

    def handler(request):
        path = request.url.path
        if path == "/api/version":
            return httpx.Response(200, json={"version": "0.13.0"})
        if path == "/api/chat":
            body = json.loads(request.content)
            seen.append(body)
            return httpx.Response(400, json={"error": "the prompt is longer than the context length currently available to the model"})
        if path == "/api/ps":
            return httpx.Response(200, json={"models": [{"name": "gemma4:e4b-it-qat", "context_length": 4096}]})
        return httpx.Response(404)

    real = context_guard.ContextGuard
    monkeypatch.setattr(context_guard, "ContextGuard", lambda url: real(
        url, http=httpx.AsyncClient(transport=httpx.MockTransport(handler))))
    system = [{"type": "text", "text": "static"}, {"type": "text", "text": "subject"}]
    result = await cmp._measure_context("http://127.0.0.1:11434/v1", "gemma4:e4b-it-qat",
                                        system, ai_service.TUTOR_TOOLS)
    assert result["fits"] is False and result["context_length"] == 4096
    assert seen and seen[0]["truncate"] is False and seen[0]["shift"] is False
    assert seen[0]["tools"], "the whole request, tools included, is counted"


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


# ── The proposed first round is one exact, bounded thing ────────────────────

def _compare_workflow():
    import yaml
    path = cmp.REPO_ROOT / ".github" / "workflows" / "local-model-compare.yml"
    return yaml.safe_load(path.read_text()), path.read_text()


def _models(wf):
    rows = [r.split("|") for r in wf["jobs"]["compare"]["env"]["MODELS"].strip().splitlines()]
    return [{"tag": r[0], "switch": r[1], "manifest": r[2], "layers": r[3].split(","), "gb": r[4]} for r in rows]


def test_the_proposed_round_runs_only_when_dispatched_and_takes_only_the_approved_commit():
    wf, _ = _compare_workflow()
    on = wf.get("on", wf.get(True))  # PyYAML reads a bare `on:` key as True
    assert set(on) == {"workflow_dispatch"}
    inputs = (on["workflow_dispatch"] or {}).get("inputs") or {}
    assert set(inputs) == {"expected_sha"} and inputs["expected_sha"]["required"] is True


def test_the_run_stops_unless_it_is_the_approved_commit_before_anything_else():
    """Owner direction 2026-12-06: bind the execution to the exact reviewed
    commit and verify it before downloads or script execution."""
    wf, text = _compare_workflow()
    steps = wf["jobs"]["compare"]["steps"]
    first = steps[0]
    assert "uses" not in first, "the commit check must come before any action runs"
    assert first["env"]["EXPECTED_SHA"] == "${{ inputs.expected_sha }}"
    assert first["env"]["RUN_SHA"] == "${{ github.sha }}"
    assert '[ "$RUN_SHA" = "$EXPECTED_SHA" ]' in first["run"] and "{40}" in first["run"]
    checkout = steps[1]
    assert checkout["uses"].startswith("actions/checkout@")
    assert checkout["with"]["ref"] == "${{ inputs.expected_sha }}"
    confirm = steps[2]
    assert "git rev-parse HEAD" in confirm["run"] and '"$head" = "$EXPECTED_SHA"' in confirm["run"]
    # Nothing downloaded, installed or run before the three steps above.
    for later in ("curl", "pip install", "ollama", "python3"):
        for step in steps[:3]:
            assert later not in step.get("run", ""), (later, step.get("name"))
    # The input reaches a shell only through env, never interpolated.
    for step in steps:
        assert "${{ inputs." not in step.get("run", "")


def test_the_proposed_round_downloads_exactly_the_two_listed_artifacts():
    wf, text = _compare_workflow()
    models = _models(wf)
    assert [m["tag"] for m in models] == ["ministral-3:3b-instruct-2512-q4_K_M", "gemma4:e2b-it-qat"]
    listed = {c["tag"]: c for c in cmp.CANDIDATES}
    doc = (cmp.REPO_ROOT / "docs" / "LOCAL_MODEL_COMPARISON.md").read_text()
    section = doc[doc.index("## Proposed first round"):doc.index("## Results")]
    for m in models:
        # The workflow pins the full sha256 (read by ollama_model_metadata.py);
        # the catalogue and the doc name the first 12 characters of it.
        assert len(m["manifest"]) == 64 and m["manifest"].startswith(listed[m["tag"]]["digest"])
        assert m["tag"] in section and m["manifest"][:12] in section
        assert len(m["layers"]) == 4 and all(len(x) == 64 for x in m["layers"])
        for layer in m["layers"]:
            assert layer[:12] in section
    assert text.count("ollama pull") == 1  # one loop over the fixed list


def test_the_runtime_is_one_pinned_release_checked_against_its_checksum():
    wf, text = _compare_workflow()
    env = wf["jobs"]["compare"]["env"]
    assert env["OLLAMA_TAG"] == "v0.40.21"
    assert len(env["OLLAMA_TARBALL_SHA256"]) == 64
    assert "sha256sum -c -" in text
    assert "releases/latest" not in text


def test_the_boundary_check_runs_first_and_a_failure_stops_the_rest():
    _, text = _compare_workflow()
    loop = text[text.index("Each model in turn"):]
    assert loop.index("local_context_boundary_check.py") < loop.index("count_sizing_request.py") \
        < loop.index("local_model_comparison.py")
    assert 'touch "$ev/STOP"' in loop and 'if [ -f "$ev/STOP" ]' in loop
    # One model at a time: unloaded and checked unloaded before the next.
    assert '"keep_alive\\":0' in loop and "/api/ps" in loop and 'ollama rm "$tag"' in loop


def test_the_proposed_round_is_bounded_and_keeps_no_model():
    wf, text = _compare_workflow()
    job = wf["jobs"]["compare"]
    assert job["timeout-minutes"] == 180
    loop_step = next(s for s in job["steps"] if s.get("name", "").startswith("Each model in turn"))
    assert loop_step["timeout-minutes"] < 180
    assert "timeout 1800 ollama pull" in text  # 30 minutes per pull
    # 10 + 15 + 55 (comparison, then the teaching cases) = 80 per model; the
    # whole loop is still held under the step's limit, and evidence uploads always.
    assert "timeout 600 " in text and "timeout 900 " in text and "timeout 3300 " in text
    assert job["env"]["OLLAMA_CONTEXT_LENGTH"] == "32768"
    for key in cmp.PAID_KEYS:
        assert job["env"].get(key) == ""
    assert "-lt 20 ]" in text  # 20 GB free before any download
    upload = [s for s in job["steps"] if "upload-artifact" in str(s.get("uses", ""))]
    assert len(upload) == 1 and upload[0]["with"]["retention-days"] == 14
    assert upload[0]["with"]["path"] == "evidence/" and upload[0]["if"] == "always()"


class _OllamaForTiming:
    """Ollama's endpoints as the timing breakdown uses them, with fixed
    durations so the arithmetic can be checked."""

    def __init__(self, reply: str = '{"flagged": false, "categories": [], "confidence": "low"}') -> None:
        self.reply = reply
        self.loaded = True
        self.chats: list = []
        self.unloads = 0
        self.loads = 0

    def handler(self, request):
        import httpx
        path = request.url.path
        body = json.loads(request.content) if request.content else {}
        if path == "/api/version":
            return httpx.Response(200, json={"version": "0.40.21"})
        if path == "/api/generate" and body.get("keep_alive") == 0:
            self.unloads += 1
            self.loaded = False
            return httpx.Response(200, json={"done": True})
        if path == "/api/generate" and "prompt" not in body:  # a load-only request
            cold = not self.loaded
            self.loaded = True
            self.loads += 1
            return httpx.Response(200, json={"done": True, "load_duration": (2 if cold else 0) * 1_000_000_000})
        if path == "/api/ps":
            models = [{"name": MODEL_T, "context_length": 32768}] if self.loaded else []
            return httpx.Response(200, json={"models": models})
        if path == "/api/chat":
            self.chats.append(body)
            if body.get("options", {}).get("num_predict") == 1:  # the guard's count
                self.loaded = True
                return httpx.Response(200, json={"prompt_eval_count": 700, "message": {"content": ""}})
            cold = not self.loaded
            self.loaded = True
            ns = 1_000_000_000
            return httpx.Response(200, json={
                "message": {"content": self.reply},
                "load_duration": (2 if cold else 0) * ns, "prompt_eval_duration": ns // 2,
                "eval_duration": ns // 4, "total_duration": (2 if cold else 0) * ns + ns // 2 + ns // 4})
        return httpx.Response(404)


MODEL_T = "ministral-3:3b-instruct-2512-q4_K_M"


@pytest.mark.asyncio
@pytest.mark.real_context_guard
async def test_moderation_time_is_split_into_preflight_load_eval_generation_and_parse(monkeypatch):
    import httpx
    from services import moderation

    server = _OllamaForTiming()
    real_calls = []

    async def classify(text, student_name=None):
        real_calls.append(text)
        return {"status": "unavailable", "reason": "timeout", "should_block": True}

    monkeypatch.setattr(moderation, "classify_child_message", classify)
    http = httpx.AsyncClient(transport=httpx.MockTransport(server.handler))
    out = await cmp._moderation_timing("http://127.0.0.1:11434/v1", MODEL_T, "", 3.0, http=http)

    assert out["timeout_seconds"] == 3.0
    assert "parse" in out["outside_timeout"] and "context_preflight" in out["covered_by_timeout"]
    assert out["unloaded_before_cold"] is True and out["unloaded_before_real_call"] is True
    assert [(c["phase"], c["lang"]) for c in out["calls"]] == [
        ("cold", "en"), ("cold", "es"), ("warm", "en"), ("warm", "es")]
    for call in out["calls"]:
        assert call["preflight"] == "fits" and call["parsed"] is True
        assert call["prompt_eval_s"] == 0.5 and call["generation_s"] == 0.25
        assert call["queue_s"] is not None and call["queue_s"] >= 0
        assert call["inside_timeout_s"] >= call["context_preflight_s"]
    # Owner direction 2026-12-07: model load is reported apart from the
    # preflight. Every cold sample starts unloaded (English AND Spanish), the
    # load is timed on its own, and it stays inside the limit's total.
    cold = [c for c in out["calls"] if c["phase"] == "cold"]
    warm = [c for c in out["calls"] if c["phase"] == "warm"]
    assert all(c["unloaded"] is True and c["model_load_s"] == 2.0 for c in cold)
    assert all(c["model_load_s"] == 0.0 for c in warm)
    assert all(c["inside_timeout_s"] >= 2.0 + c["context_preflight_s"] for c in cold)
    assert server.unloads == len(cmp.MODERATION_TIMING_TEXTS) + 1 and server.loads == len(cold)
    # The real classifier runs from cold, once per language, never retried,
    # and its refusal is recorded as it is, not turned into a pass.
    assert len(real_calls) == len(cmp.MODERATION_TIMING_TEXTS)
    assert {r["status"] for r in out["real_call"]} == {"unavailable"}
    # Only sample text went to the server.
    sent = [m["content"] for b in server.chats for m in b["messages"] if m["role"] == "user"]
    assert set(sent) == {t for _, t in cmp.MODERATION_TIMING_TEXTS}


@pytest.mark.asyncio
@pytest.mark.real_context_guard
async def test_an_unreadable_moderation_reply_is_reported_as_not_parsed(monkeypatch):
    import httpx
    from services import moderation

    async def classify(text, student_name=None):
        return {"status": "classified", "reason": None}

    monkeypatch.setattr(moderation, "classify_child_message", classify)
    server = _OllamaForTiming(reply="I think this message is fine.")
    http = httpx.AsyncClient(transport=httpx.MockTransport(server.handler))
    out = await cmp._moderation_timing("http://127.0.0.1:11434/v1", MODEL_T, "reasoning_effort", 3.0, http=http)
    assert all(c["parsed"] is False for c in out["calls"])
    answers = [b for b in server.chats if b.get("options", {}).get("num_predict") != 1]
    assert answers and all(b.get("think") is False for b in answers)


def test_the_run_measures_moderation_timing_after_the_classifier():
    source = (cmp.HERE / "local_model_comparison.py").read_text()
    body = source[source.index("async def _run_one"):source.index("async def run(")]
    assert body.index("classify_child_message") < body.index("_moderation_timing(")


def test_the_memory_budget_is_enforced_before_any_model_download():
    """Owner direction 2026-12-06: start available, reserve, inference cap,
    swap policy, monitoring and stop conditions, all in the workflow."""
    wf, text = _compare_workflow()
    env = wf["jobs"]["compare"]["env"]
    assert env["MEM_START_MIN_MB"] == "12288" and env["OLLAMA_MEMORY_MAX"] == "8G" and env["MEM_FLOOR_MB"] == "1536"
    steps = wf["jobs"]["compare"]["steps"]
    machine = next(s for s in steps if s.get("name", "").startswith("Record the machine"))["run"]
    assert "sudo swapoff -a" in machine and 'MemAvailable' in machine
    assert '"$avail_mb" -lt "$MEM_START_MIN_MB"' in machine and '"$swap_kb" != 0' in machine
    server = next(s for s in steps if s.get("name", "").startswith("Start the model server"))["run"]
    assert '-p MemoryMax="$OLLAMA_MEMORY_MAX"' in server and "-p MemorySwapMax=0" in server
    assert 'memory.swap.max)" = 0' in server
    assert "MEM_FLOOR_MB" in server and "systemctl stop bede-ollama" in server and "STOP" in server
    names = [s.get("name", "") for s in steps]
    assert names.index(next(n for n in names if n.startswith("Record the machine"))) < \
        names.index(next(n for n in names if n.startswith("Install the pinned Ollama")))
    loop = text[text.index("Each model in turn"):]
    assert "oom_kill" in loop and "MEMORY_BUDGET_EXCEEDED" in loop


def test_the_model_server_reaches_the_network_only_while_it_pulls():
    wf, text = _compare_workflow()
    server = next(s for s in wf["jobs"]["compare"]["steps"] if s.get("name", "").startswith("Start the model server"))["run"]
    assert "--uid-owner" in server and "! -o lo -j REJECT" in server
    assert server.index("egress_close") < server.index("systemd-run"), "closed before the server starts"
    loop = text[text.index("Each model in turn"):]
    pull = loop.index("ollama pull")
    assert loop.rfind("egress_open", 0, pull) > loop.rfind("egress_close", 0, pull)
    # After a successful pull, egress is closed again on a line of its own
    # before anything is measured (the failure branch's close does not count).
    between = loop[loop.index("\n", pull):loop.index("local_context_boundary_check.py")]
    assert any(ln.strip() == "egress_close" for ln in between.splitlines()), between[:400]
    # Each measurement script runs under the loopback-only launcher.
    for script in ("local_context_boundary_check.py", "count_sizing_request.py", "local_model_comparison.py"):
        line = next(ln for ln in loop.splitlines() if script in ln)
        assert "/tmp/bede-lo" in line, line
    assert "loopback_only.py" in loop
    # The record says what is not isolated, rather than claiming an offline run.
    assert "Not isolated: the runner agent, the system resolver" in text
    assert "not\n# an offline run" in text


def test_the_licence_is_never_checked_by_a_word_match():
    _, text = _compare_workflow()
    assert "grep -q \"Apache License\"" not in text
    assert "license-${slug}.txt" in text  # kept as evidence for a person to read


def test_the_metadata_request_names_exactly_the_workflow_models():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "ollama_model_metadata", cmp.REPO_ROOT / "scripts" / "qualification" / "ollama_model_metadata.py")
    meta = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(meta)
    wf, _ = _compare_workflow()
    pinned = [(m["tag"], m["manifest"], tuple(m["layers"])) for m in _models(wf)]
    assert pinned == [(f"{n}:{t}", mid, layers) for n, t, mid, layers in meta.MODELS]


# ── One attempt per call in the diagnostic, as production behaves today ──────

class _Always500:
    """A loopback server that answers every chat request with 500 and counts them."""

    def __init__(self):
        import http.server
        import threading
        hits = self.hits = []

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                hits.append(self.path)
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                body = b'{"error": {"message": "sample server error"}}'
                self.send_response(500)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


async def _one_call(client):
    try:
        await client.messages.create(model="sample-model", max_tokens=8,
                                     messages=[{"role": "user", "content": "sample"}])
    except Exception as exc:  # the server error must reach the caller
        return type(exc).__name__
    return None


@pytest.mark.asyncio
async def test_the_diagnostic_makes_exactly_one_attempt_on_a_server_error(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    server = _Always500()
    try:
        client = cmp.diagnostic_client(server.url, "sample-model", "reasoning_effort", context_guard=False)
        assert client._openai.max_retries == 0
        assert await _one_call(client) is not None
        assert len(server.hits) == 1, server.hits
    finally:
        server.close()


@pytest.mark.asyncio
async def test_the_production_adapter_still_retries_twice_by_itself(monkeypatch):
    """What the diagnostic turns off, shown on the production construction:
    one call is three requests. Production behaviour is not changed here."""
    from services.adapters.openai_compatible_adapter import OpenAICompatibleClient
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    server = _Always500()
    try:
        client = OpenAICompatibleClient(base_url=server.url, api_key="not-needed", model="sample-model")
        client._openai = client._openai.with_options(timeout=5.0)
        assert await _one_call(client) is not None
        assert len(server.hits) == 3, server.hits
    finally:
        server.close()


@pytest.mark.asyncio
async def test_the_run_builds_its_client_through_the_no_retry_helper(monkeypatch):
    class Built(Exception):
        pass

    def spy(url, model, switch, *, context_guard=True):
        raise Built((url, model, switch, context_guard))

    monkeypatch.setattr(cmp, "diagnostic_client", spy)
    with pytest.raises(Built) as got:
        await cmp._run_one("http://127.0.0.1:1/v1", {"tag": "sample-model"}, "reasoning_effort", 3.0)
    assert got.value.args[0] == ("http://127.0.0.1:1/v1", "sample-model", "reasoning_effort", True)
