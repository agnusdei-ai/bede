# The scope coordinator

**Status: built and tested; one live scope run locally; not wired into CI.**
`scripts/release_repair/coordinator.py`, tests in
`homeschool-api/tests/test_scope_coordinator.py`.

The repair loop (`REPAIR_LOOP.md`) fixes failing checks on a release
candidate. The scope coordinator tracks the other work that has to finish
before a release: named pieces of work ("scopes"), each with written
acceptance criteria, the files and shared resources it owns, the human
decisions it needs, and its evidence. Each scope closes on its own.

It is a small layer, not a second engine:

- It reuses `leases.issue`/`leases.check` and `state_store.Store` unchanged.
- It keeps its **own** store. It never writes the repair controller's state
  and does not import the controller (a test checks the imports).
- A CI failure on a scope is handed to the repair loop and recorded here only
  as the repair task's id. The scope unblocks only when the repair
  controller's own summary shows that task finished (`FIXED` or `INTEGRATED`).
  The coordinator does not copy the repair task's status into its own state.
- It changes no release gate, workflow or acceptance rule.

## A scope

Opened with one `open_scope` event:

| Field | Meaning |
|---|---|
| `scope` | name, unique |
| `criteria` | list of `{id, text, phase}`; `phase` is `integration` (default: checked on the branch before merging) or `deployment` (checked on what was published) |
| `paths` | files, directories (`dir/`) or patterns the scope may change |
| `resources` | shared things only one scope may hold at once (a deploy target, an environment) |
| `depends_on` | scopes that must be closed first |
| `decisions` | human decisions it needs: `owner_review`, `academic`, `device`, `security`, `release` |
| `needs_integration`, `needs_deployment` | whether it merges and whether it publishes |

A path is always read as an `fnmatch` pattern (`*` also crosses `/`); one ending in `/` owns everything under it. Two scopes overlap exactly when some path is owned by both: the coordinator walks the two patterns together, so `site/*.css` and `site/*.html` run in parallel while `site/*/` and `site/inquire/index.html` conflict. This is checked against a brute-force enumeration in the tests. It relies on no tracked file name containing `*`, `?`, `[` or `]`, which a test also checks.

Some decisions are added automatically, from the paths (any overlap counts, so `homeschool-api/routers/*` needs the owner because it reaches `auth.py`):

- **`owner_review`**: any path the repair policy marks protected or sensitive. That includes `site/`, `demo/`, auth, consent, and this directory.
- **`academic`**: teaching content, meaning `services/ai_service.py`, the `*_catalog.py` modules, `data/` and the constitution.

## The life of a scope

```
OPEN → DISPATCHED → RESULT_RECORDED → INTEGRATING → INTEGRATED → (DEPLOYING → DEPLOYED) → CLOSED
                         ↓ CI failure
                  BLOCKED_ON_REPAIR → (repair task FIXED) → DISPATCHED
any state → BLOCKED (a rejected decision, an exhausted repair, or by hand)
```

## What it enforces

All of these are refusals recorded in the append-only event log. Each was
checked by breaking it and watching its test fail (30 of 31 breaks), except one
noted below.

| Rule | Refusal |
|---|---|
| One worker per scope while its lease is live | `already_dispatched` |
| The same event id twice, even from racing writers | recorded once, read back as a duplicate |
| Two active scopes may not own overlapping paths or the same resource | `ownership_conflict:<scope>:<path>` |
| A scope waits for its dependencies | `dependencies_not_closed` |
| A result must carry the current lease | `stale_lease`, `stale_lease_generation`, `lease_expired` |
| A result must be built on the current `main` | `stale_base` |
| A result may change only paths the scope owns | `write_outside_ownership` |
| Evidence comes from CI or a person, never a worker's own claim | `evidence_must_come_from_ci_or_a_person` |
| CI evidence is for the recorded result's commit; deployment evidence is for the recorded deployed commit, only after the deployment finished, even if `main` has moved since | `ci_evidence_not_for_the_current_result`, `deployment_evidence_before_the_deployment_finished`, `deployment_evidence_not_for_the_deployed_revision` |
| A human decision is recorded by a person | `decisions_are_made_by_people` |
| A decision needs a recorded result, names its review target (the result's `head_sha` **and** `base_sha`), and carries a `ref` | `decision_requires_a_recorded_result`, `decision_not_for_the_current_result`, `decision_ref_required` |
| Decisions are cleared whenever the result is invalidated (main moved, a repair finished) or a new result is accepted; the old decision events stay in the log | a new decision is needed |
| The integration gate checks the binding again, so an approval for any other target, or one with no target, never counts | `not_ready:decision_<kind>_missing`, `not_ready:decision_<kind>_stale` |
| A deployment reports the exact commit it published, which must be `main` as it was when the deployment lane was granted | `deployed_sha_must_be_40_hex`, `deployed_sha_is_not_the_requested_revision` |
| One scope at a time integrates, one at a time deploys | `integration_busy:<scope>`, `deployment_busy:<scope>` |
| Integration needs every integration criterion `PASS`, every decision approved, no open repair | `not_ready:<what is missing>` |
| Closing needs every criterion `PASS`, including deployment ones | `not_closable:<what is missing>` |

When a scope integrates, `main` moves. Any other scope that had a result recorded goes back to `DISPATCHED` with the reason `main_moved_rebase_needed`. Its evidence is cleared and it must report a new result.

If a worker abandons a lease and it expires, the scope can be dispatched again. The new lease has a higher generation, and the old worker's late result is refused. An integration lane whose lease expires works the same way: another scope may take it over, and the first scope's late "done" is refused.

## What it does not enforce

- It refuses a **result** that changed files outside its scope. It cannot stop the edit itself. Ownership is enforced when work comes back, not while it is being done.
- A decision is bound to a head and base, but the coordinator cannot check that the person actually looked at them.
- Clearing decisions when a new result is accepted cannot be shown by a test: a result is accepted only after a reset, and every reset already clears them. It is kept as defence in depth; the gate check above is what holds.
- It cannot tell **who** sent an event. A decision recorded as `human:owner` is only as trustworthy as whoever may submit events. Today that is the owner's own session.
- Within one store file, SQLite serializes writes, so two processes cannot both take a lease. A store copied between CI runs as an artifact has no compare-and-swap, exactly like the repair store (`state_store.py`), so a race between copies is detected, not prevented. The coordinator is not wired into CI.
- `NOT_RUN` is never treated as a pass. A criterion nobody could check stays `NOT_RUN`, and the scope stays open.

## Running it

```
python3 scripts/release_repair/coordinator.py --store <dir> --event events.json
```

`events.json` holds one event or a list. The output lists each event as accepted or refused, with the reason, and gives a summary of every scope, including what it is still missing.

## The first live scope

`why-bede-fit-conversation` (PR #984 and the homeschool fit-conversation path) was run on 2026-12-04 in a local store against `main` 664eb05. That run showed:

- a second dispatch refused;
- an overlapping claim on `site/` refused;
- a dispatch from a new process after a restart refused, with the lease intact;
- results built on an old `main` and with an old lease refused;
- the rebased result recorded;
- a worker's own evidence refused;
- integration refused until CI, the owner's claims check and the owner's review are in.

Two design faults were found that way and fixed before this was written:

- **An impossible criterion.** A criterion could be worded so it could never pass.
- **Wrong timing for after-publish checks.** A check that can only run after publishing was required before merging. That is why criteria now have a `phase`.

Next scopes, after this one closes and only with the owner's go-ahead:

- the Socratic guidance baseline evaluation;
- whichever part of grades 9-12 music turns out to complete an existing promise.
