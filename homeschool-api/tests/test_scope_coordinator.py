"""The scope coordinator (scripts/release_repair/coordinator.py).

These drive the real `apply` against a real SQLite store in a temp directory,
and the concurrency case uses real separate processes on one store file.
They prove the coordinator's rules; they do not prove a live CI loop.
"""
from __future__ import annotations

import ast
import json
import multiprocessing
from pathlib import Path

import pytest

import release_repair_helpers  # noqa: F401  (puts scripts/ on sys.path)
from release_repair import coordinator as co
from release_repair import controller, policy, state_store

REPO = Path(__file__).resolve().parents[2]
MAIN, HEAD1, HEAD2, MERGE1, MERGE2 = "a" * 40, "b" * 40, "c" * 40, "d" * 40, "e" * 40
POL = policy.load(REPO / "config" / "release-repair.json")


class Coord:
    def __init__(self, tmp: Path, now=1000.0):
        self.dir, self.now, self.n = tmp, now, 0
        self.store = state_store.Store(tmp)
        assert self.ev("start", cycle_id="coord", main_sha=MAIN)["accepted"]

    def ev(self, kind, event_id=None, **kw):
        self.n += 1
        return co.apply(self.store, {"kind": kind, "event_id": event_id or f"e{self.n}", **kw}, POL, self.now)

    @property
    def s(self):
        return self.store.get("state")

    def lease(self, scope):
        x = self.s["scopes"][scope]
        return {"lease_id": x["lease_id"], "generation": x["lease_generation"]}

    def lane_lease(self, lane):
        x = self.s["lanes"][lane]
        return {"lease_id": x["lease_id"], "generation": x["lease_generation"]}

    def open(self, name, paths, **kw):
        kw.setdefault("criteria", [{"id": "c1", "text": "the thing works"}])
        r = self.ev("open_scope", scope=name, paths=paths, **kw)
        assert r["accepted"], r
        return r

    def to_result(self, name, head=HEAD1, changed=None):
        assert self.ev("dispatch", scope=name, worker="w")["accepted"]
        paths = changed or [p.rstrip("/") + "/x.py" if p.endswith("/") else p for p in self.s["scopes"][name]["paths"]]
        r = self.ev("result", scope=name, lease=self.lease(name), base_sha=self.s["main_sha"],
                    head_sha=head, changed_paths=paths)
        assert r["accepted"], r

    def ready(self, name, head=HEAD1):
        for c in self.s["scopes"][name]["criteria"]:
            if c["phase"] != "integration":
                continue
            assert self.ev("evidence", scope=name, criterion=c["id"], source="ci", status="PASS",
                           ref="run/1", sha=head)["accepted"]
        for d in self.s["scopes"][name]["decisions_required"]:
            result = self.s["scopes"][name]["result"]
            assert self.ev("decision", scope=name, decision=d, actor="human:owner", outcome="approved",
                           reviewed_result={"head_sha": result["head_sha"], "base_sha": result["base_sha"]},
                           ref="pr comment")["accepted"]


# ── duplicate dispatch ───────────────────────────────────────────────────────
def test_a_live_scope_cannot_be_dispatched_twice(tmp_path):
    c = Coord(tmp_path)
    c.open("s", ["scripts/socratic_audit.py"])
    assert c.ev("dispatch", scope="s", worker="a")["accepted"]
    r = c.ev("dispatch", scope="s", worker="b")
    assert not r["accepted"] and r["reason"] == "already_dispatched"
    assert c.s["scopes"]["s"]["worker"] == "a"


def test_the_same_event_twice_is_applied_once(tmp_path):
    c = Coord(tmp_path)
    c.open("s", ["scripts/socratic_audit.py"])
    first = c.ev("dispatch", event_id="d1", scope="s", worker="a")
    again = c.ev("dispatch", event_id="d1", scope="s", worker="a")
    assert first["accepted"] and again["duplicate"] and again["accepted"]
    assert c.s["scopes"]["s"]["lease_generation"] == 1


def _dispatch_in_another_process(store_dir, worker, queue):
    store = state_store.Store(Path(store_dir))
    out = co.apply(store, {"kind": "dispatch", "event_id": f"d-{worker}", "scope": "s", "worker": worker},
                   policy.load(REPO / "config" / "release-repair.json"), 2000.0)
    queue.put(out["accepted"])


def test_two_processes_racing_to_dispatch_get_exactly_one_lease(tmp_path):
    c = Coord(tmp_path, now=2000.0)
    c.open("s", ["scripts/socratic_audit.py"])
    c.store.close()
    ctx = multiprocessing.get_context("spawn")
    q = ctx.Queue()
    procs = [ctx.Process(target=_dispatch_in_another_process, args=(str(tmp_path), f"w{i}", q)) for i in range(6)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(60)
    results = [q.get(timeout=5) for _ in procs]
    assert results.count(True) == 1, results
    store = state_store.Store(tmp_path)
    assert store.get("state")["scopes"]["s"]["lease_generation"] == 1


def _same_event_in_another_process(store_dir, worker, queue):
    store = state_store.Store(Path(store_dir))
    try:
        out = co.apply(store, {"kind": "dispatch", "event_id": "the-one-dispatch", "scope": "s", "worker": worker},
                       policy.load(REPO / "config" / "release-repair.json"), 2000.0)
        queue.put(("dup" if out["duplicate"] else "new", out["accepted"]))
    except Exception as exc:                     # noqa: BLE001
        queue.put(("raised", type(exc).__name__))


def test_the_same_event_sent_by_racing_processes_is_recorded_once_and_nobody_crashes(tmp_path):
    c = Coord(tmp_path, now=2000.0)
    c.open("s", ["scripts/socratic_audit.py"])
    c.store.close()
    ctx = multiprocessing.get_context("spawn")
    q = ctx.Queue()
    procs = [ctx.Process(target=_same_event_in_another_process, args=(str(tmp_path), f"w{i}", q)) for i in range(8)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(60)
    results = [q.get(timeout=5) for _ in procs]
    assert not [r for r in results if r[0] == "raised"], results
    assert [r[0] for r in results].count("new") == 1
    store = state_store.Store(tmp_path)
    assert [e["event_id"] for e in store.events()].count("the-one-dispatch") == 1


def test_an_event_recorded_between_the_check_and_the_insert_reads_as_a_duplicate(tmp_path):
    """Store.transact checks `seen` before taking the write lock, so a second
    writer can pass the check and then hit the unique event id. Forced here."""
    c = Coord(tmp_path)
    c.open("s", ["a.py"])
    other = state_store.Store(tmp_path)
    assert co.apply(other, {"kind": "dispatch", "event_id": "same", "scope": "s", "worker": "a"}, POL, 1000.0)["accepted"]
    real_seen, calls = c.store.seen, []

    def seen_misses_once(eid):
        calls.append(eid)
        return None if len(calls) == 1 else real_seen(eid)

    c.store.seen = seen_misses_once
    out = co.apply(c.store, {"kind": "dispatch", "event_id": "same", "scope": "s", "worker": "b"}, POL, 1000.0)
    assert out["duplicate"] and out["accepted"]
    assert c.s["scopes"]["s"]["worker"] == "a"


# ── ownership conflicts ──────────────────────────────────────────────────────
@pytest.mark.parametrize("a,b", [
    ("site/index.html", "site/index.html"),
    ("site/", "site/index.html"),
    ("site/**", "site/inquire/index.html"),
    ("homeschool-api/services/*.py", "homeschool-api/services/ai_service.py"),
])
def test_overlapping_ownership_is_refused_at_dispatch(tmp_path, a, b):
    c = Coord(tmp_path)
    c.open("one", [a])
    c.open("two", [b])
    assert c.ev("dispatch", scope="one", worker="w")["accepted"]
    r = c.ev("dispatch", scope="two", worker="w")
    assert not r["accepted"] and r["reason"].startswith("ownership_conflict:one:")


def test_a_shared_resource_is_exclusive(tmp_path):
    c = Coord(tmp_path)
    c.open("one", ["a.py"], resources=["render-demo-env"])
    c.open("two", ["b.py"], resources=["render-demo-env"])
    c.ev("dispatch", scope="one", worker="w")
    assert c.ev("dispatch", scope="two", worker="w")["reason"] == "ownership_conflict:one:resource:render-demo-env"


def test_independent_scopes_run_in_parallel(tmp_path):
    c = Coord(tmp_path)
    c.open("one", ["site/"])
    c.open("two", ["scripts/socratic_audit.py"])
    assert c.ev("dispatch", scope="one", worker="a")["accepted"]
    assert c.ev("dispatch", scope="two", worker="b")["accepted"]


def test_closing_a_scope_releases_its_files(tmp_path):
    c = Coord(tmp_path)
    c.open("one", ["x.py"], needs_integration=False)
    c.open("two", ["x.py"])
    c.to_result("one")
    c.ready("one")
    assert c.ev("dispatch", scope="two", worker="w")["reason"].startswith("ownership_conflict")
    assert c.ev("close", scope="one")["accepted"]
    assert c.ev("dispatch", scope="two", worker="w")["accepted"]


def test_a_result_that_changed_a_file_it_does_not_own_is_refused(tmp_path):
    c = Coord(tmp_path)
    c.open("s", ["site/"])
    c.ev("dispatch", scope="s", worker="w")
    r = c.ev("result", scope="s", lease=c.lease("s"), base_sha=MAIN, head_sha=HEAD1,
             changed_paths=["site/index.html", "homeschool-api/main.py"])
    assert r["reason"] == "write_outside_ownership:homeschool-api/main.py"


def test_dependencies_must_close_first(tmp_path):
    c = Coord(tmp_path)
    c.open("one", ["a.py"])
    c.open("two", ["b.py"], depends_on=["one"])
    assert c.ev("dispatch", scope="two", worker="w")["reason"] == "dependencies_not_closed:one"


# ── stale results ────────────────────────────────────────────────────────────
def test_an_expired_lease_can_be_reissued_and_the_old_worker_is_refused(tmp_path):
    c = Coord(tmp_path)
    c.open("s", ["a.py"])
    c.ev("dispatch", scope="s", worker="old", ttl=60)
    old = c.lease("s")
    c.now += 61
    assert c.ev("result", scope="s", lease=old, base_sha=MAIN, head_sha=HEAD1, changed_paths=["a.py"])["reason"] \
        == "lease_expired"
    assert c.ev("dispatch", scope="s", worker="new")["accepted"]
    assert c.s["scopes"]["s"]["lease_generation"] == 2
    assert c.ev("result", scope="s", lease=old, base_sha=MAIN, head_sha=HEAD1, changed_paths=["a.py"])["reason"] \
        == "stale_lease"
    assert c.ev("result", scope="s", lease=c.lease("s"), base_sha=MAIN, head_sha=HEAD1,
                changed_paths=["a.py"])["accepted"]


def test_a_result_built_on_an_old_main_is_refused(tmp_path):
    c = Coord(tmp_path)
    c.open("s", ["a.py"])
    c.ev("dispatch", scope="s", worker="w")
    assert c.ev("result", scope="s", lease=c.lease("s"), base_sha="f" * 40, head_sha=HEAD1,
                changed_paths=["a.py"])["reason"] == "stale_base"


def test_ci_evidence_must_be_for_the_recorded_result(tmp_path):
    c = Coord(tmp_path)
    c.open("s", ["a.py"])
    c.to_result("s", head=HEAD1)
    r = c.ev("evidence", scope="s", criterion="c1", source="ci", status="PASS", ref="run/9", sha=HEAD2)
    assert r["reason"] == "ci_evidence_not_for_the_current_result"


def test_a_workers_own_claim_is_never_evidence(tmp_path):
    c = Coord(tmp_path)
    c.open("s", ["a.py"])
    c.to_result("s")
    assert c.ev("evidence", scope="s", criterion="c1", source="agent", status="PASS",
                ref="I checked")["reason"] == "evidence_must_come_from_ci_or_a_person"
    assert c.s["scopes"]["s"]["evidence"] == {}


# ── restart recovery ─────────────────────────────────────────────────────────
def test_state_survives_a_restart(tmp_path):
    c = Coord(tmp_path)
    c.open("s", ["a.py"])
    c.ev("dispatch", scope="s", worker="w")
    lease = c.lease("s")
    c.store.close()
    reopened = state_store.Store(tmp_path)
    again = co.apply(reopened, {"kind": "dispatch", "event_id": "e-after", "scope": "s", "worker": "x"}, POL, 1000.0)
    assert again["reason"] == "already_dispatched"
    ok = co.apply(reopened, {"kind": "result", "event_id": "e-res", "scope": "s", "lease": lease, "base_sha": MAIN,
                             "head_sha": HEAD1, "changed_paths": ["a.py"]}, POL, 1000.0)
    assert ok["accepted"]


def test_a_snapshot_round_trip_verifies_and_keeps_the_record(tmp_path):
    c = Coord(tmp_path / "work")
    c.open("s", ["a.py"])
    c.ev("dispatch", scope="s", worker="w")
    c.store.export(tmp_path / "snap", cycle_id="coord", controller_revision="t", run_id="1", run_attempt="1")
    loaded = state_store.load(tmp_path / "snap", tmp_path / "work2", cycle_id="coord")
    assert loaded.get("state")["scopes"]["s"]["status"] == "DISPATCHED"
    (tmp_path / "snap" / "state.sqlite").write_bytes(b"tampered")
    with pytest.raises(state_store.SnapshotError):
        state_store.load(tmp_path / "snap", tmp_path / "work3", cycle_id="coord")


# ── serialized integration and deployment ────────────────────────────────────
def test_integration_is_one_scope_at_a_time_and_moves_everyone_elses_base(tmp_path):
    c = Coord(tmp_path)
    c.open("one", ["a.py"])
    c.open("two", ["b.py"])
    c.to_result("one", head=HEAD1)
    c.to_result("two", head=HEAD2)
    c.ready("one", HEAD1)
    c.ready("two", HEAD2)
    assert c.ev("request_lane", scope="one", lane="integration")["accepted"]
    assert c.ev("request_lane", scope="two", lane="integration")["reason"] == "integration_busy:one"
    assert c.ev("lane_done", scope="one", lane="integration", lease=c.lane_lease("integration"),
                merge_sha=MERGE1)["accepted"]
    assert c.s["main_sha"] == MERGE1
    two = c.s["scopes"]["two"]
    assert two["status"] == "DISPATCHED" and two["result"] is None and two["reason"] == "main_moved_rebase_needed"
    assert c.ev("result", scope="two", lease=c.lease("two"), base_sha=MAIN, head_sha=HEAD2,
                changed_paths=["b.py"])["reason"] == "stale_base"


def test_an_abandoned_integration_lease_can_be_taken_over_and_the_late_finish_is_refused(tmp_path):
    c = Coord(tmp_path)
    c.open("one", ["a.py"])
    c.open("two", ["b.py"])
    c.to_result("one", HEAD1)
    c.to_result("two", HEAD2)
    c.ready("one", HEAD1)
    c.ready("two", HEAD2)
    c.ev("request_lane", scope="one", lane="integration", ttl=30)
    late = c.lane_lease("integration")
    c.now += 31
    assert c.ev("request_lane", scope="two", lane="integration")["accepted"]
    assert c.s["scopes"]["one"]["status"] == "RESULT_RECORDED"
    assert c.ev("lane_done", scope="one", lane="integration", lease=late, merge_sha=MERGE1)["reason"] == "lane_not_held"


def test_deployment_is_its_own_serialized_lane(tmp_path):
    c = Coord(tmp_path)
    c.open("s", ["a.py"], needs_deployment=True)
    c.to_result("s")
    c.ready("s")
    c.ev("request_lane", scope="s", lane="integration")
    c.ev("lane_done", scope="s", lane="integration", lease=c.lane_lease("integration"), merge_sha=MERGE1)
    assert c.ev("close", scope="s")["reason"] == "not_closable_from_integrated"
    assert c.ev("request_lane", scope="s", lane="deployment")["accepted"]
    assert c.ev("lane_done", scope="s", lane="deployment", lease=c.lane_lease("deployment"), ref="deploy/1",
                deployed_sha=MERGE1)["accepted"]
    assert c.ev("close", scope="s")["accepted"]


def test_a_deployment_criterion_waits_for_the_published_main_and_gates_closing(tmp_path):
    c = Coord(tmp_path)
    c.open("s", ["a.py"], needs_deployment=True,
           criteria=[{"id": "built", "text": "x"}, {"id": "live", "text": "live check", "phase": "deployment"}])
    c.to_result("s")
    c.ready("s")                                   # only the integration-phase criterion
    assert c.ev("evidence", scope="s", criterion="live", source="ci", status="PASS", ref="r",
                sha=HEAD1)["reason"] == "deployment_evidence_before_the_deployment_finished"
    assert c.ev("request_lane", scope="s", lane="integration")["accepted"]
    c.ev("lane_done", scope="s", lane="integration", lease=c.lane_lease("integration"), merge_sha=MERGE1)
    c.ev("request_lane", scope="s", lane="deployment")
    c.ev("lane_done", scope="s", lane="deployment", lease=c.lane_lease("deployment"), ref="deploy/1",
         deployed_sha=MERGE1)
    assert c.ev("close", scope="s")["reason"] == "not_closable:criterion_live_not_run"
    assert c.ev("evidence", scope="s", criterion="live", source="ci", status="PASS", ref="r", sha=MERGE1)["accepted"]
    assert c.ev("close", scope="s")["accepted"]


def test_a_scope_that_does_not_deploy_cannot_declare_a_deployment_criterion(tmp_path):
    c = Coord(tmp_path)
    r = c.ev("open_scope", scope="s", paths=["a.py"], criteria=[{"id": "x", "text": "y", "phase": "deployment"}])
    assert r["reason"] == "deployment_criterion_on_a_scope_that_does_not_deploy"


def test_integration_needs_every_criterion_and_decision(tmp_path):
    c = Coord(tmp_path)
    c.open("s", ["a.py"], criteria=[{"id": "c1", "text": "x"}, {"id": "c2", "text": "y"}])
    c.to_result("s")
    c.ev("evidence", scope="s", criterion="c1", source="ci", status="PASS", ref="r", sha=HEAD1)
    c.ev("evidence", scope="s", criterion="c2", source="human", status="NOT_RUN", ref="device not available")
    r = c.ev("request_lane", scope="s", lane="integration")
    assert r["reason"] == "not_ready:criterion_c2_not_run"


# ── human decisions ──────────────────────────────────────────────────────────
@pytest.mark.parametrize("path,decision", [
    ("site/", "owner_review"),
    ("scripts/release_repair/coordinator.py", "owner_review"),
    ("homeschool-api/routers/auth.py", "owner_review"),
    ("homeschool-api/services/ai_service.py", "academic"),
    ("homeschool-api/data/composer_catalog.json", "academic"),
])
def test_protected_sensitive_and_teaching_paths_need_a_person(tmp_path, path, decision):
    c = Coord(tmp_path)
    c.open("s", [path])
    assert decision in c.s["scopes"]["s"]["decisions_required"]


@pytest.mark.parametrize("path", ["homeschool-api/routers/*", "homeschool-api/routers/a*.py", "*.html",
                                  "homeschool-api/core/*.py"])
def test_a_wildcard_that_reaches_a_protected_or_sensitive_file_needs_the_owner(tmp_path, path):
    c = Coord(tmp_path)
    c.open("s", [path])
    assert "owner_review" in c.s["scopes"]["s"]["decisions_required"]


def test_an_agent_cannot_record_a_human_decision(tmp_path):
    c = Coord(tmp_path)
    c.open("s", ["site/"])
    c.to_result("s", changed=["site/index.html"])
    r = c.ev("decision", scope="s", decision="owner_review", actor="agent:claude", outcome="approved",
             reviewed_result={"head_sha": HEAD1, "base_sha": MAIN}, ref="r")
    assert r["reason"] == "decisions_are_made_by_people"


def test_integration_waits_for_the_owner_on_a_site_change(tmp_path):
    c = Coord(tmp_path)
    c.open("s", ["site/"])
    c.to_result("s", changed=["site/index.html"])
    c.ev("evidence", scope="s", criterion="c1", source="ci", status="PASS", ref="r", sha=HEAD1)
    assert c.ev("request_lane", scope="s", lane="integration")["reason"] == "not_ready:decision_owner_review_missing"
    c.ev("decision", scope="s", decision="owner_review", actor="human:owner", outcome="rejected",
         reviewed_result={"head_sha": HEAD1, "base_sha": MAIN}, ref="r")
    assert c.s["scopes"]["s"]["status"] == "BLOCKED"


# ── CI failures go to the repair controller ──────────────────────────────────
def _repair_summary(task_id, status):
    return {"kind": "ReleaseRepairSummary", "tasks": {task_id: {"status": status}}}


def test_a_ci_failure_is_referenced_by_repair_task_id_and_only_a_finished_repair_unblocks(tmp_path):
    c = Coord(tmp_path)
    c.open("s", ["a.py"])
    c.to_result("s")
    assert c.ev("ci_failure", scope="s", repair_task_id="t001-x")["accepted"]
    assert c.s["scopes"]["s"]["status"] == "BLOCKED_ON_REPAIR"
    assert c.ev("repair_outcome", scope="s", repair_task_id="t001-x",
                repair_summary=_repair_summary("t001-x", "REPAIRING"))["reason"] == "repair_task_still_running"
    assert c.ev("repair_outcome", scope="s", repair_task_id="t001-x",
                repair_summary={"tasks": {"t001-x": {"status": "FIXED"}}})["reason"] == "not_a_repair_controller_summary"
    assert c.ev("repair_outcome", scope="s", repair_task_id="t001-x",
                repair_summary=_repair_summary("t001-x", "FIXED"))["accepted"]
    s = c.s["scopes"]["s"]
    assert s["status"] == "DISPATCHED" and s["result"] is None and s["repair_task_ids"] == []


def test_an_exhausted_repair_blocks_the_scope(tmp_path):
    c = Coord(tmp_path)
    c.open("s", ["a.py"])
    c.to_result("s")
    c.ev("ci_failure", scope="s", repair_task_id="t002-y")
    c.ev("repair_outcome", scope="s", repair_task_id="t002-y", repair_summary=_repair_summary("t002-y", "BUDGET_EXHAUSTED"))
    assert c.s["scopes"]["s"]["status"] == "BLOCKED"


def test_the_repair_summary_shape_is_the_real_controllers(tmp_path):
    from release_repair_helpers import Cycle
    cyc = Cycle(tmp_path / "repair")
    real = controller.summary(cyc.store)
    tid = next(iter(real["tasks"]))
    c = Coord(tmp_path / "coord")
    c.open("s", ["a.py"])
    c.to_result("s")
    c.ev("ci_failure", scope="s", repair_task_id=tid)
    r = c.ev("repair_outcome", scope="s", repair_task_id=tid, repair_summary=real)
    assert r["reason"] == "repair_task_still_running"     # the real summary is read, its task is not terminal


def test_the_coordinator_never_writes_the_repair_controllers_state():
    """It imports nothing that writes the repair store: no controller, no intake."""
    tree = ast.parse((REPO / "scripts" / "release_repair" / "coordinator.py").read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            imported |= {a.name for a in node.names} | {node.module or ""}
        elif isinstance(node, ast.Import):
            imported |= {a.name for a in node.names}
    assert not imported & {"controller", "intake", "build_event", "release_repair.controller"}
    assert {"leases", "state_store", "gates"} <= imported


# ── the CLI ──────────────────────────────────────────────────────────────────
def test_the_cli_applies_an_event_file(tmp_path, capsys):
    events = [{"kind": "start", "event_id": "s0", "cycle_id": "coord", "main_sha": MAIN},
              {"kind": "open_scope", "event_id": "o1", "scope": "s", "paths": ["a.py"],
               "criteria": [{"id": "c1", "text": "x"}]},
              {"kind": "dispatch", "event_id": "d1", "scope": "s", "worker": "w"},
              {"kind": "dispatch", "event_id": "d2", "scope": "s", "worker": "w2"}]
    f = tmp_path / "ev.json"
    f.write_text(json.dumps(events))
    assert co.main(["--store", str(tmp_path / "store"), "--event", str(f)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert [a["accepted"] for a in out["ack"]] == [True, True, True, False]
    assert out["summary"]["scopes"]["s"]["status"] == "DISPATCHED"


# ── regressions requested in review of #1009 ─────────────────────────────────
def _integrate_other(c, name="other", head=HEAD2, merge=MERGE2):
    """Integrate an unrelated scope so `main` moves."""
    c.open(name, [f"{name}.py"])
    c.to_result(name, head=head)
    c.ready(name, head)
    assert c.ev("request_lane", scope=name, lane="integration")["accepted"]
    assert c.ev("lane_done", scope=name, lane="integration", lease=c.lane_lease("integration"),
                merge_sha=merge)["accepted"]


def _target(head, base=MAIN):
    return {"head_sha": head, "base_sha": base}


def test_a_decision_needs_a_result_a_matching_review_target_and_a_reference(tmp_path):
    c = Coord(tmp_path)
    c.open("s", ["site/"])
    d = dict(scope="s", decision="owner_review", actor="human:owner", outcome="approved", ref="r")
    assert c.ev("decision", reviewed_result=_target(HEAD1), **d)["reason"] == "decision_requires_a_recorded_result"
    c.to_result("s", head=HEAD1, changed=["site/index.html"])
    assert c.ev("decision", **d)["reason"] == "decision_not_for_the_current_result"
    assert c.ev("decision", reviewed_result=_target(HEAD2), **d)["reason"] == "decision_not_for_the_current_result"
    assert c.ev("decision", reviewed_result=_target(HEAD1, base=MERGE1), **d)["reason"] \
        == "decision_not_for_the_current_result"
    assert c.ev("decision", reviewed_result=_target(HEAD1), **{**d, "ref": ""})["reason"] == "decision_ref_required"
    assert c.ev("decision", reviewed_result=_target(HEAD1), **d)["accepted"]
    assert c.s["scopes"]["s"]["decisions"]["owner_review"]["reviewed_result"] == _target(HEAD1)


@pytest.mark.parametrize("cause", ["main_moved", "repair"])
@pytest.mark.parametrize("decision", ["owner_review", "academic"])
def test_a_replacement_result_requires_fresh_review(tmp_path, cause, decision):
    c = Coord(tmp_path)
    c.open("s", ["a.py"], decisions=[decision])
    c.to_result("s", HEAD1)
    c.ready("s", HEAD1)
    old_target = {"head_sha": HEAD1, "base_sha": MAIN}
    if cause == "main_moved":
        c.open("other", ["b.py"])
        c.to_result("other", HEAD2)
        c.ready("other", HEAD2)
        assert c.ev("request_lane", scope="other", lane="integration")["accepted"]
        assert c.ev("lane_done", scope="other", lane="integration", lease=c.lane_lease("integration"),
                    merge_sha=MERGE1)["accepted"]
    else:
        assert c.ev("ci_failure", scope="s", repair_task_id="t-review")["accepted"]
        assert c.ev("repair_outcome", scope="s", repair_task_id="t-review",
                    repair_summary=_repair_summary("t-review", "FIXED"))["accepted"]
    assert c.s["scopes"]["s"]["decisions"] == {}
    assert c.ev("result", scope="s", lease=c.lease("s"), base_sha=c.s["main_sha"], head_sha=HEAD2,
                changed_paths=["a.py"])["accepted"]
    assert c.ev("evidence", scope="s", criterion="c1", source="ci", status="PASS", ref="run/new",
                sha=HEAD2)["accepted"]
    stale = c.ev("decision", scope="s", decision=decision, actor="human:owner", outcome="approved",
                 reviewed_result=old_target, ref="old-review")
    assert not stale["accepted"] and stale["reason"] == "decision_not_for_the_current_result"
    blocked = c.ev("request_lane", scope="s", lane="integration")
    assert not blocked["accepted"] and blocked["reason"] == f"not_ready:decision_{decision}_missing"
    result = c.s["scopes"]["s"]["result"]
    assert c.ev("decision", scope="s", decision=decision, actor="human:owner", outcome="approved",
                reviewed_result={"head_sha": result["head_sha"], "base_sha": result["base_sha"]},
                ref="new-review")["accepted"]
    assert c.ev("request_lane", scope="s", lane="integration")["accepted"]


@pytest.mark.parametrize("approved_target", [
    None,
    {"head_sha": HEAD1, "base_sha": MAIN},
    {"head_sha": HEAD2, "base_sha": MAIN},
])
def test_readiness_rejects_unbound_or_stale_approval(approved_target):
    s = {"result": {"head_sha": HEAD2, "base_sha": MERGE1}, "criteria": [], "evidence": {},
         "decisions_required": ["owner_review"],
         "decisions": {"owner_review": {"outcome": "approved", "reviewed_result": approved_target}},
         "repair_task_ids": []}
    assert co._ready_problems(s) == ["decision_owner_review_stale"]


def _deployable(c, name="s"):
    c.open(name, ["a.py"], needs_deployment=True,
           criteria=[{"id": "built", "text": "x"}, {"id": "live", "text": "live check", "phase": "deployment"}])
    c.to_result(name)
    c.ready(name)
    c.ev("request_lane", scope=name, lane="integration")
    c.ev("lane_done", scope=name, lane="integration", lease=c.lane_lease("integration"), merge_sha=MERGE1)


def test_a_deployment_records_the_exact_revision_it_published(tmp_path):
    c = Coord(tmp_path)
    _deployable(c)
    assert c.ev("request_lane", scope="s", lane="deployment")["accepted"]
    lease = c.lane_lease("deployment")
    assert c.ev("lane_done", scope="s", lane="deployment", lease=lease, ref="d")["reason"] \
        == "deployed_sha_must_be_40_hex"
    assert c.ev("lane_done", scope="s", lane="deployment", lease=lease, ref="d",
                deployed_sha=HEAD2)["reason"] == "deployed_sha_is_not_the_requested_revision"
    assert c.ev("lane_done", scope="s", lane="deployment", lease=lease, ref="d", deployed_sha=MERGE1)["accepted"]
    assert c.s["scopes"]["s"]["deployed_sha"] == MERGE1


def test_deployment_evidence_is_for_the_deployed_revision_even_after_main_moves(tmp_path):
    c = Coord(tmp_path)
    _deployable(c)
    c.ev("request_lane", scope="s", lane="deployment")
    assert c.ev("evidence", scope="s", criterion="live", source="ci", status="PASS", ref="early",
                sha=MERGE1)["reason"] == "deployment_evidence_before_the_deployment_finished"
    c.ev("lane_done", scope="s", lane="deployment", lease=c.lane_lease("deployment"), ref="d", deployed_sha=MERGE1)
    _integrate_other(c, head="9" * 40, merge=MERGE2)            # main moves on after the deploy
    assert c.ev("evidence", scope="s", criterion="live", source="ci", status="PASS", ref="wrong",
                sha=MERGE2)["reason"] == "deployment_evidence_not_for_the_deployed_revision"
    assert c.ev("evidence", scope="s", criterion="live", source="ci", status="PASS", ref="right",
                sha=MERGE1)["accepted"]
    assert c.ev("close", scope="s")["accepted"]


# Ownership matching and overlap, against a brute-force ground truth.
def _owns(pattern, path):
    return co.owns({"paths": [pattern]}, path)


@pytest.mark.parametrize("pattern,path", [
    ("site/*/", "site/inquire/index.html"),        # a directory pattern with a wildcard
    ("homeschool-api/*/", "homeschool-api/services/ai_service.py"),
])
def test_a_wildcard_directory_pattern_owns_what_is_under_it(pattern, path):
    assert _owns(pattern, path)


@pytest.mark.parametrize("a,b,expected", [
    ("site/*.css", "site/*.html", False),          # same stem, disjoint endings
    ("site/a*", "site/b*", False),
    ("*.md", "docs/*.py", False),
    ("site/*/", "site/inquire/index.html", True),
    ("site/*.css", "site/*/x.css", True),
    ("homeschool-api/*/ai_*.py", "homeschool-api/services/*", True),
    ("[ab]*", "b/x", True),
    ("[!a]*", "a/x", False),
])
def test_overlap_is_exact_for_intersecting_wildcards(a, b, expected):
    assert co.overlaps(a, b) is expected
    assert co.overlaps(b, a) is expected


def test_overlap_agrees_with_brute_force_over_a_small_alphabet():
    import itertools
    toks = ["a", "b", "/", "*", "?", "[ab]", "[!a]"]
    pats = sorted({"".join(p) for n in range(1, 4) for p in itertools.product(toks, repeat=n)})
    strs = ["".join(p) for n in range(1, 7) for p in itertools.product("ab/", repeat=n)]
    owned = {p: frozenset(s for s in strs if _owns(p, s)) for p in pats}
    wrong = []
    for a, b in itertools.combinations(pats, 2):
        truth = bool(owned[a] & owned[b])
        if truth and not co.overlaps(a, b):
            wrong.append(("missed", a, b))
        # a claimed overlap must be real; strings up to length 6 are enough for patterns this short
        if co.overlaps(a, b) and not truth:
            wrong.append(("invented", a, b))
    assert not wrong, wrong[:10]


def test_no_tracked_path_contains_a_pattern_character():
    """`owns` reads every pattern only as a pattern. That is exact only while no
    tracked file name contains *, ?, [ or ]."""
    import subprocess
    try:
        files = subprocess.run(["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    assert not [f for f in files.splitlines() if any(ch in f for ch in "*?[]")]
