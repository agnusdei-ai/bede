"""The scope coordinator: named pieces of release work, one writer per file.

A small layer over the repair loop's own parts (docs/release/SCOPE_COORDINATOR.md).
It reuses `leases.issue`/`leases.check` and `state_store.Store` unchanged and
keeps its own store, so it never writes the repair controller's state. A CI
failure is handed to the repair controller and referenced here only by that
controller's task id; this module never decides whether a repair worked.

What it tracks per scope: dependencies, acceptance criteria, the files and
shared resources it owns, the human decisions it needs, its evidence, and the
repair task ids blocking it.

What it enforces, in its own store:
  - a scope is dispatched to one worker at a time (a second dispatch while the
    lease is live is refused; an expired lease may be re-issued, and the old
    worker's late result is then refused);
  - no two active scopes own overlapping paths or the same resource;
  - a result must come from the current lease, be based on the current main,
    and change only paths the scope owns;
  - one scope at a time holds the integration lane, and one the deployment lane;
  - evidence comes from CI or a person, never from a worker's own claim;
  - a scope that touches a protected, sensitive or teaching path needs the
    owner's (or an academic reviewer's) recorded decision before integration.

What it does NOT enforce, stated so nobody relies on it: it cannot stop a
person or agent from editing a file without asking it first (it refuses the
RESULT, not the edit), it cannot authenticate who sent an event (a recorded
human decision is as trustworthy as whoever is allowed to submit events), and,
like the repair store, a snapshot passed between CI runs as an artifact has
no compare-and-swap, so two writers racing on copies is detected, not
prevented. Within one store file, writes are serialized by SQLite.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import sqlite3
import sys
import time
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from release_repair import gates, leases  # noqa: E402
from release_repair import policy as policy_mod  # noqa: E402
from release_repair import state_store  # noqa: E402

DISPATCH_TTL = 4 * 3600
LANE_TTL = 3600
LANES = ("integration", "deployment")
DECISION_KINDS = ("owner_review", "academic", "device", "security", "release")
EVIDENCE_SOURCES = ("ci", "human")
EVIDENCE_STATUSES = ("PASS", "FAIL", "NOT_RUN")
PHASES = ("integration", "deployment")      # when a criterion can first be checked
# Teaching content: what Bede says to a child. Changes need an academic decision.
TEACHING_PATHS = ("homeschool-api/services/ai_service.py", "homeschool-api/services/*_catalog.py",
                  "homeschool-api/data/**", "homeschool-api/constitution/**")
ACTIVE = ("DISPATCHED", "RESULT_RECORDED", "BLOCKED_ON_REPAIR", "INTEGRATING", "INTEGRATED", "DEPLOYING")
REPAIR_SUCCESS = ("FIXED", "INTEGRATED")


class Refused(Exception):
    pass


# ── paths ────────────────────────────────────────────────────────────────────
# A path pattern is always read as an fnmatch.fnmatchcase pattern ("*" also
# crosses "/"); a pattern ending in "/" also owns everything under it. No tracked
# path contains *, ?, [ or ], so a pattern is never also read as a literal name.
# Two patterns overlap exactly when some path is owned by both, decided by
# walking their token lists together.
_STAR = ("star",)


def _glob_tokens(pat: str) -> list:
    """fnmatch's grammar: *, ?, [set], [!set] (a "]" first in a set is literal;
    an unclosed "[" is a literal "[")."""
    out, i, n = [], 0, len(pat)
    while i < n:
        ch = pat[i]
        i += 1
        if ch == "*":
            if not out or out[-1] != _STAR:
                out.append(_STAR)
        elif ch == "?":
            out.append(("set", True, frozenset()))          # any one character
        elif ch == "[":
            j = i
            if j < n and pat[j] == "!":
                j += 1
            if j < n and pat[j] == "]":
                j += 1
            while j < n and pat[j] != "]":
                j += 1
            if j >= n:
                out.append(("set", False, frozenset("[")))
                continue
            body, i = pat[i:j], j + 1
            negate = body.startswith("!")
            body = body[1:] if negate else body
            chars, k = set(), 0
            while k < len(body):
                if k + 2 < len(body) and body[k + 1] == "-":
                    lo, hi = ord(body[k]), ord(body[k + 2])
                    chars.update(chr(c) for c in range(lo, hi + 1))
                    k += 3
                else:
                    chars.add(body[k])
                    k += 1
            out.append(("set", negate, frozenset(chars)))
        else:
            out.append(("set", False, frozenset(ch)))
    return out


def _alternatives(pat: str) -> list[list]:
    """Every token list whose matches together make up what `pat` owns (see `owns`)."""
    tokens = _glob_tokens(pat)
    return [tokens + [_STAR]] if pat.endswith("/") else [tokens]


def _chars_meet(x, y) -> bool:
    """Is there one character both single-character tokens accept?"""
    (_, nx, cx), (_, ny, cy) = x, y
    if not nx and not ny:
        return bool(cx & cy)
    if nx and ny:
        return True                      # two complements of finite sets always share a character
    pos, neg = (cx, cy) if not nx else (cy, cx)
    return bool(pos - neg)


def _intersect(a: list, b: list) -> bool:
    seen, todo = set(), [(0, 0)]
    while todo:
        i, j = todo.pop()
        if (i, j) in seen:
            continue
        seen.add((i, j))
        if i == len(a) and j == len(b):
            return True
        ta = a[i] if i < len(a) else None
        tb = b[j] if j < len(b) else None
        if ta == _STAR:
            todo.append((i + 1, j))              # the star matches nothing more
        if tb == _STAR:
            todo.append((i, j + 1))
        if ta is None or tb is None:
            continue
        # consume one character on both sides; a star stays put while it consumes
        ca = ("set", True, frozenset()) if ta == _STAR else ta
        cb = ("set", True, frozenset()) if tb == _STAR else tb
        if _chars_meet(ca, cb):
            todo.append((i if ta == _STAR else i + 1, j if tb == _STAR else j + 1))
    return False


def overlaps(a: str, b: str) -> bool:
    """Exact: True when some path is owned by both patterns."""
    return any(_intersect(x, y) for x in _alternatives(a) for y in _alternatives(b))


def owns(scope: dict, path: str) -> bool:
    for pat in scope["paths"]:
        if fnmatch.fnmatchcase(path, pat + "*" if pat.endswith("/") else pat):
            return True
    return False


def required_decisions(paths: list[str], declared: list[str], pol) -> list[str]:
    need = set(declared)
    guarded = [] if pol is None else list(pol.data["protected_paths"]) + list(pol.data["sensitive_paths"])
    for p in paths:
        if any(overlaps(p, g) for g in guarded):
            need.add("owner_review")
        if any(overlaps(p, t) for t in TEACHING_PATHS):
            need.add("academic")
    return sorted(need)


# ── handlers ─────────────────────────────────────────────────────────────────
def _scope(state, name):
    if name not in state["scopes"]:
        raise Refused("unknown_scope")
    return state["scopes"][name]


def h_start(state, ev, pol, now):
    if state is not None:
        raise Refused("coordinator_already_started")
    sha = ev["main_sha"]
    if len(sha) != 40:
        raise Refused("main_sha_must_be_40_hex")
    return {"cycle_id": ev["cycle_id"], "main_sha": sha, "scopes": {}, "lanes": {l: None for l in LANES},
            "history": [{"kind": "started", "main_sha": sha, "at": now}]}


def h_open(state, ev, pol, now):
    name = ev["scope"]
    if name in state["scopes"]:
        raise Refused("scope_exists")
    criteria = ev.get("criteria") or []
    if not criteria or any(not c.get("id") or not c.get("text") for c in criteria):
        raise Refused("criteria_required")
    if len({c["id"] for c in criteria}) != len(criteria):
        raise Refused("criteria_ids_must_be_unique")
    if any(c.get("phase", "integration") not in PHASES for c in criteria):
        raise Refused("unknown_criterion_phase")
    if any(c.get("phase") == "deployment" for c in criteria) and not ev.get("needs_deployment"):
        raise Refused("deployment_criterion_on_a_scope_that_does_not_deploy")
    paths, resources = list(ev.get("paths") or []), list(ev.get("resources") or [])
    if not paths and not resources:
        raise Refused("ownership_required")
    for dep in ev.get("depends_on") or []:
        if dep not in state["scopes"]:
            raise Refused(f"unknown_dependency:{dep}")
    declared = list(ev.get("decisions") or [])
    if any(d not in DECISION_KINDS for d in declared):
        raise Refused("unknown_decision_kind")
    state["scopes"][name] = {
        "name": name, "summary": ev.get("summary", ""), "status": "OPEN",
        "depends_on": list(ev.get("depends_on") or []), "paths": paths, "resources": resources,
        "criteria": [{"id": c["id"], "text": c["text"], "phase": c.get("phase", "integration")}
                     for c in criteria],
        "decisions_required": required_decisions(paths, declared, pol), "decisions": {},
        "needs_integration": bool(ev.get("needs_integration", True)),
        "needs_deployment": bool(ev.get("needs_deployment", False)),
        "worker": None, "lease_id": None, "lease_generation": 0, "lease_expires_at": 0,
        "result": None, "claims": [], "evidence": {}, "repair_task_ids": [], "reason": None,
        "integrated_sha": None, "deploy_target": None, "deployed_sha": None,
    }
    return state


def _conflicts(state, scope) -> list[str]:
    out = []
    for other in state["scopes"].values():
        if other["name"] == scope["name"] or other["status"] not in ACTIVE:
            continue
        for p in scope["paths"]:
            for q in other["paths"]:
                if overlaps(p, q):
                    out.append(f"{other['name']}:{q}")
        out += [f"{other['name']}:resource:{r}" for r in scope["resources"] if r in other["resources"]]
    return out


def h_dispatch(state, ev, pol, now):
    s = _scope(state, ev["scope"])
    if s["status"] == "DISPATCHED" and now <= s["lease_expires_at"]:
        raise Refused("already_dispatched")
    if s["status"] not in ("OPEN", "DISPATCHED"):
        raise Refused(f"not_dispatchable_from_{s['status'].lower()}")
    pending = [d for d in s["depends_on"] if state["scopes"][d]["status"] != "CLOSED"]
    if pending:
        raise Refused("dependencies_not_closed:" + ",".join(pending))
    clash = _conflicts(state, s)
    if clash:
        raise Refused("ownership_conflict:" + ";".join(sorted(set(clash))))
    lease = leases.issue(s, now, int(ev.get("ttl", DISPATCH_TTL)))
    s.update(status="DISPATCHED", worker=ev.get("worker"), lease_id=lease["lease_id"],
             lease_generation=lease["generation"], lease_expires_at=lease["expires_at"], reason=None)
    return state


def h_result(state, ev, pol, now):
    s = _scope(state, ev["scope"])
    if s["status"] != "DISPATCHED":
        raise Refused(f"no_result_expected_in_{s['status'].lower()}")
    bad = leases.check(s, ev.get("lease"), now)
    if bad:
        raise Refused(bad)
    if ev.get("base_sha") != state["main_sha"]:
        raise Refused("stale_base")
    changed = list(ev.get("changed_paths") or [])
    outside = [p for p in changed if not owns(s, p)]
    if outside:
        raise Refused("write_outside_ownership:" + ",".join(outside))
    head = ev.get("head_sha") or ""
    if len(head) != 40:
        raise Refused("head_sha_must_be_40_hex")
    s["decisions"] = {}                  # every accepted result needs fresh decisions; the log keeps the old ones
    s["result"] = {"head_sha": head, "base_sha": ev["base_sha"], "branch": ev.get("branch"),
                   "changed_paths": changed, "at": now}
    s["claims"].append({"summary": str(ev.get("summary", ""))[:500], "at": now})   # a claim, never evidence
    s["status"] = "RESULT_RECORDED"
    return state


def h_evidence(state, ev, pol, now):
    s = _scope(state, ev["scope"])
    if ev.get("source") not in EVIDENCE_SOURCES:
        raise Refused("evidence_must_come_from_ci_or_a_person")
    if ev.get("status") not in EVIDENCE_STATUSES:
        raise Refused("unknown_evidence_status")
    cid = ev.get("criterion")
    crit = {c["id"]: c for c in s["criteria"]}.get(cid)
    if crit is None:
        raise Refused("unknown_criterion")
    if not ev.get("ref"):
        raise Refused("evidence_ref_required")
    if ev["source"] == "ci":
        if crit.get("phase") == "deployment":
            # checked against the exact revision that was published, not whatever main is now
            if s["status"] != "DEPLOYED":
                raise Refused("deployment_evidence_before_the_deployment_finished")
            if ev.get("sha") != s.get("deployed_sha"):
                raise Refused("deployment_evidence_not_for_the_deployed_revision")
        elif not s["result"] or ev.get("sha") != s["result"]["head_sha"]:
            raise Refused("ci_evidence_not_for_the_current_result")
    s["evidence"][cid] = {"status": ev["status"], "source": ev["source"], "ref": ev["ref"],
                          "sha": ev.get("sha"), "at": now}
    return state


def review_target(s):
    """What a person reviews: the result's head AND the base it was built on.
    The same head reported against a new base is a new review target."""
    result = s.get("result")
    if result is None:
        return None
    return {"head_sha": result["head_sha"], "base_sha": result["base_sha"]}


def h_decision(state, ev, pol, now):
    s = _scope(state, ev["scope"])
    kind, actor = ev.get("decision"), str(ev.get("actor", ""))
    if kind not in DECISION_KINDS:
        raise Refused("unknown_decision_kind")
    if not actor.startswith("human:"):
        raise Refused("decisions_are_made_by_people")
    if ev.get("outcome") not in ("approved", "rejected", "deferred"):
        raise Refused("unknown_decision_outcome")
    target = review_target(s)
    if target is None:
        raise Refused("decision_requires_a_recorded_result")
    if ev.get("reviewed_result") != target:
        raise Refused("decision_not_for_the_current_result")
    if not ev.get("ref"):
        raise Refused("decision_ref_required")
    s["decisions"][kind] = {"outcome": ev["outcome"], "actor": actor, "ref": ev["ref"],
                            "reviewed_result": target, "at": now}
    if ev["outcome"] == "rejected":
        s["status"], s["reason"] = "BLOCKED", f"{kind}_rejected"
    return state


def h_ci_failure(state, ev, pol, now):
    s = _scope(state, ev["scope"])
    tid = ev.get("repair_task_id")
    if not tid:
        raise Refused("repair_task_id_required")
    if s["status"] not in ("RESULT_RECORDED", "INTEGRATING", "BLOCKED_ON_REPAIR"):
        raise Refused(f"no_ci_failure_expected_in_{s['status'].lower()}")
    if tid not in s["repair_task_ids"]:
        s["repair_task_ids"].append(tid)
    if s["status"] == "INTEGRATING":
        _release(state, "integration", s["name"])
    s["status"], s["reason"] = "BLOCKED_ON_REPAIR", f"repair:{tid}"
    return state


def h_repair_outcome(state, ev, pol, now):
    """Read a repair task's outcome from the repair controller's own summary.
    The status is not copied here; the repair store stays its only record."""
    s = _scope(state, ev["scope"])
    summary, tid = ev.get("repair_summary") or {}, ev.get("repair_task_id")
    if summary.get("kind") != "ReleaseRepairSummary":
        raise Refused("not_a_repair_controller_summary")
    if tid not in s["repair_task_ids"]:
        raise Refused("repair_task_not_linked_to_scope")
    task = (summary.get("tasks") or {}).get(tid)
    if task is None:
        raise Refused("repair_task_not_in_summary")
    if task.get("status") not in gates.TERMINAL_TASK:
        raise Refused("repair_task_still_running")
    open_ids = [t for t in s["repair_task_ids"] if t != tid]
    if task["status"] in REPAIR_SUCCESS:
        s["repair_task_ids"] = open_ids
        if not open_ids:
            s.update(status="DISPATCHED", result=None, evidence={}, decisions={}, reason=f"repaired:{tid}")
    else:
        s.update(status="BLOCKED", reason=f"repair_{task['status'].lower()}:{tid}")
    return state


def _ready_problems(s, phases=PHASES) -> list[str]:
    """What still stands between a scope and the given phase(s). Integration
    asks only for integration-phase criteria; closing asks for all of them."""
    probs = []
    for c in s["criteria"]:
        if c.get("phase", "integration") not in phases:
            continue
        e = s["evidence"].get(c["id"])
        if not e or e["status"] != "PASS":
            probs.append(f"criterion_{c['id']}_{(e or {}).get('status', 'NOT_RUN').lower()}")
    # Checked here as well as cleared on invalidation, so a path that forgets to
    # clear, or a stored approval with no target, still cannot pass the gate.
    target = review_target(s)
    for d in s["decisions_required"]:
        decision = s["decisions"].get(d) or {}
        if decision.get("outcome") != "approved":
            probs.append(f"decision_{d}_missing")
        elif target is None or decision.get("reviewed_result") != target:
            probs.append(f"decision_{d}_stale")
    if s["repair_task_ids"]:
        probs.append("repair_open")
    return probs


def _release(state, lane, name):
    if (state["lanes"].get(lane) or {}).get("holder") == name:
        state["lanes"][lane] = None


def h_request_lane(state, ev, pol, now):
    s, lane = _scope(state, ev["scope"]), ev.get("lane")
    if lane not in LANES:
        raise Refused("unknown_lane")
    want = {"integration": "RESULT_RECORDED", "deployment": "INTEGRATED"}[lane]
    renewing = s["status"] == ("INTEGRATING" if lane == "integration" else "DEPLOYING")
    if s["status"] != want and not renewing:
        raise Refused(f"{lane}_needs_{want.lower()}")
    if lane == "integration":
        if not s["needs_integration"]:
            raise Refused("scope_does_not_integrate")
        if s["result"]["base_sha"] != state["main_sha"]:
            raise Refused("stale_base")
        probs = _ready_problems(s, ("integration",))
        if probs:
            raise Refused("not_ready:" + ",".join(probs))
    elif not s["needs_deployment"]:
        raise Refused("scope_does_not_deploy")
    held = state["lanes"].get(lane)
    if held and held["holder"] != s["name"] and now <= held["expires_at"]:
        raise Refused(f"{lane}_busy:{held['holder']}")
    if held and held["holder"] != s["name"]:            # the old holder's lease expired: it goes back a step
        former = state["scopes"][held["holder"]]
        if former["status"] in ("INTEGRATING", "DEPLOYING"):
            former.update(status="RESULT_RECORDED" if lane == "integration" else "INTEGRATED",
                          reason=f"{lane}_lease_expired")
    prev = {"lease_generation": (held or {}).get("lease_generation", 0)}
    lease = leases.issue(prev, now, int(ev.get("ttl", LANE_TTL)))
    state["lanes"][lane] = {"holder": s["name"], "lease_id": lease["lease_id"],
                            "lease_generation": lease["generation"], "lease_expires_at": lease["expires_at"],
                            "expires_at": lease["expires_at"]}
    if lane == "deployment":
        s["deploy_target"] = state["main_sha"]          # the revision this deployment must publish
    s["status"] = "INTEGRATING" if lane == "integration" else "DEPLOYING"
    return state


def h_lane_done(state, ev, pol, now):
    s, lane = _scope(state, ev["scope"]), ev.get("lane")
    held = state["lanes"].get(lane) if lane in LANES else None
    if not held or held["holder"] != s["name"]:
        raise Refused("lane_not_held")
    bad = leases.check(held, ev.get("lease"), now)
    if bad:
        raise Refused(bad)
    if lane == "integration":
        merged = ev.get("merge_sha") or ""
        if len(merged) != 40:
            raise Refused("merge_sha_must_be_40_hex")
        state["main_sha"] = merged
        s["status"], s["integrated_sha"] = "INTEGRATED", merged
        for other in state["scopes"].values():       # main moved: other results are now stale
            if other["name"] != s["name"] and other["status"] == "RESULT_RECORDED":
                other.update(status="DISPATCHED", result=None, evidence={}, decisions={},
                             reason="main_moved_rebase_needed")
        state["history"].append({"kind": "integrated", "scope": s["name"], "main_sha": merged, "at": now})
    else:
        deployed = ev.get("deployed_sha") or ""
        if len(deployed) != 40:
            raise Refused("deployed_sha_must_be_40_hex")
        if deployed != s.get("deploy_target"):
            raise Refused("deployed_sha_is_not_the_requested_revision")
        s["status"], s["deployed_sha"] = "DEPLOYED", deployed
        state["history"].append({"kind": "deployed", "scope": s["name"], "deployed_sha": deployed,
                                 "ref": ev.get("ref"), "at": now})
    state["lanes"][lane] = None
    return state


def h_close(state, ev, pol, now):
    s = _scope(state, ev["scope"])
    if s["needs_deployment"]:
        done = s["status"] == "DEPLOYED"
    elif s["needs_integration"]:
        done = s["status"] == "INTEGRATED"
    else:
        done = s["status"] == "RESULT_RECORDED"
    if not done:
        raise Refused(f"not_closable_from_{s['status'].lower()}")
    probs = _ready_problems(s)
    if probs:
        raise Refused("not_closable:" + ",".join(probs))
    s.update(status="CLOSED", lease_id=None, reason=None)
    return state


def h_block(state, ev, pol, now):
    s = _scope(state, ev["scope"])
    if s["status"] == "CLOSED":
        raise Refused("scope_closed")
    for lane in LANES:
        _release(state, lane, s["name"])
    s.update(status="BLOCKED", lease_id=None, reason=str(ev.get("reason", "blocked"))[:200])
    return state


HANDLERS = {"start": h_start, "open_scope": h_open, "dispatch": h_dispatch, "result": h_result,
            "evidence": h_evidence, "decision": h_decision, "ci_failure": h_ci_failure,
            "repair_outcome": h_repair_outcome, "request_lane": h_request_lane, "lane_done": h_lane_done,
            "close": h_close, "block": h_block}


def apply(store: state_store.Store, event: dict, pol=None, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    kind, eid = event.get("kind"), event.get("event_id")
    if kind not in HANDLERS or not eid:
        raise Refused("unknown_event_kind_or_missing_id")

    def run(state):
        if state is None and kind != "start":
            raise state_store.SnapshotError("no_state_for_coordinator")
        before = json.dumps(state, sort_keys=True)
        try:
            new = HANDLERS[kind](json.loads(before) if state is not None else None, event, pol, now)
        except Refused as exc:
            return state, False, str(exc)
        return new, True, None

    payload = {k: v for k, v in event.items() if k != "repair_summary"}
    try:
        return store.transact(eid, kind, payload, now, run)
    except sqlite3.IntegrityError:
        # Another writer recorded the same event id between our check and our insert.
        prior = store.seen(eid)
        if prior is None:
            raise
        return {**prior, "duplicate": True}


def summary(store: state_store.Store) -> dict:
    s = store.get("state") or {}
    return {"kind": "ScopeCoordinatorSummary", "cycle_id": s.get("cycle_id"), "main_sha": s.get("main_sha"),
            "lanes": {k: (v or {}).get("holder") for k, v in (s.get("lanes") or {}).items()},
            "scopes": {n: {"status": x["status"], "reason": x["reason"], "worker": x["worker"],
                           "lease_generation": x["lease_generation"], "depends_on": x["depends_on"],
                           "decisions_required": x["decisions_required"],
                           "decisions": {k: v["outcome"] for k, v in x["decisions"].items()},
                           "criteria": {c["id"]: (x["evidence"].get(c["id"]) or {}).get("status", "NOT_RUN")
                                        for c in x["criteria"]},
                           "repair_task_ids": x["repair_task_ids"],
                           "missing": _ready_problems(x)}
                       for n, x in (s.get("scopes") or {}).items()},
            "events": store.events()}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--store", required=True, help="directory holding the coordinator's state.sqlite")
    p.add_argument("--event", help="JSON file: one event or a list of events")
    p.add_argument("--policy", default=str(policy_mod.DEFAULT_POLICY))
    a = p.parse_args(argv)
    pol = policy_mod.load(a.policy)
    store = state_store.Store(Path(a.store))
    ack = []
    if a.event:
        loaded = json.loads(Path(a.event).read_text())
        for e in loaded if isinstance(loaded, list) else [loaded]:
            try:
                out = apply(store, e, pol)
            except (Refused, state_store.SnapshotError) as exc:
                out = {"accepted": False, "reason": str(exc), "duplicate": False}
            ack.append({"event_id": e.get("event_id"), **out})
    print(json.dumps({"ack": ack, "summary": summary(store)}, indent=2, sort_keys=True))
    store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
