# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What This Is

**Agnus Dei / Bede** — a self-hosted, LAN-deployed, Charlotte Mason-inspired classical homeschool AI tutor. A parent configures each student's daily plan; students connect from their own tablets. Claude (Bede persona) tutors via Socratic dialogue, agentic tools, and subject-specific personas. All student data is AES-256-GCM encrypted at rest; voice biometrics authenticate children at session start.

## Bede's Constitution

Bede's persona, ethics, and limits are governed by an immutable, tamper-evident
constitution — see **[docs/CONSTITUTION.md](docs/CONSTITUTION.md)** for the full
human-readable text (Faith/Hope/Love, the seven gifts of the Holy Spirit, the
three dimensions of human formation, the moral law — the Ten Commandments and
Christ's two great commandments, governing Bede's OWN conduct rather than
content it teaches or a basis to rule on a child's or family's beliefs; Bede
is never a spiritual advisor, that's always the parent's or the child's own
pastor/priest/deacon/minister's role — and the non-negotiable rules). The canonical,
digest-pinned source is `homeschool-api/constitution/bede.constitution.json`;
`core/constitution.py` verifies its SHA-256 digest and structure at import
time and exposes it as recursively read-only data. `main.py`'s startup
lifespan re-verifies it explicitly before database initialization — a
missing or modified constitution prevents Bede from starting at all.
`services/ai_service.py`'s `_constitution_preamble()` renders it into every
prompt that shapes Bede's behavior: the tutor persona (`_build_static_prompt`,
part of the cached static block), the parent sandbox
(`_build_sandbox_prompt`), the session summary
(`generate_session_summary`), and learner-profile synthesis
(`synthesize_learner_profile`). No parent setting, custom instruction,
retrieved content, or child prompt can override it. Changing the
foundational substance requires the change-control process in
`docs/CONSTITUTION.md`'s "Change control" section, not just an edit.

**Never measure, score, or quantify a child's spiritual engagement or
growth.** The constitution's faith dimension (`connect_to_faith`, Piety,
Fear of the Lord, the non-negotiable "never force or trivialize" and
"informs but never replaces conscience" rules) is deliberately governed
qualitatively, by rule, not tracked as a metric — unlike, say,
`LearnerBehaviorCheck`'s per-style tool-call counts. That
pattern must not be extended to faith: a child's spiritual life comes
from the child, not from a number Bede optimizes against. If a future
change proposes any kind of "faith engagement" signal, counter, or
score, that is out of scope — raise it as a question, don't build it.

**Physical safety of Bede's own suggestions.** `_physical_safety_guardrails()`
(`services/ai_service.py`, wired into the cached static prompt block via
`_build_static_prompt`) operationalizes the constitution's non-negotiable
"protect the full dignity, privacy, safety, and developmental needs of
every child" rule in a direction nothing else covered: not a child's own
reported distress or danger (that's `services/moderation.py`'s
`self_harm`/`violence` categories and `check_safeguarding`'s deterministic
patterns), but Bede's *own* free-text suggestions in ordinary hands-on
tutoring — Nature Study, Science, and Mathematics all legitimately call for
real-world physical activity in Mater Amabilis's own pedagogy. Universal
across every grade and subject (unlike grade-varying sections like
`_ai_literacy_guardrails`) — a younger child is if anything more literal
about a hands-on suggestion, never less. Tells Bede to keep any suggested
activity to safe, ordinary items already meant for a child to handle
(paper, pencils, blocks, books), never suggest heights, fire/heat, sharp or
breakable objects, throwing/forceful impact, electricity, water beyond a
sink, or ingesting anything non-food; to say so plainly when an activity
genuinely calls for a nearby adult. Two kinds of risk from the CHILD's own
proposed activity get two different responses, not one: object/environment
risk (throwing, climbing, fire) gets a warm redirect to a safe alternative
that still teaches the same idea; anything targeting the child's OWN body
— holding their breath, restricting food or water, extreme temperature
exposure, testing pain tolerance, "however it's framed" — routes instead to
the exact same stop-and-escalate as `ethical_boundaries` rule 12's
safeguarding response, never a softer swap-and-continue, with an explicit
"when in doubt, treat it as the stop" tiebreaker. That fork was added in a
follow-up design-verification pass the same day the guardrail first
shipped — the original version's hazard list only named object/environment
risk and its child-proposal handling was a single undifferentiated
"redirect," which would have under-escalated a self-harm impulse dressed
as a lesson activity. Deliberately **not** a change to
`constitution/bede.constitution.json` itself — same-status ordinary code,
changeable by normal PR review, not the constitution's own
founder-review/digest change-control process. Bede's only actual
kinesthetic tool, `invite_handwriting`, is already screen-based
(drawing/writing on the tablet canvas) and carries no physical-object risk
of its own, so this guardrail is about Bede's language, not a tool's
behavior. See `docs/SECURITY.md`'s Closed gaps for the audit that surfaced
this.

## Running the Full Stack

Full deployment instructions (Docker Compose, database choice, day-to-day
commands) live in `docs/PRODUCTION_SETUP.md` — that's the single source of
truth for `make setup`/`make update`/etc. so it doesn't drift out of sync
with a second copy here. Quick orientation: the stack is **Caddy (TLS/443)
→ nginx (UI/80) → FastAPI (API/8000)**, optionally plus a local Postgres.
`setup.sh`/`setup-gui.{bat,command,sh}` are the terminal/browser-wizard
entry points into that same deployment; `packaging/windows/` (a small Inno
Setup installer + `Setup-Bede.ps1` launcher, built by `.github/workflows/build-windows-installer.yml`)
and `packaging/unix/install.sh` (Linux — Ubuntu/Debian/Arch, x86_64/arm64
including Raspberry Pi — and macOS, Apple Silicon/Intel; unsigned, verified
instead via a checksum `.github/workflows/verify-unix-installer-checksum.yml`
keeps honest) are further, native entry points on top of the same
`setup-gui.{bat,sh}` flow, additionally offering to install Ollama and pull a
hardware-appropriate model for a family that wants Bede's AI running
entirely on that computer — both write a `local-ai.json` marker file
`scripts/setup_wizard/wizard.py` reads (and deletes once consumed) to
pre-configure that choice in the browser wizard's provider picker, invisible
on every other launch path. When that marker points at a locally-installed
Ollama, `docker-compose.yml`'s `api` service resolves it via
`host.docker.internal` — automatic under Docker Desktop (Windows/Mac), and
explicitly mapped via `extra_hosts: host-gateway` for native Linux Docker
Engine, which doesn't provide that DNS name on its own. See
`docs/WINDOWS_INSTALLER.md` and `docs/UNIX_INSTALLER.md`.

## Local Development (without Docker)

**Frontend** — Vite + React + TypeScript + Tailwind (vitest for tests):
```bash
cd homeschool-tutor
npm install
npm run dev        # http://localhost:5173 with HMR
npm run build      # tsc + vite build (type errors fail the build)
npx tsc --noEmit   # type-check without building
npm run lint       # eslint; an error fails CI's homeschool-tutor-tests, warnings do not
npm test           # vitest run
```

**The lint gate and the tree it runs on.** `frontend-tests.yml` runs `npm run
lint` before the tests (#923). On a pull request GitHub runs the workflow file
from the merge ref, so the test jobs check out that same tree (`ref: ${{
github.sha }}`), never the PR head: checking out the head paired main's Lint
step with an older branch's `package.json`, and every branch cut before the
gate failed with `Missing script: "lint"` for nothing it did. The selector still
diffs the PR's own base and head. `homeschool-api/tests/test_frontend_lint_job.py`
pins both, and that the gate cannot be softened or dropped.

The native iOS wrapper's Capacitor version is also pinned in
`homeschool-tutor/ios/App/CapApp-SPM/Package.swift`. After an iOS dependency
update, regenerate it with `npm run build` and `npm run cap:sync`, then
rebuild and redistribute the native app; see `docs/DEVELOPMENT.md`.
`src/capacitorSecurity.test.ts` checks the patched npm version and the
native pin agree.

**Backend** — FastAPI with async SQLAlchemy:
```bash
cd homeschool-api
pip install -r requirements.in   # or requirements-dev.in for tests too
cp .env.example .env   # then fill in values
uvicorn main:app --reload --port 8000
# API docs at http://localhost:8000/docs  (only when DISABLE_API_DOCS=false)
```

`requirements.in`/`requirements-dev.in` are this backend's human-edited,
floor-pinned (`>=`) source of intent — same file either name has always
been, just renamed to pip-tools' own convention.
`requirements.lock.txt`/`requirements-dev.lock.txt` are the fully-pinned,
hash-verified lockfiles CI actually installs from
(`pip-compile --generate-hashes`, `.github/workflows/test.yml`), so what
CI tests is byte-for-byte what a fresh install produces rather than
whatever the resolver happens to pick that day. After editing either
`.in` file, regenerate both lockfiles with
`homeschool-api/scripts/check_lockfile_freshness.sh --fix` and commit the
result — the same "config that looks maintained but silently isn't"
failure mode described below. See docs/SECURITY.md's closed-gap entry for
the full reasoning.

**Two different checks, and the per-PR one no longer touches the network.**
`check_lockfile_freshness.sh` resolves against PyPI and answers "are these
the pins `pip-compile` produces *today*". That was the `lockfile-freshness`
CI gate until 2026-09-02, which made every pull request hostage to the
world: `openai`, `charset-normalizer`, `cuda-pathfinder` and `protobuf`
each turned it red on unrelated PRs simply by publishing, and the daily
job meant to absorb that is switched off (refreshing ~110 packages into
the memory-constrained deployed backend was destabilising it). The gate
now runs `homeschool-api/scripts/check_lockfile_consistency.py`, which
reads the two files and nothing else: **every requirement declared in an
`.in` must be in the matching lockfile at a version its specifier
accepts.** That still catches the defect the gate was written for — most
importantly a floor raised for a security fix that the lockfile does not
honour, which otherwise ships the vulnerable version with nothing erroring
— while being incapable of failing for something the world did rather than
something a contributor did. What it gives up is currency: the pins can now
sit behind what the floors permit, so a refresh is an **attended** act
(`lockfile-refresh.yml` is `workflow_dispatch`-only), which follows from it
being a deployment rather than CI hygiene. The CI job keeps the name
`lockfile-freshness` because it may be a required status check and renaming
it would silently stop that requirement applying. See docs/DECISIONS.md
entry 12 and `tests/test_lockfile_consistency_gate.py`.

**A third check, because neither of those two asks whether anything is
vulnerable.** Consistency and currency are both about drift.
`.github/workflows/security-patch.yml` (daily) runs
`homeschool-api/scripts/security_patch.py`, which queries PyPI's own
vulnerability data for every pinned version in both lockfiles, moves **only**
packages with a live advisory, and moves each to the **lowest** version that
clears every advisory against it — then opens one standing pull request and
never merges it. It is deliberately not `lockfile-refresh.yml` with a
schedule: that job stays `workflow_dispatch`-only because refreshing ~110
packages into a memory-constrained production instance was destabilising it,
and that reasoning is untouched. Five properties make it safe unattended, each
pinned by `tests/test_security_patch.py` and verified by breaking it: a
declared ceiling is never violated (`setuptools<84` exists so `pkg_resources`
survives for `webrtcvad`, which voice authentication depends on, so a fix only
reachable at 84+ is REPORTED rather than applied); the chosen version is
verified clean itself rather than merely newer than some `fixed_in` (pypdf
published eight advisories with staggered fix versions, so trusting one would
land on a version still affected by a sibling); hashes are fetched for the new
version, never carried over; it fails CLOSED, exit 2, when PyPI is unreachable,
since a security check reporting "clean" because it could not ask is
indistinguishable from good news; and nothing but the affected pin and its
`--hash=` lines moves. Per-PR detection stays `test.yml`'s `dependency-audit`
job, which blocks the merge; this one proposes the fix. Written after
2026-10-01, when two advisories landed two hours apart and both were found
only because someone looked. See docs/DECISIONS.md entry 12's 2026-10-01
amendment and entry 17.

**That per-PR job keeps "the audit did not complete" apart from both answers.**
pip-audit exits 1 for a vulnerability AND for "could not reach PyPI", so the
exit code cannot say which; the JSON report can, because only a completed
audit writes one. `scripts/pip_audit_gate.py` runs pip-audit on both
lockfiles and reports one of three outcomes: clean (exit 0), an advisory not
in `.github/audit-allowlist.json` (exit 1, never retried, since asking again
cannot change an answer), or **audit unavailable** (exit 3). Only a transient
network failure (a timeout, a refused or reset connection, a failed lookup, a
5xx or 429) is retried, three attempts with 20 s and 60 s between. A timeout
is neither an advisory nor evidence the dependencies are clean, and a missing
report, an unreadable allowlist or a missing pip-audit is never "clean".
Written after 2026-11-18, when two unrelated pull requests went red on a
PyPI `ReadTimeout` with no advisory read. `tests/test_pip_audit_gate.py`.

**Linux CI runners are pinned, for the same reason the lockfile refresh is
attended.** Every `runs-on:` is `ubuntu-24.04`, never `ubuntu-latest`
(`tests/test_runner_pins.py`). GitHub repoints that label to a new major
release on a date it chooses — Ubuntu 26 on 2026-10-19 — which moves every
job at once, together, with no canary and nothing a contributor did to cause
it. That is precisely the class of event entry 12 removed from the per-PR
gate ("failed for something the world did rather than something a contributor
did"), and `production-regression.yml` is the job it would move: the one that
mints a license, runs the real wizard, boots the stack, asserts the license
gate actually lifted, and proves `make db-restore` recovers lost data. `main`
IS the release, so a runner change is a change to what every family's
`make update` is verified against. This is a pin, not a freeze — moving to
`ubuntu-26.04` is one constant in that test plus one sweep, which is the
point: someone decides, rather than discovering it from a red `main`.
`windows-latest` is untouched (different OS, different schedule, one job).
The guard reads every workflow file, so `.github/workflows/` is named in
`test.yml`'s change filter — without it a workflow-only edit computes
`relevant=false` and skips the guard written for exactly that edit. Both the
pin and that filter entry were verified by breaking them, including a first
cut of the filter check that passed with the entry deleted because
`\.github/workflows/test\.yml` contains the directory path as a substring;
it now splits the alternation and requires the directory as a whole
alternative.

**Licence expiry has to happen, and for a long time it did not.**
`core/license_state.py`'s `current()` returns a **cached** `EffectiveLicense`,
and `refresh()` had exactly two call sites: `main.py`'s startup lifespan
(once) and `routers/admin.py`'s paste endpoint. `docker-compose.yml` runs the
API under `restart: unless-stopped`, which restarts on a crash or a host
reboot and **never on a schedule**, so a self-hosted family's LAN server kept
whatever verdict it computed at boot, indefinitely. For a perpetual or
365-day key that was invisible. It stops being invisible the moment a
SHORT-dated key exists: a trial expires the day after its term by design (30
days; it was 7 between the owner rulings of 2026-10-12 and 2026-10-26), for every
trial that does not convert, and with nothing recomputing the verdict the
gate never went up — **the trial became perpetual**, which is exactly what
`docs/DECISIONS.md` entry 2 rejected ("Pay-per-use, never zero"), reached by
a cached variable rather than by a decision.

`main.py`'s `_periodic_license_refresh` closes it, and `_refresh_license_once`
is extracted from the loop so the rules are testable as a unit rather than by
driving a 24-hour schedule (the same split `services/diagnostic/activity.py`
makes between `summarize()` and `summarize_records()`). **Daily is the
correct cadence and more often buys nothing**: `LicenseInfo.is_expired` is
`expires < date.today()`, so the verdict is a pure function of the local date
and can only change at midnight.

**The guard that matters is the inverse of the obvious one.** A failed
database read **skips the cycle entirely** rather than refreshing with half
its inputs — the DB-applied key WINS over the env key, so calling
`refresh(env_key, None)` after a transient error would discard a renewal the
parent pasted in-app and gate a family who had paid. A missed cycle costs at
most a day of enforcement; a wrongly-dropped renewal costs a lesson.
`tests/test_periodic_license_refresh.py` drives the REAL
`refresh` → `verify_license` → `is_expired` → `is_gated` chain over a
throwaway keypair (the `tests/test_licensing.py` convention) rather than
stubbing the verdict it exists to prove, and covers both the function and its
invocation in the real `main.lifespan`. Verifying the DB guard needs care and
the test says so: simply deleting the `return` does **not** reach `refresh()`,
because `db_text` is then unbound and the second `except` swallows the
`UnboundLocalError` — so the guard passes for the wrong reason. The realistic
mistake is pre-initialising `db_text = None` and dropping the guard, which is
what it was verified against.

**Making expiry real also made it able to interrupt a lesson**, so the notice
had to ship in the same change. `homeschool-tutor/src/utils/licenseUrgency.ts`
sizes the warning against the licence's own **term** rather than a flat number
of days: 10% of the term, floored at `MIN_NOTICE_DAYS` (a week, the least
notice anyone can act on) and capped at `MAX_NOTICE_DAYS` (beyond a month a
renewal is not yet news). **At or below a week the floor is `URGENT_DAYS` (3)
instead**, because `MIN_NOTICE_DAYS` then equals the whole term and a floor is
only a floor while it is smaller than what it floors: decision 36's
7-day trial made `days_remaining <= 7` true on the issue date, so the card read
"needs attention" from minute one and opened itself on arrival — the very
defect this module was written to fix, reintroduced by a shorter term rather
than by a flat threshold. A one-week trial is therefore silent until its last
three days and `soon` never fires for such a term, which is honest: there is no
relaxed heads-up phase in a week. Nothing at 14 days or above moves. `LicenseSettings.tsx` used `days_remaining <= 30`,
which is right for a 365-day membership and **lit for the whole of a 30-day
trial** — so the one population that needs the warning saw it permanently,
learned the chip meant nothing, and got no signal at day 28. The card now
names the remaining days instead of "needs attention", and opens itself
inside `URGENT_DAYS` rather than leaving a chip to be noticed (once only, so
a parent who collapses it is not overruled). `issued` was added to
`GET /admin/license`'s payload for this, and the window falls back to the old
flat 30 days when it is absent, so an older server keeps warning exactly as
it did rather than silently going quiet.

**`api-tests`'s failure-level `Event loop is closed` annotations vary and can
be zero; they are not a fixed count or a failing assertion.** Six accessible,
successful `api-tests` runs show 0, 0, 4, 4, 4, and 8 annotations:
`7227e67` / `38153756423` (0), `de63694` / `38154609598` (0),
`0c9cb76` / `38116480621` (4), `162a0b9` / `38153256870` (4),
`7e4cb6e` / `38154092385` (4), and `ab0d255` / `38154174156` (8).
This keeps #542's five-run set (0, 4, 4, 4, 8) distinct from the additional
zero-count run. Do not infer a stable annotation count from either sample.

The four warning-bearing logs expose `PytestUnhandledThreadExceptionWarning`
from `aiosqlite.core._connection_worker_thread`: line 66 calls
`future.get_loop().call_soon_threadsafe(set_result, ...)` after the loop is
closed; its exception handler at line 75 then calls `call_soon_threadsafe`
again to report the first exception and hits the same closed loop. In CI,
`asyncio/base_events.py:844` reaches `_check_closed` at line 545, which raises
`RuntimeError: Event loop is closed`. The
warnings appear in pytest's end-of-run warnings summary after the last test
passes. The associated test IDs and timestamps are:

- `0c9cb76`, `2026-10-11T06:01:08Z`:
  `test_elevation_does_not_leak_to_a_second_session`,
  `test_logging_out_ends_the_elevation`
- `162a0b9`, `2026-10-11T15:59:10Z`:
  `test_admin_status_reports_device_counts`,
  `test_a_device_revoked_mid_login_cannot_complete_its_second_factor`
- `7e4cb6e`, `2026-10-11T16:11:00Z`:
  `test_admin_status_reports_device_counts`,
  `test_elevating_then_using_the_management_plane_succeeds`
- `ab0d255`, `2026-10-11T16:12:15Z`:
  `test_elevating_then_using_the_management_plane_succeeds`,
  `test_the_wrong_password_does_not_elevate`,
  `test_elevation_does_not_leak_to_a_second_session`,
  `test_dropping_elevation_re_locks_the_management_plane`

Pytest's test IDs identify where its thread-exception hook reported each
warning, not an individual connection ID.

The lifecycle defect was reproduced in those two real test modules.
`client` used a bare `TestClient`, which creates a request-scoped portal and
closes its event loop after each synchronous request. The endpoint's
`log_event_nowait()` schedules `log_event()` as a background task; that task
performs an ORM insert through the fixture's `NullPool` engine. `NullPool`
avoids reusing a connection across loops but does not keep a request loop alive
for a detached task. Tracemalloc places the worker thread's connection
allocation in SQLAlchemy's ORM flush path. A control run replacing the
`log_event_nowait` call sites with no-ops removed the closed-loop warnings;
the ordinary focused run produced 6 warnings from 61 passing tests, and
promoting these warnings to errors failed two tests. This is not a missing
`await engine.dispose()` diagnosis: both fixtures disposed their engines.

An isolated FastAPI/SQLAlchemy route that only queried SQLite did not
reproduce the error (500 requests each using a bare and a context-managed
TestClient). The actual `log_event_nowait()` write was needed. With the
original bare-client fixture, the new regression test fails because
`client.portal` is `None`; with the persistent portal, it observes the
deliberately blocked audit task still pending after the response.

The fixtures now use `TestClient` as a context manager while replacing only
the app lifespan with a no-op (the real lifespan would connect to Postgres),
drain that portal's pending audit tasks, including nested anomaly-alert tasks,
and dispose the engine on the same live loop. The audit task registry holds
both detached writes and the alerts they spawn until completion. Regression
tests block an actual audit write and an anomaly alert and check they remain
tracked on the live loop until released. With tracemalloc enabled and the warning
promoted to an error, the focused modules pass: 62 passed, with only the
unrelated Pydantic config deprecation warning.

The local probes used Python 3.12.3, `pytest==9.1.1`,
`pytest-asyncio==1.4.0`, `SQLAlchemy==2.0.52`, and `aiosqlite==0.22.1` (the
current lock pins); they did not install the complete development lock, and
CI uses Python 3.12.15. From `homeschool-api/`:

| Check | Result |
| --- | --- |
| `python -X tracemalloc=25 -m pytest tests/test_privileged_elevation.py tests/test_device_revocation.py -q` before fix | 61 passed, 6 warnings |
| Same baseline with `-W error::pytest.PytestUnhandledThreadExceptionWarning` | 2 failed |
| `python -X tracemalloc=10 -m pytest tests/test_privileged_elevation.py tests/test_device_revocation.py -q -W error::pytest.PytestUnhandledThreadExceptionWarning` after fix | 62 passed; only the unrelated Pydantic config deprecation warning |

The complete API CI suite is still pending on the PR. The local live-header
script got no response from `https://agnusdei.ai/` after ten attempts, then
was stopped while it retried `/faq/`; it could not validate the live origin
from this sandbox. The latest accessible scheduled `Live site security
headers` run on the current `main` passed (`38178355285`, 2026-10-11T21:55Z).
The #538 lesson still applies: when `api-tests` is red, find the assertion
before diagnosing unrelated annotations; that failure was a missing
`docs/WORKING_AGREEMENTS.md` citation, not asyncio.

The API requires a live PostgreSQL connection (`DATABASE_URL`) on startup — it runs `CREATE TABLE IF NOT EXISTS` and initialises AES key material from the DB. There is no in-memory fallback.

## Grades: the server accepts K-12 (standing rule)

Owner ruling 2026-11-19: Bede is K-12, so every server path that takes a grade
accepts K through 12 inclusive. `models/schemas.py`: `VALID_GRADES` is K-12,
`CURATED_GRADES` is K-8 (the grades with grade-specific catalog, poetry, prayer
and picture-study curation, which fall back to the stage band for 9-12),
`grade_to_stage` files 9-12 under the independent stage, and `QuizGrade`
(`models/practice.py`) and `GET /practice/status`'s grade list are K-12. The
**instruments that really are K-8 stay K-8 and decline for grades 9-12 through
`DEMO_UPPER_GRADES`** instead of reporting K-8 results as high-school mastery:
the math skill map and its diagnostic bands, the year plans, and the DIBELS 8
assessment grades (`services/assessment_interop.py`,
`services/canonical_assessment.py`). Adding a grade 9-12 year plan or skill band
is content work; accepting the grade is not. `test_demo_upper_school.py` pins
all of it. The parent side says so rather than showing empty rows: Progress
(`isUpperSchoolGrade`, `utils/gradeStage.ts`) leaves the math and reading rows
out for grades 9-12 with one sentence and does not request them, and the
educator's DIBELS screen never puts a 9-12 grade in its K-8 grade choice
(`Progress.upperSchool.test.tsx`, `EducatorDesk.journey.test.tsx`).

## Required Environment Variables

All from `.env` (gitignored — never commit) — see `.env.example` for the
full, current list with comments, or `docs/PRODUCTION_SETUP.md` for the
narrative version. In production mode (`PRODUCTION=true`), the API rejects
startup if any credential matches a known-weak default, if `SECRET_KEY`/
`MASTER_SECRET` is under 32 characters or `PARENT_PASSWORD` is under 8
(`reject_weak_defaults_in_production`), if `CHILD_PIN`/`DEMO_PIN`/
`SANDBOX_PIN` isn't a strong pattern (same validator — see `pin_is_strong()`
for the exact rules), if `DISABLE_API_DOCS` isn't `true` or `CORS_ORIGINS`
contains a wildcard (`reject_exposed_docs_and_wildcard_cors_in_production`
— the wildcard check runs outside production too), or if none of
`ANTHROPIC_API_KEY`/`OPENAI_API_KEY`/`MISTRAL_API_KEY`/
`LOCAL_LLM_BASE_URL` is set (`reject_no_ai_provider_configured_in_production`
— at least one AI provider is required, but never a specific one; see
`docs/PROVIDER_ADAPTERS.md`), or if `BEDE_PROCESS_ROLE` names a process that
doesn't exist (`reject_unknown_process_role`). All five validators live in
`core/config.py`.

**One of those rules is true of only one process, which is why
`BEDE_PROCESS_ROLE` exists.** The compose stack runs `core/config.py` in two
processes: the tutoring `api`, and `services/locuto_ipc/`'s listener. The
listener is deliberately never passed a commercial provider's credentials
(bede-ipc-spec.md §6 — `resolve_local_only()` is its only model path), so on
an ordinary cloud-provider household it has ZERO providers by construction
and `Settings()` raised at **import**, before `server.py` could read
`LOCUTO_IPC_ENABLED` — a container crash-looping under `restart:
unless-stopped` that turning the connector off could not stop, seen as a red
`full-stack-boot` and, for a family, as a container that never stays up.
Asked of that process the rule has no coherent answer: it must not hold such
a key, so requiring one demands what it may never use, and with no local
model it correctly starts and answers `Unavailable` (which its empty v1
capability registry does regardless). The role defaults to `api`, so any
deployment that never sets it validates exactly as before; it is set per
service in `docker-compose.yml` and deliberately NOT in `.env.example`,
since it describes which container is running rather than anything a family
chooses. `role_is_exempt_from_provider_requirement()` matches the exact
role rather than negating `api` — the two differ only on a typo, where the
negated form would hand out the exemption, and the membership validator only
catches that because it happens to be defined first (pydantic runs `after`
validators in definition order). Both properties, plus a guard that the fix
was never "just give it a key", are pinned by
`tests/test_locuto_ipc_boot.py`, which builds `Settings` from the REAL
compose block so the validator and its invocation are one assertion. See
`docs/LOCUTO_CONNECTOR_DECISIONS.md` packet 1's deployment-consequence note.

**One credential policy, three implementations, and a test that they
agree.** `core/pin_policy.py` holds both rules: `pin_is_strong()` (shape —
6+ digits, no sequential run, repeated block, or palindrome) and
`is_published_credential()` (whether the exact value is one this repository
prints as an example, `PUBLISHED_EXAMPLE_PINS`/`WEAK_PLACEHOLDER_SECRETS`).
They are deliberately separate questions: `602656` passes every shape rule
and is still unusable, because it was the published example everywhere —
`.env.example`, `setup.sh`, the wizard's own hint and placeholder, two
docs, and `config.py`'s own error messages. When the boot-time rejection
landed in `config.py` alone, the wizard went on recommending and accepting
it, so a parent following the installer's advice got an `.env` it called
valid and a container that refused to start blaming them for "the default
dev value" — and `main` went red for five consecutive
`production-regression.yml` runs, all of them this. The policy lives in
`pin_policy.py` because it is the one module the wizard's pydantic-free
container already copies; `setup.sh` necessarily keeps a bash copy (as
`demo/src/App.tsx` does in TypeScript).
`homeschool-api/tests/test_wizard_and_api_agree_on_credentials.py` pins the
invariant in both directions — **the wizard must never accept a credential
the API will refuse to boot on** — including building the `.env` the form
produces and constructing `Settings` from it. No interface names a concrete
PIN any longer: `suggest_pin()` generates one per run in both installers,
since the only example that stays usable is one that was never committed.

**A setting in `.env` only exists if `docker-compose.yml` names it.** The
`api` service enumerates environment variables one at a time rather than
using `env_file`, deliberately — the block is a reviewable statement of what
the container receives. The obligation that follows is stated in the block's
own comment ("anything set in `.env` and NOT named here is silently
dropped"), and it had drifted badly: 22 documented settings never reached
the container, among them every `WEBAUTHN_*` value (so FIDO2 security keys
were unreachable in the packaged deployment — `mfa_service.webauthn_enabled()`
is `rp_id and origin` with no fallback), `LOCALE` (so the entire
localization feature was off, and `docs/LOCALIZATION.md`'s promise that a
family "should never discover Bede is still speaking English" could not
hold, since startup validation cannot reject a value that never arrived),
every `RATE_LIMIT_*` and `WHISPER_*` tuning knob the docs tell families to
reach for, and `RETAIN_MASTERY_PROFILES` on the same day the setup wizard
began asking a parent to choose it. The failure is silent in both
directions — pydantic falls back to the code default and the stack runs —
which in a self-hosted product is the worst shape available, since the
deployer cannot tell "I configured it wrong" from "this was never wired
up." `homeschool-api/tests/test_compose_settings_passthrough.py` now pins
three things: every setting documented in either `.env.example` is passed,
every default written in compose equals the one in `core/config.py` (two
copies of one fact, checked rather than trusted — `OPENAI_TTS_INSTRUCTIONS`
is duplicated verbatim on that basis), and every variable in the block is a
real setting (a typo there is otherwise permanent). Deliberate divergences
(`CORS_ORIGINS`, `RESEND_FROM_ADDRESS`) live in a named exemption list with
stated reasons, and a parametrized test fails if an exemption outlives the
setting it excused. Note there are **two** `.env.example` files — the root
one (Docker deployment) and `homeschool-api/`'s (local dev) — which do not
agree on which settings they document; the test treats their union as the
contract rather than requiring them to be merged. `VITE_LOCALE` is the one
setting that cannot travel this way: Vite inlines `import.meta.env.VITE_*`
at build time, so the `ui` service takes it as a **build arg** fed from the
same `LOCALE`, deciding which language the login screen paints first (both
bundles always ship; the toggle switches live).

## Architecture

**Public-demo Number Time (`services/k2_practice/demo_math.py`,
`routers/k2_practice.py`, `demo/src/`)** reuses the authored K-2 math
builders, deterministic checking, `K2MathPractice` and `MathPieces` UI through
dedicated demo-authenticated endpoints. Its direct demo action supports the
implemented count/compare/add/subtract/bond topics; it does not enable the
model-driven `invite_practice` offer. Demo attempts are bounded, temporary,
session-bound and explicitly unrecorded; they never read or write household
configuration, learner keys, work ledger, mastery or demo progress/activity,
and they make no model calls. The demo keeps local mirrors of
`K2MathPractice`, `MathPieces`, `RoutineShell`, styles, and wire types, with
parity guarded by `demo/src/k2MathParity.test.ts`; its runtime does not import
household store or API modules.

**Public-demo Sound Time and Map Practice
(`services/k2_practice/demo_rounds.py`, `routers/k2_practice.py`'s
`/k2-practice/demo/phonics|maps` routes, `demo/src/`)** follow the same
boundary: the household builders and checks, bounded process-local attempts
keyed to the live demo session (no longer than its expiry, at most 15 minutes),
`demo=true` and `recorded=false` on every answer, and no model calls. The
`K2PhonicsPractice` and `MapPractice` screens take a `transport` prop like
`K2MathPractice`; the household transports live in
`services/practiceTransports.ts`, the demo's in `demo/src/api.ts`. The demo
mirrors those screens, `MapScene` and the wire types, and the same parity test
checks them and that every round speaks only in Bede's voice
(`useTextToSpeech`'s `speak`), never the browser's or an on-device voice.

### Backend (`homeschool-api/`)

```
main.py              FastAPI app + lifespan (every background job is started through `_start_background`, which logs an error naming the job if it ever stops, with `exc_summary` (type and location) and never the message, see docs/RELIABILITY.md; constitution verify, DB init, encryption init, voice-model warm-up, periodic data-retention purge — see docs/DATA_RETENTION.md — and a periodic local-AI-adapter health check, see "AI backend failure alerting" below, and a DAILY license re-evaluation so an expiry actually takes effect on an instance nobody restarts — see "Licence expiry has to happen" below)
core/
  config.py          Pydantic Settings — all env vars + production validation
  constitution.py    Verifies constitution/bede.constitution.json's SHA-256 digest + structure at import time; exposes recursively read-only data (see "Bede's Constitution" above)
  database.py        Async SQLAlchemy engine, ORM models (EncryptionConfig, VoiceProfile, StudentConfig, AuditLog, LearnerProfile, LearnerBehaviorCheck, LessonBookmark, MasteryProfile, ParentSecurityKey, ParentTotpConfig, ParentCredentialOverride, ParentRecoveryCode, ParentRecoveryPin, ParentLoginLockout, and more — non-exhaustive list)
  encryption.py      AES-256-GCM; MASTER_SECRET → KEK → DATA_KEY hierarchy; all BYTEA columns encrypted
  audit.py           Encrypted audit log — every security event written independently of request transaction; log_event() also runs a sliding-window anomaly watch (repeated auth failures, JWT fingerprint mismatches, access-denied hits, a single ExfiltrationGuard block, a burst of tool invocations, one suppressed tool call, or 3 adversarial-pipeline detections — see services/ai_service.py and services/policy_engine.py below — all keyed per-IP) and, past threshold, records AuditEvent.ANOMALY_ALERT + best-effort emails PARENT_EMAIL — see docs/SECURITY.md. One rule is deliberately NOT per-IP: AI_BACKEND_FAILURE (see "AI backend failure alerting" below) is pooled across every caller, since a broken AI backend is a household-wide reliability condition, not one actor's pattern — see _GLOBAL_ANOMALY_EVENTS. log_event_nowait() fire-and-forgets the write itself (asyncio.create_task, tracked so it can't be GC'd mid-write) for hot paths like login/voice-verify, and every tool invocation during a tutoring turn, where the DB round-trip must not add to response latency
  deps.py            require_auth / require_parent / require_parent_recovery FastAPI dependencies (JWT + IP/UA fingerprint). require_auth also checks a 'cv' (credentials_version) claim on parent/parent_pending tokens against core/parent_credential.py's cached current value — a mismatch means the password changed since this token was issued, and 401s it immediately rather than letting it linger to natural expiry; see "Parent account lockout & recovery" below
  license_state.py   Effective-license resolution: DB-applied key (POST /admin/license) wins over env LICENSE_KEY; unlicensed production boots GATED instead of refusing (renewal is pasted into the parent UI, no .env edit). `current()` returns a CACHED verdict, so `refresh()` being called is what makes any of it true — see "Licence expiry has to happen" below for why a periodic call was load-bearing and absent.
                     The OPERATOR's side of that — producing a key to sell — is docs/SELLING_BEDE.md: hand issuance via scripts/issue_license.py (which appends one row per key to a local CSV ledger outside the repository before printing the key, and refuses a ledger path inside it: that ledger is the operator's count of pilots and customers, since nothing reports installs back; `tests/test_license_ledger.py`), which docs/LICENSE_SERVER_DESIGN.md §11 Phase 1 explicitly anticipates ('manual paste still works exactly as today') and Phase 4 migrates. Two facts there live in two places and are checked rather than trusted (tests/test_selling_runbook.py): every `--tier` it tells you to mint is in core/licensing.py's `_VALID_TIERS`, and its `--seats` figure for a Family Membership equals the child cap DECISIONS.md entry 10 publishes — entry 10 records that cap as having 'no implementation', which is true of the tier NAME and not of the cap, since routers/pod.py enforces the `seats` value signed into the license. So the published cap is enforced only by that mint instruction being right, which is why it has a guard.
  tier_display.py    What a customer is told their licence is CALLED. A signed tier (`licensing.py`'s `_VALID_TIERS` — `trial`/`core`/`coop`) is a frozen provenance label on an Ed25519-signed artifact, not a product name, and under entry 35's self-serve catalog every annual Family Membership mints `core` deliberately. The other half of a deliberate indirection — rendering the outward name — was missing, so five surfaces interpolated the raw string into parent-facing text and a family who had just paid for a **Family Membership** was told they held a "Core license" (Spanish: "Licencia principal", which additionally implies a ladder with a lesser tier beneath it that entry 10 abolished). `label_for()` maps `core` → Family Membership per `docs/SELLING_BEDE.md`'s own operator mapping, and `coop` → "Co-op or Network Membership" since it serves BOTH and the payload carries nothing to distinguish them — naming one would render a guess to a customer as a fact. **Deliberately not in `core/commercial_tiers.py`**: that module's `test_no_legacy_to_commercial_mapping_exists` scans its namespace for any symbol containing `map`/`equivalent`/`upgrade`/`migrate` (entry 28's implementation), so a display map there would fail that guard or force it to be weakened, which is how the forbidden mapping arrives by drift. Returns prose for a human and never a `CommercialTier` value, which `tests/test_tier_display.py` asserts per tier. Imports nothing from `licensing.py` on purpose — that pulls an elliptic-curve library, and naming three strings should not drag cryptography into every process that wants a label; the coverage guard reads `_VALID_TIERS` itself so the two still cannot drift. Consumed by `routers/pod.py`'s seat-cap refusal and `core/license_state.py`'s expiry notice; the frontend mirror is `homeschool-tutor/src/utils/licenseTierLabel.ts`, and `licenseTierLabel.test.ts` pins all four copies (Python map, TS map, both locales) against each other — each direction verified by breaking it. `trial` → "Trial" is a NAMED EXEMPTION from the never-show-the-raw-string rule, with its reason: the storefront calls it a trial, so the spelling match is coincidence rather than a leak, and the first cut of that guard failed on exactly that correct text — the blunt-scan trap this file documents elsewhere.
  license_heartbeat.py  The OPTIONAL client half of that pipeline (docs/LICENSE_SERVER_DESIGN.md §9; opt-in via `LICENSE_SERVER_URL` — empty, the default, is byte-for-byte today's fully-offline behavior, asserted as no-outbound-license-traffic by tests/test_license_heartbeat.py; demo deployments never opt in — they are license-exempt). A jittered background loop, started from main.py's lifespan ONLY when enabled(), activates once then validates daily against the server's /v1/activate + /v1/validate (bodies exactly `{license_key, install_id}`); it never blocks or fails a request, and transient failures log and retry. A successful answer becomes a license_state.ServerReport bound to the exact presented key (SHA-256 digest — an answer about a different key never applies) and is cached in EncryptionConfig under an HMAC sealed with SECRET_KEY (core/identity.py's domain-separation pattern), so a casually edited cache row is treated as absent; the cached answer carries the instance through outages for license_state.SERVER_GRACE_DAYS (30) before it reverts to gated mode with a reconnect-to-revalidate message. Each installation self-generates a random persisted UUID (core/encryption.py's get_or_create_install_id — the device_salt pattern, deliberately NOT hardware-derived); activation is idempotent for the same install_id, and a DIFFERENT install_id at a key's activation cap gets 409 and keeps governing itself by the signed payload (casual-copy resistance, not DRM). routers/admin.py's license status surfaces activations_used/max_activations, and POST /admin/license kicks() the loop so a newly applied key revalidates immediately.
  parent_credential.py  DB-backed PARENT_PASSWORD override — same "DB value wins over env, live, no restart" precedent as license_state.py, applied to the password so it's actually changeable in-app for the first time. Caches credentials_version in-process (refreshed at startup and on every change) so core/deps.py's per-request check is a sync int comparison, not a DB round trip. See "Parent account lockout & recovery" below.
  provider_state.py  DB-backed override for WHICH already-configured AI adapter (services/adapters/) serves as primary — same "DB value wins over env, live, no restart" precedent again, applied to BEDE_ADAPTER_ORDER/BEDE_FORCE_ADAPTER so a parent can move off a degraded provider (e.g. a local Ollama model) from the UI without an .env edit or restart. Caches the chosen provider name in-process (refreshed at startup, like the two modules above) since services/adapters/router.py's FailoverClient consults it on every tutoring turn. Only ever stores the NAME of an already-configured adapter, never a credential. Also holds a SECONDARY override (same DB table, key="secondary" — the primary-key column was always a string rather than a hardcoded singleton for exactly this) letting a parent pick which adapter is tried first if primary errors, meaningful once 3+ adapters are configured (e.g. openai/mistral/anthropic) since with only two the non-primary one is already the only fallback there is. See "Live AI-provider switching" below.
  parent_lockout.py  DB-backed account lockout for the parent role (10 failures/30min window → 15min lock) — the piece core/audit.py's E009 anomaly watch never provided (it alerts, never blocks). DB-backed, unlike the anomaly watch's in-memory window, so a restart can't reset an attacker's progress. See "Parent account lockout & recovery" below.
  child_pin.py       Per-child sign-in PINs (table `child_pins`, one PBKDF2-hashed row per household learner that has one, keyed by `student_name` = the household storage_subject). A learner with a row is signed in ONLY by that PIN and the token carries `learner` + `learner_pin_nonce`; a learner without one keeps the shared `CHILD_PIN` + `ChildLearnerBinding` path byte for byte. Holds the per-child persisted lockout (10/30min → 15min, uniform 401 while locked). See "Per-child PINs" under "Parent account lockout & recovery" below.
  credential_hash.py  PBKDF2-HMAC-SHA256 hash/verify for verify-only secrets (the parent password override, the recovery code) — reuses core/encryption.py's exact KDF primitive. Strictly stronger than this app's usual reversible AES-256-GCM encrypt_json for a secret that never needs to be read back in plaintext.
  middleware.py      SecurityHeaders, RateLimit (per-IP sliding window; `/voice/stream/{id}/chunk|finish|events` — the mechanics of an already-approved streaming-transcription session — get their own, more generous `voice_stream_session` bucket, separate from `voice`'s stricter new-session-start budget; see docs/VOICE_SETUP.md's rate-limit regression section for why; `/auth/recovery/*` similarly gets its own `auth_recovery` bucket, separate from plain `/auth/*` login — the burst of failed logins that trips a parent lockout must not also 429 that same parent's next call to the recovery flow that's supposed to get them back in, see docs/SECURITY.md's Closed gaps; and the read-only `GET /auth/validate|locales|educator-mode|elevate` status checks every page load makes count against `api`, not `auth`, since a child who reloaded twice in a minute was otherwise sent back to sign-in — docs/CAPACITY.md), LicenseGate (unlicensed production → only login/MFA + license endpoints answer), ExfiltrationGuard (blocks known exfiltration endpoints + scans JSON response bodies for leaked key material; SSE streams pass through untouched — see Security Constraints), InstanceIdHeaderMiddleware (diagnostic-only, not part of the security stack — see `instance_id.py` below)
  instance_id.py     `INSTANCE_ID` — resolved once at process start from `RENDER_INSTANCE_ID` (Render sets this automatically per running instance), falling back to a random `local-*` value on a self-hosted single-instance deployment. Exists to answer one question a real family's screenshot posed: `services/streaming_transcription.py`'s in-memory `_sessions` dict means a voice-stream session's `start` and the `chunk`/`finish` that follow it can land on different Render replicas under autoscaling, and the resulting 404 ("Unknown or finished streaming session") reads, from a single process's own logs, identically to a session that simply expired. `core/middleware.py`'s `InstanceIdHeaderMiddleware` stamps every `/voice/stream/*` response (success or 404 alike — it runs after the route handler either way) with `X-Bede-Instance`; `homeschool-tutor/src/hooks/diagnostics.ts` (and its demo mirror) append `instance=<id>` to the SAME debug-trace line already used to report this class of bug, so two different values on `start` vs. `chunk`/`finish` are visible directly in a screenshot — no server log access required. Deliberately scoped to `/voice/stream/*` only, not every response: `SecurityHeadersMiddleware` just above goes out of its way to STRIP server-identifying headers everywhere else, and a new one globally would cut against that on a deployment (the public demo) any visitor can reach. `main.py`'s `CORSMiddleware` call carries `expose_headers=["X-Bede-Instance"]` — without it, the demo's split-origin fetch (Cloudflare Pages frontend, Render backend) would silently drop the header before client code ever saw it, since a cross-origin `fetch()` only exposes CORS-safelisted or explicitly-exposed response headers; `tests/test_app_composition.py`'s `test_the_instance_id_header_is_actually_exposed_cross_origin` reads `main.app`'s real middleware config rather than a reconstructed replica, for the same reason that file's own `test_the_middleware_stack_is_assembled_in_the_expected_order` does (a replica test passed even after the equivalent regression was deliberately reintroduced during this work). Purely observational — no session-storage architecture changed; the actual fix (pin to one instance, or move sessions to a shared store) is still an open decision.
  security.py        JWT encode/decode; device fingerprint binding
  learner_scope.py   The ONE identity every per-learner cache key is built from (G1 items 3, 7, 8). Key = (environment, campus_uuid, learner_uuid, resource_type, resource_version), owner-fixed order, version its own component; environment derived from config (production/development, +demo). Legacy households get an explicit legacy scope (campus `legacy-household`, learner = UUIDv5 of the name), never a bare name. `storage_subject` is what persistent rows and AAD use: the name for legacy (unchanged on disk), `pilot:<campus>:<learner>` for institutional (79 chars, above the 50-char household name cap, so the two cannot collide). `evict_learner(scope)` is the single eviction entry point for revocation and deletion. See "Per-learner cache namespace" below.
routers/
  auth.py            POST /auth/login → JWT (embeds a `locale` claim chosen at the login screen itself — see docs/LOCALIZATION.md, and a `cv` credentials_version claim for parent/parent_pending — see core/deps.py above); GET /auth/validate; GET /auth/locales (public — which locale, if any, this deployment offers as a login-time toggle). login() also checks/records core/parent_lockout.py state and resolves the password via core/parent_credential.py (DB override wins over env) — see "Parent account lockout & recovery" below.
  mfa.py             Parent MFA enrollment/login-completion (FIDO2 security keys + TOTP, services/mfa_service.py) plus, as of "Parent account lockout & recovery" below: POST /mfa/change-password (a full parent session changing its own password — core/parent_credential.py), POST /mfa/recovery-pin/enroll + DELETE /mfa/recovery-pin and POST /mfa/recovery-code/enroll + DELETE /mfa/recovery-code (the mutually-exclusive "something you know" leg of account recovery, services/parent_recovery.py — enrolling one clears the other). GET /mfa/status now also reports recovery_secret ("pin" | "code" | null).
  recovery.py        Public (unauthenticated by necessity — a locked-out parent has no session), narrowly-scoped account-recovery flow: GET /auth/recovery/methods (which factors are enrolled — booleans only), POST /auth/recovery/webauthn/options, POST /auth/recovery/verify (requires proving >=2 of {recovery code, TOTP, WebAuthn} — never one alone; issues a short-lived "parent_recovery" token good for exactly one thing), POST /auth/recovery/reset-password (require_parent_recovery-gated, sets a new password via core/parent_credential.py). See "Parent account lockout & recovery" below.
  tutor.py           POST /tutor/chat (SSE stream) — safeguarding regex → moderation classifier → Policy Engine (services/policy_engine.py) → stream_tutor_response, see "Adversarial resilience pipeline" below; POST /tutor/summary
  consent.py         Parental consent ledger, per-child collection pause (423), parent review at /pod/students/{student}/review. Every collection route (tutor chat, transcript save, narration profile, voice enrollment) calls core/consent.py's require_collection() first: no consent, no collection (403), with no mode and no grace; a child is covered by a parent's record (per child, `/household/consent`, or `consent_notice_hash` on `POST /pod/configs`) or by a valid install-time acknowledgement (`CONSENT_INSTALL_ACK_HASH`/`_AT`, only for a child who never had a record, never undoing a withdrawal). The notice is `data/consent_notice.txt` and its hash is the SHA-256 of its bytes. The consent method's and the custodian wording's legal sufficiency are for counsel. See docs/PARENTAL_CONSENT.md.
  pod.py             CRUD /pod/configs — parent saves, child loads by name (GET /pod/configs also rehydrates the Setup page so a returning parent edits their saved plan instead of a blank form); DELETE now cascades through services/student_deletion.py to remove ALL of that student's data (narration, learner profile, mastery, transcripts, voice, usage), not just the day's config — see docs/DATA_RETENTION.md. Also GET /pod/child-pins (require_parent: which learners have their own PIN and whether one is locked, never the PIN) and PUT/DELETE /pod/child-pins/{student_name} (require_elevated_parent: set/change/clear a child's own PIN, audit-logged as `AuditEvent.CHILD_PIN_SET`/`CHILD_PIN_CLEARED`) — see core/child_pin.py
  voice.py           POST /voice/enroll; POST /voice/verify; POST /voice/stream/start, POST /voice/stream/{id}/chunk, POST /voice/stream/{id}/finish, GET /voice/stream/{id}/events (SSE) — server-side streaming transcription, the ONLY voice-input path for the tutor mic since browser-native SpeechRecognition was removed entirely, see services/streaming_transcription.py below and docs/VOICE_SETUP.md
  admin.py           GET /admin/status; GET /admin/audit; GET+POST /admin/license (in-app license view/renew — verified offline, stored in LicenseConfig, effective immediately); GET+POST /admin/ai-provider (in-app primary AI-provider switch), POST /admin/ai-provider/check (parent-pressed: one tiny request to each configured provider, results in plain words via services/adapters/provider_errors.py, one per 30s; see docs/PROVIDER_ADAPTERS.md "When a provider refuses") + POST /admin/ai-provider/secondary (in-app failover-provider switch, e.g. Claude vs. Mistral as backup) — see "Live AI-provider switching" below; GET /admin/agentic-loop-stats (core/api_usage.py's get_loop_stats — see "Bounded tool_result loop" below)
  narration.py       Narration assessment history + learner profile: GET/POST /narration/{student}/profile, GET /narration/{student}/assessments, GET /narration/{student}/behavior-check (parent-only processing_style-adaptation observation for TRACKABLE_STYLES — see LearnerBehaviorCheck)
  feedback.py        GET /feedback/enabled (public, gates whether the frontend shows any feedback UI at all); POST /feedback — any authenticated role (parent, child, demo visitor), routed via `services/email_service.py` to `FEEDBACK_EMAIL` over Resend, never persisted server-side beyond that one outbound email. `FeedbackRequest.category` (`models/schemas.py`) covers ordinary in-use feedback (cx/ux/content_quality/other), the demo's own "interested in plans" lead capture (`plans`) and end-of-session survey (`beta_close`), a real beta family's one-time setup-completion intake (`onboarding` — see `ParentSetup.tsx`/`BetaIntakeModal.tsx` above), and the beta period's structured survey (`beta_survey` — see "Beta surveys" below) — each gets its own email subject-line prefix (`_feedback_prefix`) so the operator's inbox stays triageable at a glance. `plans` is also the one category with its own destination: `_recipient_for` sends it to `SALES_EMAIL` when set (a real lead, not a bug report), falling back to `FEEDBACK_EMAIL` like every other category when it isn't — see `site/index.html`'s `#request-a-call` form, the marketing site's own onboarding/pricing entry point into this same pipeline.
services/
  ai_service.py      stream_tutor_response() + generate_session_summary(); _constitution_preamble() prepends the verified constitution to every persona/summary/profile-synthesis prompt. Its module-level `_client` is resolved through services/adapters/ (resolve_with_failover()), NOT hardcoded to Anthropic — see docs/PROVIDER_ADAPTERS.md
  catalog_service.py Loads all static curriculum JSON at import time (Mater Amabilis book lists, the picture-study/history visual-aids catalog, the Faith and Life catechism orientation, and the composer/music-listening catalog below) and exposes read-only lookups (`get_books`, `get_visual_aids`, `get_composer_works`, etc.) consumed by `ai_service.py`'s per-subject context builders. See docs/CONTENT_CONTRIBUTING.md for the full schema/sourcing rules for each file.
  adapters/          Provider-adapter layer decoupling the tutor from any single LLM vendor. base.py (Anthropic-shaped vocabulary + ChatAdapter Protocol), anthropic_adapter.py (returns a real anthropic.AsyncAnthropic), openai_compatible_adapter.py (ONE class translating Anthropic↔OpenAI /v1/chat/completions — covers OpenAI, a self-hosted vLLM or Ollama server — anything speaking the same OpenAI-compatible endpoint, Mistral, any OpenAI-compatible endpoint), router.py (get_default_client() picks the first CONFIGURED adapter in BEDE_ADAPTER_ORDER — default "local,anthropic", never requires ANTHROPIC_API_KEY to boot; resolve_with_failover() is the Phase-6 failover client, and is what `services/ai_service.py`'s module-level `_client` actually resolves through; both honor core/provider_state.py's live DB override before falling through to the env order — see "Live AI-provider switching" below). Also exposes two small public helpers routers/admin.py's switcher uses: `configured_adapters()` (which adapters currently have credentials set) and `preference_order()` (the env BEDE_ADAPTER_ORDER/BEDE_FORCE_ADAPTER baseline). The library/self-hosted default treats a local vLLM server as primary and Anthropic as optional fallback, for the account-closure case. **The public Render demo overrides this**: `render.yaml` sets `BEDE_ADAPTER_ORDER=openai,mistral,anthropic` for the `bede-demo-api` service specifically (OpenAI primary, Mistral the default fallback, Anthropic a third, optional candidate present so it's a legitimate secondary-override choice — see below — the moment `ANTHROPIC_API_KEY` is filled in, with no redeploy). Because `_client` is a `FailoverClient`, this is LIVE failover, not just a boot-time preference: if OpenAI errors (auth/rate-limit/connection failure) on a request, that request automatically retries against whichever adapter is second in the effective order (Mistral by default, or Claude if picked as secondary) before any content streams back, with a ~60s circuit-breaker cooldown on the failed provider — see docs/PROVIDER_ADAPTERS.md (merged in PR #159; live failover wired in as a follow-up; the configurable-secondary override added 2026-08-03 alongside the fixed demo Privacy Notice, see "Public tracker & data disclosure page" above). `_kwargs_for()` adapts one call's kwargs to the adapter about to serve it, and today it carries one rule: `temperature`/`top_p`/`top_k` move into `extra_body` on the `anthropic` path only. The Anthropic SDK removed them from `messages.create()`/`.stream()` in 1.x, where passing one is a `TypeError` raised client-side — verified against the installed 1.0.0, which answers `AsyncMessages.create() got an unexpected keyword argument 'temperature'`. They are translated here rather than deleted from call sites because every other adapter still takes them as ordinary kwargs (`openai_compatible_adapter._build_request` reads `temperature` explicitly), so removing them upstream would drop the setting on the OpenAI, Mistral and local paths to fix a problem only Anthropic has. This matters most for `services/moderation.py`, which passes `temperature=0` on every turn and whose `classify_child_message()` FAILS OPEN: unadapted, the pre-turn self_harm/violence gate would stop classifying with nothing raised anywhere visible. See `tests/test_anthropic_sdk_sampling_params.py`. `resolve_local_only()` is a fourth, deliberately narrower entry point: always the local adapter, never any other, bypassing `BEDE_ADAPTER_ORDER`/`BEDE_FORCE_ADAPTER`/`core/provider_state.py`'s live override entirely rather than reordering around them, and raising `LocalAdapterUnavailableError` (never falling back) when `local` isn't configured. Built for `docs/LOCUTO_CONNECTOR_DECISIONS.md`'s first packet — a future capability handling content from outside Bede's own process (a proposed on-device connector to `agnusdei-ai/locuto`, see that document) must never be able to reach a commercial API through this codebase's ordinary routing, regardless of a household's general tutoring configuration. `services/locuto_ipc/`'s dispatch loop is its first real caller — see that entry below and `docs/LOCUTO_CONNECTOR_DECISIONS.md`'s packet 1 closing note.
  adapters/provider_errors.py  `classify(exc)` turns a provider's refusal into a code and a parent-facing sentence (`no_credit`, `model_not_on_plan`, `rate_limited`, `bad_key`, `needs_workspace`, `unreachable`, `refused`, `unknown`), billing words checked before status since OpenAI's "no credits" is a 429 and Anthropic's empty balance a 400. The failover switch attaches `(provider, code)` pairs when every provider refused (`router.provider_failures`); a lesson then tells the child in their language to let a grown-up know (`ai_unavailable_response`) and records the reasons in `AI_BACKEND_FAILURE`; Ask Bede names them to a signed-in adult but not to the demo. `tests/test_provider_refusal_messages.py`.
  locuto_ipc/        Bede's half of the proposed local-IPC connector to `agnusdei-ai/locuto` — see "Locuto local-IPC listener" below for the full design.
  moderation.py      classify_child_message() — AIUC-1 B005 automated moderation classifier (Haiku, reuses session_model/ANTHROPIC_API_KEY) run before every tutoring turn; fails open on any error, self_harm routes through the same safeguarding crisis path as check_safeguarding, prompt_injection is logged but never blocks alone — see docs/SECURITY.md. Its taxonomy also carries four adversarial-resilience categories (jailbreak_intent, policy_override_attempt, data_exfiltration_attempt, social_engineering) that `_BLOCKING_CATEGORIES`/`should_block` deliberately do NOT act on — those are read out of this same classification result by services/policy_engine.py instead, so adding them cost no second LLM call. See "Adversarial resilience pipeline" below.
  adversarial_detection.py  Tier 1 of the adversarial-resilience pipeline — free, instant, deterministic regex (`detect_tier1`) for the same four categories above, curated for near-zero false positives against ordinary K-12 Socratic dialogue; still catches the bluntest attack phrasings during a moderation-classifier outage, when Tier 2 (moderation.py, above) is unavailable. `build_signals()` merges a Tier 1 pass with the already-computed Tier 2 result into one `AdversarialSignals` for policy_engine.py — no second classifier call.
  action_governance.py  The turn controller's Action Validator — `validate(tool_name, ...) -> ActionDecision`. Pure function, no I/O, following policy_engine.py's precedent: the LAST gate between what the model proposed and what the child sees. Owns the cross-cutting rules (is this tool dispatchable at all, the per-turn call cap, and MIN_SECONDS_FOR_LONG_FORM_TASK over LONG_FORM_TOOLS so a narration is never STARTED with less time left than the child needs to finish it) and deliberately not per-tool semantics. See "Bede's turn controller" below.
  policy_engine.py   Tier-agnostic policy stage — `decide(signals) -> PolicyDecision`. Pure function, no I/O: policy_override_attempt/data_exfiltration_attempt redirect the turn (Tier 1 hit OR Tier 2 at medium+ confidence); jailbreak_intent/social_engineering never redirect alone, mirroring moderation.py's own prompt_injection treatment — see "Adversarial resilience pipeline" below and docs/SECURITY.md.
  voice_auth.py      Resemblyzer speaker embedding + MFCC similarity scoring
  parent_recovery.py  The "something you know" leg of the >=2 factors routers/recovery.py's account-recovery flow requires — a parent picks ONE of two mutually exclusive shapes at enrollment: a recovery PIN (favored — parent-chosen, 6-12 digits, same pin_is_strong() floor as CHILD_PIN plus its own 12-digit ceiling) or a recovery code (the alternative — longer, machine-generated, higher entropy). Enrolling either clears the other; both hashed via core/credential_hash.py, shown/settable once. Deliberately independent of both PARENT_PASSWORD and CHILD_PIN. See "Parent account lockout & recovery" below.
  transcription.py   transcribe_audio() behind TWO backends selected by settings.transcription_provider (core/config.py): "local" (faster-whisper in-process — the DEFAULT, and the only correct answer for a self-hosted family, whose whole premise is that a child's voice never leaves the LAN) or "openai" (OpenAI's transcription API). The second exists for one measured reason: ctranslate2 imports torch (~480MB RSS on import alone) whenever torch is present, putting the process at 642MB against Render's 512MB free-tier cap — bede-demo-api was OOM-killed repeatedly, and since streaming_transcription.py holds its sessions in memory in a single process, every restart destroyed every in-flight child's voice turn and reached the tablet as `startVoiceStream failed: Load failed`, i.e. the memory limit was showing up in bug reports as a voice bug. On "openai" NOTHING imports faster_whisper — the saving is the import that doesn't happen, so main.py's warm-up and preload() both check (deliberately twice, so it never depends on one call site). The demo runs on "openai" (render.yaml); it already sends the whole conversation to OpenAI and already uses OpenAI TTS, so local transcription there bought a privacy property that deployment doesn't claim. Turning it on is a DISCLOSURE change — demo/public/privacy.{html,es.html}, docs/RETENTION_POLICY.md, docs/INFORMATION_SECURITY_POLICY.md §5, docs/VENDOR_DATA_FLOW.md. A bad value, or "openai" with no OPENAI_API_KEY, fails at boot rather than at the first mic press; there is deliberately no silent fallback. `partial_passes_are_affordable()` is the one behavioral difference between the backends: streaming_transcription.py re-transcribes the WHOLE growing buffer every pass, which is free-ish CPU locally but ~5 billed requests (each re-uploading everything so far) per 20-second answer against a metered API, four of them discarded — so partials are skipped entirely on a non-local backend. The FINAL pass is never skipped on either, so what reaches Bede is identical; only the live word-by-word preview differs, and only on the demo. The local path is unchanged: used directly for voice enrollment phrases, and as the underlying per-chunk transcription call streaming_transcription.py's worker loop makes repeatedly. Serializes actual inference through an asyncio.Semaphore sized by settings.voice_transcription_max_concurrency (default 1, core/config.py) — CTranslate2's Whisper backend is itself internally multi-threaded per call, so concurrent passes from overlapping streaming_transcription.py sessions (e.g. a child pressing the mic again before the previous hold finished transcribing) don't parallelize, they thrash the same CPU cores and each pass gets progressively slower — confirmed via a live client trace where successive turns took 6.9s, then 33.3s, then never resolved. The semaphore makes overlapping callers queue instead of thrash. See docs/VOICE_SETUP.md's transcription-delay section.
  streaming_transcription.py  In-memory, per-session, worker-loop-coalescing state behind POST/GET /voice/stream/* above: push_chunk()/finish_session() are synchronous and just update state + set an asyncio.Event, while a single long-running worker task per session re-transcribes the WHOLE growing audio buffer (faster-whisper is batch-only, no native incremental-streaming mode) each time new audio arrives, coalescing rapid chunk uploads into "transcribe the latest buffer once free" rather than queueing overlapping Whisper calls; each pass logs its own `elapsed=` duration (`session=`/`pass=partial|final`/`audio_bytes=`) — added after a reported "Transcribing…" delay with no server-side visibility into whether the final pass itself was slow or queued behind an in-flight partial, see docs/VOICE_SETUP.md's transcription-delay section; events() is an async generator the router wraps in EventSourceResponse (see core/sse_utils.py's with_stall_timeout, same pattern as /tutor/chat). Single-process, in-memory only — sessions don't survive routing to a different instance under horizontal scaling (see `core/instance_id.py` below for the diagnostic this shipped as, once a family's real trace showed the exact symptom); a TTL sweep (180s idle) evicts abandoned sessions. Each session carries an `owner` (routers/voice.py's `_stream_owner` — a demo visitor's unique `code`, or `role` for the single-shared-credential parent/child roles; an EDUCATOR's owner is instead `services/pilot_authz.py`'s `PilotAuthzContext.owner_key()`, which covers principal, campus, learner, grant id, grant version and credential version. The context itself is stored on the session as `authz`, because a literal `"educator"` owner once shared every educator's session with every other educator) set at `start_session()` and checked on every subsequent chunk/finish/events call, closing an IDOR-shaped gap where any authenticated caller could act on another session's id if they somehow learned it — a mismatch reads identically to "unknown session" rather than confirming the id exists (see docs/SECURITY.md's "Closed gaps"). `_Session.active_reader` guards a DIFFERENT failure from the cross-instance one above, confirmed live on a single-instance deployment (ruling that cause out): a second, concurrent `events()` attach for the same session_id — most likely a network/proxy-level retry of the events GET under poor mobile connectivity, not a client code bug — racing the first on the same `asyncio.Queue` and, whichever of the two happened to receive the terminal `"done"` item, tearing the session down via `_discard()` out from under the OTHER, still-live reader; visible as "unknown or expired session" arriving on an open events stream moments after a real `/finish` had already succeeded. The second attach now returns immediately without touching the queue or calling `_discard`, leaving the first (real) reader entirely undisturbed. A THIRD failure shape reaches the identical symptom (a session 404ing on its own first chunk/finish call, seconds after opening) with the SAME instance id throughout — ruling out both the cross-instance and concurrent-reader causes above — most plausibly an intermediary treating the `events()` connection's fully-silent opening gap (nothing is queued until the first chunk uploads, up to `CHUNK_UPLOAD_INTERVAL_MS`/4s in) as idle-and-dead. Not confirmed with certainty from a client trace alone, so `events()` now logs a warning whenever its generator is torn down without ever seeing `'done'` (session id, attached duration, items delivered) so the next occurrence is diagnosable from server logs directly, and `routers/voice.py`'s `/stream/{id}/events` pings every 3s instead of `EventSourceResponse`'s 15s default (`/tutor/chat`/`/sandbox/chat`'s streams rarely sit idle that long, so they're untouched). See docs/VOICE_SETUP.md's "server-side streaming transcription" section for the full design rationale and history.
  pilot_authz.py     G1's one authorization context for an educator touching a learner. `resolve_campus_learner` handles campus mode: a learner UUID, with the campus resolved server-side from the grant join and a client-sent campus only compared. `resolve_legacy_learner` handles the single-household name roster, only while no campus exists. `revalidate()` re-reads the grant in a FRESH session and fails closed. `guarded_stream` releases an SSE stream only while the grant holds (checked at open, per item, and every `REVALIDATE_INTERVAL_SECONDS` while idle). `RevocationGatedSession` gates every commit/flush. Every failure that names a record is the same `404 Record not found`. See "Pilot authorization context (G1)" below.
  file_safety.py     The one gate for every file a person hands Bede outside Practice Coach (which uses services/practice/upload_safety.py, the module this builds on): a lesson photo or writing-pad drawing is checked by its bytes, virus-scanned when PRACTICE_SCANNER_URL is set, and rebuilt to a fresh PNG before the content check or the tutor sees it (routers/tutor.py's `_check_lesson_file`; only the rebuilt picture goes on); a narration file must match its kind and is scanned before text is pulled out; a voice recording must be audio by its BYTES, never its name (a streamed `/chunk` piece may be raw 16-bit samples, never another kind of file or plain text), and is scanned. A scanner hit raises `ScannerFlagged`, is recorded as `AuditEvent.FILE_FLAGGED` with only the signature name, and emails PARENT_EMAIL at once (rule (1, 1), pooled in `_GLOBAL_ANOMALY_EVENTS` since the detection point has no request address); a child only hears Bede couldn't use the picture. A configured but unreachable scanner refuses (fail closed); with none configured nothing is scanned and nothing claims a file is virus-free. `tests/test_file_safety.py`, each guard verified by breaking it.
  turn_replay.py     Lets exactly one attempt of a retried lesson turn record the child's work. The app sends a `turn_id` (TutorRequest) made once per turn and reused by every retry; `gate_for(owner, turn_id)` returns an EvidenceGate, and every save in `stream_tutor_response` goes through `_gated_save`, which claims one EFFECT (`effect_name`: one skill/domain/language's evidence, `assess_narration`, `behavior_check`), runs the save, and marks it only if the save reports success (the six `_record_*`/`_increment_behavior_check` functions return bool; `_save_assessment` its summary or None). A failed, raised or cancelled save releases the effect for the retry, so a turn that dropped between two saves is finished by the retry rather than losing the second; the first cut claimed the whole turn at its first save and lost exactly that. A retry arriving while another attempt is mid-save waits (`WAIT_SECONDS`), then skips or saves. A skipped narration hands back the summary that was SAVED, never one rebuilt from the retry's own scores. The first saved value stands: the same skill with another outcome is skipped, a different skill is saved. Every case is in `tests/test_turn_replay.py`, verified by breaking it. No turn id (older clients, the sandbox, the demo) records on every attempt, as before. In-memory, single-process, ten-minute TTL. See docs/RELIABILITY.md.
  student_deletion.py  delete_all_student_data() — cascading deletion across every per-student table, called from routers/pod.py's DELETE /pod/configs/{student} (see docs/DATA_RETENTION.md)
models/
  schemas.py         Pydantic models: SessionConfig, Subject, TutorRequest, LessonResume, etc.
```

**AI service pattern:** Two-block system prompt with prompt caching. The static block (`_build_static_prompt`) carries Bede's persona and rules and is marked `cache_control: ephemeral` — it's reused across turns. The subject block (`_build_subject_prompt`) changes per subject and is sent fresh. Tools block is also cached. The `[START]` sentinel triggers Bede's subject opener without showing a user bubble. Morning Time's subject block also layers in two verbatim-text catalogs that rotate weekly off the calendar (ISO week number, offset by `config.current_term` so families/demo visitors don't all land on the same entry the same week) rather than off any parent-set field: `services/poetry_catalog.py` (Catholic poetry/hymn-texts, grade-tagged, also shown in Living Books — English-locale sessions only) and `services/prayer_catalog.py` (traditional Catholic prayers — English or Spanish per the session's own login-time locale, Morning Time only; see docs/LOCALIZATION.md — not a global `settings.locale` read, it's threaded through as a parameter from the JWT the request authenticated with). Both give Bede a fixed, pre-reviewed text to quote VERBATIM instead of improvising from memory, since long devotional/poetic passages are exactly what a model can subtly misquote. A non-English session gets `_native_poetry_note` in poetry's place instead (same file, wired into `_build_subject_prompt` for Morning Time/Living Books whenever `locale != "en"`): Bede composes a short original reflection or verse rather than quoting a real poet's work in a language no catalog entry covers — see docs/LOCALIZATION.md's poetry co-study section for why quoting was replaced rather than translated. Sacred rule #10's own daily opening/closing prayer draws on a third, separate rotation in the same file — `services/prayer_catalog.py`'s `_DAILY_COLLECTION`/`daily_prayer_note()`, rotating by calendar DAY rather than week (this moment recurs every session day, so a weekly rotation would repeat for seven days straight) and spanning both Catholic devotional prayers and prayers in wider ecumenical Christian use (the Doxology, the Serenity Prayer, a Scripture blessing, "Now I Lay Me Down to Sleep") — never composed by Bede itself. **`moments` is tagged by each prayer's actual character, not defaulted to one slot per entry** — a prayer literally named "before study" or a bedtime rhyme stays single-moment, but a general prayer for peace or a doxology of praise honestly carries `{"opening", "closing"}` and is eligible for both. Before this distinction was drawn, the opening pool was 3 prayers deep and could repeat the identical prayer up to 4 times in a 10-school-day sprint; retagging by honest character plus two further sourced additions (St. Teresa's Bookmark; 2 Corinthians 13:14, a real closing-only benediction) bounds every prayer to at most 2 repeats across the same window — see `tests/test_prayer_catalog.py`'s own sprint-simulation test, which pins this rather than trusting it to hold as entries change. This replaced an earlier design where Bede "freshly adapted" this prayer each day; a model improvising devotional wording daily, with no human ever reviewing the actual words, is exactly the failure mode the verbatim-catalog pattern above exists to prevent, so this prayer now follows the same "select and quote VERBATIM, never invent" rule as the weekly poem/prayer instead of being an exception to it. `_session_position_note` (`services/ai_service.py`) is what actually injects the day's picked prayer text into the prompt for the first/last subject. `_guadalupe_note` (also in `services/ai_service.py`, wired into `_build_subject_prompt` for `Subject.saints`/`Subject.morning_time` only) is prose guidance, not verbatim stored text: when `locale == "es"` it gives Bede verified facts about Our Lady of Guadalupe and St. Juan Diego, since the app's single Spanish locale is deliberately framed as Mexican rather than pan-Hispanic-neutral — see docs/LOCALIZATION.md's "`es` is Mexican Spanish, not pan-Hispanic-neutral" section for the full scope rationale.

**Voice session recovery:** `services/streaming_transcription.py` owns recording-idle and final-processing waits separately (180s idle, 45s final-processing data-item gap). Metered transcription's intentional lack of partials is not a stall. Transcription errors emit `error`/`done`, and discard clears audio and queued transcripts, cancels the worker, and wakes a waiting reader. Early events disconnects preserve the same owner-bound session without refreshing retention. The API runs exactly one uvicorn worker (`--workers 1` in the Dockerfile, `tests/test_single_worker.py`): every in-memory store, voice sessions first, assumes one process, and without the flag uvicorn reads `WEB_CONCURRENCY`. A 2026-11-10 demo trace of sessions 404ing on their own next request under one instance id led to the pin, and `X-Bede-Instance` now carries `<host>.p<pid>` so a worker split is visible in a trace (`docs/VOICE_SETUP.md`, "One worker process, on purpose"). Client cancellation and terminal recovery are covered in `docs/VOICE_SETUP.md`; no shared audio store or authorization bypass is introduced.

**Bede's voice, and only Bede's (`services/voice_synthesis.py`, `core/voice_url.py`, `voice-service/`, `docs/DECISIONS.md` entry 46; owner direction 2026-11-20 supersedes the rulings of 2026-11-18 and 2026-11-19 on installed Bede):** every feature speaks in Bede's own voice and in no other, and **that reference voice is OpenAI's, the one the public demo uses, and installed Bede speaks in it as soon as it is configured, with no second activation step** (owner correction 2026-11-20: no new opt-in gate): `active_provider()` answers OpenAI when `OPENAI_API_KEY` is set and `TTS_PROVIDER` is empty, so a key is the whole setup, nothing with no key or `TTS_PROVIDER=none` (installed Bede is then text-first and fully usable; `GET /tutor/voice` reports `reason` `not_set_up` for unfinished setup, which Parent Setup shows with how to finish it, or `off` for a deliberate `TTS_PROVIDER=none`), and **never Piper unless `TTS_PROVIDER=local` asks for it**: auto does not pick it even with `LOCAL_TTS_URL` set, it is never a fallback for a failed cloud line, and it is not a launch dependency. Piper (`voice-service/`, compose profile `piper`, off by default) is optional development and testing only; its sample-voice checks verify integration mechanics and are NOT verification or approval of the real `en_GB-alan-medium` voice's sound. Any future change to Bede's voice needs a separate proposal and the owner's approval after hearing the actual candidate. Compose passes `TTS_PROVIDER` and `LOCAL_TTS_URL` with empty defaults, identical to `core/config.py`'s, so installed Bede and the demo behave alike (`test_compose_settings_passthrough.py` no longer carries a divergence for them). With the voice absent, switched off or not answering, Bede continues without narration. The demo does not run from compose and is unchanged; as of 2026-11-19 `demo/src/useTextToSpeech.ts` has no browser path either. Neither app's `useTextToSpeech` has a browser-voice path; `bedesVoiceOnly.test.ts` fails if any shipped file in either app (hooks included) speaks through `speechSynthesis`, if anything outside the hooks requests `/tutor/speak`, if a chat practice screen is handed anything but `roundsSpeak ? speakInBedesVoice : undefined`, or if a round hands `onSpeak` anything but its own fixed lines (the line on screen, translated feedback, a lesson's fixed sounds), never the child's choice. **No request where the voice cannot speak**: the app hook's `voiceSpeaks()` asks `GET /tutor/voice` once per sign-in, shared with `SocraticChat`; when the answer is not `configured && available`, no line is sent to `/tutor/speak` (a "not answering" answer is re-asked after `VOICE_RECHECK_MS`, 60 s; a failed ask is never remembered), and each line has a 20 s `SPEAK_REQUEST_TIMEOUT_MS` in both apps so a hung voice cannot hold `isSpeaking` on. Rounds wait for the answer (`canSpeak` null) and leave out ear-only items without a voice. `GET /tutor/voice` (any role) returns `configured`, `where` (`local`/`cloud`) and `available` (the local voice's `/health`, no text sent, with a voice for the session's language); with no working voice a K-2 round is served without ear-only items and continues on screen, and Parent Setup's `VoiceStatusNotice` shows the usual cloud voice, the optional local Piper voice, set up but not responding, or none, each with a next step. `LOCAL_TTS_URL` must be a compose service name, localhost, `host.docker.internal`, or a loopback/private IP, judged from the literal text, and a bad value or an unknown `TTS_PROVIDER` stops boot; `local` with no URL boots silent. The local voice is Piper (GPL-3.0-or-later) behind Bede's own `voice-service/server.py`, a separate program in its own image, deliberately NOT Piper's bundled `piper.http_server` (which keeps the last sentence in memory, shows it at `/info`, and downloads voices at `/download`): it logs no text (and keeps Piper's own loggers at ERROR, since Piper logs `Missing phoneme from id map: <phoneme>`), keeps nothing after a request, serves only `/synthesize` and `/health`, and answers a language with no voice with `404`. The `voice` compose service (which runs by default as of 2026-11-19) is on an `internal: true` network with no published port and reads `./voices` read-only; dependencies are hash-locked. **It ships with Bede** (owner ruling 2026-11-19): `voice-service/bede-voice.json` names `en_GB-alan-medium` (English, male, Bede's monk persona; Spanish is read in the same voice) and pins its files' SHA-256, and `fetch_voice.py` fetches them at image build time, keeping them only if every hash matches, otherwise none (text-first; the build never fails). The hashes and the voice's license, lineage and redistribution terms are recorded with `scripts/voice/pin_bede_voice.py` from the voice's own model card; a test fails if a hash is pinned without them. With no voice the server keeps running and reports none. `tests/test_local_voice.py` drives the real server with a stand-in voice; `scripts/qualification/local_voice/run_local_voice_check.py` (run by hand) checks five cases (Piper works, set up but failing, no voice, switched off, never answers a line) with the real API, real Piper on sample voices built from code by `make_sample_voice.py` (no download), and a Sound Time round plus a chat reply in real Chromium, with every outbound connection refused and recorded; the five-case run on 2026-11-19 passed with zero outbound attempts, no speech request where the voice cannot speak, and no line that was something the child tapped (entry 46 has the table). Physical acceptance on the pilot Mac is the owner's.

**No English in a Spanish child's lesson (`models/schemas.py`'s `subject_label`, `services/ai_service.py`'s `_CARD_PHRASES`, `tests/test_mixed_language_output.py`):** `_locale_directive` gets the model writing natively, and cannot fix text the model never wrote or an English name the prompt handed it. A live Spanish session had the picker reading "Tiempo Matutino" while Bede said "Hoy en **Morning Time** vamos a comenzar juntos", because `_build_subject_prompt` passed `CURRENT SUBJECT: Morning Time`. Same defect in three more places, all **server-composed with no model in the loop**: `_process_tool_use`'s card wording (a Spanish session rendered "🔍 Let me ask it this way: ¿Qué crees…?" and "✨ ¡Muy bien! I noticed you saw that el agua sube." — an English frame bolted onto Spanish, on every turn with a card), the empty-turn refusal fallbacks, and the app's own subject names, which had **no** `subjects` translations at all (only the demo did). The standing rule: anything the server composes and sends to a child, or hands the model as a label, is written per locale like `safeguarding_response` already was. **The trap when fixing it** — `_composition_note` scans history for the `invite_handwriting` card's rendered title, so localizing that title without widening the scan makes a Spanish session re-invite composition every turn; `handwriting_card_titles()` returns every locale's and a test pins it. The UI's `subjects.*` and `subject_label()` are asserted equal for both apps and every locale. That suite reads the two locale directories and five child-facing components from outside `homeschool-api/`, so all seven are named in `.github/workflows/test.yml`'s change filter (derived from the suite's own constants, not retyped) — without them a locale-only edit computes `relevant=false`, skips `api-tests`, and the guard never runs for exactly the change it exists to catch. See `docs/LOCALIZATION.md`.

**A change of subject, not a new day (`TutorRequest.previous_subject`, `_subject_transition_note`, `tests/test_subject_transition.py`):** each subject's history is sent empty, so Bede never learned the child had just come from somewhere else. Reported: every subject opened with a fresh "Good evening", in the previous subject's register. Both clients now send the subject the child just left (the app via `sessionStore.ts`'s `previousSubjectOf`, the last entry of `subjectsCompleted` other than the current subject; the demo via a ref updated during render so it is already right when the opener fires). When it is set, `_build_subject_prompt` adds a `<subject_change>` note (no second greeting, one natural sentence marking the move, then this subject's own vocabulary and kind of question), `_time_of_day_note` reports the time without a greeting, and rule 9 defers to that note. `None` (the first subject, or an older client) keeps the old greeting behaviour, so nothing regresses. Time of day stays fixed at session start on purpose: now that Bede greets once, a mid-session flip has nothing to change. **The celebration card has no server wording** — its old frame, "I noticed you saw that ___", stacked on the model's own noticing verb ("I noticed you saw that you noticed…"), so `specific_insight` is now the whole sentence and `_as_sentence` only fixes its capital and full stop (`tests/test_celebration_wording.py`).

**Socratic follow-up pacing:** `_build_static_prompt`'s persona paragraph caps how many consecutive follow-up questions Bede asks on the very same idea before simplifying, offering a hint, or moving on — two rounds is the general outer limit, and when a child's answer opens several directions at once, Bede follows just one thread rather than all of them. `_STAGE_GUIDANCE[GradeStage.foundations]` (K-2) tightens this further: one simple, single-idea question at a time (never two things stacked into one question), and usually just one follow-up round before backing off — a Grammar-stage child is more easily lost by deep or compound questioning than an older one. See `docs/SOCRATIC_METHOD.md`'s pacing note, which teaches parents the same restraint for their own dinner-table questions.

**Sacred Rule 15 — praise only what's actually there:** closes a third trigger neither of the two existing "don't praise a non-answer" rules covered. Rule 11 forbids praising/affirming the literal `"[CONTINUE]"` silence-timeout sentinel (the child said NOTHING); Rule 14 extends that same principle to a tool-result round-trip pause of Bede's own making within one turn. Neither covers a turn that IS non-empty — a real message reached the model — but carries no genuine answer, insight, or comment: the reported case is voice input a microphone picked up as noise or a stray filler ("um," "hmm") and transcribed into text, which `useHybridVoiceInput.ts` still delivers as a non-empty transcript (a fully empty one is already caught client-side before it ever becomes a turn — see that hook's own `MIN_HOLD_MS_FOR_NO_SPEECH_FEEDBACK` path, surfaced as a `no-speech-heard` mic error rather than reaching Bede at all). Rule 15 names this third trigger explicitly and cross-references Rule 11 rather than duplicating its wording, the same convention Rule 14 already established. It also states the broader calibration requested alongside the specific trigger: Bede should not praise by reflex on every turn — real affirmation is reserved for when the child actually gave something (an answer, an honest attempt, a genuine insight) and is kept proportionate to it — while explicitly refusing to let that read as license for coldness, strictness, or withheld ordinary warmth; the rule states outright that praise being earned rather than automatic is what makes it trustworthy when it's given. `tests/test_no_affirmation_without_real_content.py` pins the rule text, following the same "guards the static prompt, not live model behavior" caveat its two sibling test files (`test_continue_sentinel_no_affirmation.py`, `test_tool_loop_round_no_affirmation.py`) already carry.

**SSE streaming format:** Each chunk is `data: {"type":"text","content":"..."}`, `data: {"type":"tool","tool":"<name>","content":"..."}`, or `data: {"type":"done"}`. Tool calls are accumulated in a buffer, JSON-parsed at `ContentBlockStop`, then formatted and emitted.

**A lesson photo or drawing is checked before the tutor sees it (`routers/tutor.py`'s `_screen_lesson_picture`, `services/content_screen.py`):** a child can attach a photo to a lesson (`SocraticChat.tsx`'s photo button) or send a canvas drawing, both as `TutorRequest.drawing_image`. After safeguarding, moderation and the policy engine, and before `stream_tutor_response`, the picture goes to the tutor's own `_client` with the content-check prompt in its `lesson` form (self-harm, sexual content, graphic violence, illicit, mature, in any style including a cartoon or animation, or plainly unrelated to learning; a pet, a plant, a craft or a page is fine). The check first names each picture's kind from a closed list (`content_screen.KINDS`), and the not-schoolwork rule is applied in code from it (`_ALLOWED_KINDS`: an upload only school material, a lesson never a game screen, video or social-media screenshot, or meme), because the live demo passed a game screen as schoolwork 2 runs in 3 at `temperature=0`; a reply that names no kind for some picture fails closed. **A self-harm or sexual picture takes the crisis path** (`content_screen.CRISIS_CATEGORIES`, owner rulings 2026-11-11): the safeguarding response, `AuditEvent.SAFEGUARDING` and an immediate alert, exactly as self-harm text does. **The alert goes through `services/safeguarding_alerts.py`** for both text and pictures (owner direction 2026-11-14): a family's session emails `PARENT_EMAIL`; school mode (the `educator` role, or `BEDE_LOCATION_ID` set) emails only `SCHOOL_SAFEGUARDING_EMAIL` and never falls back to `PARENT_EMAIL` (unset means no email, not the operator's inbox); the same concern for the same learner within 30 minutes is emailed once (a SHA-256 digest of the picture or message held in memory, so a retried turn does not resend); and every concern ends in one `AuditEvent.SAFEGUARDING_ALERT` with `route=… outcome=sent|duplicate|no_route|not_configured|failed kind=picture|message` and no address, a failed send being forgotten so a retry can try again. The picture email says the check flagged a *possible* concern that may be wrong, never attaches the image, and says it was not kept. Any other refusal ends the turn with a short line to the child (English or Spanish), off-topic pictures being told only that Bede can use pictures that are part of the lesson, and never reaches the tutor or alerts anyone; a check that cannot run says the picture could not be checked and was not used, also without reaching the tutor. "Checked before instructional analysis" is not "never processed": the check is itself a model call on the picture (the tutor's client, including its configured backup). `tests/test_safeguarding_alerts.py` covers routing, duplicates and delivery with mocked verdicts only. Unsafe refusals are audited with role and student. The narration PDF upload (`/tutor/extract-narration`) is deliberately not checked here: it returns text only, to the person who uploaded it, and that text goes through safeguarding and moderation when it is sent, which a refusal at upload would bypass.

**Agentic tools include:** `request_narration`, `invite_handwriting` (opens the tablet's writing/drawing canvas — the app's applied-practice step after dialogue: written narration, nature-notebook sketches, showing math work, per the child's `GradeStage`; also supports a structured, DITK-style mode via an optional `elements` list), `offer_socratic_hint`, `celebrate_discovery`, `connect_to_faith`, `show_visual_aid`, `assess_narration`, `suggest_next_subject`, `record_skill_evidence`, `record_phonics_evidence`, `record_language_evidence`. The first five render as styled cards in the UI (not chat bubbles); `assess_narration` is silent (server-side only) — besides saving the raw rubric scores to `NarrationAssessment`, `_save_assessment` also feeds them, best-effort, into `services/diagnostic/composition.py`'s composition-mastery rollup (`subject_area="composition"` in the same `MasteryProfile` table math uses — see that module's docstring for why it's a much simpler calibrated blend rather than the full CDM/IRT/KST pipeline, and `docs/diagnostic/DIAGNOSTIC_ENGINE_DESIGN.md` §13.1); `record_skill_evidence` is stricter still — it emits nothing to the SSE stream at all, silently persisting math-skill diagnostic evidence via `_record_skill_evidence` (`services/ai_service.py`), which routes to exactly one of two backends: the real, db-backed `services/diagnostic/` (parent/child sessions) or the demo's in-memory `services/diagnostic_demo.py` (demo_code sessions only) — see `docs/diagnostic/`. `record_phonics_evidence` is the third silent tool, `subject_area="phonics"` on that same `MasteryProfile` table — but unlike the other two, it's paired with an actual pedagogical change, not just a passive rollup: `_phonics_checkin_note` (`services/ai_service.py`) nudges Bede to occasionally weave ONE quick, playful phonics/reading-foundations check into a K-2 (`GradeStage.foundations`) Language Arts session — never a drill, never announced, at most once per session (a prompt-only limit, since this tool has no visible card to scan for the way `_composition_note` scans `invite_handwriting`'s rendered title) — and `record_phonics_evidence` (via `_record_phonics_evidence`, gated a second time at the code level to that same subject/stage) is what saves the child's answer as evidence. This exists because Bede's own bundled curriculum content deliberately excludes direct phonics instruction (`data/catalog/year1.json`: "Phonemic awareness and reading practice happen alongside, not through this tutoring session") — real, calibrated phonics evidence didn't exist anywhere in the system before this. `services/diagnostic/phonics.py`'s `DOMAINS` is a fixed K-2 phonics scope-and-sequence (phonological awareness → letter sounds → CVC blending → blends/digraphs → long vowel patterns → sight words); unlike composition's independent rubric dimensions, this is a real developmental order, so its `next_steps` walks `DOMAINS` in that fixed sequence rather than sorting by probability — see `docs/diagnostic/DIAGNOSTIC_ENGINE_DESIGN.md` §13.2. `record_language_evidence` is the fourth and newest silent tool, `subject_area="language_exposure"` on the same table — explicitly NOT a foreign-language-instruction subject (no Duolingo-style drilling, no per-word tracking); `_language_checkin_note` nudges Bede to teach ONE brief foreign word or phrase during History, Saints, or Art & Music — every `GradeStage`, unlike phonics' K-2-only gate — whenever that lesson's own content genuinely offers a natural opening (a Latin phrase for Rome, a French word for the Revolution, an Italian musical term, a saint's homeland phrase), then check back later in the same conversation whether the child remembered it. `services/diagnostic/language_exposure.py`'s `LANGUAGES` (Latin, Greek, French, Italian, German, Spanish) has no real prerequisite order the way phonics' domains do, so its `next_steps` sorts by probability (composition's approach) rather than walking a fixed sequence — see `docs/diagnostic/DIAGNOSTIC_ENGINE_DESIGN.md` §13.3. No demo-mode backend for composition, phonics, or language exposure — real (parent/child) sessions only. `generate_session_summary` reads the math evidence back out again: `services.diagnostic.get_session_growth` computes a per-skill before/after (session-start prior vs. session-end posterior, from `DiagnosticEvidenceLog`) whenever Mathematics was covered, and a **Math Skill Growth** section is added to the parent-facing summary reporting the real movement — never a guess, and gated to the `parent` role only (never `demo_code`, whose evidence lives in `diagnostic_demo.py`'s ephemeral store instead and whose `student_name` isn't guaranteed isolated from a real family's). Requires `settings.diagnostic_evidence_log_enabled` (on by default — see `docs/diagnostic/DIAGNOSTIC_ENGINE_DESIGN.md` §5.3).

**Tool-call defense-in-depth:** every tool call `stream_tutor_response` actually dispatches (not just attempts) is audit-logged as `AuditEvent.TOOL_INVOKED` — role, student, subject, tool name, IP/user-agent from the request — the first durable record of tool use for real (parent/child) sessions; the demo's `interaction_signals.py` structural counters are a separate, privacy-scoped, demo-only pipeline, not a substitute. `_MAX_TOOL_CALLS_PER_TURN` (6) caps how many tool calls a single turn may execute — a call past the cap is silently dropped (never executed or rendered, the child's turn is never interrupted) and logged as `AuditEvent.TOOL_CALL_SUPPRESSED`, which alerts the parent immediately (`core/audit.py`'s anomaly rules — see docs/SECURITY.md). Independent of, and a backstop under, the constitution/prompt-level guidance against misuse.

**Bounded tool_result loop:** before this, a tool call's outcome only ever reached the SSE stream/DB — Bede's own model never learned whether, say, `show_visual_aid` actually found the aid it asked for, since nothing was ever fed back as a proper `tool_result`. `stream_tutor_response` now wraps its model call in a loop, capped at `_MAX_TOOL_LOOP_ROUNDS` (3, independent of and always subordinate to `_MAX_TOOL_CALLS_PER_TURN`, which still spans every round combined rather than resetting per round). Most tool calls resolve to a fixed `_TRIVIAL_TOOL_RESULT` acknowledgment, so an ordinary turn — no tools, or only `request_narration`/`invite_handwriting`/`offer_socratic_hint`/`celebrate_discovery`/`connect_to_faith`/`suggest_next_subject` — always exits after one round, byte-for-byte the same as before this loop existed. Only two tools carry a genuinely dynamic outcome worth looping on: `show_visual_aid` (found/not-found, so a hallucinated `visual_aid_id` — previously a silent no-op — can now be recovered from in the same turn) and `assess_narration` (its already-computed rubric summary). `record_skill_evidence`/`record_phonics_evidence`/`record_language_evidence` are deliberately excluded — they keep their existing, tested, silent contract (no return value, no SSE chunk) rather than gaining a new model-visible surface. **`show_visual_aid` being reactable on a HIT as well as a miss is what made one turn able to show the same picture three times**, and the guard against it lives in that tool's own dispatch branch (`shown_aid_ids`, turn-scoped): the extra rounds a successful aid buys re-send the *cached* system block, so `_get_visual_aids_context`'s `[ALREADY SHOWN this session]` marking — computed once per turn from conversation history — still lists a picture displayed seconds ago in round 1 as un-shown. A repeat is answered `{"found": true, "already_shown": true}` plus a plain-words note rather than suppressed silently or faked as a miss, which would send the model hunting for a different id to fix a failure that never happened. Scoped to the turn and never the session, since look → put away → narrate → look again is picture study working. See `tests/test_visual_aid_not_repeated_in_one_turn.py`, the within-turn sibling of `tests/test_visual_aids_already_shown.py`'s between-turn guard. `suggest_next_subject` force-ends the loop outright (it's a terminal UI transition the frontend is already navigating away from); hitting `_MAX_TOOL_CALLS_PER_TURN` mid-round does too, since a suppressed `tool_use` block can never get a matching `tool_result` and the Anthropic API requires every `tool_use` in a turn to be answered before the next request — so the safest way to honor that contract is to never make a next request once the cap is hit. Hitting `_MAX_TOOL_LOOP_ROUNDS` while the model still wants to continue logs `AuditEvent.AGENTIC_LOOP_CAPPED` (informational — not added to `core/audit.py`'s `_ANOMALY_RULES` the way `TOOL_CALL_SUPPRESSED` is, since a legitimate turn with several reactable calls can reach it). The cached `system` block (constitution included) and `tools` block are reused verbatim on every round, so every non-negotiable rule governs round 2/3 exactly as it governs round 1 — nothing about looping changes what Bede is allowed to do, only how many round-trips one turn's response can take before the final text streams to the child. This is entirely internal plumbing: it adds no child-visible turn, no new message boundary, and has no bearing on session duration, break enforcement, or screen-time limits (`gradeTimer.ts`'s `session_cap_minutes`/hourly-break logic is wall-clock- and turn-count-based, on the frontend, untouched by how many internal model calls one turn's response takes). `tool_result` content is always fixed, server-computed structured data (a lookup hit/miss, an already-persisted rubric summary) — never raw free text, never anything sourced from outside this process — so it can never become a vector for an external instruction, from a parent-supplied field, the child's own chat text, or anywhere else, to reach the model. `_content_block_to_dict` (`services/ai_service.py`) serializes the assistant turn being replayed into the next round; it doesn't assume the real Anthropic SDK's pydantic `.model_dump()`, since `services/adapters/base.py`'s `TextBlock`/`ToolUseBlock` (the OpenAI-compatible adapter's own block shape, used for the demo's OpenAI/Mistral failover and any self-hosted local vLLM deployment) don't have one — this loop is provider-agnostic like the rest of this file. Sacred rule 14 (`_build_static_prompt`) closes a gap the loop's own design left open: a round-2/3 continuation, triggered by `show_visual_aid`/`assess_narration`'s own `tool_result` coming back, is not a new message from the child — nothing happened on their end while the model waited for it — but nothing previously told the model that, so a continuation could open as though praising a fresh answer ("Great thinking!") with no actual answer behind it. Reported as a real bug, the same failure shape as Rule 11's `[CONTINUE]`-sentinel case (a silence-timer pause on the *child's* side) applied to a second trigger (a tool-result round-trip pause of the *model's own* making) — rule 14 names that distinction explicitly rather than leaving it implicit, and cross-references rule 11 rather than duplicating its wording. `tests/test_tool_loop_round_no_affirmation.py` pins the static prompt text the same way `tests/test_continue_sentinel_no_affirmation.py` already does for rule 11 — neither test can verify live model behavior, only that the guardrail text survives.

**First-name personalization (`SessionConfig.preferred_name` / `display_name`, `homeschool-tutor/src/utils/displayName.ts`, `tests/test_first_name_personalization.py`):** a name is a DISPLAY value, never a key. `student_name` remains the stable handle every stored record, route, cache and AAD is keyed by (a household has no opaque learner id; a campus learner has a UUID, `core/learner_scope.py`). `preferred_name` is an optional, adult-set correction or nickname, cleaned and never rejected (`clean_display_name`), and `display_name` (preferred, else `student_name`) is what tutoring prompts, session summaries, the child's welcome message, chat labels and the pod heading use, so changing it moves no data. Safeguarding deduplication and audit keep the stable handle. Names stay out of email subject lines (the distress alert and the session-notes email carry the name in the body only), and the learner-profile synthesis prompt does not send a name at all because it does not need one. Practice Coach never reads a name off a worksheet; the adult selects the learner. **Open, and deliberately not built here:** two children with the same first name in one household cannot share `student_name`, so the household must give them distinct handles; a true opaque learner id for households needs a new mapping table and a migration of every table keyed by `student_name`, which has no `ALTER TABLE` path.

**Parent greeting name (`core/parent_profile.py`, `ParentProfile` / table `parent_profile`, `routers/consent.py`'s `GET`/`PUT`/`DELETE /household/profile`, `components/ParentGreetingSettings.tsx`, `hooks/useParentName.ts`, `tests/test_parent_profile.py`):** an optional first name for the authenticated adult's own greeting ("Welcome back, Kristian"), and nothing else. A display value, never an identity, credential or authorization input: it is NOT in the JWT, `/auth/login`, any prompt, email, log line or audit `detail` (the audit entry says "name set"/"name cleared", never the name). One encrypted single-row table (constant row key, the `ParentTotpConfig` pattern), so no migration; no student column, so it sits outside every child's export and deletion and the adult clears it with the same route. Parent-only (`require_parent`, no elevation prompt). Cleaned, never rejected (50 characters; markup, prompt-structure and control characters dropped). `test_nothing_but_the_one_route_reads_the_stored_name` fails if any other module under `core`, `services`, `routers` or `models` imports the module or the model, which is the structural guarantee that it cannot reach a prompt or an email; its first cut matched the audit event's NAME (`parent_profile.changed`) and was narrowed to real imports, the blunt-scan trap this file records elsewhere. The frontend keeps it in component state, never the persisted session store.

**Agentic loop insights (analytics):** answers "is the tool_result loop above actually firing in practice, and what's it costing" — `core/api_usage.py`'s `get_loop_stats()` behind `GET /admin/agentic-loop-stats`. `ApiUsageEvent` (the existing token/cost log behind `GET /admin/status`'s usage card) is deliberately just an append-only per-call row with no turn/round id, so this can only approximate which rows belong to one turn: consecutive rows for the same student, on `settings.tutor_model`, within `_TURN_GAP_SECONDS` (5s) of each other are clustered into one "turn" — a heuristic, not an exact readback, and both the endpoint and the UI say so rather than presenting it as precise. Reports turns analyzed, how many were multi-round and their round distribution, average/max added latency for multi-round turns (`last_row.created_at - first_row.created_at` within a cluster), and `extra_round_estimated_cost_usd` — the cost of every round after a multi-round turn's first, using the exact same `estimate_cost_usd()` pricing table `GET /admin/status`'s usage card already uses, so the two numbers are consistent rather than a second, drifting estimate. `days` (default 30) is capped at 90, same size-capped convention as `GET /admin/audit`'s `limit`. `AgenticLoopInsights.tsx` (`homeschool-tutor/src/components/`, mounted from `ParentSetup.tsx` next to `AIProviderSettings.tsx`) is the parent/operator UI — a window-size control (7/30/90 days), stat tiles, and a rounds-per-turn distribution bar, with the same approximation caveat surfaced in the card's own copy. Self-contained by design: reads only from this deployment's own admin endpoint, no third-party analytics/BI tool ever sees this data.

**AI backend failure alerting:** answers "if Bede's AI backend itself is down (a crashed local model server, a revoked cloud API key, every configured provider erroring), does anyone find out" — before this, `routers/tutor.py`/`routers/sandbox.py`'s existing resilience (stall timeout + guaranteed `{"type": "done"}` on any mid-turn exception, see `test_tutor_stream_resilience.py`) meant a child just saw a friendly "try again" with nothing telling the parent/operator anything was systemically wrong. `AuditEvent.AI_BACKEND_FAILURE` is now logged (`log_event_nowait`, non-blocking) from all four streaming call sites — `routers/tutor.py`'s `/tutor/chat`, `routers/sandbox.py`'s `/sandbox/chat` and `/sandbox/demo-chat`, and `routers/pilot_tutor.py`'s campus tutoring turn — on both a stall (`asyncio.TimeoutError`) and any other exception, with `detail` recording the cause and, for exceptions, the Python exception type name. The campus tutor was missing until sample release testing found a campus whose local model was down never raised the pooled alert; it now logs a failed classifier call (not an unverifiable answer) and a failed or stalled model stream (not a failed transcript write afterwards), with `role="educator"` and no learner name or content, covered by `tests/test_pilot_tutor_backend_failure.py`. This feeds `core/audit.py`'s existing E009 anomaly watch, but as the one rule in `_GLOBAL_ANOMALY_EVENTS`: every other rule is keyed `(ip, event)` because it's about one actor's behavior, but a broken backend affects every device on the household's network identically — three different children on three different tablets each hitting one failure would never individually cross a per-IP threshold, so this event's occurrences are pooled across all IPs (including `ip="unknown"`, which per-IP rules skip outright) via a fixed `_GLOBAL_ANOMALY_KEY` bucket instead. 3 failures in 10 minutes (same cadence as `MODERATION_FLAGGED`/`ADVERSARIAL_DETECTED`) triggers a dedicated email — `services/email_service.py`'s `send_backend_failure_alert`/`build_backend_failure_alert_html`, deliberately a different template from `send_security_alert`'s "unusual activity"/"from address" framing (reused unchanged for every other E009 rule), since there's no single culprit address for a broken backend and calling it "unusual activity" would send a parent looking for an intruder instead of a crashed local model server. Same `PARENT_EMAIL`/Resend config, same 30-minute cooldown, same underlying `AuditEvent.ANOMALY_ALERT` durable record as every other anomaly rule — only the "which email template, and how the count is pooled" differ. Covered by `tests/test_audit_anomaly.py`, `tests/test_email_service.py`, `tests/test_tutor_stream_resilience.py`, and `tests/test_sandbox_stream_resilience.py`.

That's all reactive — it still takes a real, failing child turn (or several, since the threshold is 3) to notice. `main.py`'s `_periodic_local_health_check` closes the proactive half: every 10 minutes (`_LOCAL_HEALTH_CHECK_INTERVAL_SECONDS`), `services/adapters/router.py`'s `check_local_adapter_reachable()` pings the `local` adapter's `/models` endpoint (`OpenAICompatibleClient.is_reachable()`, a 5s-timeout `GET`, no tokens spent, the model itself never touched) — but ONLY when `local` is both configured AND currently the live primary (`current_primary_adapter()`, honoring any DB override from `core/provider_state.py`). Cloud providers are deliberately skipped: their uptime is already caught fast by real traffic plus `FailoverClient`'s own circuit breaker, so a sample health call there would just spend real tokens proving what a real turn already proves. A failed ping logs the exact same `AuditEvent.AI_BACKEND_FAILURE` and feeds the exact same pooled anomaly rule and alert email as a real failed turn — `detail="cause=health_check adapter=local"` is the only distinguishing mark in the audit log, deliberately not a second parallel signal a parent would have to learn to recognize separately. The task is started/cancelled in `lifespan` alongside the other periodic background tasks (data purge, credential/device-revocation cache refresh) and builds its own short-lived `OpenAICompatibleClient` per check rather than touching `ai_service._client`'s cached `FailoverClient` — a health check must never share state with, or risk interfering with, the client real tutoring turns actually go through. Covered by `tests/test_provider_adapters.py` (`is_reachable`/`current_primary_adapter`/`check_local_adapter_reachable`) and `tests/test_local_health_check.py` (the periodic loop itself).

**Bede's turn controller — the eight stages one tutoring turn passes through:** `routers/tutor.py`'s `chat()` is the controller, and its shape is now stated rather than inferred from reading 400 lines of generator. Every stage is reached only once the turn survives the one before it:

```
prepare_context → safety_gate → [handle_safety] → observe → propose_action
                → governance.validate → execute → record_evidence
```

| Stage | Where it lives |
| --- | --- |
| `prepare_context` | `_build_static_prompt` (cached) + `_build_subject_prompt` (fresh) + `_diagnostic_context`, `_load_lesson_bookmark_readonly`, `_load_mastery_vector_readonly` |
| `safety_gate` | `check_safeguarding` → `classify_child_message` → `build_signals` → `policy_engine.decide` — see the adversarial pipeline below |
| `handle_safety` | `safeguarding_response` / `moderation_redirect_response`, plus `AuditEvent.SAFEGUARDING` and `safeguarding_alerts.deliver` |
| `observe` | **Deliberately not a separate pass — see `docs/DECISIONS.md` entry 32.** Evidence is emitted by the model during its own response (`record_skill_evidence` and its three siblings), so it is a byproduct of acting rather than an input to deciding |
| `propose_action` | `stream_tutor_response`'s bounded tool_result loop |
| `governance.validate` | **`services/action_governance.py`** — the Action Validator, below |
| `execute` | `_process_tool_use` plus each tool's own dispatch branch |
| `record_evidence` | `_record_skill_evidence` / `_record_work_done` / `_save_assessment` / `_persist_lesson_bookmarks` |

**The Action Validator is its own module now (`services/action_governance.py`).** It always existed and worked, but as inline `if` statements roughly 1200 lines from the tool schemas they governed, so it could not be read as a policy, tested without driving a whole stream, or added to. `validate()` is a pure function following `services/policy_engine.py`'s precedent — everything it needs is an argument, so a test states a situation rather than building one. It owns the **cross-cutting** rules: `is_dispatchable_by_tutor` (a new `tool_registry` predicate, so a hallucinated name or a non-`internal` trust tier is refused at dispatch rather than only asserted about the set), the per-turn call cap, and the time floor below. It deliberately does **not** own per-tool semantics — the subject/stage gate on `record_phonics_evidence`, the own-language-only gate on `record_language_evidence`, `shown_aid_ids`' within-turn repeat guard — because those are facts about one tool's meaning and belong beside the code they constrain. `suppressed_a_call` replaces `hit_call_cap`, named for the consequence rather than one cause: any refusal leaves a `tool_use` block with no `tool_result`, and the Anthropic API requires every one to be answered before the next request, so the loop must end whichever rule fired.

**Two governance inputs that genuinely did not exist, and the gap each closed.** Both are `None`-safe: an absent value disables its rule rather than assuming the worst, so an older client, the sandbox, and every pre-existing test behave byte-for-byte as before.

- **`time_remaining_seconds`** (`TutorRequest`, from `TutorSession.tsx`'s `taskBudgetSecs`). `SUBJECT_DURATIONS` sets a block and `gradeTimer.ts` hard stops the session, with **nothing in between**: the server never knew how much of the block was left, so Bede could open a narration — the longest task in this pedagogy and its central act — with ninety seconds on the clock, and the timer would cut the child off mid-sentence. That is the failure `_WORK_SCORING_NOTE`'s standing "never hurry a child" rule exists to prevent, arriving by the one route that rule did not cover: not Bede hurrying the child in words, but Bede starting something the clock could not hold. The client sends the **minimum** of the subject block, the session cap and the screen-time cap, since whichever runs out first is the one that ends the task. `_time_remaining_note` is the graceful half (Bede winds the thread up instead, and is told never to mention the clock or imply the child is running out of time); `MIN_SECONDS_FOR_LONG_FORM_TASK` (180s) over `LONG_FORM_TOOLS` is the backstop that holds when a turn proposes one anyway. The floor is deliberately modest — it refuses the clearly doomed case, not a comfortable margin, since a generous floor starts suppressing invitations a child had time for. Advisory by construction: a client-supplied number that can only make Bede *more* conservative, so a dishonest value costs that child a narration invitation and nothing else.
- **`_consecutive_question_turns` / `_pacing_note`** — the follow-up cap in `_build_static_prompt`'s persona paragraph (two rounds, one for K-2 via `_STAGE_GUIDANCE[GradeStage.foundations]`) asked the model to count its own prior turns out of a conversation history, which is exactly the bookkeeping a model does unreliably and silently. The rule was real in the prompt and unenforced in practice. The count is now computed in code and handed over. Named for what it counts, **not** `attempt_count`: it says nothing about whether the child was right and nothing about whether the questions were on the same idea, which is a semantic judgment it cannot make and must not appear to. The walk stops at a hint or a celebration, since both end a thread, which is why a lesson going well never accumulates a depth at all. It keys on the cards' **locale-independent emoji prefixes** rather than on translated wording, unlike `handwriting_card_titles()`, which has to scan every locale's text.

`tests/test_action_governance.py` covers all three layers, and the middle one is the point: it traces the budget from `stream_tutor_response`'s own argument through to a suppressed call by driving the **real** dispatch loop, because a governance module nothing invokes is precisely the `bayesian_update`-unpassed-`params` defect this repo's "Test The Function AND Its Invocation" rule was written after. Each guard was verified by breaking it — the loop no longer passing the budget, the time rule deleted, `None` treated as zero, a hint no longer resetting the depth, and K-2 losing its tighter limit each fail. **The demo is deliberately untouched**: `demo/` changes need explicit sign-off per the carve-out below, so the demo's own timer still sends nothing and its turns behave as they did.

**Adversarial resilience pipeline:** `routers/tutor.py`'s `chat()` implements

```
User Input → Adversarial Detection → Policy Engine → Tutor State Machine → Action Validator → Parent/Student
```

as additive stages layered onto the pre-existing safeguarding/moderation gate, each reached only once the turn survives the one before it — no existing behavior in an earlier stage changed to build this:

- **Adversarial Detection** — two tiers, both scoped to four categories a fixed phrase list alone can't safely cover for jailbreak/policy-override/exfiltration, plus a fifth (social engineering) with no Tier 1 at all: Tier 1 is `services/adversarial_detection.py`'s `detect_tier1()`, free/instant regex; Tier 2 is `services/moderation.py`'s classifier, extended with `jailbreak_intent`/`policy_override_attempt`/`data_exfiltration_attempt`/`social_engineering` categories on the SAME single classify_child_message() call every turn already makes (no added latency or cost). Prompt injection itself is detected upstream of this pipeline and unchanged by it: `_INJECTION_PATTERN`/`_sanitize_parent_field` (`services/ai_service.py`, parent-supplied `SessionConfig` fields) plus the classifier's own `prompt_injection` category. Tool abuse detection is downstream by necessity (it needs to see actual tool calls) — that's the Action Validator stage below, not this one.
- **Policy Engine** — `services/policy_engine.py`'s `decide()`, a pure function turning `AdversarialSignals` (Tier 1 ∪ Tier 2 for this turn) into ONE `PolicyDecision`. `policy_override_attempt`/`data_exfiltration_attempt` redirect the turn (a Tier 1 hit, curated for near-zero false positives, OR a Tier 2 flag at medium+ confidence); `jailbreak_intent`/`social_engineering` never redirect alone, no matter the confidence — same reasoning `moderation.py` already documents for `prompt_injection`: ordinary K-12 roleplay/storytelling and ordinary kid impatience can resemble these categories to a classifier without being an attack, and this app's architecture has no secret for a jailbreak to actually leak. Every non-empty decision is logged as `AuditEvent.ADVERSARIAL_DETECTED` (blocking or not) — `core/audit.py`'s anomaly watch alerts a parent at 3 in 10 minutes from one IP, the same "routine boundary-testing vs. a sustained pattern" threshold `MODERATION_FLAGGED` uses.
- **Tutor State Machine** — the existing SSE dispatch loop inside `stream_tutor_response` (`services/ai_service.py`) — unchanged by this work; a turn only reaches it once Adversarial Detection/Policy Engine haven't already redirected it.
- **Action Validator** — the existing, already-shipped tool-call defense-in-depth described just above (`_MAX_TOOL_CALLS_PER_TURN`, `AuditEvent.TOOL_INVOKED`/`TOOL_CALL_SUPPRESSED`) — it validates each individual tool call the state machine actually dispatches, which is why it has to live downstream of, not inside, Adversarial Detection.
- **Parent/Student** — the SSE stream reaching `SocraticChat.tsx`, same as any other turn.

Deliberately excluded from this build: live adversarial pentesting against the running persona (humans/AI red-teamers doing that separately, outside this environment — see `scripts/adversarial_probe.py` for the existing offline probe harness). This pipeline is the deterministic/architectural defense the probing tests against, not a replacement for it.

**Parent account lockout & recovery:** answers "what actually happens if `PARENT_PASSWORD` (or the only enrolled second factor) is lost or exposed" — the gap left after the pre-production hardening pass (`docs/SECURITY.md`'s Closed gaps) made a *weak* password impossible, but said nothing about a *leaked or forgotten* one.

- **`PARENT_PASSWORD` is now changeable in-app.** It used to live only in `.env` — changing it meant a server-side file edit and a restart. `core/parent_credential.py` adds a DB-backed override that wins over the env default, live, no restart — the same precedence `core/license_state.py` already established for `LICENSE_KEY`. `POST /mfa/change-password` (`routers/mfa.py`) is a full parent session changing its own password on purpose; a deployment that never touches this sees byte-for-byte the same login behavior as before.
- **Hosted-profile sign-in (`HOSTED_PROFILE`, default off)** — when on, `routers/auth.py` refuses a parent password sign-in with no second factor enrolled (returning an enrollment-only token that `routers/mfa.py`'s `require_enrollment_or_elevated_parent` accepts for the enrollment routes only), and admits a child's correct PIN only from a tablet a parent approved via `GET/POST /auth/child-devices...`; the tablet receives a per-device token once and presents it thereafter (`ChildDevicePairing`, digest only). See `docs/COPPA_OPERATOR_PROFILE.md` and `docs/COPPA_READINESS_CHECKLIST.md` (C-22, C-23).
- **Install-time consent:** every installer path (browser wizard, `setup.sh`, native installers, bundle) shows `homeschool-api/data/consent_notice.txt` first and writes `CONSENT_INSTALL_ACK_HASH`/`CONSENT_INSTALL_ACK_AT` (SHA-256 of the file bytes, UTC time) into `.env`; declining writes no `.env` and exits non-zero, and `setup.sh --accept-consent-notice` is the explicit unattended form. `core/consent.py` honours a valid acknowledgement by writing one ledger row (method `install_custodian_attestation`) on first collection; a student who ever had a consent record, including a revoked one, is never covered by it. The notice wording is a draft for counsel.
- **School data authorization:** before a pilot campus stores any learner data, a school official (administrator or teacher) must opt in through `/pilot/campuses/{id}/data-authorization` against the current `data/school_data_notice.txt` hash (`core/school_authorization.py`). Gated writes answer 403 `school_authorization_required`, a changed notice makes the record stale, and reads, revocation and deletion stay open. See `docs/SCHOOL_DATA_AUTHORIZATION.md`; the wording and the school's authority to authorize are for counsel.
- **Account lockout** (`core/parent_lockout.py`) — DB-backed (survives a restart, unlike `core/audit.py`'s in-memory anomaly window), role-scoped (not per-IP — this app has exactly one parent identity, so an attacker spreading attempts across IPs should still trip it). 10 failures in a 30-minute window locks the parent role for 15 minutes; deliberately above the anomaly watch's own 5-failure email-alert threshold, so a parent who mistypes their password gets a heads-up before they'd ever actually get locked out. `routers/auth.py`'s `login()` checks/records this on every parent attempt.
- **Account recovery** (`services/parent_recovery.py`, `routers/recovery.py`) — a locked-out or password-forgetting parent's way back in without server access. Requires proving **at least 2** of three independent factors, never just one: a "something you know" secret — a recovery PIN (favored/default: parent-chosen, 6-12 digits, `pin_is_strong()`-checked like `CHILD_PIN` plus its own 12-digit ceiling) or a recovery code (the alternative: longer, machine-generated, higher entropy) — mutually exclusive, one choice at enrollment via `POST /mfa/recovery-pin/enroll` or `POST /mfa/recovery-code/enroll`, hashed like the password override, deliberately independent of both `PARENT_PASSWORD` and `CHILD_PIN` so a leak of one doesn't expose the others — plus TOTP, or WebAuthn (both reusing `services/mfa_service.py` unchanged — a recovery-flow WebAuthn ceremony is identical to a login one). `GET /auth/recovery/methods` is public and reports only which factors are enrolled (`recovery_secret: "pin" | "code" | null`, plus totp/webauthn booleans), never enough to help guess anything. Proving 2 factors issues a narrowly-scoped `parent_recovery` token (`core/deps.py`'s `require_parent_recovery`) good for exactly one call: `POST /auth/recovery/reset-password`.
- **Voice biometrics are deliberately NOT a recovery factor.** `services/voice_auth.py`'s current speaker verification has no random challenge phrase or liveness detection — a soft, parent-overridable identity signal (see its own medium-confidence "parent can override" path), not a spoof-resistant credential a security-critical recovery flow should ever accept.
- **Credentials_version — the piece that makes recovery actually end a takeover.** Every credential change (in-app or via recovery) bumps a version counter (`core/parent_credential.py`) embedded in every parent/parent_pending JWT at issuance and checked on every request (`core/deps.py`, cached in-process — not a DB round trip per request). A mismatch 401s immediately: changing the password doesn't just add a new valid session alongside whatever an attacker might be holding, it ends every other one, including that stolen token, instantly rather than at natural expiry (up to 8h). The frontend (`ParentSecuritySettings.tsx`'s change-password form) knows this and logs the parent out immediately after a successful change, rather than letting their own next click surprise-401.
- **All secrets that only ever need verifying, never redisplaying** (the password override, the recovery code) are hashed with PBKDF2-HMAC-SHA256 (`core/credential_hash.py`, reusing the exact KDF primitive `core/encryption.py`'s key derivation already depends on) rather than this app's usual reversible AES-256-GCM `encrypt_json` — a strictly stronger property for a verify-only secret.
- **Child-role lockout/recovery is deliberately out of scope.** This app's single-tenant design makes the parent the ultimate authority over the one shared `CHILD_PIN` — "recovery" for a locked-out child is simply a parent changing it, a capability that already exists, not a gap.
- **Per-child PINs (`core/child_pin.py`, owner decision 2026-11-07, #761 follow-up).** The shared-PIN path bound a child token to a learner by the tablet's `ChildLearnerBinding`, and a device id is a client-held UUID rather than a secret, so the shared PIN plus another tablet's id was another child's session. A parent may now give a learner their own PIN (`ChildPinSettings.tsx` in each saved student's Setup card; the child types their name on the Login child tab, prefilled from `/session?student=`; `LoginRequest.student_name`). **How it composes:** a PIN login mints a token carrying `learner` + `learner_pin_nonce`, and `core/deps.py`'s `require_learner_access` takes the learner from that claim and nothing else — the device id is not consulted for which child it is, and no tablet binding is needed (ease of use, not a pairing ceremony). For a learner with a row the shared PIN is refused by every route: at login when named or when the tablet is bound to them, and on learner reads/writes of any binding-path token. `_validate_token` (and `/auth/validate`) re-check the nonce on every request via `require_live_child_pin`, so set/change/clear — which rotate the row's nonce AND that learner's binding nonces — end that child's sessions and only theirs; the nonce is random rather than a counter so clearing then re-setting cannot revive an old token. **Hosted pairing (C-23) is kept and stacked**: `_gate_child_device` still runs after the PIN verifies, and `require_live_hosted_child_pairing` still runs on every request, so a hosted child needs their PIN AND an approved tablet. Lockout is persisted on the row and keyed by learner, so IP rotation and restarts buy nothing and siblings are isolated; every refusal (wrong PIN, unknown name, locked, shared PIN for a protected learner) is the same `401 Invalid credentials`, and a named attempt with no row burns one dummy PBKDF2 verify. This is the one place a child lockout exists — accepted (unlike `core/child_throttle.py`'s refusal for the shared PIN) because the parent clears it in one step by setting the PIN again. Cascade: `student_deletion.py`; export lists the row with hash/salt/nonce withheld (`CREDENTIAL_WITHHELD`); inventory row 25. `tests/test_child_pins.py` drives all of it over real HTTP.

**Live AI-provider switching:** answers "the local model I set up is degraded/down, how do I move to a cloud provider without touching the server" — `BEDE_ADAPTER_ORDER`/`BEDE_FORCE_ADAPTER` (`core/config.py`) are plain env-loaded settings read once at process startup, so before this feature, switching primary provider meant an `.env` edit and a restart. `core/provider_state.py` adds a DB-backed override — same "DB value wins over env, live, no restart" precedent `core/license_state.py`/`core/parent_credential.py` already established — scoped to WHICH already-configured adapter serves as primary, and (see below) which one serves as the failover tried first if primary errors.

- **`GET/POST /admin/ai-provider`** (`routers/admin.py`) is the parent-facing surface: GET reports which adapters have real credentials configured (`services/adapters/router.py`'s `configured_adapters()`), which one is primary right now, and whether that's a live override or just the env order; POST switches it (`provider: "mistral"`) or clears it (`provider: null`, reverting to the env order). Picking a provider with no credentials configured is rejected (422) before it ever reaches the database — this table only ever stores the NAME of an adapter, never a credential.
- **`POST /admin/ai-provider/secondary`** answers a narrower question, added once 3+ adapters can be configured at once: with exactly two, picking primary already determines the failover (the other one is the only fallback there is), but with three or more (e.g. `openai`/`mistral`/`anthropic` all credentialed) a family might prefer Claude over Mistral as backup, or the reverse. Same live, no-restart mechanism, same `AIProviderOverride` table (`key="secondary"` — that column was always a string primary key rather than a hardcoded singleton for exactly this reason), same validation (naming an unconfigured or unknown adapter is rejected; naming the current primary is rejected too, as a no-op). `AIProviderSettings.tsx` only shows this second picker once `status.configured.length >= 3`.
- **Takes effect immediately, mid-session** — no restart. `services/adapters/router.py`'s `FailoverClient._live_order()` (what `services/ai_service.py`'s `_client` actually consults on every tutoring turn) calls `provider_state.effective_order()`, which now places the DB-overridden primary first and the DB-overridden secondary second (each only if set, configured, and distinct from the other) before circuit-breaker filtering runs. `get_default_client()` (the non-failover resolution path) honors the same overrides for consistency.
- **A `BEDE_FORCE_ADAPTER` env pin still wins.** That's a stronger, explicit operator decision — when set, `_configured_order()` only ever contains the forced adapter to begin with, so there's nothing left for either DB override to reorder.
- **A stale override degrades silently, not loudly.** If a parent's chosen provider's credentials are later removed from `.env`, `effective_order()` just falls back to the env order for that slot rather than breaking service — the override is a preference among what's configured, not itself a source of credentials.
- **`AIProviderSettings.tsx`** (`homeschool-tutor/src/components/`, mounted from `ParentSetup.tsx` next to `LicenseSettings.tsx`) is the parent UI — a one-click list of configured providers, current primary highlighted, "revert to default order" when an override is active, plus (once 3+ adapters are configured) a second list for picking the failover. Renders nothing only when NO provider is configured at all (a broken-deployment problem this card isn't about). With exactly one configured, it renders a lightweight nudge instead of the full switcher — naming that one provider and suggesting a backup, since there's nothing to switch between yet but a family running single-provider for months previously had no ongoing prompt to ever add one (this component used to render nothing at all below two configured). The full switcher (as described above) only appears once two or more are actually configured.
- Every change is audit-logged (`AuditEvent.AI_PROVIDER_CHANGED`), for both the primary and secondary endpoints.
- **The public demo uses this too, just without its own UI for it.** `render.yaml`'s `BEDE_ADAPTER_ORDER=openai,mistral,anthropic` makes Claude a legitimate secondary-override candidate for `bede-demo-api` the moment `ANTHROPIC_API_KEY` is filled in — the demo's own frontend never renders `AIProviderSettings.tsx`, but the same backend endpoints exist underneath it, so an operator with that deployment's parent credentials can call `POST /admin/ai-provider/secondary` directly to pick Claude over Mistral as its backup, live, without a redeploy. This is also why the demo's Privacy Notice (`demo/public/privacy.html`/`privacy.es.html`) and `docs/RETENTION_POLICY.md` name BOTH Mistral and Claude as possible backups rather than asserting one — see "Public tracker & data disclosure page" above.

**Practice Coach — a photographed, graded quiz becomes parent-approved practice (`services/practice/`, `routers/practice.py`, `models/practice.py`, `docs/PRACTICE_COACH.md`, register entry 39):** a parent uploads any number of pages (JPEG including Android multi-picture files, PNG, WebP, AVIF, or a scanned PDF; HEIC waits for a patched decoder), with **no page limit** (owner ruling 2026-11-05: the six-page cap was removed): `upload_safety.page_groups` checks every file first, then rebuilds pages `READ_GROUP_SIZE` (6) at a time, rendering a PDF in slices, and `extract.read_pages` makes one model call per group and joins the readings with `merge_readings` (a section split across groups is rejoined), so memory does not grow with page count; the browser sends a long upload in parts of at most six files and 24 MB (`utils/uploadParts.ts`, mirrored in the demo and asserted equal to each other and to the Python limits and nginx by `demo/src/uploadParts.test.ts`, which is why those two Python files are in `frontend-tests.yml`'s filter) and refuses more than **1 GB in all** (owner ruling 2026-11-05) or 25 MB a file before anything is sent, each part continuing the same reading (`continues_record` on the app's stored reading, `continues` by value on the demo, which stores nothing, and `first_page`/`pages_read` keep page numbers right across a multi-page PDF); a quiz source with more than one group is copied out as text a group at a time before drafting (`generate._transcribe`), and one longer than a request is sent in parts to `POST .../quiz/source` (parent, educator local-only, demo charged per group) whose text the draft reads as `source_pages_text` (first 60,000 characters; it counts as photos for routing and consent); on the demo each group is two model calls, the content check and the reading, each charged one message (`demo/read` previously charged nothing); **every page is checked for school-appropriateness before it is read** (`services/content_screen.py`, via `extract.screened_page_groups`, which is the only caller of `page_groups` on any route path; self-harm, sexual content, graphic violence, illicit or mature content, judged in any style including cartoons and animation, or not school material refuses the whole upload with a 422, an unclear or failed check refuses with a 503, the check uses the same client that would read the pages, and an unsafe refusal is audited as `AuditEvent.UPLOAD_REFUSED` with the category only, anomaly-alerting at 3 in 10 minutes like `MODERATION_FLAGGED`; `tests/test_content_screen.py`, every guard verified by breaking it; tests stub the check unless marked `real_content_screen`, the `real_consent` pattern); a progress bar polls `GET .../progress/{progress_id}` (`services/practice/progress.py`: in memory, owner-keyed, four numbers and a stage word, 10-minute expiry; `utils/readingProgress.ts` mirrored in the demo) for reading, copying a quiz source and drafting a quiz; `services/practice/upload_safety.py` validates and rebuilds every one before `extract.read_pages` sends the rebuilt PNGs to the model as the SAME base64 `{"type": "image"}` blocks the handwriting canvas uses (so the OpenAI-compatible adapter's existing translation covers it, and `test_pages_go_out_in_the_drawing_canvas_shape_the_real_adapter_accepts` runs the real `_build_request` rather than a stub). Reading goes to the household's local model via `resolve_local_only()` when configured and never falls back; otherwise to the configured cloud provider, **on by default** (`PRACTICE_CLOUD_READING_ENABLED`, owner ruling 2026-11-04, switchable off) and **only with per-upload `cloud_consent`**, next to which the screen names the provider's retention (up to 30 days, its own API terms) and suggests, never requires, cropping a full name; only the re-encoded images and one fixed line go, no learner id or metadata, refused before any call without it (409 naming the provider), and pinned to that named provider (`router.resolve_named`, built once and reused) with no failover, the name following any primary/backup override the parent set. The photos are not saved to the database or a file by Bede and are held in memory while the request runs (no temporary file is ever created; both tables are scanned raw and decrypted by a test, and nothing from an upload is logged). **File validation and hardening (`upload_safety.py`, `docs/PRACTICE_COACH.md`) — hardening, never a "virus-free" claim:** type from magic bytes only (no filename or content type exists in the API); PNG/JPEG (MPO from Android cameras: first picture)/WebP/AVIF (Pillow-native)/HEIC (ftyp brands heic/heix/hevc/mif1/msf1/heif via pillow-heif, refused until a patched libheif ships; the pickers omit HEIC so iPhones send JPEG) are fully decoded with Pillow and re-encoded to a fresh PNG, after a header pixel cap (30 MP, 12,000 px a side), Pillow's bomb warning promoted to an error, `verify()` then reload, EXIF rotation applied then all metadata and any appended polyglot payload dropped; a PDF is checked with pypdf and then RENDERED with pdfium (`pypdfium2`), the rendered page being what is validated (owner ruling 2026-11-04) — pypdf refuses encrypted files (even with an empty user password) and any `/JavaScript`/`/JS`/`/Launch`/`/EmbeddedFile`/`/OpenAction`/`/AA`/`/AcroForm`/`/XFA`/`/RichMedia`/`/SubmitForm`/`/ImportData` across the whole object graph (object streams and `#xx`-escaped names included), then every image is held to the 30 MP cap and every Flate stream is inflated against a fixed bound BEFORE rendering (a renderer inflates whatever a page asks for); each page is drawn at no more than 3,000 px a side with annotations drawn and form fields not, so a scanner's stacked layers (background plus CCITT ink masks), typed text, drawn marks and a teacher's comments all survive, a page that renders blank is refused, an unclear page is read rather than refused (a partial or malformed reply is repaired and flagged for the parent, and a group that still fails gets one sharpened second look, `upload_safety.enhance_for_reading`), and rendering is serialised behind `_PDFIUM_LOCK` because pdfium is not thread-safe and two uploads may decode at once. `tests/practice_scanner_fixture.py` is a generated copy of a real three-layer office-scanner PDF's structure (the real scan, a publisher's page, stays out of the repository). HEIC is refused with "Use JPEG, PNG, or PDF" and is out of the Mac pilot's acceptance scope. Caps: 1 GB an upload (browser), 25 MB a file, 30 MB a request (`/api/practice/` takes 42 MB in nginx for a quiz source), no page count, 25 s a file, two concurrent decode jobs (`_bounded`'s semaphore is released when the worker THREAD ends, not when the caller gives up; a busy queue answers 503). Decoding is an in-process thread, **not process isolation**. `PRACTICE_SCANNER_URL` (local clamd: `unix://` or loopback `tcp://` only, judged from the literal text with no DNS lookup by `core/scanner_url.py` — refused at boot by a `Settings` validator and again in `_scan` before any socket opens; another container's clamd is reached through a shared unix-socket volume; passed through `docker-compose.yml`) is scanned first, fails CLOSED when set and unreachable/unintelligible, and is a no-op that claims nothing when unset. Consent and routing are settled BEFORE anything is parsed or scanned. Adds three native-wheel dependencies, `pillow`, `pillow-heif` (bundles libheif) and `pypdfium2` (bundles pdfium). `tests/test_practice_upload_safety.py`; every guard was verified by breaking it (encryption, page limits and the byte cap are each held by two layers and were broken together). `GradedAssessment` is `extra="forbid"` with no name/school/teacher/date field, so a reading that transcribes one fails validation instead of being stored. Everything after reading is **deterministic**: `core_checks.py` (answer format, unanswered, unmarked-but-off-bank — all parent-only, and an item the teacher marked correct is never "unanswered", which is what keeps a white *alba* circle from being flagged) plus a subject pack's `classify_errors`/`find_strengths`/`generate_practice`. Packs live in `services/practice/packs/<id>/` (manifest, taxonomy with a `remediation_strategy` per category, extract hints, item bank, hand-typed golden fixtures) and register with one line in `packs/__init__.py`. Latin generates only from words in the worksheet's own word banks (the lexicon supplies meanings, never vocabulary), never re-asks the missed scene, and schedules +3d/+7d re-checks. Anything the reader flagged is neither diagnosed nor planned until the parent confirms it. A question whose reading changed its meaning is left out by the parent (**Leave this question out**, `AssessmentItem.excluded`, which only the parent can set: a reader reply carrying it is refused whole) or the parent starts over with a clearer upload; `GradedAssessment.reviewed()` drops excluded questions before any pack diagnoses or plans and the teacher's count skips them, so a misread question is never silently graded against (owner ruling 2026-11-08; rewording a question is deferred). Two encrypted, student-key tables (`PracticeAssessment`, `PracticeSetRecord`) join `student_deletion.py`'s cascade; a set is `draft` until a parent approves or discards it, once. Golden test #1 is a real quiz hand-typed into `packs/latin/golden/` — the photos stay off this public repository, and `scripts/practice_golden_eval.py` checks the reading against them by hand. The parent screen is `homeschool-tutor/src/components/PracticeCoach.tsx`, a card on each student's Progress page: it shows where pages will be read and requires the consent tick before a cloud read is even attempted, blocks planning until every flagged reading is settled with **Looks right**, splits the diagnosis into what to work on / just for the parent / what was solid, lets the parent untick items before approving, prints a worksheet (through `utils/printDocument.ts`, which prints the sheet from the page itself inside a shadow root with everything else hidden for print (never a popup or an iframe, which iOS can print as the page behind it), mirrored in the demo, which also offers it; see `docs/PRACTICE_COACH.md`'s Printing), and resets when the parent switches child so one child's quiz never lingers on another's page (`PracticeCoach.test.tsx`, each gate verified by breaking it). **The parent picks a school subject, not a pack** (`_SUBJECTS` in `packs/__init__.py`: Mathematics, Reading and language arts, Spelling, Grammar, Science, History and social studies, Geography, Latin, Other), each naming the pack that checks it, since packs group subjects by how a mistake is checked and a parent looks for subjects; a subject id is accepted wherever a pack id is. **Picture questions, in every subject,** carry a closed-vocabulary `diagram` (twenty kinds, numbers and short labels only, including a ruler with things laid along it, coins and bills, a thermometer, pictures of things from a fixed ~100-name `ICONS` list, a scene, a timeline, a Venn diagram, a table, a cycle and a sequence; the recall and reading packs keep a re-asked question's picture, Latin draws its practice scenes, and the reader and drafter share `diagrams.PROMPT_SCHEMA`; a picture the reader could only describe is drawn from its words by `diagrams.from_stimulus`, run by an `AssessmentItem` validator so saved readings are drawn too, and no screen shows a "picture:" label; a named real thing (an event, place, artwork) becomes an `image` diagram holding only a Wikipedia article title, which the browser resolves with picture study's own lookup and shows only when the file is on Wikimedia Commons (free licence), credited, falling back to the words (disclosed in both demo Privacy Notices, `site/privacy/`, `docs/VENDOR_DATA_FLOW.md`); `services/practice/diagrams.py`, `homeschool-tutor/src/components/Diagram.tsx` mirrored in the demo): the app draws it as SVG on screen and in print (React escapes every label; no model markup ever reaches the page), the math pack diagnoses and practises picture misses with answers counted off the picture and never redraws the missed one, and a drafted quiz's picture decides its answer (a non-matching multiple choice or an unknown kind is dropped). Five packs are registered: `reading` (passage comprehension; a question asking for judgement, or any answer over twelve words, is never marked by Bede and goes to the parent; multiple choice is checked against the teacher's marked answer), `latin`, `math` (works each problem out exactly with `Fraction` and names the slip that produces the child's answer; a word problem, or a teacher's correction that disagrees with the computed answer, goes to the parent instead), `spelling` (names the pattern against the correction on the page, then look-say-cover-write-check on the missed word and same-pattern words from `item_bank/patterns.json`), and `recall` (history, science, geography, grammar, multiple choice; it never supplies a fact, since every practice answer is the teacher's correction or the child's own right answer). Each has a sample golden quiz and `tests/test_practice_packs.py`, every guard verified by breaking it. The repeat-problem guard needed a forced collision to test at all: random practice problems rarely match the page, so a test that only planned once passed with the guard deleted. The demo's Practice Coach copy is deliberately short ("Bede uses the data for this session only and does not store it." — it says Bede, because a cloud read means the provider keeps the images under its own terms) and the banned nomenclature appears nowhere a visitor can see it (owner direction 2026-11-03: it is implied in the demo; `siteSchoolAffiliation.test.ts` and `test_site_aeo.py` fail if it returns on the school or launch pages; owner direction 2026-11-14 extended it to the whole repository, see "Standing Workflow: Banned Nomenclature"). The school-pilot promises are written as plain sentences, not clipped fragments: the pilot "uses example records", "Bede does not tutor students directly", and "Taking part does not mean a school has signed on with us or endorses Bede." Those exact sentences are what the tests pin, so a rewrite keeps the promise and updates the test. **Quizzes and exams (`services/practice/generate.py`, register entry 39's 2026-11-03 amendment)** draft a new quiz from an uploaded quiz, a previous or prep exam, pasted text or a topic, for any taught Bede subject, K-8, from a quick check to a final, up to 50 questions. **A draft from typed text only** (a topic or a pasted quiz, no photos) is not governed by `PRACTICE_CLOUD_READING_ENABLED`: it may use the configured cloud provider with the parent's tick naming it, pinned to that one provider by `services/adapters/router.py`'s `resolve_named` (no failover to a provider the parent did not agree to), reported as the route's `draft_provider`; photos follow the photo switch, which is now on by default, and teachers stay local-only (register entry 39, 2026-11-04 amendments). It is the one place Bede writes questions and answers, so `finish()` checks the draft in code: math answers are recomputed with the math pack's exact evaluator (`computed`), every other non-essay answer is answered again by an independent second call that never sees the first answers (`checked` on agreement; `verify` plus `second_answer` on disagreement; `verify` when the checker is unsure or fails — a cross-check by the same kind of model, not research against outside sources, and the copy says so), a multiple-choice answer that is not an option drops the question, a question copied from the source is dropped, and the duplicate key keeps digits (core_checks.normalize drops them, which first collapsed every arithmetic prompt to one key). Scripture, Saints & Catechism and Morning Time are refused (never scored), Logic below grade 3 is refused, and the prompt carries `_constitution_preamble()`. Routes: `POST /practice/{student}/quizzes/generate` (parent; the app's `QuizBuilder.tsx` prints the quiz and an answer key through `utils/printDocument.ts`, as `DemoQuizBuilder.tsx` now does too, nothing stored) `POST /practice/educator/quiz/generate` (teacher, `require_educator`; LOCAL MODEL ONLY, never a cloud provider even with consent, because a teacher's upload can hold students' work; no learner is named; `QuizBuilder audience="educator"` on `EducatorDesk.tsx`), and `POST /practice/demo/quiz/generate` (demo; counts twice against the demo message quota, before any model call, since a draft is two model calls; `DemoQuizBuilder.tsx` delivers the approved questions into the chat). `tests/test_practice_quiz_generation.py`, every guard verified by breaking it. **Teacher quizzes with answer keys (`services/practice/teacher_quiz.py`, `TeacherQuizStudio.tsx` on `EducatorDesk.tsx`, register entry 39's 2026-11-05 amendment)**: a teacher writes a quiz, or brings one (pasted text, or pages through the same `page_groups`, read six at a time with no page-count limit, questions joined and renumbered, student answers joined by `merge_responses`; a teacher upload is one request, so the browser bounds it at 25 MB a file and 24 MB together), approves its key, prints it, then uploads one student's completed work for proposed scores they approve or correct. Every answer carries `key_source` (`teacher`/`page`/`bede`) and only a typed one is approved; the rest, and any `reading_note`, wait for **Looks right**, and `approval_problems()` is the one server check, re-run by `score` and `finalize` regardless of the client's `approved` flag. **The reader of a student's work is given the questions and options, never the key or rubric.** Scoring is deterministic in code (choices by text or letter, numbers with the math pack's exact evaluator, short answers via a digit-keeping `text_key` against the answer and `accepted_answers`); a short answer off the key goes to the teacher, never an automatic zero, and only a written response with a rubric gets a model-proposed score, always for review. `finalize` refuses while any result is unsettled (`points: None`). Local model only (`resolve_local_only()`), a per-upload tick before any page is parsed, nothing stored, no learner field: a quiz is kept as an exported `bede.teacher-quiz` JSON file, and a confirmed result is stored only when the teacher saves it to a student they pick from their roster (owner direction 2026-11-14): `POST /pilot/me/learners/{id}/quiz-results` (`services/teacher_quiz_records.py`, table `pilot_quiz_results`, in the pilot deletion cascade) requires `confirmed: true` plus the same approved-key and all-settled check as finalize, goes through `_assigned`, school authorization and the commit-time grant re-check, replays a retried `submission_id` and refuses one reused with different marks, and takes a correction as a new row that `supersedes` the old one (which then stops counting). Math questions `packs.math.skill_for` can read feed a mastery estimate at `QUIZ_EVIDENCE_WEIGHT` with per-question provenance, computed on read and never stored (`GET .../quiz-mastery`); everything else stays in the history (`GET .../quiz-results`). Never written to the canonical assessment records, a gradebook or an export (`tests/test_pilot_quiz_results.py`, each guard verified by breaking it). Routes `POST /practice/educator/teacher-quiz/{review,approve,extract,score,finalize}`; `tests/test_teacher_quiz.py` (over HTTP through the real router), `TeacherQuizStudio.test.tsx`, `EducatorDesk.teacherQuiz.test.tsx` (the hand-off from `QuizBuilder`'s `onEdit`). **A confirmed quiz counts toward progress** (owner ruling 2026-11-11, `services/practice/evidence.py`, `tests/test_practice_quiz_evidence.py`): when a reading becomes `confirmed`, each teacher-marked, non-excluded question with a clear skill becomes one observation in the mastery estimate at `QUIZ_EVIDENCE_WEIGHT` (0.5, the math engine's `confidence` and `literacy.process_evidence`'s new `weight`) and, if marked correct, one work-ledger row tagged `source="marked_quiz"`; math via `packs.math.skill_for` (problem shape or picture kind, `None` when unclear), spelling and reading to literacy domains for grades 3-8 only, other subjects nothing; once per quiz via `PracticeEvidenceMark` (`practice_evidence_marks`, a committed primary-key claim, in the deletion cascade and inventory row 26); `RETAIN_MASTERY_PROFILES` off writes the ledger only. Not built yet: delivery to the child and re-checks (PR 3), the game wrapper (PR 4), and page straightening. `tests/test_practice_coach.py`; each guard was verified by breaking it, and student scoping on practice sets turned out to be held twice — by the query and by the per-student AAD — so removing the query filter alone is still refused.

**processing_style adaptation:** `_processing_style_note` (`services/ai_service.py`) nudges Bede's tool choice per the synthesized learner profile — kinesthetic (favor `invite_handwriting` WITH `elements`, a structured DITK task), reading_writing (favor `invite_handwriting` WITHOUT `elements`, plain written narration), visual (favor `show_visual_aid` when this subject has one available), auditory (favor oral narration/discussion/recitation — a behavioral nudge only, no tool call to count). For the three tool-backed styles, each matching call also increments `LearnerBehaviorCheck` (`_increment_behavior_check`; row lifecycle in `routers/narration.py`'s `TRACKABLE_STYLES`/`_sync_behavior_check`) — a minimal, parent-only, encrypted count of whether that profile's own nudge is actually changing Bede's behavior, surfaced on the Progress page. It is deliberately not a psychometric claim that any of these labels improves learning, and auditory is deliberately excluded from the counter — no honest tool-level signal exists for it (almost all ordinary Socratic dialogue already is auditory).

**Picture study rotation — one artist per grade+term, one picture per week (`services/ai_service.py`'s `_TERM_ARTISTS`/`_term_rotation_index`/`_this_weeks_pick`/`_get_visual_aids_context`):** picture study used to pick its artist from the parent's `current_term` alone and then list that artist's three or four works identically every turn, so which picture a child saw was the model's coin-flip each session and term 1 was Millet for every child every year — "iterating through content" held within a year and failed across them. Two changes, both in the prompt-building layer and neither touching the card or the tool. **The artist is a function of grade AND term**: `_term_rotation_index` walks `_TERM_ARTISTS` three entries per trimester year or four per quarterly year, grade K from entry 0, each grade continuing where the last stopped — so within one grade no term repeats an artist, consecutive grades never see the same set, and every entry (now five: Millet, Fra Angelico, Constable, Raphael, **Rodin** — the first sculptor, so picture study is not only paintings) is reachable by some grade, which a list longer than a year's rotation could not otherwise guarantee. `_TERM_COMPOSERS` goes through the same helper so the two catalogs cannot drift apart in mechanism. **Within the term, one work is featured per ISO calendar week** (`_this_weeks_pick`, `current_term` as salt, the same clock and salt as poetry/prayer/composer study), marked `_THIS_WEEK_MARK` in the prompt and listed first with guidance to open on it; the rest of the term's pictures stay listed, since look → put away → narrate → compare with last week's is the method working, and `[ALREADY SHOWN this session]` marking is unchanged and can share a line with the weekly mark. `_get_visual_aids_context` takes `today` and `_build_subject_prompt` passes `local_date`, so the week is the child's, not the server's. History's maps and artifacts get no weekly mark (a map is shown when the lesson reaches it). The catalog obligation this creates — at least `MIN_WORKS_PER_ROTATION_ARTIST` (5) works per rotation artist, `creator` byte-identical to the list entry, sculpture descriptions that say "statue"/"bronze"/"bust" so Bede never calls The Thinker a painting — is pinned in `tests/test_catalog_data_integrity.py`; the rotation and weekly-pick properties in `tests/test_visual_aids_already_shown.py` (which pins grade "K" wherever it names an artist, and a fixed `today` wherever it names a week). Wikipedia was egress-blocked when the new titles were added, so each `wiki_title` was confirmed through a search engine's canonical `en.wikipedia.org/wiki/…` URL rather than the summary API — recorded in `docs/CONTENT_CONTRIBUTING.md` §3 as the fallback procedure.

**Music knowledge — the first diagnostic engine defined by what it refuses to measure (`services/diagnostic/music.py`, `subject_area="music_knowledge"`, `record_music_evidence`):** composer study had content and no memory. A child could listen for a year and the system held nothing about what they had come to know, so every lesson restarted from the grade rather than from the child. This is the fifth `MasteryProfile` area (a new row, not a new table — that composite PK was built for this) and structurally phonics' sibling: single-domain-per-call blend, `next_steps` walking `DOMAINS` in fixed developmental order rather than sorting by probability, because hearing fast-from-slow really does precede naming a form which precedes placing a period — the same progression each catalogue entry's own `stage_notes` already encodes, so a score sort would contradict the content. Domains: `musical_elements`, `instrumentation`, `composer_knowledge`, `form`, `period_placement`, `historical_connection`.

**The refusal is the design, and it is enforced in code rather than promised in prose.** A listening lesson offers two very different things to score. **Knowledge** is measurable and is what this holds: that a largo is slow, that Vivaldi worked in Venice, that the Baroque ran to about 1750. **A child's response is not ours to score** — whether they found it beautiful, loved it, would choose it again. `_SUBJECT_CONTEXT[Subject.art_music]` calls this subject "the contemplation of the beautiful … appreciation, not technical critique", and a number standing for a child's appreciation is false precision about the one part of the subject that belongs entirely to them. This is the same refusal CLAUDE.md already makes for a child's spiritual engagement and for `_character_virtues_note`'s deliberate absence of a `record_virtue_evidence` tool; aesthetic response joins that list. `FORBIDDEN_DOMAIN_SUBSTRINGS` names the words someone would reach for and `tests/diagnostic/test_music.py` fails if any domain name, any tool input field, or the rendered summary payload contains one — plus a second test that the word list is wide enough to catch synonyms, since a guard with a narrow vocabulary passes while the thing it forbids walks in under another name. The `record_music_evidence` description carries the refusal in the text the **model** reads, and `_music_checkin_note` pairs it with an explicit instruction to still delight in the music with the child and simply never write that down — refusing to score a response must not read as licence for coldness. This needs tests rather than a comment because the forbidden field is the easy thing to add later: "how much did they enjoy it" looks like richer data and reads, in a diff, exactly like the fields beside it.

**Demo and production both work, differently on purpose** — the split phonics/literacy/language already carry. The mastery estimate writes only when `db is not None`, so a fifteen-minute demo never accumulates an estimate it has no history for; the work ledger writes either way, because it records an event rather than an estimate and its first entry is as true as its two-hundredth. `tests/diagnostic/test_music.py` asserts both halves, the Art & Music-only gate (ungated by `GradeStage`, unlike phonics — every grade listens, and what changes is the depth of the question), and that `_work_label` has a music branch, without which a parent's ledger shows raw domain ids via that function's silent fallback. Calibration is the sparsest of any engine and says so: `CALIBRATION_THRESHOLD` 3 at one listening lesson a week means roughly three weeks of Art & Music before the row settles, and the Progress calibration copy names the weekly cadence as the reason rather than lowering the threshold to flatter the card. See `docs/diagnostic/DIAGNOSTIC_ENGINE_DESIGN.md` §13.4.

**Installer feature choices (issue #763) — `PRACTICE_COACH_ENABLED` (default true) and `CURRICULUM_ENGINE_ENABLED` (default false):** both are asked together under "Optional features" by `scripts/setup_wizard/wizard.py` and `setup.sh`, and written to `.env` only when they differ from the default (the `RETAIN_MASTERY_PROFILES` rule). Re-running either installer starts from the values in the existing `.env` (`wizard.existing_choices()`, `setup.sh`'s `prior_value`), so an explicit choice is never silently undone; a value neither reader treats as a clear yes is shown as off. The native installers and the operator bundle all delegate to the browser wizard, so they ask the same way. Before this, `CURRICULUM_ENGINE_ENABLED` was not in `docker-compose.yml` at all, so setting it in `.env` did nothing in the packaged deployment. It is now a `Settings` field whose validator accepts exactly the words `services/curriculum/flag.py` reads (copied as `CURRICULUM_FLAG_TRUE_VALUES`/`_FALSE_VALUES` rather than imported, since that package must not load at startup) and refuses anything else at boot. `PRACTICE_COACH_ENABLED` is a real switch: `routers/practice.py`'s router carries `core/deps.py`'s `require_practice_coach_enabled` as a router-wide dependency, so every `/practice` route (parent, educator, child delivery, demo) answers 403 `practice_coach_disabled` to a signed-in caller when it is off (401 first without a valid token), while `GET /practice/status` (separate `status_router`, any signed-in role) reports it. The app's `usePracticeCoachEnabled` hook gates `PracticeCoach`/`QuizBuilder` on Progress, `QuizBuilder`/`TeacherQuizStudio` on `EducatorDesk`, and `PracticeDelivery` in `SocraticChat`: shown only on a clear yes, a 404 from an older server reads as on, any other failure as off. Neither switch changes any approval, consent, routing or rights gate. `render.yaml` sets neither, so the demo keeps the defaults. `tests/test_installer_feature_choices.py` and `src/hooks/usePracticeCoachEnabled.test.tsx`.

**Year 1 Aesop set list (`data/catalog/year1.json`'s `y1-aesop.readings`, `catalog_service.get_readings`, `ai_service._fable_of_the_week_note`):** 33 fables with a parent-only theme each, written for this project rather than attributed to Mater Amabilis. `_fable_term_slots` splits the list evenly across the year's terms (11 per trimester term, near-equal quarters otherwise) and appends one choice week; the ISO calendar week picks the slot, so consecutive weeks give consecutive fables. Off unless `CURRICULUM_ENGINE_ENABLED` is set (`services/curriculum/flag.py`, default off), so the current release's prompts are byte-identical; Living Books, Year 1 (K counts) only, and a parent's `current_unit` suppresses it. Titles only, never fable text: the family reads its own copy, and Bede may retell briefly in its own words without claiming an edition's wording. The theme is never stated to the child. `tests/test_aesop_set_list.py` pins coverage under both schedules and the real `_build_subject_prompt` wiring.

**Composer study (Art & Music elective):** alongside picture study, `art_music` sessions now include music-listening content — Mater Amabilis's "one composer at a time" practice extended from visual art to music. `data/composer_catalog.json` holds composer/work entries (currently three Antonio Vivaldi movements chosen for their calm, steady, plucked/bowed-string character — public domain, verified via Wikipedia/IMSLP per docs/CONTENT_CONTRIBUTING.md's sourcing standard); `services/catalog_service.py`'s `get_composer_works()` loads it. `services/ai_service.py`'s `_get_composer_context()` renders it into the `art_music` subject prompt as a `<composer_study>` block, rotating one composer per term (`_TERM_COMPOSERS`, same mechanism as picture study's `_TERM_ARTISTS`) and one of that composer's works per calendar week (same ISO-week rotation as `poetry_catalog.py`/`prayer_catalog.py`). Deliberately **content, not playback**: Bede has no audio output anywhere in this app, and the prompt block explicitly forbids Bede from claiming to be playing music or listening together with the child — it's a sourced listening guide (title, movement, instrumentation, composer facts, what-to-notice prose) meant to be taught alongside whatever recording the family has playing in the room (their own library, or a public-domain source like Musopen), especially as quiet background music during `invite_handwriting`/composition time. **Grade-by-grade progression** lives in each entry's `stage_notes` — three required tiers keyed by `GradeStage` member name (`foundations`/`core_mastery`/`independent`), not the same note recited to every grade: foundations (K-2) stays concrete and sensory ("does it feel fast or slow?"), core_mastery (3-5) adds structure and "why" reasoning, independent (6-8) adds vocabulary/history/cross-work comparison — mirroring `_STAGE_GUIDANCE`'s own Grammar/Logic/Rhetoric split rather than one fixed adult-level note for every age. The piece itself doesn't change by grade (a calm Baroque movement doesn't need age-gating the way sensitive content would) — only the depth of what Bede asks about it. `tests/test_catalog_data_integrity.py` fails CI if a work is missing any of the three tiers. **The rotation does not actually rotate yet, and there is a live contradiction to know about before touching this:** `_TERM_COMPOSERS` holds one name, so `_term_rotation_index` resolves every grade and term to Vivaldi, while `data/catalog/yearN.json` names Mozart for Year 1, Bach for Year 4 and Beethoven for Year 8 — and both strings reach the same prompt. Closing it needs sourced catalogue entries, which is blocked on a page-level source check this environment cannot perform (every reference domain is egress-blocked). See `docs/DECISIONS.md` entry 33, which also carries the findings worth keeping from the attempt, including several posthumous nicknames and misattributions the content would otherwise have repeated. See docs/PARENT_SETUP.md's §5 and docs/CONTENT_CONTRIBUTING.md's composer-catalog section for the schema and how to add more composers.

**Books and quotation (`_books_and_quotation_note`, static block, owner rulings 2026-11-29, `tests/test_books_and_quotation.py`):** Bede stays with the plan's books (each subject's list, any book the parent named, any the child says the family reads together, so Book Companion still works); a book the child brings up on their own (the owner's example: Siddhartha) goes to the parent warmly, without judging it, and Bede does not summarize, teach or quote it. Bede may bring a short passage (a sentence or a few lines, never a page or chapter) from a plan book into discussion: exactly when the prompt carries verified wording, otherwise plainly marked as from memory with the child invited to read the line from their own copy, because the constitution forbids presenting uncertain wording as exact. Whether quoting a book the child owns is permitted is a question for counsel and is not decided here. Verified passages for the public-domain books on the list are the planned follow-up.

**companion_mode (setup-time preset):** `SessionConfig.companion_mode` (`models/schemas.py`) is a parent-chosen starting point at setup — `ParentSetup.tsx`'s preset picker ("Book Companion" / "A Bit More Structure" / "Full Daily Plan") — for how much of the day Bede should drive versus defer to the family's own physical books. Picking a preset pre-fills the subject list and session length below it (both remain freely editable, and the preset doesn't itself restrict which subjects can be picked). `full_plan` is the default and the only value that existed before this field — `_companion_mode_note` (`services/ai_service.py`, wired into the STATIC prompt block, `_build_static_prompt`, not the per-subject block, since it's a session-long framing) returns `""` for it, so today's prompt is byte-for-byte unchanged for every family that never touches this setting. `book_companion`/`guided` add a `<companion_mode_guidance>` block nudging Bede to anchor questions on whatever the family is already reading (via `current_unit`/`lesson_focus`) and keep a lighter tool-call footprint — meant for families new to homeschooling, or adopting AI deliberately and cautiously, per `docs/PARENT_SETUP.md`'s §5.

**Resuming an interrupted lesson ("meet me where I am"):** answers "how does a parent tell Bede exactly where an interrupted lesson stopped, instead of leaving that to Bede's own guess" — the deliberately-authored counterpart to the auto-generated bookmarks just below. `SessionConfig.lesson_resume` (`models/schemas.py`) is a list of `LessonResume` entries — the parent's own note of where a subject's last lesson actually stopped (`stopped_at`, required, plus optional `next_step`, `sticking_point`, `recorded_on`), at most one per subject. `LessonResume.subject` is a `Subject` enum member, not free text, and `SessionConfig._validate_lesson_resume` drops any entry for a subject not scheduled for that student today: a resume note can only ever point at one of the subjects Bede already teaches, so it is structurally incapable of introducing a topic outside the curriculum. `services/ai_service.py`'s `_lesson_resume_note()` renders the matching entry into that subject's prompt block (`_build_subject_prompt`, uncached) as `<lesson_resume>`: every field runs through `_sanitize_parent_field` first, and the block tells Bede to open mid-thread rather than reintroduce the subject, to never interview the child about where they got to (the whole point — it removes that seam), to be honest that the parent supplied the note rather than claim a memory of past sessions it doesn't have (non-negotiable rule 1), to keep the resumed work inside that subject, to believe the child over the note when they disagree, and to treat the note as context under `<ethical_boundaries>` 15 that never outranks the constitution or the sacred rules. A note whose required field sanitizes to nothing is dropped entirely and the subject opens fresh. **Wins over the auto-generated bookmark below:** when a subject has both a live `lesson_resume` entry and a `LessonBookmark`, `_build_subject_prompt` suppresses the bookmark note entirely rather than showing Bede two independently-worded "where we left off" accounts that could disagree — the parent's explicit note is strictly the more authoritative of the two. `_build_static_prompt`'s `[START]` opener rule (rule 9) says so explicitly: a `<lesson_resume>` block, when present, overrides rule 9's own bookmark-driven default. `ParentSetup.tsx` renders the editor as a "Pick up where we left off" panel per student, offering only that student's own selected subjects, and warns rather than silently discards when a note's subject is later deselected.

**Lesson continuity (bookmarks):** answers "how does a new day pick a lesson back up mid-thread instead of restarting cold" when the parent hasn't written a `lesson_resume` note for it — before this, continuity was entirely parent-authored (`SessionConfig.current_unit`/`lesson_focus`, both static until retyped); nothing Bede learned during a session ever fed back into the next one. `core/database.py`'s `LessonBookmark` (one encrypted row per `(student_name, subject)`, mirroring `LearnerBehaviorCheck`'s composite-key shape) holds one short, factual, Bede-authored resume-point sentence per subject — deliberately internal-only, never surfaced in the parent UI or Progress page, since (per that model's own docstring) there's no metric being computed about the child here, unlike `LearnerBehaviorCheck`'s per-style counters — so the same "no black-box signal about my kid" instinct that shaped that counter and the phonics/language check-ins argues for keeping this invisible rather than exposing it as a dashboard. **Write path:** `generate_session_summary` (`services/ai_service.py`) — already the model call that writes the parent-facing "Tomorrow's Springboard" line — is asked to also append a trailing, never-parent-shown `<<<BOOKMARKS>>>{"subject_key": "resume sentence", ...}<<<END_BOOKMARKS>>>` block, one sentence per subject actually covered that session; `_split_bookmarks_block` strips it out of the returned summary text, and `_persist_lesson_bookmarks` upserts it into `LessonBookmark` — real (`parent`) sessions only, same `db is not None` gate `generate_session_summary`'s math-growth lookup already uses, never `demo_code`. No added latency or cost: same single Haiku call as before. **Read path:** `_load_lesson_bookmark_readonly` (cached like the sibling `_load_processing_style_readonly`/`_load_mastery_vector_readonly` loaders, same `_READONLY_PROMPT_CACHE_TTL_SECONDS`) feeds `_bookmark_note`, wired into `_build_subject_prompt` for every subject (not gated to mathematics like the mastery vector) as a new note alongside `unit_note`/`lesson_note`/`resume_note` — suppressed for a subject with its own `lesson_resume` entry, see above. **Fade, never delete:** `_bookmark_note` phrases a bookmark less than 14 days old as "last time," and anything older as "a while back," rather than ever discarding it — a lapsed family should never feel like Bede silently lost their place. **The parent's own note always wins:** `_build_static_prompt`'s `[START]` opener rule (rule 9) tells Bede to reorient the child to the bookmark's resume point UNLESS `current_unit`/`lesson_focus` for today points somewhere else, since a parent retyping either field is read as a deliberate redirect, not an oversight. Cascades on student deletion via `services/student_deletion.py` like every other per-student table (see `docs/DATA_RETENTION.md`).

**The work ledger in the public demo:** the demo shows the REAL work-ledger card, and the reason it can is the same property that makes the ledger useful to a family in their first two weeks. The ledger records **events, not an estimate** — its first entry is as true as its two-hundredth, with no calibration threshold to clear — so nothing about a fifteen-minute session makes showing it dishonest. Contrast the mastery vector, which needs history the demo doesn't have and which is why `services/diagnostic_demo.py` is a single-session preview with its own `CALIBRATION_THRESHOLD`, and why phonics/literacy/language-exposure have **no** demo mastery engine at all.

- **Storage is completely separate; the computation is identical.** `core/database.py`'s `DemoCodeActivityLog` is one encrypted blob per demo code (a JSON list, read-modify-write, capped at `_MAX_DEMO_ACTIVITIES`), a standalone table for the same no-`ALTER TABLE` reason as `DemoCodeUnitNote`/`DemoCodeFaithNote`, with the identical TTL/eviction convention — swept past `_cutoff()` in `generate_code()`, deleted immediately by `end_session()`. Never `SkillActivityLog`: a demo visitor's `student_name` is whatever they typed at the code screen and is not isolated from a real family's, so sharing that table would be both a broken promise and a collision. But `services/diagnostic/activity.py`'s `summarize_records()` — extracted from `summarize()` precisely so this could happen — and `initiative_signal()` are the REAL ones, not a second implementation. A demo that shows a card the product doesn't actually produce is worse than no demo.
- **All four evidence paths feed it**, unlike the mastery engines. `_record_work_done_demo` (`services/ai_service.py`) is the demo counterpart to `_record_work_done`, and `_record_phonics_evidence`/`_record_literacy_evidence`/`_record_language_evidence` all now take `demo_code` and split: mastery only when `db is not None`, ledger either way. Otherwise a visitor who picks Living Books gets an empty card and no reason why. `_work_label()` resolves skill ids to names for both paths so they can't disagree.
- **`GET /diagnostic/demo/activity`** (`routers/diagnostic.py`) is `_require_demo_code`-only and deliberately **not** behind `_require_diagnostic_quota`, unlike `/diagnostic/summary`. That quota exists because a mastery estimate is the demo's expensive, scrapeable asset; this endpoint aggregates what the visitor themselves did minutes ago, costs nothing, and is worthless to anyone else — charging a preview use for it would be charging for the receipt.
- **`DemoWorkLedgerCard`** (`demo/src/App.tsx`, beside `ContinuingMasteryCard`) is the compact sibling of `WorkLedger.tsx` — a demo is a chat screen, not a dashboard — and follows every one of its rules: no bars, no percentages, nothing averaged, only the notable end of each scale earns a note, a note that would read zero isn't rendered, and the scored count is stated so ordinary work can't pass for work nobody watched. Refreshed by a best-effort `fetchDemoActivity` after each completed turn, since the recording tools are silent and emit no SSE chunk to react to.
- **The consent screen says so.** `consent.bullet2Ledger` sits directly under the existing "anonymized patterns — never what was said" bullet, because that is the category this belongs to: which skill was worked, how much help it took, what Bede noticed. Never the child's words. Kept for the session only, deleted on logout.

**Demo/app voice parity:** the demo's voice input is now the app's, not a lagging copy of it. It had drifted three ways at once, all of them making the demo *look worse than the product it sells* — the wrong direction for the one surface a prospective family judges Bede by. `demo/src/endpointing.ts` mirrors `homeschool-tutor/src/utils/endpointing.ts` byte for byte apart from its header, and `demo/src/endpointing.test.ts` imports **both** and asserts every constant matches, since a silence window that drifted apart would mean the demo was demonstrating something a family wouldn't get. `demo/src/useVoiceModePreference.ts` is likewise mirrored, so the demo now offers the same opt-in, off-by-default, per-device continuous "Voice on" mode, with the same two circuit breakers (`MAX_CONSECUTIVE_VOICE_FAILURES`, `MAX_CONSECUTIVE_SILENT_TURNS`) and the same `MIN_MS_BETWEEN_AUTO_STARTS` floor. The toggle reuses the app's own i18n keys (`voiceModeToggleTooltip`/`voiceModeContinuous`/`voiceModeHold`) rather than a parallel vocabulary. Two genuine bug fixes travelled with it, both previously app-only: `finishRequestedRef` (release() finished the session and the following stop() finished it *again*, a guaranteed 404 on every successful turn, filling the debug log with 404s that made a real one hard to spot) and the **stream-ended-while-still-recording teardown** — whose original trace was a *demo* trace, since it's the demo's own multi-instance session loss on Render that produces it, and without the teardown the recorder kept capturing, the mic latched on, and every subsequent press was silently refused. `bede-voice-mode` is a new `localStorage` key, so it has a row on `site/privacy/index.html` and an entry in `demo/src/privacyInventory.test.ts` — that page promises "no rounding up," which a key without a row would make publicly false.

**Demo message quota (OWASP LLM10, "Unbounded Consumption"):** `core/demo_code_session.py`'s
`_MAX_MESSAGES_PER_CODE` (400) is a hard per-code ceiling on chat messages,
enforced ahead of both public-demo streaming entry points —
`routers/tutor.py`'s `/tutor/chat` and `routers/sandbox.py`'s
`/sandbox/demo-chat`. Before this, that module's own docstring said "No
per-code message cap by design," reasoning that `_MAX_ACTIVE_CODES`
(concurrent codes) and `core/middleware.py`'s per-IP `RateLimitMiddleware`
"api" bucket (120 req/min default) were sufficient cost control — but a
rate limit bounds REQUEST RATE, never aggregate spend, so a single
scripted session sustained at that ceiling for its whole
`demo_code_token_expire_minutes` token lifetime could run an effectively
unbounded number of real model calls, a genuine denial-of-wallet risk on
the one publicly-reachable, unauthenticated-signup surface this codebase
has. `has_message_quota(code)` is a read-only pre-check kept deliberately
separate from the existing `record_message()` counter (which stays pure
bookkeeping, uncapped) so enforcement happens BEFORE the expensive model
call a turn triggers — an over-quota turn costs one DB read, never a
model call. Both call sites check it first, ahead of the
safeguarding/moderation/policy-engine pipeline, and refuse with a plain,
localized (en/es) chat message — `services/ai_service.py`'s
`demo_quota_response`, same fallback contract as
`safeguarding_response`/`moderation_redirect_response` — audit-logged as
`AuditEvent.RATE_LIMITED` with `detail="demo_message_quota"`. 400 is sized
well above any real evaluation (every subject, both faith modules,
picture study, voice — comfortably under 200 exchanges) so it never
crimps a genuine visitor; duration and subject breadth remain
deliberately uncapped, matching `core/diagnostic_preview_quota.py`'s own
"a real demo, not a crippled preview" reasoning for the base chat. See
`docs/SECURITY.md`'s Closed gaps and `tests/test_demo_message_quota.py`.

**Continuing Mastery (demo):** the public demo's own answer to lesson continuity — deliberately a *different* mechanism from the real app's `LessonBookmark` above, not a reuse of it, because `demo_code` sessions are explicitly excluded from that table (`db=None` for the demo role — see `routers/tutor.py`'s `chat()`) and the demo's own consent screen promises "your conversation is never stored." Two independent pieces, both client-side-only within the current browser tab (`sessionStorage`/React state in `demo/src/App.tsx`, nothing new sent to or stored by the backend beyond what's below), surfaced in a "Continuing Mastery" card rendered under the subject picker in `ChatScreen`'s header (`ContinuingMasteryCard`):
- **Resuming a touched subject.** `subjectLastExchange` (React state, per-subject) is updated after every completed turn in `runStream` with that subject's REAL last exchange (Bede's actual reply text, plus the child's own message when it wasn't the silent `[START]`/`[CONTINUE]` sentinel) — never a synthesized summary, since there's no per-subject LLM bookmark call available client-side the way the real app's `LessonBookmark` write path has server-side. The card lists every subject other than the one currently open that has a recorded exchange, with a short excerpt and a "Resume →" button (`onClick={() => setSubject(s)}`). In-memory only, not persisted across a reload, mirroring the existing `openerFired` ref's own not-fully-restored posture just above it in the same file.
- **Anchoring on a lesson the family brought from outside Bede's own curriculum.** `CodeScreen` gains a third optional field (alongside name/grade) — "Continuing a lesson from home?" — a short free-text note (e.g. "reading Farmer Boy together", "our own Ancient Egypt unit"). Sent to `POST /auth/demo-code` as `current_unit` (`DemoCodeRequest.current_unit`, `models/schemas.py`), sanitized identically to `student_name` (`_sanitize_parent_field` — HTML/prompt-injection/credential stripping) since it's the second piece of free text an anonymous public visitor puts in front of the model, then stored in `core/database.py`'s `DemoCodeUnitNote` — a **new, standalone table**, not a column on `DemoCodeSession`, because this codebase's startup only ever runs `CREATE TABLE IF NOT EXISTS` (no `ALTER TABLE` migration path — see `core/database.py`'s own module docstring), so a new table is the only way to ship this to an already-running deployment without a manual schema change. Same TTL/eviction convention as `DemoCodeSession`: no expiry column, `core/demo_code_session.py`'s `_cutoff()` filters both at read time (`get_current_unit`) and in the opportunistic cleanup inside `generate_code()`; `end_session()` deletes a code's note row immediately on explicit logout, same as it does for the `DemoCodeSession` row itself. `routers/tutor.py`'s `_demo_session_config()` reads it back and sets it on `SessionConfig.current_unit` — **zero new prompt logic**: this is the exact same field a real parent's own `current_unit` already populates, so `_build_subject_prompt`'s existing `unit_note` (every subject, not just one) and the `[START]` opener rule's existing "the parent's own note always wins" precedence (`_build_static_prompt` rule 9) apply to it unchanged. The Continuing Mastery card surfaces this back to the visitor as "Following your own lesson: {note}" so they can see Bede is actually anchoring on what they typed, not just demonstrating its own bundled curriculum — this is the demo's showcase of the same `book_companion`/`current_unit` behavior `docs/PARENT_SETUP.md`'s §5 documents for real families. This one piece — a short config note, not the conversation — is the one part of Continuing Mastery that reaches the backend/database at all; it's the same category the consent screen's own "name and grade personalize this session, kept up to 6 hours" line already carves out, so that promise is unchanged, just extended to cover one more short field of the same kind.

**The demo has the parent UI, not a fixed showcase (`demo/src/DemoParentSetup.tsx`, `POST /auth/demo-code/config`, `core/database.py`'s `DemoCodeParentConfig`):** the demo ran `subjects=list(Subject)` with no plan and a gear menu holding two client-side toggles, while the product had a whole `ParentSetup.tsx`. For a parent, the setup IS the product — it is where they say what their child is learning and what helps that child — so the one surface a prospective family judges Bede by demonstrated the chat and hid the work. The panel now offers the same settings a family sets: companion-mode preset, subject list, `current_unit`/`lesson_focus`, `faith_tradition`/`faith_emphasis`/`bible_translation`, `curriculum_resources`, `character_virtues`, `learning_support`.

**Validated by building a real `SessionConfig`, never by a second copy of the rules.** `DemoParentConfigRequest` (`models/schemas.py`) declares **no validators of its own** — `routers/auth.py`'s `set_demo_parent_config` constructs an actual `SessionConfig` from the request and stores what comes back, so the subject list, the clean-never-reject caps on the three lists, and the K-2 Logic gate all apply to a demo visitor exactly as to a family, and the values persisted are the CLEANED ones. A demo that accepted a configuration the product refuses would be demonstrating a product that does not exist, and a looser copy of those rules is the "a fake looser than the real thing" failure this repository has shipped twice. `tests/test_demo_parent_setup.py` fails if that model grows a validator, if it offers a field `SessionConfig` does not have, or if the Logic gate stops biting.

**One table, not one per setting.** `DemoCodeUnitNote` and `DemoCodeFaithNote` each took their own table when there was one field each; ten fields is where that stops scaling, and these are set, read and deleted together. `DemoCodeParentConfig` holds an encrypted JSON blob per code — the same shape `StudentConfig.config_enc` uses for a real family — bound to its own row with `aad_for("demo_code_parent_configs", "config_enc", code)` (P5: one `DATA_KEY` covers every column, so an unbound blob could be copied into another code's row and decrypt cleanly). Encrypted, unlike the two plaintext note tables, because it aggregates several free-text fields a visitor typed about their own child's schooling. Same TTL/eviction convention as every sibling: swept in `generate_code()`, deleted in `end_session()`, filtered on `created_at` at read time — the COPPA guards in `tests/test_coppa_compliance.py` enforce all three, and caught the missing retention-policy row and table count the moment the model was added.

**`demo.parent_config` is its own policy action** (`core/policy.py`, `core/deps.py`'s `require_demo_parent_config`) rather than a third use of `require_demo_preview`: this one WRITES, and an action that changes what the model is told should not ride on a guard whose name says "preview". Demo domain only — a family session has `ParentSetup.tsx` and must never reach it.

**Free text is sanitized on the way IN as well as at prompt-build time**, the same belt-and-braces `current_unit`/`faith_tradition` already get at `POST /auth/demo-code`, because this is an anonymous public visitor rather than a parent behind a password. **Everything the panel collects is disclosed** in both demo Privacy Notices (`demo/public/privacy.{html,es.html}`) — `learning_support` with the same plainness the church-tradition field already carries, since a parent's description of how their child learns best is theirs and is not a diagnosis. **The demo's own TypeScript mirrors of `BIBLE_TRANSLATIONS`, `PUBLIC_DOMAIN_BIBLE_TRANSLATIONS` and the three suggestion lists are asserted equal to `models/schemas.py`'s** — two copies of one fact, and a drift means the demo offers options the product does not have (three such drifts were introduced writing this from memory and all three were caught by that guard).

Deliberately still absent, each for a reason rather than an oversight: licensing, AI provider, security keys, TOTP, the audit log, device revocation and permanent deletion all belong to a deployment a demo visitor does not have; voice enrollment has no biometrics to enrol into; the Progress page's mastery cards need history a fifteen-minute session cannot produce (the same reason `diagnostic_demo.py` is a single-session preview). `test_the_panel_offers_no_setting_that_belongs_to_a_deployment` scans the rendered markup for each. Session length, the appearance lock and the break rhythm stay in `ParentControls.tsx`'s gear menu beside the panel, since they are client-side and instant where this panel posts a configuration.

**Two independent faith modules — Scripture & Bible Study alongside Saints & Catechism:** answers "how does Bede offer real faith-formation content to a family whose church isn't Catholic, without diluting or relabeling the existing Catholic-tradition module." Before this, `Subject.saints` ("Saints & Catechism") was the only faith-formation subject beyond Morning Time's own Bible/hymn/prayer content, and it's explicitly Catholic in scope — its `_get_catalog_context` note draws on the Ignatius Press *Faith and Life* catechism series (`data/catechism/faith_and_life.json`), covering First Confession, the Mass, and the sacraments by name. A Protestant family had no equivalent module of their own; only Morning Time's general Bible content. `Subject.scripture` ("Scripture & Bible Study," `models/schemas.py`) is a new, independent sibling subject — not a relabeling of `saints`, not a merge — so a family enables either one, both, or neither, exactly matching their own church's own categories. Its `_SUBJECT_CONTEXT` entry (`services/ai_service.py`) is deliberately denomination-neutral in Bede's own voice: Bible narrative, memory verses, and the moral law the text plainly teaches, but explicitly instructed never to assert denomination-specific doctrine (a specific catechism's structure, sacramental theology, church governance) as though every Christian tradition holds it — that stays the family's own pastor's or priest's role, per `docs/CONSTITUTION.md`'s non-negotiable rule that Bede is never a spiritual advisor. `scripture` has no catechism-style catalog of its own (`_get_catalog_context` only reaches for `get_catechism_note` on `Subject.saints`) — inventing a single "the" Protestant Bible curriculum to quote from would itself take a denominational side. What it DOES have, as of the catalog-coverage pass, is a per-year `subject_plans` entry in each `data/catalog/yearN.json` (Years 1-8): a scope of Bible narrative and themes appropriate to that year, written for this project and explicitly NOT attributed to Mater Amabilis the way `get_catalog_note`'s book listings are. Every one of those eight plans carries the same canon/translation neutrality guarantee in its own text — follow whatever Bible the family reads, never assert one tradition's canon or ordering is correct, and defer denomination-specific doctrine to the family's own pastor/priest/minister — pinned by `tests/test_catalog_coverage.py` so a future edit can't quietly drop it.

`SessionConfig.faith_tradition` (`models/schemas.py`) is a new, optional, short label for the family's own church tradition (e.g. "Baptist," "Catholic," "Non-denominational"). `_faith_tradition_note` (`services/ai_service.py`, wired into `_build_subject_prompt` for `Subject.scripture`/`Subject.saints`/`Subject.morning_time`) turns a set `faith_tradition` into framing guidance only — never denomination-specific facts the way `_guadalupe_note` supplies verified Marian-devotion history for the Spanish locale — asking Bede to avoid assuming devotional practice or doctrine outside the stated tradition and to defer denomination-specific doctrinal questions to the family's own pastor/priest. One explicit exception: `_OUTSIDE_HISTORIC_CHRISTIAN_SCOPE` is a short, documented substring list (Jehovah's Witnesses/Watchtower, Mormonism/Latter-day Saints/the Book of Mormon) for groups built on a modern individual's claimed revelation alongside or in place of the Bible. A `faith_tradition` matching it does NOT get the usual "frame content to feel at home there" accommodation — Bede keeps teaching from the historic Christian consensus `_SUBJECT_CONTEXT[Subject.scripture]` itself now defines (the faith shared across the Catholic, Orthodox, and Protestant traditions), exactly as if the field were unset, and never states this as a judgment to the child or family — it's a scope decision about what Bede itself teaches from, not an adjudication of a family's private beliefs, which stays out of scope per `docs/CONSTITUTION.md`'s "not a spiritual advisor" rule. See `tests/test_faith_tradition_note.py`.

**A third faith-adjacent module — Latin & Christian Foundations:** answers "does Bede teach Latin foundationally, in the spirit of the Christian tradition, for a family of *any* Christian tradition." Before this, Latin existed in exactly one place: `latin` as one of six languages in `services/diagnostic/language_exposure.py`, surfaced by `_language_checkin_note` as an *opportunistic* one-word-per-session moment inside History/Saints/Art & Music, whose own docstring says outright "Bede does NOT teach any language systematically." That's a readiness signal for parents, not instruction. `Subject.latin` ("Latin & Christian Foundations", `models/schemas.py`) is a real K-12 language subject, opt-in per student like every other. It sits with `scripture`, NOT with `saints`: a family holding none of the distinctively Catholic doctrines (intercession of the saints, the sacraments, transubstantiation, purgatory, the Marian dogmas) must be able to teach it start to finish and never meet them — Ave Maria, Salve Regina, the Sanctus, and the Confiteor are all deliberately absent for exactly that reason, and `tests/test_latin_catalog.py` asserts it against the rendered prompt rather than trusting the intent. `SUBJECT_DURATIONS[Subject.latin]` is 10 minutes, the shortest block in the curriculum on purpose.

`services/latin_catalog.py` is its verbatim content, following `poetry_catalog.py`/`prayer_catalog.py`'s architecture (weekly ISO-week rotation, `current_term` as per-session salt, stage-filtered entries) and their VERBATIM rule — with a stricter sourcing bar than either at authoring time: every Latin text was checked against published Vulgate editions when the file was written, while `prayer_catalog.py`'s original texts came from model knowledge because a reference site wasn't reachable during that build. (A later pass did cross-check `prayer_catalog.py` against real sources via WebSearch — see that file's own docstring — closing most of that original gap, though a direct-page WebFetch remains blocked in this sandbox the same way it was then.) The bar still matters for Latin specifically because, in an inflected language, a single wrong ending is a wrong meaning and neither child nor parent can catch it. Six foundational terms — Fides, Spes, Caritas (the constitution's own three theological virtues), Sapientia (its first gift of the Holy Spirit), Veritas, Ora et Labora — each with a verified Vulgate anchor, plus per-stage shared-Christian vocabulary. The spine is the Vulgate Great Commandment (Mt 22:37, 39), present in every stage's block. Three deliberate content decisions worth not undoing: **Sapientia cites Proverbs 9:10, not the more famous "Initium sapientiae timor Domini"** — that's Vulgate Ps 110:10 but Ps 111:10 in the Hebrew numbering most Protestant Bibles follow, so citing it would force a numbering tradition on a child in the subject's own wisdom lesson; Proverbs 9:10 carries the same reference everywhere. **`ora_et_labora` states honestly that the motto appears nowhere in St. Benedict's Rule** (it's Maurus Wolter, Beuron, 1880) and supplies `Otiositas inimica est animæ` from Rule ch. 48 to quote instead — the constitution's "never fabricate certainty" rule applied to a pleasant, universally repeated, false attribution. **Pronunciation is Ecclesiastical, stated as such**, with an explicit instruction never to correct a child taught Classical pronunciation by their own program (see `SessionConfig.curriculum_resources`).

Wiring: `_SUBJECT_CONTEXT[Subject.latin]`; `_latin_catalog_note` in `_build_subject_prompt` (gated to `Subject.latin`, locale-independent unlike `poetry_note`/`prayer_recitation_note` — the Latin text is the same text in every locale, only Bede's surrounding speech is localized); per-year `subject_plans["latin"]` in all eight `data/catalog/yearN.json` (reaching `_get_catalog_context`'s existing no-books→`get_subject_plan` fallback with no code change), each carrying the inclusivity guarantee in its own text the way `scripture`'s plans carry canon/translation neutrality. `_bible_translation_note` gains `Subject.latin` as a fourth gated subject — the Vulgate Latin is verbatim, but the English shown beside it is Douay-Rheims (the English made from that same Latin, so they line up word for word) and Bede is told to use the family's own translation's wording instead when one is set; `_faith_tradition_note` deliberately does NOT gain it, since the content needs no denominational label. `ParentSetup.tsx`'s Bible-translation gate mirrors this (Church Tradition's does not). Diagnostics reuse the existing `language_exposure` `latin` domain rather than a new `subject_area`, but `_record_language_evidence`'s gate for `Subject.latin` is *narrower* than the three opportunistic subjects', not equal: a Latin session may only record evidence for `latin` itself, and a call naming any other language there is dropped.

**A fourth faith-adjacent module — Greek & New Testament Foundations:** the companion to Latin, and answering a question Latin structurally cannot: the Vulgate is a *translation*, and Koine Greek is the language the New Testament was actually written in. For a family whose tradition emphasizes reading Scripture in its own words that is the stronger draw, and Greek is also the one classical language serving **Orthodox** families, who are served by neither `saints` (Catholic in scope) nor `latin` (the Western Church's language). `Subject.greek` ("Greek & New Testament Foundations", `models/schemas.py`), 10 minutes like `latin`. Before this, Greek existed only as one of six opportunistic languages in `services/diagnostic/language_exposure.py`, exactly as Latin did before #340.

`services/greek_catalog.py` mirrors `latin_catalog.py`'s architecture and every guarantee, and its six terms are deliberately Latin's six — πίστις/ἐλπίς/ἀγάπη/σοφία/ἀλήθεια, with **λόγος** in Ora et Labora's place (the Benedictine motto has no Greek counterpart). **Four of the six carry the SAME anchor verse as their Latin counterpart** (1 Cor 13:13, Rom 12:12, John 14:6), which is a feature, not a coincidence: a child taking both subjects meets one verse in two languages and can see `caritas` translating ἀγάπη. `GREAT_COMMANDMENT["link_to_latin"]` states that explicitly and `tests/test_greek_catalog.py` pins both the shared anchors and the link, so a future edit can't quietly decouple the two subjects.

Three things are genuinely Greek-specific, not inherited from Latin. **The manuscript question is sidestepped rather than answered:** Greek has a live, denominationally charged Textus Receptus/critical-text divide the Vulgate does not, so every anchor was chosen because both traditions read it *identically* at the quoted phrase — the same instinct as Latin's psalm-numbering decision, and the block tells Bede to take no position if a student raises it. **Transliteration and English are mandatory beside any Greek** — Latin needs no such rule, its script is already the child's own. **Pronunciation is Erasmian and labelled as a teaching convention, not a reconstruction**, with an explicit instruction never to correct a Greek-heritage or Orthodox child saying words their own parish actually uses; this matters more than Latin's Ecclesiastical/Classical note because those children exist in a way "native Latin speakers" do not. Also Greek-specific: **the alphabet IS the K-2 curriculum** (`ALPHABET`, `letters_for_week` — a couple of letters per week, not all 24 in one block, with `ALPHA_OMEGA`/Rev 22:13 as the anchor giving a five-year-old a reason to care), and **term cautions are suppressed entirely at `GradeStage.foundations`** — every caution is analytical 3+ material, and the ἀγάπη one distinguishes it from ἔρως, which must never render into a K-2 prompt just because ἀγάπη is taught at every stage. Latin needs no equivalent rule (its only K-2-reachable caution contrasts `caritas` with `amor`/`amicitia`).

**Wiring is generalized, not duplicated.** Adding Greek turned Latin's three special cases into one mapping: `_CLASSICAL_LANGUAGE_SUBJECTS` (`services/ai_service.py`) maps a `Subject` to `(catalog_note_fn, language_exposure_id)`, and all three consumers read from it — `_build_subject_prompt`'s `classical_language_note`, `_bible_translation_note`'s gate, and `_record_language_evidence`'s own-language-only gate (a Greek session may not record Latin evidence, and vice versa). A third classical language should be a row in that mapping plus a catalog module, not another branch in three functions. Per-year `subject_plans["greek"]` in all eight `data/catalog/yearN.json`, each carrying the inclusivity guarantee, the quote-never-recall rule, AND the manuscript-neutrality statement in its own text — pinned by `tests/test_catalog_coverage.py`, which now parametrizes those assertions over both classical languages.

**Logic — the trivium's second art, and the app's first stage-gated SUBJECT:** `GradeStage.core_mastery`/`independent` have always been *labelled* the Logic and Rhetoric stages (`models/schemas.py`, and `_STAGE_GUIDANCE` calls the latter "the crown of the trivium"), but nothing taught reasoning — a student got Socratic questioning without ever being told what makes an argument work. `Subject.logic` ("Logic", 15 minutes — longer than the 10-minute language blocks because one argument judged properly needs the student to reason aloud, be wrong, and be walked back through it). The label is "Logic," not "Logic & Clear Thinking": clear thinking is a real benefit the subject produces in a student who studies it well, not part of the subject's own defined name — the same distinction between a thing and its effect that keeps `<logic>` (the prompt tag in `services/logic_catalog.py`, likewise renamed from `<logic_and_clear_thinking>`) named after the subject rather than its outcome.

**Deliberately not K-2, enforced in four places rather than assumed.** Formal reasoning before the Logic stage is the premature abstraction classical education warns against. `SessionConfig._validate_logic_stage` (`models/schemas.py`) drops the subject for a foundations-stage config — "clean, never reject", the same shape `_validate_term`/`_validate_curriculum_resources` use, and ordered BEFORE `_validate_lesson_resume` on purpose so an orphaned resume note for the dropped subject is filtered in the same pass; `subjectsForStage` (`ParentSetup.tsx`) never offers the card, and feeds the minutes total too so a student moved down to K-2 stops being billed 15 minutes for a subject the backend will drop; `logic_note` returns `""` for that stage; and `data/catalog/year{1,2}.json` carry no logic plan, asserted by `tests/test_catalog_coverage.py`'s `STAGE_GATED` map. Note this is a stage-gated *subject*, unlike `_phonics_checkin_note`'s stage-gated *note* inside an ungated subject.

`services/logic_catalog.py` holds fixed, worked-out content under the same VERBATIM discipline as the language catalogs, for a sharper reason: a model asked to invent a syllogism will sometimes produce an invalid one and label it valid, and catching that is precisely what the student cannot do yet. 3-5 gets six informal `_MOVES` (oral, no technical vocabulary, no fallacy names, no syllogisms); 6-8 gets eight `_FALLACIES` and six `_SYLLOGISMS`, each with an explicit verdict — including `valid_but_false` ("All birds can fly; a penguin is a bird"), the single most important example in the subject, since a student who never meets valid-form-false-premise thinks "valid" and "true" are the same word.

**The charity guardrails are the point, not decoration.** This is the one subject where teaching the material well and forming the child well can pull against each other: a student newly able to name a fallacy has been handed a weapon, and the obvious first target is their own parents. Three guarantees travel in BOTH the prompt block and every year plan (so softening one doesn't quietly soften the feature): logic serves truth and never winning (the constitution's Love as "the final measure" governs this subject more directly than any other); Bede never coaches a child in arguing against their own parents' instructions or authority, and redirects to "state the strongest version of the other side first"; and Bede rules on no contested political, moral, or religious dispute however logically it's dressed up — teach the form with neutral examples, send the substance to the family's own pastor/priest/minister, and teach that naming a fallacy doesn't show a conclusion is false. Examples are deliberately dull (weather, animals, chores) and `tests/test_logic_catalog.py` scans every one for charged or family-shaped material.

**Wiring — two mappings, deliberately not one.** `_CATALOG_NOTE_SUBJECTS` (`services/ai_service.py`) is every subject with its own weekly stage-filtered catalog block — `latin`/`greek`/`logic` — mapped to its renderer, all sharing `(grade, stage, week_salt, today) -> str`, consumed by `_build_subject_prompt`'s `subject_catalog_note`. `_CLASSICAL_LANGUAGE_SUBJECTS` is the narrower subset that teaches a *language*, mapped to its `language_exposure` id, and is what gates `_bible_translation_note` and `_record_language_evidence`'s own-language-only check. `Subject.logic` is in the first and not the second — that split is why they're two mappings, and `tests/test_logic_catalog.py` pins it (a Logic session must not pick up a Bible-translation note).

**St. Thomas Aquinas, in two subjects (`services/aquinas_catalog.py`, `services/logic_catalog.py`'s `_SUMMA_ARTICLES` and `best_reason_against` move, `docs/DECISIONS.md` entry 47, owner ruling 2026-11-24):** Saints & Catechism now has a `_CATALOG_NOTE_SUBJECTS` row (`saints_note`), rendering `<saint_thomas_aquinas>` in every Saints session: his life from facts checked against Britannica, the Vatican's Saint of the Day and EWTN (saying less where they disagree), and one first-cause picture per stage (wonder and never "proof" at K-2, the domino chain at 3-5, the five ways at 6 and up, with the "everything has a cause" misreading corrected). It promotes his story only in the ISO week holding 28 January, and a parent's own note for the day still wins. Logic gains, at 3-5, the habit the Summa is built on ("What's the best reason against?", on a dull example) and, at 6-8, the five-part shape of a Summa article worked on "Whether God exists?" (ST I q.2 a.3): the subject's one religious example and the one named exception to its no-ruling rule. By owner ruling (same day), Bede teaches the form and then explains why the argument holds rather than why it might fail (the per-se chain where each mover moves only while moved, its being about what keeps things moving now rather than a temporal beginning, and that it is not "everything has a cause"), answers objections with Aquinas's own replies, and helps the child and parent reach their own conclusion freely, never pressuring or treating agreement as the goal; Saints follows the same rule. Everything about the argument is a labelled simplified retelling, never a quotation: verbatim Summa text waits on checking a published translation, which the build environment could not fetch. `tests/test_aquinas_content.py` drives the real `_build_subject_prompt`; unwiring the Saints row and dropping the explain-why-it-holds instruction each fail it.

**A defect this surfaced and closed.** `ParentSetup.tsx`'s `full_plan` preset and `blankStudent()` both computed their subject list as "every subject except `free_study`", so shipping `latin`/`greek` had silently made them defaults for every new student — 20 extra minutes and Latin in front of families who never asked, contradicting the opt-in promise those subjects are documented with. `ELECTIVE_SUBJECTS`/`DEFAULT_SUBJECTS` now name the electives explicitly (`latin`, `greek`, `logic`, `free_study`), so "Full Daily Plan" means the Mater Amabilis **core** rotation and the electives are only ever added on purpose.

**What helps this child (`learning_support`) — accommodations under stated principles, not inference:** `SessionConfig.learning_support` (`models/schemas.py`, `LEARNING_SUPPORT_SUGGESTIONS` for the quick-picks, `_validate_learning_support` for the same clean-never-reject shape `curriculum_resources` uses) is a parent-declared list of what makes a lesson go better for one particular child — more time, shorter passages, answering aloud, one step at a time. `_learning_support_note` (`services/ai_service.py`, wired into the STATIC block beside `_companion_mode_note`/`_curriculum_resources_note`, since it spans subjects) renders it as `<what_helps_this_child>`.

**Deliberately agentic-behavioural rather than algorithmic.** Bede is not running an adaptive test and is not selecting items to maximize information about a latent trait; it is a tutor told something useful about the child in front of it, acting on it with judgment inside stated bounds — the same shape as `services/policy_engine.py` (principles, not scoring) and `lesson_planner.py` (orders, never chooses). Five rules govern it and each is pinned by `tests/test_learning_support_note.py`: it changes **how** a lesson is delivered, never **what** is taught and never the standard the work is held to (*"removing an obstacle is help; removing the material is not"* — a child with more time is still judged against what the task asked, per `_WORK_SCORING_NOTE`); the child is **never told**, and never given a reason ("Let's take this one step at a time" yes, "because reading is hard for you" never); it is never a licence to praise more easily or lower a question's difficulty; Bede **never names, guesses at, or implies a diagnosis**, to the child or the parent; and where an accommodation conflicts with a lesson's form, the accommodation wins and Bede finds another route to the same end.

**The vocabulary spans six kinds of obstacle, not one.** The original eight
suggestions were all pace or modality (more time, shorter passages, aloud
rather than written) — which covers one kind of child and left everyone else
writing their own wording. It now also covers **predictability** (say what's
coming next; keep the same routine), **ambiguity** (one direct question rather
than an open one; say what a good answer would include — Bede's whole method
is open Socratic questioning, which is the hardest shape to answer for a child
unsure what is wanted), **processing time** (the question, then quiet — a
different thing from "more time to answer", which is about how long a child
may take once started), **regulation** (a movement break partway through), and
**working memory** (recap before asking; look back at the book while telling it
back). The cap rose 8 → 10 with it: a child with more than one kind of need
should not have to drop a real accommodation to add another, and it stays low
on purpose because the note tells Bede to FOLLOW these and a list long enough
to dilute each one is worse than a short one actually held.
`test_the_quick_picks_span_more_than_pace_and_modality` pins each category by
phrase rather than by counting, so a trim cannot silently drop a whole category
while keeping the total respectable. **The frontend mirror is now checked**
(`test_the_frontend_mirror_matches_this_list_exactly`) — the list lives in
`models/schemas.py` and in `types/index.ts`, which is what a parent actually
clicks, and nothing had ever asserted they agreed.

**Narration has more than one route, named in `request_narration`'s own tool
description.** Narration is the central act of this pedagogy and the single
hardest thing to accommodate on instinct: free recall, spoken aloud, unaided is
the most language- and working-memory-heavy shape a task takes here, so the
child who cannot yet produce it is exactly the child most likely to be quietly
given less to learn instead of another way in. Five routes — tell it back with
the book open, tell one part, answer two or three concrete questions, draw it
first (`invite_handwriting`) then talk about the drawing, or Bede starts the
retelling and hands it over mid-sentence — each a change to HOW the child tells
it back and never to WHAT they are expected to have learned. **What comes back
is judged against what was actually asked for**: a child asked for one part who
gives one part well has met the standard and is celebrated exactly as any other
child would be (`_WORK_SCORING_NOTE`'s rule, spelled out here because narration
is where it is easiest to get wrong). A route is never offered as a consolation
and the child is never told the narration was shaped for them — the same rule as
the note's own "never say any of this to the child". Deliberately **prompt-only,
with no new tool field**: the routes are behavioural guidance under stated
principles, which is what `_learning_support_note`'s own docstring says this
whole feature is, and a structured `support` field was considered and dropped
because nothing downstream would have consumed it — `NarrationAssessment` has no
`ALTER TABLE` path and inventing wire semantics for a field that changed no
behaviour is decoration. `_learning_support_note` carries the pointer to the
routes rather than restating them, so the two cannot drift.
`tests/test_learning_support_note.py` pins every route, the
still-held-to-the-standard sentences, the never-a-consolation rule, and the
note's pointer — each verified by breaking it.

**Parent-declared, never inferred**, and that is the whole safety property: deciding a child needs support is a judgment about that child, reachable by a qualified evaluator or by the parent who lives with them, and Bede is neither — the constitution's own `authority_order`. `LEARNING_SUPPORT_SUGGESTIONS` is scanned by test for deficit words (`struggles`, `poor`, `unable`, `slow`…) so the list a parent reads names things to DO rather than things the child lacks; that scan is what caught "Say numbers and letters *slowly*" and got it reworded.

**Reading presentation and break rhythm — the half `learning_support` structurally could not reach (`homeschool-tutor/src/utils/readingPresentation.ts`, `SessionConfig.letter_spacing`/`line_spacing`/`frequent_break_offers`):** `learning_support` goes to the PROMPT and nothing else, so it changes what Bede *says* and cannot change what the screen *looks like*. A parent who typed "bigger text with more space between the letters" got nothing — Bede might mention it, and the app rendered identically. For a child whose obstacle is reading the screen rather than understanding the lesson, that is most of the accommodation missing. Three fields close it, all defaulting to today's rendering byte for byte, all parent-set and per-student (unlike `useChatTheme`'s background/bubble colours, which are the CHILD's own per-device choice — an accommodation that only worked on one tablet would fail silently the moment someone changed rooms). **The parent still owns the value; the reader can now move it** (`hooks/useReadingPresentation.ts`, register entry 24's second amendment): the consequence had come out inverted, with contested text size one tap away on every screen while the best-supported setting in the whole area needed a trip to Parent Setup, and a child mid-passage cannot make that trip. The child's change is per-device and never writes back to `StudentConfig`, and each stored override records the parent value it was made AGAINST — when the parent's current value differs, the override is stale and ignored, the same reading rule 9 gives a parent's own `current_unit` against a stored bookmark. Deliberately NOT gated on `appearance_locked`: that flag stops a child spending the lesson picking colours, and colours are a preference where spacing is the accommodation. The seed must be the PARENT's value and not the effective one — seeding against the effective value lets a child's second change re-seed against their own first, after which the parent's edit never takes; that defect was made and caught during development, and `useReadingPresentation.test.ts` fails on it (verified by reintroducing it, including the stale-`useCallback`-closure variant that hid it on the first attempt). `TextSizeControl.tsx` is where the reader reaches all three, gated so the spacing rows appear only once a session is loaded (nothing to restyle otherwise) and measured settled in Chromium at 375/390/820px: 9 controls, none off-screen, none under 44px. `readingStyle()` returns an inline style for `TutorSession.tsx`'s `<main>`, which already wraps both the chat and the break cards — but **inheritance alone was not enough, and the first cut shipped two of the four settings inert.** `letter-spacing`/`word-spacing` inherit cleanly (nothing downstream sets them). `line-height` does not: every element that renders lesson text carried `text-sm leading-relaxed`, which sets it ON THE ELEMENT, and a property set on an element always beats one inherited from an ancestor however specific the ancestor's rule. Measured in real Chromium: `<main>` at 45.36px while the chat bubble rendering every word of the lesson sat at 26.16px — the setting reached the surrounding chrome and nothing a child reads. So it ALSO travels as a custom property (`--bede-line-height`), which the text's own class consumes (`leading-[var(--bede-line-height,1.625)]`) on all five text-bearing elements — messages, tool cards, the live transcript, the transcribing status, and the voice-review step. The fallback is exactly what `leading-relaxed` compiles to, so a family with no setting renders byte-identically — verified in Chromium, not argued. `DEFAULT_LINE_HEIGHT` is what the `LINE` map's own `normal` entry references rather than restates, so the base and the fallback are one fact and cannot drift. `text-sm` stays a plain class on those elements: text SIZE is `useTextScale`'s job, and `text-sm` is in rem so it scales with it. **jsdom evaluates no cascade**, so the shipped defect was structurally invisible to every component test — the guards that exist now assert the contract that makes the cascade work (the classes are present, nothing shadows them, the fallbacks match), and the rendering itself is checked by hand in real Chromium, the same posture `HandwritingCanvas.tsx`'s `short:sr-only` fix carries. **Deliberately NOT a "dyslexia mode"**, and that is decision-register entry 24 with the evidence in `docs/ACCESSIBILITY_RESEARCH.md`: naming a setting after a condition would make this software hold a diagnosis (`_learning_support_note` already forbids Bede from doing so in words), it would fit two children with the same diagnosis equally badly, and the published objection to the strongest result here (Skottun and Skoyles 2012) argues the spacing benefit may belong to poor readers *generally* — an argument FOR a plain setting rather than one behind a diagnosis a family must first obtain.

**The three are not equally well founded, and each is offered to a parent in the words its evidence actually supports.** `letter_spacing` is strong (Zorzi et al. 2012, PNAS: doubled accuracy, >20% faster, replicated across Italian and French) and is the one described as an accommodation; it **carries word spacing with it as one setting**, because widening letters without widening words erodes the boundary that marks where a word ends, and two separate knobs would let a parent reach that bad combination by accident. `line_spacing` is design guidance only ("helps some readers keep their place," never "research shows"). **`text_size` is deliberately NOT here, and was removed rather than never added**: `TextSizeControl`/`useTextScale` (mounted from `AppShell` in the app and `main.tsx` in the demo) already offer it as a floating control on every screen scaling the ROOT font size 87.5%-200% (WCAG 2.1 SC 1.4.4), reaching every rem-based size in the product rather than the five elements a per-student setting could. A per-student copy shipped in #486 without anyone checking for it — two controls for one thing, the newer strictly weaker. The evidence supports the surviving placement independently (Katzir et al. 2013: bigger is not reliably better, and the direction reverses with age), so it is a *preference*, and a per-device control the reader sets themselves is where this codebase already puts preferences, as `useChatTheme`'s colours are. `readingPresentation.test.ts` and `test_no_per_student_text_size_field_comes_back` both fail if it returns — "add text size to the reading panel" is an obvious-sounding request and the reason it is refused lives in register entry 24, which nobody re-reads. **There is deliberately no dyslexia font**: peer-reviewed studies of OpenDyslexic find no improvement in rate or accuracy, sometimes worse than Arial, and the IDA's position is that no reliable evidence supports them — `readingPresentation.test.ts` fails if a `fontFamily` is ever added, so the most-requested feature in this space cannot be shipped on request without someone reading why it was refused.

`frequent_break_offers` is the one that is **not an evidence claim at all**. `getSuggestedBreak` gated the optional 20-minute rhythm on K-3, so a twelve-year-old whose parent knows they do better stopping every twenty minutes structurally could not have it — not because anyone weighed it, but because the only route in was being under nine. The flag removes an arbitrary age gate on a choice that belongs to the parent (`authority_order`); it is explicitly **not** justified from the ADHD literature, which supports structured cognitively-engaging physical activity a couple of times a week and whose frequency finding points the *opposite* way from the intuition (Liao et al. 2023 — see `docs/ACCESSIBILITY_RESEARCH.md` §5). It grants access and retunes nothing: `sessionCapacity.test.ts` pins that a K-3 student's behaviour is byte-identical with the flag on, that the marks stay at 20/40, that a third mark is still impossible, and that it still yields nothing during the mandatory break — a setting that could weaken that break would be a safety regression wearing the clothes of an accommodation.

**None of the three reaches the prompt, and that is asserted rather than intended.** `test_the_presentation_settings_never_reach_the_prompt` scans the whole of `services/ai_service.py` for their names, because a model told "this student reads with wider letter spacing" has been handed exactly the fact `_learning_support_note`'s "the child is never told" rule exists to keep out of the conversation — and the friendly thing to do with that fact, mentioning it kindly, is the failure. `test_no_setting_names_a_condition` scans **every** field on `SessionConfig` (not a hardcoded list, which someone satisfies by not adding to it) for diagnosis words. Parent-facing docs: `docs/PARENT_SETUP.md` §5 for where the settings live, and `docs/SPECIAL_NEEDS.md` for the fuller walkthrough — which settings to reach for first, a "my child…" index, the five narration routes, and what Bede honestly cannot do. `docs/CHILD_GUIDE.md` is deliberately untouched: the child is never told any of this is on.

**Subject coverage — the schedule, never the child (`services/subject_coverage.py`, `GET /diagnostic/{student}/coverage`):** a parent could always see that History had produced nothing, and could never tell whether History was **never scheduled** (a calendar fix) or **scheduled for six weeks and opened twice** (a conversation). Opposite responses, identical-looking blank column. Both halves of the answer already existed and had never been compared: `StudentConfig` says what was scheduled, and `LessonBookmark.updated_at` says when a subject was last actually taught (written at session end for every subject genuinely covered). `STALE_AFTER_DAYS` is imported-equal to `lesson_planner`'s — one number for "long enough to notice," asserted by test rather than duplicated.

**It emits no measure of the child**, and that is enforced rather than intended: `test_it_emits_no_measure_of_the_child` scans the payload for `engagement`/`interest`/`motivation`/`effort`/`avoidance`/`score`, and `to_payload` carries the refusal in the payload itself — *"not a measure of interest, engagement, or effort… says nothing about the child"* — because a consuming model can reintroduce a judgment the data doesn't contain just by summarizing it, exactly as the pod roster becomes a ranking by summing. Same discipline as the mastery cycle's `no_evidence` (a finding about the plan) and `lesson_planner`'s reason strings. **Never-taught is its own state**, distinct from "not lately" — a subject you haven't got to is not one you are neglecting. `SubjectCoverage.tsx` (parent-only, above `WorkLedger` on Progress) also names the subjects being *kept up*, so the card isn't a list of failures a parent learns to dread opening.

**One mastery picture, not five — `MasteryOverview.tsx`:** `Progress.tsx` used to render **five separate `MasterySnapshot` cards** (mathematics, composition, phonics, language exposure, literacy), each with its own heading, evidence count, amber calibration banner and bars. They are the same component with a different `subject_area`, so a parent scrolled through five near-identical panels to assemble, in their head, the one picture the page should have shown. It also made a sentence in `docs/diagnostic/PLACEMENT_SPEC.md` impossible to write: D3's "placement results seed the normal cards" is incoherent when there is no single picture to seed — which is why the unification was recorded there as a **blocking** prerequisite (D3a) rather than a styling preference.

One card now, one row per area: each row states where that area stands in a line and opens to the detail the whole card used to be. Rows sit in a **fixed pedagogical order** (mathematics, then whichever of phonics/literacy the stage gate allows, then composition, then language exposure) — deliberately never sorted by score, since a list that reshuffles as a child improves is a ranking of their own subjects. There is **no overall score** across areas: averaging math against language exposure would invent a quantity that does not exist and would read as a grade. An uncalibrated area still says so plainly on its row rather than showing a confident-looking bar built from four observations, and when nothing has been assessed anywhere the card points at the work ledger instead — the same advice `docs/MASTERY.md` gives a family in their first weeks. `MasteryOverview.test.tsx` pins all four.

**Work-ledger UI — `WorkLedger.tsx` and `PodWorkRoster.tsx`** (`homeschool-tutor/src/components/`, both mounted from `Progress.tsx`; the roster only when `podStudents.length > 1`). `WorkLedger` deliberately looks *unlike* the `MasterySnapshot` cards beside it: no bars, no percentages, no progress rings, because those read as "how far along is my child" (the mastery card's job) whereas this reports events. Unscored work renders as "N not scored" rather than a zero mark, so a blank stays visibly different from a low score. The initiative panel shows counts plus an explicit "not a rating of your child" caveat.

**The card never counts down, and that took two fixes the first cut missed** (found reviewing #353, fixed in the follow-up). Only the TOP of each scale earns a chip — the floors (`adequate`/`expected`/`deliberate`) are real outcomes, not deficiencies, so putting them on screen would read as marks against the work. But that created the mirror of the rule it was protecting: a skill scored honestly at every floor earned no chips, produced no "N not scored" line either, and so rendered **identically to work Bede never judged at all** — a low mark passing for a blank, the inversion of "a blank must not look like a low mark". A skill row now states its `scored` count alongside `notYetScored`, so both halves are always visible. Worse, `InitiativePanel` gated on `scored_activities === 0`, so that same student rendered `0 exemplary · 0 beyond the task · 0 brisk` under the heading **"Signs of initiative"** — three zeros under that heading is a verdict on the child, and the caveat underneath does not undo it. The panel now gates on `exemplary + beyond_the_task + brisk === 0` (which subsumes the old condition) and renders only its non-zero counts: **it reports a presence, never an absence.** `WorkLedger.test.tsx` pins both with an all-floor-scored fixture.

**Pod-roster student names travel as a repeated `students=` query parameter**, not a comma-joined value (`services/api.ts`'s `fetchPodActivity`, `routers/diagnostic.py`'s `get_pod_activity`). `student_name` is free text a parent types with no character restriction, so a name containing a comma split into two students who don't exist and the parent silently got a roster missing that child rather than an error.

**`PodWorkRoster` is the one component whose LAYOUT is a guarantee rather than a preference.** The API already refuses to emit a ranking, but a UI can reintroduce one the data doesn't contain just by choosing the wrong shape — a list of children with numbers beside them reads as a table of who is ahead regardless of what the numbers mean. So it is **grouped by skill, never by student**; students are **alphabetical within each skill** (matching the API, so the order can't shift when counts do); there is **no per-student total anywhere, not even derived client-side**; counts are rendered identically regardless of size with no emphasis on the largest; and a student who hasn't worked a skill is **absent from it**, never filled back in at zero. A skill only one student has worked is shown separately, since it has nobody to pair with. `PodWorkRoster.test.tsx` pins each of those as shape assertions rather than styling ones — including that Wren, with 19 completions to Ada's 2, still renders second.

**Scoring the work — quality, distinction, speed:** the ledger's first cut recorded only *that* a task was completed and how much help it took. That is too blunt to signify skill, so each completed activity now also carries three OPTIONAL scores, stored in the existing `detail_enc` blob (no schema change — this codebase has no `ALTER TABLE` path): **quality** (adequate/proficient/exemplary), **distinction** (expected/noteworthy/original), **speed** (deliberate/steady/brisk). Declared once as `WorkScoreFields` (`models/schemas.py`) and inherited by all four `Record*EvidenceInput` models, so a dimension is added in one place.

**The criteria are criterion-referenced and the vocabulary is a guide's, not a teacher's** — both deliberate, both load-bearing. `_WORK_SCORE_TOOL_FIELDS` (`services/ai_service.py`) declares the three fields' JSON-schema specs ONCE and splices them into all four `record_*_evidence` tools (they were duplicated four times before, which is four chances for the part most likely to be revised to drift). Each level names what the WORK looks like against **what the task asked for** — `_WORK_SCORING_NOTE` forbids comparison against another child, against what a child that age "should" do, and against how the same child did last week; the third is the subtlest because it sounds like encouragement, and it is the property that lets `pod_activity` exist at all without becoming a ranking. The note opens by telling Bede it is a **guide, not the teacher** — the parent teaches, Bede reports what it saw, and nothing recorded is "a grade, a pass, a level, or a verdict." That framing is what a model drifts away from first, since scoring vocabulary pulls toward a teacher's voice on its own, so it is asserted by test.

**`speed` means EASE, not the clock.** The wire value stays `speed` (frozen — see below), but what it records is how much the work still *costs* the child: `deliberate` = real effort and full attention, normal and good for new work; `brisk` = it barely costs them anything now. A quick answer that skipped the thinking is explicitly *not* `brisk`. Reframing it this way is what makes the dimension consistent with the standing "never hurry a child" rule instead of in tension with it, and it's the thing actually worth knowing — a skill that has stopped costing everything has freed up room for the next one.

**Enum values are frozen; criteria and labels are not.** Every level string is stored verbatim inside `SkillActivityLog.detail_enc` and there is no `ALTER TABLE` path, so renaming one would silently orphan every observation a family has accumulated (`summarize` drops values it doesn't recognize). What a level *means* and what a parent sees it *called* are both revisable without touching a stored row. Hence the split: wire `exemplary` → parent-facing "one to show", wire `noteworthy` → "went further", wire `original` → "their own idea", wire `brisk` → "came easily", and the assistance scale → "on their own" / "after a nudge" / "worked through together". `WorkLedger.tsx` carries a collapsed "what do these mean?" legend so a parent never has to leave the page for the definitions, and the card's own noun is **notes**, not scores — Bede *noticed* N, N went by *without notes*.

The governing distinction: **Bede scores the WORK PRODUCT, never the child.** "This narration was exemplary" is ordinary assessment; "this child is exemplary" is a claim this app has no standing to make, and `_WORK_SCORING_NOTE` forbids it explicitly. Three further rules in that note matter as much as the scales: **omit any dimension not genuinely observed** (a missing score is honest and must stay distinguishable from a low one — `test_scores_are_optional_and_absence_is_distinguishable`); **never hurry, time, or mention pace to a child** (a child who feels raced produces worse work, and `deliberate` is a description rather than a deficiency — every scale's floor is a real outcome, with no "poor" and no "slow"); and **`original` stays rare**, reserved for a genuine idea or method of the child's own, or the signal stops meaning anything.

`distinction` is the load-bearing dimension and the reason it isn't folded into quality: correctness cannot distinguish a student who answered the question from one who answered it and then asked a better one, and it is the second that shows initiative. `activity.initiative_signal()` is the learning-entrepreneur read built on it — counts of work done exemplarily, taken beyond the task, and done briskly, plus the skills where that happened. Deliberately **no threshold, badge, type, or verdict**: a learning entrepreneur is not a category Bede is competent to place a child in, so it reports counts and the parent draws the conclusion. `summarize()` still emits **distributions, never averages** — a mean over an ordinal scale would invent precision the scale doesn't carry and read as a grade for the child.

**The work ledger — measuring by evidence of activity, not by inferred trait:** `core/database.py`'s `SkillActivityLog` + `services/diagnostic/activity.py` record what a student has actually DONE, alongside (never instead of) the mastery engine. The two answer different questions and both are wanted: `MasteryProfile`/`DiagnosticEvidenceLog` hold a psychometric claim ABOUT THE CHILD ("0.47 probability of having mastered multi-digit multiplication"); the ledger holds an event ("on this date, a multi-digit multiplication task was completed unaided"). One row per completed activity, `detail_enc` = `encrypt_json({skill_id, label, assistance, subject_area})` — same derived-not-raw privacy class as `NarrationAssessment`. Written from all four evidence paths via `_record_work_done` (`services/ai_service.py`), best-effort so a ledger failure never blocks the mastery write that already succeeded or reaches the child's turn. Cascades on student deletion.

**Organizational campus location subscription (approved commercial decision):** The Bede software offer is $3,500 USD/month **per physical school location** with unlimited *enrolled learner accounts*, not unlimited simultaneous inference; another location needs another subscription and key. Individual learner pricing remains $25/learner/month. Mac mini hardware is a separate sellable bundle. `core/campus_pricing.py` defines pure operator quotations and cannot grant access. An Ed25519-signed `campus_location` key instead carries `learner_scope=unlimited_at_location` and a signed `location_id`, omitting numeric `seats`; signed legacy tiers still enforce their cap. The API requires a matching `BEDE_LOCATION_ID` to activate a campus key and fails closed on mismatches. This new signed tier is NOT a change to the three-member commercial `CommercialTier` vocabulary and is NOT an implicit mapping from it. Only controlled manual B2B pilot issuance works for now; the existing Stripe license-server SKU is Family only. No pricing-page `site/` or `demo/` changes absent owner review, and no institution/customer name is committed. See `docs/CAMPUS_LOCATION_PRICING.md` and `tests/test_campus_location_licensing.py`.

**Per-learner cache namespace (`core/learner_scope.py`, G1 items 3, 7, 8):** every per-learner in-process cache used to be keyed by display name — `core/student_keys.py`'s unwrapped data-key cache and `services/ai_service.py`'s mastery, processing-style, lesson-bookmark and `_music_vector_cache` prompt caches — so two campuses' same-named learners would have shared cached profiles and, worse, one unwrapped encryption key. All five now key by `LearnerScope.cache_key(resource_type, resource_version)`. Institutional learners also get their own `StudentKey` row, AAD and row lookups through `storage_subject`; household learners keep the name there, so no existing row or ciphertext moves. `student_keys` functions accept a name (always the legacy scope) or a `LearnerScope`; an institutional caller must pass a scope, since a name alone cannot say which campus it belongs to. The loaders and `stream_tutor_response` take an optional `learner_scope=`, defaulting to the legacy scope; `routers/tutor.py` passing it for institutional sessions is the tutor lane's integration point, not done here. **Eviction is one function**: `evict_learner(scope)` drops every scoped entry in every environment plus the unwrapped key; `routers/pilot_campuses.py`'s grant revoke and membership disable call it, and the deletion lifecycle is meant to call the same function. It is per-process, like the caches: another replica's entries expire within the 300s TTL. `tests/test_learner_scope_cache_isolation.py` (15 tests, SQLite by default, Postgres via `G1_CACHE_TEST_DATABASE_URL`) pins the key order and each component, same-named Sample Learner One/Two staying isolated across caches, key rows and AAD, the stream path threading the scope, environment isolation, both revocation routes, `destroy()`, and the unchanged legacy path. Each guard was verified by breaking it (21 mutations, including removing each key component in turn and restoring every name key).

**Bede Classical Core — parent-led focused lesson invocation:** `homeschool-tutor/src/utils/focusedLesson.ts` derives a temporary `SessionConfig` from an existing parent-approved subject without changing the saved pod configuration. `PodDashboard` lets the authenticated parent choose one preapproved subject, optionally set today's focus, and invoke the REAL `useSessionStore.startSession()` → `TutorSession` path. `Review academic evidence` links back to the existing Progress route for that student. Other student settings, learning supports, constitution, and normal evidence handling are retained. The student's tablet route still fetches the original server-side plan. This is real instruction and may generate student academic records; do not describe it as a demo. `focusedLesson.test.ts` and `PodDashboard.focusedLesson.test.tsx` pin the approved-subject boundary, immutable saved plan, and live call-site invocation. See `docs/BEDE_CLASSICAL_CORE.md` for the supportable startup boundary and independently evidenced comparison to in-person learning systems.

**Pilot authorization context (G1) — `services/pilot_authz.py`, `PilotRosterGrant.grant_id`/`version`:** every educator path that touches a learner resolves ONE immutable `PilotAuthzContext`. It carries the principal UUID, the server-resolved campus UUID, the learner UUID, the action, the grant id, the grant version and the credential version. The path re-validates it wherever continuing would release or persist learner data.

`PilotRosterGrant` gained a surrogate `grant_id` and a `version`. Revoke and re-approve both advance the version, so a context minted before a revocation never revalidates, even after the grant is re-enabled. These are new columns on a table that exists only on the unmerged pilot branch, so `create_all` is the migration.

Three surfaces use the context:

- **Voice** (`routers/voice.py`). An educator's `/voice/stream/start` must name its learner: `learner_id` in campus mode, or `student_name` only while no campus exists. The frontend sends it via `voiceScopeFor`. Chunk, finish and events recompute the full owner from the token plus the session's bound context. Chunk and finish revalidate. Events revalidates per item and while idle; on revocation it ends with the unknown-session answer and discards the session.
- **Tutoring** (`routers/tutor.py`'s educator branch, single-household mode only). Campus-mode educator tutoring stays disabled and 404s. The request's session is wrapped in `RevocationGatedSession` and the model stream in `guarded_stream`, so revocation stops output and refuses later writes. A retry is a new request that re-resolves the context.
- **Learner lookup and search** (`routers/pilot_campuses.py`). `_assigned` goes through the shared join. `POST /pilot/me/learners/search` returns only UUID-backed learners under a live grant. The query travels in the body so a name never lands in an access log.

Every revocation caught in flight records `AuditEvent.AUTHZ_REVOKED_IN_FLIGHT`, with the stage and UUIDs only.

`_require_legacy_name_route_safe` now delegates to `legacy_name_routes_allowed()` and stays instance-wide ON PURPOSE. It ignores a campus's `enabled` flag, because disabling every campus must not reopen name-keyed routes over rows that same-named learners on two campuses could share. A legacy `assign_class_roster` replacement that removes a learner now bumps `credential_version`, as the pilot revoke routes do.

**Testing needs a real server.** `TestClient`'s transport runs the app to completion before returning any body, so it cannot read SSE incrementally while a chunk or revocation is sent. `tests/g1_harness.py` serves `main.app` on a loopback uvicorn server in its own loop and seeds through the real admin routes. It runs on SQLite, or on Postgres via `G1_TEST_DATABASE_URL` under a non-superuser role. An abandoned httpx `iter_lines()` iterator closes the connection, which the server treats as the client leaving, so the tests keep one iterator per stream. `scripts/g1_browser_check.py` (run by hand) shows that a real Chromium page driving the app's own `voiceApi.ts` sees exactly what the API sees.

The inventory and remaining owner decisions are in `docs/G1_AUTHZ_VOICE_TUTOR_INVENTORY.md`.

**Idempotent campus and learner creation (`routers/pilot_campuses.py`, `PilotIdempotencyKey`):** `POST /pilot/campuses` and `POST /pilot/campuses/{id}/learners` accept an optional `Idempotency-Key` header (8-128 characters of `[A-Za-z0-9._:-]`), generated by the client once per submission and reused on that submission's own retries. Sample release testing found five concurrent identical campus creates made five campuses and a retry after a lost response made a second. Now the same key from the same caller with the same body returns the original 201 result; the same key with a different body (including a learner key reused on another campus) answers 422. The claim is the composite primary key of `pilot_idempotency_keys`, inserted in the same transaction as the created row, so a concurrent duplicate fails on the constraint, rolls back, and replays the winner's row, never a check-then-insert. The table stores an HMAC (keyed by `SECRET_KEY`) of the body, never the display name, and its `learner_id` puts it in the pilot learner deletion cascade. No header means today's behaviour. The qualification seeder (`scripts/qualification/seed.py`, also driven by `mac_check.py`) mints one key per create operation and reuses it on that operation's retries (a lost response is retried up to `CREATE_ATTEMPTS`, and running the seeding step again on the same seeder replays rather than re-creates); no frontend screen or installer creates campuses or learners. A keyless request can still duplicate on retry, recorded as a known open gap in `docs/SECURITY.md` (owner ruling 2026-11-08: keep the compatibility behaviour). `tests/test_pilot_create_idempotency.py` runs over real HTTP with genuinely overlapping requests (SQLite; Postgres via `G1_TEST_DATABASE_URL`).

**G1 integration — how the four lanes meet (`integration/g1-combined`).** The context above, `core/learner_scope.py`'s cache namespace, the canonical assessment routes and `services/pilot_learner_deletion.py` were built as separate lanes; integrating them closed three gaps none could see alone, each pinned by `tests/test_g1_integration_assessment_authz.py` or `tests/test_g1_integration_streams.py` and verified by breaking it. (1) `routers/pilot_assessments._scope` pins the request's `PilotAuthzContext` on the session (`_CTX_KEY`), and `_recheck` refuses the write unless the grant row, re-read `FOR SHARE` with `populate_existing`, is still the same grant at the same version AND the context revalidates in a fresh session. Before this, a grant revoked and re-approved mid-request (a new version, enabled again) passed the fresh re-lookup. Calling `_recheck` without `_scope` fails closed. Lock order is learner `FOR SHARE` then grant `FOR SHARE`, compatible with deletion's learner `FOR UPDATE` and `approve_roster_grant`'s learner `FOR SHARE`. (2) Every revoke or disable path now bumps the grant version, bumps `credential_version` and calls `evict_learner`; `disable_campus_membership` previously left grant versions unchanged. (3) The admin grant actions audit themselves (`AuditEvent.PILOT_GRANT_APPROVED`/`PILOT_GRANT_REVOKED`/`PILOT_MEMBERSHIP_DISABLED`, UUIDs and version only); before, a revocation was evidenced only when something happened to be in flight. Deleting a pilot learner bumps every grant holder's `credential_version`, so it ends that learner's live voice streams exactly as a revocation does. Campus-mode educator tutoring stays DISABLED: no request reaches the model or builds a legacy (name-keyed) `LearnerScope`, so `learner_scope` is deliberately not threaded into that path. Legacy household revocation (`assign_class_roster`, `disable_educator`) does not evict the household learner's caches, because those caches belong to the household learner the parent still reads, not to the revoked educator.

**DIBELS 8 assessment data-quality contract (report provenance, no inferred norms):**
`services/assessment_interop.py` now keeps historical `EducatorAssessmentInput`
records readable while `EducatorAssessmentSubmission` requires new educator
submissions to specify the source report's grade and assessment window, the
canonical measure-specific unit (for example, ORF accuracy as a percentage),
and only exact official support/risk band labels if transcribed. Scores and
norms are *not* independently calculated. `frameworks_catalog()` is the
runtime source of truth for measure/unit mapping and selection choices used
by `EducatorAssessments.tsx`; the view flags legacy missing metadata and
unit/band mismatches without silently altering existing records. The official
2026 DIBELS reporting correction for Grade 1 PSF is linked in UI and
`docs/ASSESSMENT_INTEROPERABILITY.md`. Tests cover grade/window requirements,
bounded percentages, legacy ciphertext continuity, real parent UI invocation,
and parent-only access. This is integrity of **reported** evidence, not a
claim that Bede administers or validates standardized tests.

**Sample qualification (`.github/workflows/qualification.yml`, `scripts/qualification/`):** evidence about ONE fixed 40-hex candidate SHA, never a branch. A fail-closed preflight refuses production mode, commercial/email/billing/licence credentials, a non-service database, a superuser or non-empty database, real-data/billing/auto-enrollment/bypass/delivery markers, a non-loopback AI provider, and any `/pilot` session-launch route. It then runs the real `uvicorn main:app` with the real lifespan against Postgres as a non-superuser role, seeds sample campuses, teachers and two same-named learners through the real API, logs in by passkey on a Chromium CDP virtual authenticator, and runs one declarative matrix (G1, DIBELS/Data Day, G2, deletion). In that matrix a missing route is `ABSENT`, never skipped, and every non-`PASS` cell fails the run. The run ends by writing a manifest, `SHA256SUMS` and a fail-closed credential scan. There are exactly two stubs, both loopback: an OpenAI-compatible AI stub and a Resend-compatible mail sink. The real invite route's enrollment email reaches the sink through `RESEND_API_BASE_URL` (core/config.py; loopback-only, refused in production, pinned by `tests/test_mail_endpoint_loopback.py`). Teachers then enroll and sign in through the real passkey ceremony over the run's own TLS certificate. `minted_token` remains a documented fallback, off by default. G3/Mac is a placeholder input; nothing claims a physical Mac check. `tests/test_qualification_workflow.py` guards it against the parsed YAML. See `docs/SAMPLE_QUALIFICATION.md`.

**Capacity run (`.github/workflows/capacity.yml`, `scripts/qualification/capacity/`, `docs/CAPACITY.md`): how many children ONE backend serves at once. Report only.** The API is one process (`--workers 1`), so concurrency is a property of one process, one pool and one machine, and nothing had ever measured it. Dispatch-only, `contents: read`, `ubuntu-24.04`, no secrets, every input through `env:`. The workflow boots the real compose stack with a throwaway licensed production `.env` (`stack_env.py`, production-regression.yml's licence-minting approach) and `docker-compose.capacity.yml` layered on, which changes only the api's command: `instrumented_api.py` serves the same `main.app` with the Dockerfile CMD's uvicorn flags and adds read-only cumulative counters to its own `/tmp` (the DB pool through the pool class's `_do_get`, statuses, the client address after proxy headers, 429s by bucket from the middleware's own audit detail, RSS/threads/fds/disk I/O). `run_capacity.py` then steps real Chromium sessions (1-10, the primary result; `browser_sessions.cjs` reuses the journeys' `child_steps.cjs`, extracted from `journeys.cjs` rather than copied) and API clients (`loadgen.py`, to 64, for headroom), samples the container (`docker stats`/`inspect`: memory against `mem_limit`, OOMKilled, restarts, pids, Postgres size and free space) and the runner (so a saturated runner reads as `client_side`, never as a Bede limit), and writes `report.json`, `report.md` and `SHA256SUMS` after a fail-closed credential scan (the run's secrets and every learner PIN). `report.py` owns the arithmetic as pure functions: nearest-rank percentiles; a step passes only if it RAN and met every `capacity.json` threshold (zero 5xx, 429, dropped or duplicated turns and practice answers; no OOM or restart; p95 first token within 3 s of the one-session median, so the stub's fixed delay is not counted against Bede); supported = the largest step with every smaller step also passing (a pass above a failure is noise); the required point is PASS only when 10 sessions ran and passed, otherwise FAIL or NOT_RUN, never PASS; the closest limit (DB pool, rate limit, CPU, memory, stub) is judged at the first failing step. **Every sample device has its own address** (`relay.py` binds each device's upstream connection to its own address on the stack network, local mode uses httpx `local_address` and `vite preview`'s `xfwd`), because the per-IP rate limit keys on the client address and ten browsers on one runner would otherwise measure one shared device; the report records what the API actually saw per device and, on the stack, what several devices on the runner's loopback through the published port look like. `DB_POOL_SIZE`/`DB_MAX_OVERFLOW` (core/config.py, default 20 and 20 by owner decision 2026-11-28, passed through compose, `tests/test_db_pool_settings.py` reads the real module-level engine's pool) and `RATE_LIMIT_API_PER_MINUTE` can be overridden per dispatch; such a run is labelled NON-DEFAULT. The model stub's delays are settable (`STUB_*_DELAY_S`, defaults unchanged for the journeys). `model=ollama` is reported NOT_RUN (not built). The stack target has not run in CI from this sandbox (no docker daemon here); the local target was run end to end, and its first reading (SQLite, recorded in `docs/CAPACITY.md`) is that **the DB pool binds first, as a cliff**: with the shipped 5 + 5, 8 sessions are fine and 10 browsers wait the pool's full 30-second timeout, because a lesson turn holds its request's connection for the whole streamed reply while opening further short sessions (usage, audit); 20 + 20 passed 10 browsers and 32 API clients, so 20 + 20 is now the shipped default (owner decision 2026-11-28). `tests/test_capacity_report.py` and `tests/test_capacity_workflow.py` pin the arithmetic, the fail-closed rules, the workflow shape, the change filter, and the invocations (the instrumented API booted for real, the relay's source address, the shared child steps); each guard was verified by breaking it.

**Teacher invites without a mail key (`routers/educator_passkeys.py`, `services/educator_invites.py`'s `issue_invitation_for_admin`, owner decision 2026-11-08):** with mail configured (`email_service.email_configured()`), `POST /auth/educator-passkey/invite` emails the one-time link and never returns it, unchanged. With no mail configured it no longer 503s: it commits the same ticket (token and mailbox stored as SHA-256 digests only, single-use, ten minutes) and returns the link once in the 202 (`delivery: "shown_to_admin"`, `enrollment_url`, `expires_in_minutes`) to the same elevated passkey admin the route already requires, and `ClassroomSetup.tsx` shows it with a copy button in component state only. The link is never logged, stored in plaintext, put in the audit row (`AuditEvent.EDUCATOR_INVITED`, detail `educator=<uuid> delivery=shown_to_admin|email`) or returned by any other route; the commit happens before the link is returned, so a concurrent duplicate's loser gets the usual 422 and no link. Lost-passkey recovery (`POST /auth/educator-passkey/recovery/{educator_id}`, "Replace a lost passkey" on the same page) follows the same rules, unchanged `{"sent": true}` when mail is configured, audited as `AuditEvent.EDUCATOR_RECOVERY_ISSUED`; concurrent recoveries each get their own committed ticket, as each would get its own email. The qualification run configures its sink, so it exercises the email path. `tests/test_educator_invite_without_mail.py` and `tests/test_educator_recovery_without_mail.py` drive both over real HTTP with real WebAuthn "none" attestations; `ClassroomSetup.invite.test.tsx` covers the screen. See `docs/SECURITY.md`'s Closed gaps.

**Pre-release repair loop (`scripts/release_repair/`, `docs/release/REPAIR_LOOP.md`), built but NOT yet operational.** It repairs a release candidate, then qualifies it. It never merges, deploys or approves.

- **No model and no secret in CI.** Triage, reproduce, repair and review are Claude Code sessions under the owner's account, run by a coordinator session.
- **Every decision is deterministic.** `controller.py` is a state machine over an append-only SQLite event log (`state_store.py`). Its snapshots travel as artifacts with a verified digest chain. A missing, corrupt, expired or ambiguous snapshot is BLOCKED, never a fresh start.
- **A model's `AgentResult` is stored as a claim and is never evidence.** Only trusted CI facts move a task, bound to the candidate SHA, controller revision, policy revision and run.
- **What the controller enforces:**
  - a 2-attempt budget;
  - leases with a generation and an expiry;
  - existing-test changes wait for the owner, and four kinds are always named;
  - protected paths wait for the owner;
  - integration supersedes tasks on the old base;
  - blockers keep separate reason codes;
  - missing evidence stays NOT_RUN.
- **The WebKit reload crash is the first active task.** It is deduplicated by check and crash frame, never suppressed. Only an `owner_approval_ref` can suppress repair.
- **Six loop definitions and four owner rulings (2026-11-16)** are enforced in the controller and listed in `docs/release/REPAIR_LOOP.md`:
  - a reproduce result blocked SOLELY because the environment is unavailable (`blocked_code: environment_unavailable`) waits in non-terminal `AWAITING_DIAGNOSIS` for a `diagnosis` event, which only the `record` job builds (`diagnosis.py`) from a named `webkit-reload-diagnosis.yml` run bound to the task's SHA and #848's pins (Node `v24.22.2`, Playwright 1.56.0 as the control, 1.63.0 as the comparison). A control that did not crash is `diagnosis_control_did_not_reproduce`; a crash only on the control adds `not_reproducible_in_trusted_environment` beside the original reason; never a pass or waiver;
  - `resolved_outside_loop` (owner only) closes a failure fixed outside the loop, such as #841, only when git shows the fix is in the current candidate and every current result for its checks passes;
  - `independent_review` is PASS only on a recorded review (assignment, diff digest, findings), NOT_REQUIRED (reported by that name, not blocking) when no repair reached integration, NOT_RUN otherwise;
  - a new test that passes on the base is an invalid verification that costs no attempt, and the second one blocks the task;
  - package evidence is recorded per artifact, and a missing checksum is NOT_RUN, never inferred from the Actions archive digest.
- **The record job's intake refuses trusted facts from `event_json`.** `intake.py screen` replaces a coordinator-submitted `diagnosis`, `verification` or `results` event, or an `ancestry` field, with a refused event recorded in the log.
- **Trust boundary in `release-repair.yml`.** `resolve` and `record` run only code at the run's own `main` SHA. `candidate` alone runs candidate code, with `contents: read` and no state access. Snapshots dated before `record` started are refused.
- **The `main` guard detects a push, it does not prevent one.** `release-repair-audit.yml` checks every commit's provenance. This is open as `docs/DECISIONS.md` entry 41, awaiting the owner's written confirmation. The `demo-watchdog` and event-driven-merge holds are untouched.
- **Tests:** `homeschool-api/tests/test_release_repair_*.py`. Each guard was verified by breaking it (32 breaks, plus 35 for the 2026-11-16 definitions in `test_release_repair_loop_definitions.py`). Their demonstrations are controller tests; the live agent-to-CI handoff, a live diagnosis record and a live integration are post-merge demonstrations.

**Parent-entered assessment interoperability (DIBELS 8 + classical evidence):** `services/assessment_interop.py` validates strictly bounded educator-supplied evidence with three frameworks: DIBELS 8, classical academic observations, and other externally reported measures. No DIBELS test items, proprietary norms, administration protocols, model-calculated benchmarks, grade normalization, or inference about the child is generated or stored. `core/database.py` adds `EducatorAssessmentEvidence`, with T3 student-key encryption and `student_deletion.py` crypto-shred coverage. Parent-only `routers/diagnostic.py` CRUD calls serve `homeschool-tutor/src/components/EducatorAssessments.tsx`, embedded independently alongside the existing Diagnostic mastery cards in Progress. English and Spanish use matching `assessmentStudio` labels. External evidence is not ingested into diagnostic mastery, model prompts, or child-facing scores. `tests/test_assessment_interop.py` pins validation, ciphertext, isolation, real API invocation and authorization. See `docs/ASSESSMENT_INTEROPERABILITY.md` for exact limits and official DIBELS conditions.

**Map practice for K-2 (`services/map_practice.py`, `routers/map_practice.py`, `components/MapPractice.tsx`, `components/MapScene.tsx`, `components/routine/RoutineShell.tsx`, `docs/MAP_PRACTICE.md`):** early map reading in a Watch, Together, Your turn routine, with the three grades kept distinct (K: position words, a map as a picture from above, following a path; 1: symbols and a key, four directions, placing a thing; 2: compass rose routes, lettered and numbered grid squares, land and water). A lesson is a pure function of (level, skill, seed): the server builds every map from ten fixed symbols and computes every answer, and no model draws a map or judges an answer. Nothing about a lesson is stored. The lesson id is an HMAC over level, skill, seed and day bound to one learner (valid today and yesterday, UTC), and the server rebuilds the task to check an answer. The level comes from the SAVED grade, never the request. Together sends hints (`guide_cells`, a labeled compass) and records nothing; Your turn sends none, allows two tries, and writes ONE work-ledger row (`subject_area="map_skills"`) per question answered correctly, never a mastery estimate and never a math skill. Answers are a tapped square, one of the task's own choices, or spoken words matched only against those choices (en/es), so no free text is accepted or kept, and no prompt or symbol names a real place. Bede opens it with `invite_map_practice` (empty input schema; the card is server-composed per locale), allowed by `_map_practice_allowed` only for K-2, in History, Nature Study or Living Books, once a session (found by the card's prefix in history), never in the demo; the gate runs when the prompt note is built AND again at dispatch, and the tool is in `LONG_FORM_TOOLS`. `RoutineShell` is the shared three-step frame with no lesson logic. Not built: voice capture in the practice screen (the route accepts `spoken`), the demo, and grade 2's real continents and oceans, which stay in lessons with the sourced picture catalogue. `tests/test_map_practice.py` and `MapPractice.test.tsx`; the question keys and symbol names in both locales are asserted against the Python module.

**K-2 phonics practice, step 1 of `docs/K2_PRACTICE.md` (`services/k2_practice/`, `routers/k2_practice.py`, `components/K2PhonicsPractice.tsx`, `SessionConfig.practice_offers`):** the same Watch, Together, Your turn pattern as map practice, for phonics. `services/k2_practice/__init__.py` holds the closed `AREAS` of the one `invite_practice` tool, `ENABLED_AREAS` (only `phonics`; every other area is refused at prompt build and dispatch and gets no card), each area's subjects (phonics: Language Arts, Living Books), the card prefix, and an in-memory per-session record of what was offered, since history is per subject. `phonics.py` builds a lesson from (level, domain, seed) out of authored word lists per domain with `models/practice.py` ICONS pictures; the level is the SAVED grade and the domain the first not-secure domain at or after the grade's start (K rhyming, 1 CVC blending, 2 blends and digraphs) in the saved phonics record, never anything in the request. In Your turn, where reading the word is the skill, the payload carries neither the word nor the letters' sounds. `_practice_allowed` (`services/ai_service.py`) runs when the `<practice>` note is built AND at dispatch: built area, not the demo, `practice_offers == "todays_subjects"` (the default, decision 40(a); "approved_only" never lets Bede choose), K-2, the area's subject AND in today's routine, not under `MIN_SECONDS_FOR_LONG_FORM_TASK`, once per area per session. "The parent's plan comes first" is a sentence in the note, not a gate. The routes (`GET /k2-practice/{student}/phonics/lesson`, `POST .../lessons/{id}/answers`) mirror map practice: HMAC lesson id bound to the learner and day, `require_learner_access` and consent on both, spoken answers counted only when they match exactly one choice, each question recorded once. Decision 40(b): right first try is a ledger row (unaided) plus a phonics observation at `QUIZ_EVIDENCE_WEIGHT` (0.5); second try, with a hint at 0.25; answer shown, nothing. `diagnostic/phonics.process_evidence` gained `weight` like literacy's, and `skip_calibration_boost`, which only the practice route passes (owner ruling 2026-11-16), so a practice answer moves the estimate by its weight alone and, from a fresh record, no single one can make a domain secure. The parent sees each offer as the card in the conversation; no new table. The tutor turn takes `practice_offers` from the SAVED config for a child or parent (`routers/k2_practice.saved_practice_offers`, failing closed to "off"), never the tablet's copy, and the routes serve only "todays_subjects". A round speaks in Bede's own voice (owner direction 2026-11-18: every feature uses Bede's voice, with no other voice as a default): `SocraticChat`'s `speakInBedesVoice` hands it `useTextToSpeech`'s `speak`, each line replacing the last, so the round's fixed lines (never the child's answers) reach the configured speech provider. `utils/onDeviceSpeech.ts` was removed, and `bedesVoiceOnly.test.ts` fails if any shipped file in either app outside `useTextToSpeech` speaks through the browser directly or requests `/tutor/speak` itself, or if any speaking screen in `SocraticChat` (Map Practice, Sound Time, Number Time, and any added later, Practice Coach included should it ever speak) is handed anything but `ttsEnabled ? speakInBedesVoice : undefined`; each screen also stops speaking when closed. With narration off the client asks for a lesson without audio and the server drops audio-only items (sight words), never changing level or domain. Bede's chat voice skips the end-of-turn reading when the turn opened a round. The tutor reads the saved setting only on foundations-stage turns. Owner rulings 2026-11-16 (product defaults): practice does not advance `evidence_count` (`count_toward_calibration=False`), so Bede's check-ins keep the full early boost and the summary stays calibrating; and one recorded round per area per sign-in (`routers/k2_practice._rounds`, keyed on a digest of the token's claims, in memory), at most `MAX_RECORDED_ANSWERS` (3), later rounds `practice_only` and writing nothing, which Progress states for a K-2 child whose practice is not off. A round is claimed by its first RECORDED answer, never by serving a lesson, so opening and leaving, a lost response and "Try again", or a no-sound lesson leaves it unused; the check and the claim run with no await between them, so two lessons answered at once record one round. Practice ledger rows carry `source="practice_round"` (`activity.ACTIVITY_SOURCES`), and the phonics summary's `practice_answers` counts them, so `MasteryOverview`'s calibrating line reads "0 lesson check-ins so far, plus N practice answers" instead of implying nothing was recorded. Negative evidence for a shown answer is decision 40(h), open. A spoken answer to a question whose spoken instruction contains the answer (sight words) is an echo and counts as nothing (`speech_echoes_answer`), and a turn remembers areas it already offered, so an older client with no session id cannot get two cards in one turn. The card and the screen share one name, Sound Time / Hora de los Sonidos. The screen's targets are rem (56/64 px at default text), verified by class contract; the real 200% browser check is step 6. `tests/test_k2_phonics.py`, `tests/test_k2_phonics_invitation.py` (every limit through the real prompt builder and the real dispatch loop), `K2PhonicsPractice.test.tsx`, `SocraticChat.k2Practice.test.tsx`, `ParentSetup.practiceOffers.test.tsx`.

**K-2 practical math, step 3 of `docs/K2_PRACTICE.md` (`services/k2_practice/practical_math.py`, `routers/k2_practice.py`'s `/math/` routes, `components/K2MathPractice.tsx`, `components/MathPieces.tsx`):** counters, a ten-frame and number bonds, built before step 2 (handwriting) because that waits on decision 40(c). `ENABLED_AREAS` is now `{"phonics", "math"}`, math belongs to Mathematics only, and its card is "Number Time" / "Hora de los Números" with prefix 🔢, which the chat also uses to reopen the right round from a stored card. Five topics, each one existing K-2 skill and no new id: count (`cc.count_objects_20`), compare (`cc.compare_quantities`), add (`oa.add_within_20`), subtract (`oa.subtract_within_20`), bond (`cc.number_bonds`); `oa.fact_fluency_20` is deliberately not recorded (an untimed round says nothing about recall speed). Level from the saved grade, topic from the saved math record, never the request. Every answer is worked out twice, by the math pack's `evaluate` on the question's arithmetic and by `diagrams.answer` counting the picture, and `_checked` refuses a question where they disagree. The three new pictures are a sibling closed vocabulary, `models/practice.py`'s `PieceDiagram`/`PIECE_DIAGRAM_KINDS`, deliberately NOT in `Diagram`/`DIAGRAM_KINDS`: `Diagram` is what a quiz reader may emit and `Diagram.tsx` is mirrored byte for byte by the demo, so adding them there would be a demo change. A building question's answer is how many counters are on the frame (every count the frame holds is an offered choice); counters move by drag, by tapping a box, or by two large buttons, so dragging is never the only way (`MathPieces.test.tsx` reaches every count with taps alone). `match_spoken` has its own en/es table for numbers, quantities and clock times, where a longer phrase absorbs a shorter one inside it ("ten thirty" is 10:30, "diez y seis" 16), and the phonics echo rule. In-screen voice answering is not built (the route accepts `spoken`). A building question records `cc.count_objects_20` only, whatever topic framed it (owner ruling 2026-11-16, `practical_math.recorded_skill`; the frame does the arithmetic for anyone who counts), and a picked answer records the topic's skill. Records follow phonics exactly: `services/diagnostic.process_evidence` gained keyword-only `skip_calibration_boost`/`count_toward_calibration`, passed only by `_record_math` (`confidence` 0.5 first try, 0.25 second, nothing when shown, ledger `source="practice_round"`, ledger only with `RETAIN_MASTERY_PROFILES` off); `record_skill_evidence` and `count_quiz` call it unchanged, pinned by `test_process_evidence_without_the_flags_behaves_exactly_as_before` and `test_a_marked_quiz_still_counts_with_the_boost_and_advances_the_count`. The two areas share the router's lesson-id signing (each area signs with its own key, so a phonics id is a forgery to the math route), the per-sign-in round (keyed per area, so Sound Time and Number Time are counted apart) and the answer settling (`_settle`); `routers/diagnostic.get_math_summary` adds `practice_answers`, and Progress carries a Number Time note beside Sound Time's. Speech is in Bede's own voice, as phonics, in the app and the demo (`speakNumberTime`). A ten-frame that cannot fit five boxes across turns on its side (two across, five down, filled down each column) by a rem container query on its wrapper (`FRAME_CONTAINER`, `BUILD_FRAME_GRID`, `PICTURE_FRAME_GRID`), never a viewport breakpoint, since rem follows the in-app text size; squeezed columns had made boxes overlap. Measured in real Chromium at 375 and 820 px, 100-200% text (docs/K2_PRACTICE.md §5.3). In Your turn a picture's accessible name never states the quantity asked for (`frameQuiet`, `rowQuiet`), and a Together take-away frame outlines the counters to remove (`data-remove`). `tests/test_k2_math.py`, `tests/test_k2_math_invitation.py`, `K2MathPractice.test.tsx`, `MathPieces.test.tsx`, `SocraticChat.k2Practice.test.tsx`.

**Essay Studio, grades 6-12 (`services/essay_studio.py`, `routers/essay_studio.py`, `core/database.py`'s `EssayDraft`, `components/EssayStudio.tsx`, `docs/ESSAY_STUDIO.md`, register entry 48):** a lesson activity where a student writes an essay with Bede coaching beside the draft, built on classical writing practice. Opened like Sound Time: `invite_essay_studio` (prompt and an optional exercise; the card is server-composed, prefix 📝, "Essay Studio" / "Estudio de Ensayo") is allowed by `_essay_studio_allowed` only outside the demo, for grades 6-12, in Language Arts or Living Books when that subject is in today's plan, with at least `MIN_SECONDS_FOR_LONG_FORM_TASK` left, once a session (card prefix plus `k2_practice.mark_offered(..., "essay_studio")`); the gate runs at prompt build and dispatch, an exercise not offered at the student's stage is dropped, and the tool is in `LONG_FORM_TOOLS`. The card shows **Continue writing** for an unfinished draft, else **Start an essay**; no menu or header control. Exercises are three progymnasmata, `narrative`, `refutation`, `thesis`; logic stage gets the first two, rhetoric all three, and where rhetoric begins is the per-student `SessionConfig.essay_rhetoric_from_grade` (6-12, None means 9). The student sees three steps (Get ready, Write, Check it) over the stored stages task, model, position, opposing view (refutation and thesis only), plan, draft, examine, revise, reflect, moved freely and resumed where left; the question shows once. No model passages are bundled: the model step is the student's own assigned book. **Authorship is enforced by `clean_coaching`**: one closed-list criterion (the five composition dimensions reused by name, plus `position`, `opposing_view`, `audience`, audience only at examine and revise, the argument two never for narrative), one note of at most 240 characters and one question ending in "?", and anything quoting words not in the student's own fields (double, single or angle quotes) or offering wording without quotes (`hands_over_wording`: an instruction before a colon, "something like", a question proposing what a part should say, en/es; a pattern list, the prompt forbids the rest) is refused (a 503 that leaves the draft untouched); nothing ever writes into the draft except the student's saves. Coaching goes through `ai_service._client` (the routed failover client, so `BEDE_FORCE_ADAPTER=local` stays local on retry), after `check_safeguarding` (a match gets the safeguarding response and `safeguarding_alerts.deliver`, no model call) and `_redact_credentials`; coaching writes nothing to `MasteryProfile` or the work ledger. Starting also needs the subject in the saved plan. One unfinished draft per student (a new start needs `replace: true` after the child confirms, and sets the old one aside as `set_aside`, never deleting it), every save carries the version (409 `version_conflict`, and the database write is one guarded UPDATE of `detail_enc` only), coaching lives in its own `coaching_enc` column so a save and a coaching reply never overwrite each other, 20,000 characters and 1,200 per other field, 12 coaching requests per student a day across drafts and one at a time (409 `coaching_in_progress`), consent required for writes, `require_learner_access` on every route, parent-only list and delete, a child sees only the active draft. Stored encrypted under the student key with AAD bound to the draft id, in `student_deletion.py`'s cascade, the export and inventory row 28; `ESSAY_STUDIO_SAVE_DRAFTS=false` (passed through compose) keeps drafts only in memory for the sign-in (`k2_practice.sign_in_key`, 6 hours) and the studio says so before writing. Copy says "built on classical writing practice" and never "classical" until a classical educator reviews the exercises and prompts (pending). `tests/test_essay_studio.py`, each guard verified by breaking it; frontend tests beside `EssayStudio.tsx`. **Phase 2 (owner brief 2026-11-28, `tests/test_essay_studio_phase2.py`):** grades 3-5 write their own `fable`, `narrative` (story) or `description`, each after reading a model (the fable told back first), only once a parent ticks `SessionConfig.essay_ready_to_write` (the readiness gate; otherwise `status.narration_first`, and narration stays in the ordinary lessons, never an Essay Studio exercise). Placement is one ordered `LADDER` of seven rungs (3-5 fable, story, description; 6-8 narrative, refutation; 9-12 refutation, thesis): the grade sets only the starting rung, a rung is secure when accepted secure on two different days, two accepted not-secure readings step down one rung at a time, stopping at the upper rung of two consecutive secure rungs, and grades 6-12 keep phase 1's offered exercises plus a `suggested` rung. On finishing, `_make_proposal` asks the routed client for a reading (parts with the student's verbatim words, a rating per domain in words only, not_yet/developing/secure, secure, support level), validated by `clean_proposal` and stored PENDING in `essay_proposals`; a parent accepts, edits or rejects it once (`decide_proposal`: one guarded UPDATE claims a still-pending reading and decisions run one at a time per student, so a double click applies once; audited as `essay.proposal_decided` without any writing). Words become 2/3/4.5 (Secure is 4.5 so approved Secure pieces can read secure under the 0.80 cutoff; refinement R2) only inside `es.rating_scores` on the way into the existing update, and the composition vector is not a record of approvals (narration updates it too), so the parent's record is Essay Studio's own Decided list; "a day" is the approver's own time zone (`household_day`, sent by the browser, UTC fallback recorded). Only accepted or edited domain ratings go to the existing `services.diagnostic.composition.process_assessment` (the one permitted contact with the diagnostic package, pinned by a source-scan test; grades 3-5 omit synthesis; one counted essay per student per day; nothing with `RETAIN_MASTERY_PROFILES` off), argument domains to a separate `MasteryProfile` row `subject_area="argument"` via `es.blend_argument` (a mirror of the composition blend, asserted equal); both rulings pending. Support level and rung come only from accepted decisions, the parent's override in `essay_support_settings` always wins, and the student never sees a level. Grades 3-5 coaching is form tier only and forbids supplying a plot, character, setting or idea; sentence-starter patterns are refused. A save starting the writing before the model is read (409 `model_first`) or before the other side (409 `opposing_view_first`) is refused, writing already saved never is, and a refused save changes nothing. Archive and restore are parent actions; Delete is separate and parent-only on the server, confirmed in the screen (a server-side confirm is blocked on an existing phase 1 assertion), and removes the draft's readings; both new tables are in the cascade, the export and inventory rows 29-30. Essay Studio plays no audio. The classical model map and its departures, and a constructed (not human-scored) reference set with `services/essay_reference.py`'s consistency check, are in `docs/ESSAY_STUDIO.md`.

**Canonical DIBELS / assessment model (`core/pilot_assessment_models.py`, `services/assessment_lifecycle.py`, `services/canonical_assessment.py`, `routers/pilot_assessments.py`):** the UUID-keyed record a pilot campus keeps per learner, deliberately NOT the generic G2 evidence table. Separate records for the administration, per-measure scores (with `administration_status` `scored`/`not_administered_by_rule`/`not_administered_other`/`invalid` — a skipped measure has no score, never 0, and never enters growth), item responses, a hash-chained lifecycle ledger (the current state is its head, so a finalized row never changes), evidence (a pointer to the finalized snapshot's SHA-256), Bede's proposal (never an approval), the teacher's hash-chained decision, a recorded plan (`delivery_state` `NOT_REQUESTED`) and teacher-confirmed progress-monitoring dates. The lifecycle (`DRAFT` .. `PROGRESS_MONITORING_SCHEDULED` plus `INTERRUPTED`/`INVALID_ADMINISTRATION`/`VOIDED_BY_TEACHER`/`SUPERSEDED_WITH_AUDIT_LINK`) is one pure function tested over the whole state x action product; interrupted/invalid records cannot finalize without a written teacher resolution, and a finalized record is corrected only by supersede with an audit link. Immutability is also a database property (SQLite and Postgres triggers refuse UPDATE of a finalized administration or any append-only row, and any score/response INSERT under a finalized one; DELETE stays possible for erasure). `administration_purpose` is separate from the campus's configurable `instructional_cycle` (Valor default Q1-Q4 Data Days nine weeks apart, never Fall/Winter/Spring, and no dates invented); only `benchmark` carries an official window, and benchmark needs a recorded per-campus authorization covering the form or the API refuses with 403. `report_source`, `official_benchmark_window` and `vendor_next_assessment_date` are transcribed, never derived from the cycle. Both composite label vocabularies and any printed cut points are stored exactly as printed and validated, never computed or reconciled; vendor guidance is stored as the vendor's and never becomes a proposal. Routes are `/pilot/campuses/{campus_id}/learners/{learner_id}/assessments...` plus the read-only `/data-day?cycle=` packet, all resolved through G1's `_assigned` with the path campus checked against the learner's own campus, every bad/foreign/stale/substituted UUID answering the byte-identical 404, and the grant re-checked immediately before every commit. `services/canonical_assessment_adapter.py` is the documented seam to #604's G2 tables. The campus engagement rubric is deliberately NOT built pending an owner decision on character-adjacent categories. `tests/test_canonical_assessment_api.py` runs every case over real HTTP on SQLite and on Postgres as a non-superuser role (`BEDE_REQUIRE_PG=1` makes an unreachable Postgres a failure). See `docs/CANONICAL_ASSESSMENT_MODEL.md`, which lists every table the deletion lane must cascade.

**Pilot teacher wording and the printed plan (`services/pilot_recommender.py`, `services/canonical_assessment.propose`, `homeschool-tutor/src/utils/printTeacherPlan.ts`, `docs/release/PILOT_CONTENT_INVENTORY.md`):** what a pilot teacher reads and prints is versioned content. `pilot-recommender/2` orders suggested focuses by the reading-skill sequence (`_SKILL_SEQUENCE`), never by measure code, shows measure and band names in full, and names a skill to practise, never the test task. `canonical-review-2026-11-15` never says "continue current instruction" unless every printed label is on track: a flagged composite alone leaves the focus to the teacher, and a record with no printed label gets a proposal that suggests no focus (still a proposal, so the teacher can record a decision). Both journeys print the approved plan on its own sheet through `printTeacherPlan` (the official form used to print the whole screen); the print button exists only after approval. A wording change moves the `POLICY_VERSION` and the inventory's content revision together. The inventory records an automated review only; an educator's read-through is listed there as owed. `docs/release/PILOT_V1_RELEASE_DECISION.md` is the release packet (status HOLD). `tests/test_canonical_proposal_wording.py`, `tests/test_valor_pilot_g2_journey.py`, `printTeacherPlan.test.ts`.

**Pilot learner deletion (`services/pilot_learner_deletion.py`):** removes one pilot learner's ACTIVE application records by campus UUID + learner UUID, never by display name, in one transaction: lock the `pilot_learners` row `FOR UPDATE`, sign out every grant holder (`credential_version += 1`), delete by `(campus_id, learner_id)` from every `LEARNER_SCOPED_TABLES` table, then `pilot_roster_grants`, then `pilot_learners` last, plus any household-shaped row under the learner's institutional storage subject (`pilot:<campus>:<learner>`) in every `student_name` table except `student_keys`; then re-count by learner UUID ALONE (stricter than the delete key, so a misattributed row blocks the commit) and roll everything back on any leftover. `evict_learner(scope)` runs only after the commit, then one audit tombstone whose detail is exactly `pilot_learner_deleted campus=<uuid> learner=<uuid> rows=<n> tables=<n>` -- UUIDs and counts, never a name, score, label, evidence text or note. Campus calendar and benchmark authorization are kept. `routers/pilot_assessments._recheck` holds the learner row `FOR SHARE` until the teacher's write commits, so a write in flight is either deleted with everything else or waits and then gets the uniform 404 -- without it a write could commit an orphan row past a deletion. `routers/pilot_campuses.approve_roster_grant` takes the same `FOR SHARE` lock for the same reason, so a grant can never commit for a learner a concurrent deletion removed. **Not** secure deletion, permanent erasure or backup destruction: these tables are under the deployment DATA_KEY, so backups, WAL and dead tuples may still hold encrypted historical copies until a human-approved retention policy exists; the `student_keys` row is deliberately retained because per-learner key destruction is a human-only decision. Service only on this base: the owner route in #609 is the intended caller (receipt via `before_commit`), and the whole-metadata guard in `tests/test_pilot_learner_deletion.py` fails until any new `pilot_*` table with a `learner_id` joins the cascade. That suite runs over real HTTP on SQLite and on Postgres as a non-superuser role (`BEDE_DELETE_PG_URL`, `BEDE_REQUIRE_PG=1`), including both lock orders, and each guard was verified by breaking it.

**Stage 2 adaptive teaching evidence trail — suggestion, not an efficacy verdict:** `core/database.py` adds `AdaptiveInstructionTrace`, an encrypted student-key-scoped, hash-deduplicated record with immutable policy/reason/skill/source-work IDs and `status="recommended_in_prompt"`. `services/adaptive_evidence.py` records it from the *actual* `stream_tutor_response()` prompt-building path, where it belongs, and reads a bounded parent history through `GET /diagnostic/{student_name}/adaptive-learning` with `require_parent`. The read may link later completed work (timestamp + same skill) but labels it temporal evidence, never verified delivery of a teaching move or proof of causal improvement. This is a data trail for subsequent independent evaluations, not an evaluator. Repeat turns from the same evidence do not generate duplicate records. Student deletion and key shredding cover the new table, while the public demo has no such history. See `tests/test_adaptive_evidence.py` and `docs/ADAPTIVE_LEARNING_INTELLIGENCE.md`.

**Adaptive learning intelligence — real math-turn instructional controller:** `services/adaptive_learning.py` reads up to 48 of the current student's encrypted `SkillActivityLog` entries without storing a second copy of the child's words or answers. `select_instruction()` uses the ordered help/independence pattern to choose one bounded Socratic move (different concrete representation after repeated help, smaller step, fading a hint, brief retrieval after a long gap, explanation or transfer after independent work), tagged with the policy version and source ledger row IDs. `stream_tutor_response()` loads this evidence before assembling the dynamic subject prompt and passes `render_instruction()`'s controlled guidance into `_build_subject_prompt()` on REAL math sessions only. No parent-defined lesson/unit is ever displaced, and the child's actual reply always wins. No mastery claim, new child-data table, model training, provider change, or causal teaching-effect claim is produced. Read failures simply omit the note rather than interrupting a lesson. `tests/test_adaptive_learning.py` verifies the policy cases, encrypted student-scoped read, changing behavior after new work, parent precedence, and the real stream invocation. Full limits and the independent competitive-efficacy bar are in `docs/ADAPTIVE_LEARNING_INTELLIGENCE.md`.

Three deliberate refusals, each pinned by `tests/diagnostic/test_activity_ledger.py`: **`incorrect` writes no row** (a missed attempt isn't completed work, and logging it would make this a record of failures — the mastery engine already captures struggle); **`summarize()` emits no average, level, percentage, or score**, only counts and dates, because each of those collapses a work record back into a judgment of the person; and **`pod_activity()` emits no ranking** — no per-student total, no ordering by any measure (students sort by NAME so the order can't shift when the amounts do), and a student with no work in a skill is simply absent from its roster rather than listed at zero beside a sibling's count. `assistance` (unaided/with_a_hint/with_help) is factual, describing how the work went rather than how able the child is.

This is what makes a pod workable as a self-managed team without ranking children: "who has done this work" is ordinary for a team to know and is how one member comes to help another; "who is better at this" is not built. `GET /diagnostic/{student}/activity` and `GET /diagnostic/pod/activity` are both `require_parent` and never surfaced to a child — a child who can see they are behind a sibling has been ranked whatever the UI calls it. Note `/diagnostic/pod/activity` is declared BEFORE `/diagnostic/{student_name}/activity` because FastAPI matches in declaration order and the parameterized path would otherwise swallow it as `student_name="pod"`.

**Reading & spelling for grades 3-8 — `services/diagnostic/literacy.py`:** literacy measurement previously stopped at the end of 2nd grade. `phonics.py` covers K-2 decoding (gated to `GradeStage.foundations`), `composition.py` measures writing from narration rubrics, and between them there was **nothing for reading in grades 3-8 and no spelling anywhere in the codebase at any grade** — a 5th grader could work with Bede for a year and produce zero evidence about how they read. New `subject_area="literacy"` on the same `MasteryProfile` table, following `phonics.py`'s architecture (self-contained module, simple calibrated blend, not the full CDM/IRT/KST pipeline) rather than the math engine. Ten `DOMAINS` structured on the Simple View of Reading / Scarborough's Reading Rope — word recognition (`decoding_multisyllable`, `spelling_patterns`, `morphology`, `spelling_homophones`, `fluency`) then language comprehension (`vocabulary`, `literal_comprehension`, `inference`, `text_structure`, `author_craft`) — and, like phonics, **`next_steps` walks `DOMAINS` in developmental order rather than sorting by probability**, because a child still decoding is not helped by being pointed at author's craft however low that number is. Wiring: `record_literacy_evidence` (a fourth silent tool), `_record_literacy_evidence` and `_literacy_checkin_note` both gated to `language_arts`/`living_books` × `core_mastery`/`independent` — the stage gate matters because a K-2 session must fall through to `phonics.py`, never to this engine, and `tests/diagnostic/test_literacy.py` asserts the two domain sets don't overlap. Registered in `routers/diagnostic.py`'s `_SUMMARY_BUILDERS`. The check-in is deliberately **observational, not probing**: reading evidence is already lying around in an ordinary lesson, and the prompt forbids inventing an exercise to generate it. Spelling gets three of ten domains on purpose — English is opaque (`sign` → `signature`) in a way a transparent orthography like Finnish is not, so an English curriculum needs *more* explicit word study, not less.

**Classical-language companion mode** — `_classical_language_companion_note` (`services/ai_service.py`, gated to `_CLASSICAL_LANGUAGE_SUBJECTS` and to `curriculum_resources` being non-empty) tells Bede that when a family runs their own Latin or Greek course, THEY own the sequence: the child's own lesson material outranks the weekly catalog term, their course's terminology wins over Bede's, Bede never presents its term as "the lesson", and it defers rather than pre-empting what their course will cover later. `_curriculum_resources_note` already asked Bede to align terminology, but it lives in the STATIC block and is deliberately generic across math/writing/phonics publishers — it says nothing about who owns a *sequence*, which is the thing that actually competes with a real syllabus. Keyed off `curriculum_resources` being set at all rather than pattern-matching publisher names, since a name list would be wrong the moment a family typed something unexpected and the guidance is safe either way. Parent fields are `_sanitize_parent_field`'d, asserted by test.

**Year plans teach what the skill map measures** — raising the map (above) without raising `data/catalog/yearN.json`'s `mathematics` plan would have produced a diagnostic probing for material the prompt never introduces, which reads to a parent as their child failing at things Bede never taught. All eight plans now match the expanded scope, with grade 7 stated as "pre-algebra completed, Algebra I begun", grade 8 as a full Algebra I year explicitly framed against prep-school rather than conventional expectations, and grade 5 named as the last year of pure arithmetic. `tests/diagnostic/test_prep_school_scope.py` pins ~27 (year, competency) pairs so the two can't drift apart again.

**Progress page shows Reading & Spelling for grades 3-8** — `Progress.tsx` gains a `literacySummary` card gated on `activeStudentIsBeyondFoundations`, the exact complement of the existing `activeStudentIsFoundations` gate that shows phonics only to K-2. The two never both render, mirroring the backend handoff (phonics owns K-2 decoding, `services/diagnostic/literacy.py` owns 3-8), so no student ever sees two competing reading pictures and neither card is shown where it could never have data.

**Math skill map targets preparatory-school scope (42 → 95 skills):** `services/diagnostic/skill_map.py` originally tracked a conventional public-school K-8 scope, topping out at two-step equations and a first look at linear functions — but a prep-school 8th grader normally *finishes Algebra I*. The top band now carries multi-step/literal/both-sides equations, inequalities, systems, exponent laws, radicals, scientific notation, irrationals, polynomial arithmetic, factoring, quadratics by factoring, slope and slope-intercept form, the Pythagorean theorem, transformations/similarity/surface area, and scatter plots with a line of best fit; 3-5 gains the arithmetic pre-algebra assumes is finished (order of operations, factors/primes, all four decimal operations, dividing fractions); K-2 gains Singapore-style number sense (number bonds, skip counting, equal groups). **Strictly additive** — no existing id, label, band, or prerequisite changed, because `MasteryProfile` stores `encrypt_json({skill_id: probability})` and those ids are the only link to a family's history, with no migration path for an encrypted blob. `tests/diagnostic/test_prep_school_scope.py` pins all 42 original ids plus the structural invariants (no cycles, no dangling prerequisites, no prerequisite in a higher band than its dependent, a probe for every skill). `mastery.ensure_complete()` is what makes growing the map safe at all: every consumer iterates the VECTOR rather than the map, so a vector stored before the extension wouldn't crash — the new skills would just be permanently invisible for the longest-standing families. Both load paths in `services/diagnostic/__init__.py` now backfill against the current map (band-aware on the write path; neutral 0.5 on the render path, which has no grade available since `MasteryProfile` stores no band and there's no `ALTER TABLE` path). See `docs/diagnostic/DIAGNOSTIC_ENGINE_DESIGN.md`.

**Phase 5 tuning — the engine measured against ground truth:** `services/diagnostic/mastery.py`'s `TUNED_PARAMS` and `tests/diagnostic/test_convergence.py`. Phase 1's acceptance test feeds all-correct evidence up a prerequisite chain, which proves the vector moves in the right DIRECTION but structurally cannot catch a wrong verdict — every answer in it is correct. `test_convergence.py` generates students with a known, prerequisite-closed knowledge state, samples answers from the DINA response model, and scores the engine's own verdicts against the truth it started from. Two things came out of it. **First, a defect that blocked the tuning itself:** `bayesian_update` never passed `params` to `cdm.update_attribute_posteriors`, so the slip/guess values Phase 5 exists to tune were unreachable from the path that used them. **Second, the finding:** accuracy was not uniform across children and the bias ran backwards — a student who truly knew 15% of the map drew a false-secure verdict (told "secure" on a skill they don't have — the error that sends a family PAST a gap) on 9.3% of skills, versus 0.8% for a student who knew 85%. Structural, not a bug: `guess` is P(correct | not mastered), so understating it mis-credits lucky answers, and a struggling child produces far more not-mastered attempts to mis-credit. `guess` 0.20 → **0.25** roughly halves it at every level (9.3%→4.9%, 3.0%→1.7%, 0.8%→0.5%) for ~10 points of coverage; 0.25 is the knee, and raising the "secure" cutoff instead was measured and rejected (twice the coverage cost, and WORSE overall accuracy under a messy world). `CALIBRATION_THRESHOLD` was swept 1→20, moved accuracy 0.3pp, and was left at 5 — the `[to verify final N]` flag is now a measured decision rather than an open question. The test file states its own limits plainly: it simulates from the same model the engine assumes (one case deliberately breaks that), and it measures the ESTIMATOR, not whether real tutoring actually produces the evidence volumes assumed — that is unit 5.1, which needs a live stack and is recorded as blocked in `docs/diagnostic/DIAGNOSTIC_BUILD_PROGRESS.md` rather than quietly skipped.

**Mastery estimates that don't outlive the session (`RETAIN_MASTERY_PROFILES`):** answers "can Bede assess rigorously without keeping a psychometric claim about a child on disk". `core/config.py`'s `retain_mastery_profiles` defaults to `True`, which is today's behaviour byte for byte; setting it `False` runs the identical diagnostic but holds the estimate in `services/diagnostic_session.py` (in-memory, keyed by session, 6h TTL, bounded) instead of `MasteryProfile`, and writes nothing describing the child. **Deployment-wide, not per-child** — a privacy posture should be a property of the installed software rather than a checkbox to remember per student, and one sibling carrying a retained profile while another doesn't is hard to explain and easy to get wrong (D1 in the spec). The position is one this codebase already drew: `MasteryProfile`/`DiagnosticEvidenceLog` hold a *claim about the child*, `SkillActivityLog` holds an *event* — so the work ledger is deliberately **unaffected** by this setting and keeps recording what was actually completed. `_record_skill_evidence` gains a third branch, checked BEFORE the `db` branch so a configured database can never become a silent fallback. The key is the session (`TutorRequest.session_id`, minted in `sessionStore.ts`'s `startSession()`, deliberately not persisted — a reload starts a fresh estimate rather than resurrecting the old one); keying by `student_name` would have quietly recreated the accumulating profile being removed. **The cost is real and stated rather than hidden:** `CALIBRATION_THRESHOLD` is 5 and flagged in-code as untuned, mathematics is a 20-minute block, and evidence is opportunistic — so one sitting lands near the calibration floor and these families see "still getting to know your learner" more often. Same single-process in-memory limitation as `services/streaming_transcription.py`. Reads are wired too, and were the loose end the first cut left: `live_vector()` feeds the session estimate into `_diagnostic_context` so Bede's questioning adapts *within* the sitting (without it, evidence accumulated in memory and nothing ever read it back, defeating the whole reason for accumulating across a session), and `generate_session_summary` reports a **Math Skills Today** section from the session snapshot before calling `discard()` — the summary is the one moment the estimate is delivered, and the last moment it's needed. The Progress page's mastery cards are deliberately empty on this setting: a parent opening Progress later isn't in the child's session and has no way to reach an in-memory estimate, which the spec now states rather than implying. **Reachable from the installer, not only from `.env`:** `scripts/setup_wizard/wizard.py` asks the question directly ("Should Bede remember what your child has mastered between sessions?", default yes) and writes `RETAIN_MASTERY_PROFILES=false` ONLY when a parent actively picks no — so silence, a "yes", and the code default all agree, and an ordinary install's `.env` never restates a default back at itself. A privacy posture reachable only by hand-editing a file is not actually offered to the families this wizard exists for. `tests/diagnostic/test_ephemeral_diagnostic.py`'s first 11 cases all assert **refusals** (empty tables against a real DB), since the failure mode is silent persistence rather than a visible error; verified to fail 8 of those 11 when the branch is bypassed. Four further cases cover the read paths, including that reading the live estimate does not consume it. Still open: D3, whether an estimate deserves its own key scope separate from `StudentKey` so it can be crypto-shredded without taking the family's whole record with it. See `docs/diagnostic/EPHEMERAL_DIAGNOSTIC_SPEC.md`.

**Mastery cycle — a cadence between the session summary and the term:** `term_mastery_topics` is scored across a whole term (9-12 weeks), and `Progress.tsx`'s `statusFor` took the best level EVER recorded for a topic with no time window at all — an assessment from ten weeks ago counted exactly as much as one from yesterday. That read structurally cannot answer "did this move lately", which is the question a parent has between term reports, and which the learner's guarantee (written in 30 days) actually depends on. `SessionConfig.travel_mode` / `mastery_cycle_days` (`models/schemas.py`, mirrored in `types/index.ts`; no migration needed — `StudentConfig.config_enc` is an encrypted JSON blob) plus `utils/masteryCycle.ts`'s `readCycle()` add that window. **It bounds the LOOKING, never the child's work** — a sprint commits that scope is finished by a date, which pointed at a child is a deadline on a person and contradicts `_WORK_SCORING_NOTE`'s standing rule never to hurry, time, or mention pace to a child. Deliberately a **rolling** window rather than a numbered cycle with a start date: no boundary to hit, nothing resets, nothing rolls over, and no velocity can be computed across cycles (the same refusal `summarize()` already makes about averaging an ordinal scale). Three outcomes, and the third is load-bearing: `moved` (real evidence of advance), `held` (worked, no visible movement — normal, and deliberately earns no chip, since marking it would read as a flag), and `no_evidence` — **a finding about the PLAN, not the child**, surfaced at the core-area level as "check it is scheduled often enough" rather than beside the child's topic like a score. Same discipline as `WorkLedger`'s "a blank must not look like a low mark". `now` stays an all-time high-water mark that the window can never lower — a child who demonstrated mastery in week two has demonstrated it. Default 28 **actual** (calendar) days; `travel_mode` is the only control, and is what *unlocks* widening to 3-6 weeks for a family whose weeks away don't fit the usual evidence into 28 days — with it off there is one honest window, so `_validate_term` forces the default back (the same "clean, never reject" shape it already applies to `term_mastery_topics`) and the parent is never asked to pick a number. Parent-only; a child never sees a cycle. See `tests/test_mastery_cycle.py` and `utils/masteryCycle.test.ts`.

**Stated intent vs. capacity (mastery-based outcomes):** `session_cap_minutes` is WALL-CLOCK time and includes `gradeTimer.ts`'s mandatory 10-minute break each hour; a subject list is INSTRUCTION time. Nothing reconciled the two, and they had silently diverged — `COMPANION_MODES`' `full_plan` preset scheduled `DEFAULT_SUBJECTS`' **185 minutes** of subjects into a hardcoded **120-minute** cap, which holds only 110, so ~75 minutes of every default day were structurally unreachable and the only symptom was the timer hard-stopping mid-subject. `studyMinutesWithinCap()`/`capForStudyMinutes()` (`utils/gradeTimer.ts`, exact inverses of each other) make the arithmetic explicit, and **every preset's `sessionCapMinutes` is now derived from its own subject list** rather than typed in, so the two can't drift again: book_companion 65→75, guided 100→110, full_plan **185→215**. `blankStudent()`'s cap is derived the same way; `formFromConfig`'s `?? 120` fallback and `models/schemas.py`'s `session_cap_minutes` default are deliberately left alone so an existing saved config keeps whatever the parent chose. `ParentSetup.tsx` renders `totalMin / availableStudyMin` together and warns (with the exact cap needed) when subjects exceed capacity — the mismatch used to be invisible. `src/utils/sessionCapacity.test.ts` pins the inverse relationship, the 185/215 figures, and that every preset fits its derived cap. Note the 4-hour structural ceiling (`MAX_SESSION_CAP_MINUTES`) means the full plan PLUS all three electives (220 min) genuinely cannot fit one sitting — asserted as a known fact rather than left to surprise a family.

**Suggested (not mandatory) 20-minute breaks for K-3:** `getSuggestedBreak(phase, isYounger)` (`utils/gradeTimer.ts`) — a younger child's attention is shorter but not uniformly so, and stopping a settled six-year-old dead at 20 minutes wastes the best stretch of their morning, so the 20-minute rhythm is OFFERED rather than imposed. Returns `{mark, key}` at the 20- and 40-minute marks **of each 60-minute study block**, `null` otherwise. Derived from the session's own `PhaseInfo`, so it can never disagree with the mandatory rhythm it sits inside: null during any mandatory break, null once concluded, null for grades 4-8 (the 60/10 cycle already IS their pacing), and structurally incapable of a third mark (`floor(3599/1200) = 2`). **Nothing here can shorten, skip, delay, or extend past the mandatory hourly break** — `tests/…/sessionCapacity.test.ts` asserts each of those. `TutorSession.tsx` renders it as a dismissible *banner* (not the full-screen overlay a mandatory break gets, which still has no dismiss button): "Yes, let's pause" → a voluntary full-screen break the child ends themselves, no countdown; "No thanks, keep going" → dismissed until the next mark. Both `dismissedBreakKey`/`acceptedBreakKey` store the suggestion's own **key** rather than a bare boolean, which makes them self-clearing — a voluntary break cannot outlive its mark, survive a mandatory break, or leak into the next hour, and so needs no cleanup effect (which matters because every hook in that component must be declared before the `sessionConfig` guard). `isPaused = isOnBreak || voluntaryBreakActive` is what drives `SocraticChat`'s `breakActive` and the 5-minute break-inactivity logout, so a voluntary break is still a real break in every safety sense. **The demo runs this too, and the parity is asserted rather than intended.** `demo/src/gradeTimer.ts` had none of it, so a visitor evaluating Bede on a K-2 grade saw a session that never offered a short break while a real family's child was offered one twice an hour — the demo looking worse than the product it sells, the same drift `demo/src/endpointing.ts` was written to end. `demo/src/gradeTimer.test.ts` imports **both** copies and asserts `getSuggestedBreak` returns identical results at every minute of a study block (plus the safety properties: nothing during a mandatory break or once concluded, no third mark, one stable key per mark), the same technique `endpointing.test.ts` and `readingPresentation.test.ts` already use. `ParentControls.tsx` — the demo's gear-menu stand-in for the parent-only settings — carries `frequentBreakOffers` alongside session length and the appearance lock, so `frequent_break_offers` is reachable there as it is in `ParentSetup.tsx`.

**Learning sprint length (`SessionConfig.sprint_minutes`, `utils/gradeTimer.ts`):** an optional per-learner setting, 20, 30 or 60 minutes (`SPRINT_MINUTES_OPTIONS` in `models/schemas.py` and `gradeTimer.ts`, asserted equal by `sprintLength.test.ts`), chosen in `ParentSetup.tsx` under the break checkbox. Unset is today's behaviour exactly. When set, `getSuggestedBreak`'s optional fourth argument makes the dismissible pause offer come at the end of each sprint for any grade (20: at 20 and 40 minutes; 30: at 30; 60: none, the sprint runs to the required break). It cannot change the mandatory hourly break, and it never reaches a prompt (`tests/test_sprint_minutes.py` scans `ai_service.py`), so Bede cannot mention the clock. Any other stored value is cleaned to unset, never rejected. The demo's `gradeTimer.ts` and `ParentControls.tsx` do not have it yet (needs sign-off); the parity test still passes because an unset sprint gives identical results.

**Mathematics is in every `COMPANION_MODES` preset**, deliberately: it's foundational, and it's the only subject carrying the full `services/diagnostic/` engine, so a family on `book_companion`/`guided` previously got no mastery signal at all — which made "mastery-based outcome" untrue for exactly the families most likely to need it. Still removable by hand; just never omitted by a preset.

**Frontend tests DO run** — `npm test` (`vitest run`), 1,191 passing in `homeschool-tutor/` and 696 in `demo/` (counted 2026-11-28). Earlier text in this file claiming "no test runner configured" was stale, and the counts before these were stale too (405/195, then 584/317) — they are stated here because the number is the only cheap signal that a suite stopped running, which is exactly what the audit split below was written after.

**The frontend dependency audit is its own job, for the reason the backend's already was.** `npm audit` ran as a STEP inside `homeschool-tutor-tests` and `demo-tests`, immediately before `Type-check` and `Run tests`, so a failing audit left both **skipped** — and what fails an audit is an advisory a stranger published, not a change a contributor made. On 2026-10-04 GHSA-vfj7-8cjw-p6xm (`braces`) did exactly that, hiding 574 + 317 frontend tests behind a finding unrelated to the pull request under review. This is `tests/test_dependency_audit_job.py`'s fix (2026-10-01, backend, twice in one day) applied to the frontend, and `tests/test_frontend_audit_job.py` is deliberately its mirror. The gate is not weakened: it still fails the workflow, and a red audit still means upgrade or record why it is unreachable — never delete the step (`frontend-tests.yml`'s header on #296, where deleting an audit gate took this repo from one blocked PR to zero vulnerability visibility).

**`scripts/npm_audit_gate.py` exists because the escape hatch was named but never built for npm.** Both audit workflows' comments have always said to "record why it is unreachable in `.github/audit-allowlist.json`", and that file was built for `pip-audit`'s `--ignore-vuln` flags only. `npm audit` has no such flag, so for the npm half the only ways out of a red gate were an upgrade or deleting the step. The gate runs `npm audit --json`, filters by **advisory id rather than package name** (npm reports a vulnerable package's dependents as findings of their own — one `braces` advisory surfaces as five entries — and a package-name allowlist would hide every future `tailwindcss` advisory, which nobody decided), fails **closed** on a missing `npm`, unparseable JSON or a malformed entry, and prints an allowlisted advisory that no longer appears so a stale exemption is deleted rather than accumulating. The one entry today is `braces`: the advisory range is `<=3.0.3` and 3.0.3 **is** the latest release, so npm's own remedy is `tailwindcss@4` — a major migration that moves configuration into CSS and would take both `tailwind.config.js` files, ~930 ramp-referencing classes and `src/palette.test.ts` (which parses those configs) with it. It reaches this repo only at build and dev time, through Tailwind's content globbing and chokidar's file watching, over patterns we author ourselves; it is in neither shipped bundle.

**Real Parent Setup.** `ParentSetup.tsx`'s optional "session context" panel (`StudentForm.faith_tradition`, alongside `current_unit`/`faith_emphasis`/`lesson_focus`) gains a **Church Tradition** field, shown only once that student has `scripture` or `saints` enabled — a family not using either faith module never sees it, and enabling one already narrows which module the label refines the framing for. Saved/loaded through `handleSavePod`/`formFromConfig` exactly like the sibling context fields; sanitized the same way every other free-text parent field is, at prompt-build time (`_faith_tradition_note` above), not at save time.

**Bible translation preference.** `SessionConfig.bible_translation` (`models/schemas.py`) is a second, narrower optional field in the same panel — not "what does this family believe" but "what wording should Bede's own quoting/paraphrasing of Scripture match." `BIBLE_TRANSLATIONS` (also `models/schemas.py`, mirrored in `homeschool-tutor/src/types/index.ts` — same duplication convention as `VALID_GRADES`/`DEMO_GRADES`) deliberately spans both Protestant editions (KJV, NKJV, ESV, NIV, NASB, NLT, CSB) and Catholic editions (RSV-CE, NABRE, NRSV-CE, Douay-Rheims), same reasoning as `scripture` existing alongside `saints` rather than assuming one tradition's preferred text. `_bible_translation_note` (`services/ai_service.py`, wired into `_build_subject_prompt` for the three subjects `_faith_tradition_note` covers — `Subject.scripture`/`Subject.saints`/`Subject.morning_time` — plus every subject in `_CLASSICAL_LANGUAGE_SUBJECTS` (`Subject.latin`/`Subject.greek`), see the two sections above) is guidance only, never a verbatim quote catalog the way `services/prayer_catalog.py`'s daily prayer rotation is — Bede still quotes/paraphrases from its own knowledge, just oriented toward the stated translation's wording. `ParentSetup.tsx` renders it as a `<select>` (not free text, unlike `faith_tradition`) gated on `scripture`/`saints`/`morning_time`/`latin`/`greek` — a wider gate than `faith_tradition`'s, since `morning_time` is in the default subject list and already includes daily Bible reading for every family, not just those with an explicit faith module enabled.

**Public-domain vs. copyrighted translations — closing a real accuracy/licensing gap.** `PUBLIC_DOMAIN_BIBLE_TRANSLATIONS` (`models/schemas.py`, `{"KJV", "Douay-Rheims"}`) splits `BIBLE_TRANSLATIONS` into two groups `_bible_translation_note` treats differently, added on an explicit instruction not to let Bede present unverified wording as fact. KJV and Douay-Rheims are genuinely public domain, so Bede may favor their exact wording as freely as its own knowledge allows. Every other option (NKJV, ESV, NIV, NASB, NLT, CSB, RSV-CE, NABRE, NRSV-CE) is a modern, actively copyrighted translation owned by its own publisher (Crossway, Biblica, the Lockman Foundation, Tyndale, Holman, the USCCB for NABRE, and so on).

A follow-up research pass looked up each publisher's own actual stated permission-to-quote policy — `data/bible_translations/copyright_permissions.json` (see `docs/CONTENT_CONTRIBUTING.md`'s own entry for the sourcing standard), fed by `services/catalog_service.py`'s `get_bible_translation_permission()` — rather than assuming a blanket restriction. The real numbers are generous: 500 to 1,000 verses (or, for NABRE, 5,000 words, the unit the USCCB itself states) without formal permission from any of the nine publishers, far beyond anything a single tutoring turn would ever approach. So licensing was never really the binding constraint here. `_bible_translation_note` now says so explicitly, citing the family's translation's real, sourced limit — but the constraint that actually governs Bede's behavior is **accuracy**: Bede has no verified, licensed copy of any of these nine translations to check its own memory against, so it cannot guarantee its "recollection" of a specific translation's exact wording is correct, independent of how much that publisher's license would otherwise permit. The note tells Bede to paraphrase by default, keep any direct quotation to a verse or two it's genuinely confident about, always cite book/chapter/verse so the family can check the exact text themselves, and never present uncertain wording as though it were that translation's precise text — the constitution's "never fabricate certainty" rule applied specifically to a text Bede cannot verify, the same failure mode as inventing a fact or a source. An explicit closing line keeps this from being misread as license to thin out the lesson itself: Bede still narrates Scripture's real people and events fully and keeps asking real Socratic questions — Charlotte Mason/Mater Amabilis narrative teaching and this app's Socratic method (`docs/SOCRATIC_METHOD.md`) are untouched; only literal verbatim wording needs the extra care. `ParentSetup.tsx`'s hint text under the translation picker states the public-domain/copyrighted distinction plainly to the parent rather than leaving it implicit. Covered by `tests/test_bible_translation_note.py` and `tests/test_catalog_data_integrity.py`.

**Curriculum resources the family already uses.** `SessionConfig.curriculum_resources` (`models/schemas.py`) is a third, general-purpose field in the same panel — a list of up to 6 curriculum publisher/resource names (`_validate_curriculum_resources` trims, drops empties, dedupes case-insensitively, and caps at 6, the same "clean, never reject" shape `_validate_term` already applies to `term_mastery_topics`). Unlike `faith_tradition`/`bible_translation`, this isn't scoped to the faith subjects — `CURRICULUM_RESOURCE_SUGGESTIONS` (also `models/schemas.py`, mirrored in `homeschool-tutor/src/types/index.ts`) spans Latin/classical method (Memoria Press, Classical Academic Press, Well-Trained Mind Press), writing (Institute for Excellence in Writing), math (RightStart Mathematics), and phonics (Logic of English) — not a closed list; a family's own entry outside it is kept as typed. `_curriculum_resources_note` (`services/ai_service.py`) is wired into the STATIC prompt block (`_build_static_prompt`, like `_companion_mode_note`) rather than the per-subject block, since these resources span different subjects rather than one. Deliberately narrow in what it asks Bede to do: align terminology/approach where it naturally overlaps with a named resource's known general method, but explicitly **never** claim to reproduce that publisher's actual proprietary lesson content — unlike `data/catechism/faith_and_life.json`'s sourced Ignatius Press scope-and-sequence, there is no verified dataset backing these names, so treating them as anything more than a name to align tone with would risk the exact kind of fabricated certainty the constitution's first non-negotiable rule forbids. `ParentSetup.tsx` renders it as a comma-separated free-text input (same editing convention as `term_topics`) with six quick-pick suggestion chips that append themselves into the field — always visible in the session-context panel (not gated to any subject), since these resources aren't specific to the faith modules.

**Character virtues — a family's or school's own character-formation framework.** `SessionConfig.character_virtues` (`models/schemas.py`) sits right beside `curriculum_resources` in the same panel, same "clean, never reject" convention (`_validate_character_virtues` trims, drops empties, dedupes case-insensitively, caps at 12 rather than 6, since a family may list both a school's own named program — commonly six to eight virtues — and a few of their own). `CHARACTER_VIRTUE_SUGGESTIONS` (also `models/schemas.py`, mirrored in `homeschool-tutor/src/types/index.ts`) is Courage, Humility, Wonder, Attentiveness, Honesty, Gratitude, Perseverance, Kindness — not a closed list, and not proprietary to any one program; a family's own entry outside it is kept as typed. `_character_virtues_note` (`services/ai_service.py`) is wired into the STATIC prompt block alongside `_curriculum_resources_note`, since these virtues aren't specific to any one subject. **The governing rule this note exists to protect, and the reason it wasn't simply folded into a diagnostic subject_area like phonics/composition/language_exposure:** this is a framing lens for subject content, not a behavioral evaluation of the child — Bede is told to occasionally connect a lesson to one of the declared virtues in its own Socratic voice when a natural opening comes up, and explicitly never to rate, score, track, or tell a child whether they are or aren't showing one in a given moment. There is no `record_virtue_evidence` tool, and there must never be one — the same standing refusal that keeps a child's spiritual engagement from ever becoming a metric (see "Bede's Constitution" above) applies here to character, deliberately extended by analogy rather than left as an unstated assumption. Also deliberately **not** the same thing as the constitution's own theological virtues (Faith, Hope, Love) and the seven gifts of the Holy Spirit, which govern Bede's own conduct — `_character_virtues_note` says so explicitly, so a family's or school's own list is never presented as equivalent to or drawn from that framework. `ParentSetup.tsx` renders it the same way as `curriculum_resources` — a comma-separated free-text input with quick-pick chips — directly below that field in the session-context panel.

**Demo intake — an optional church-tradition field, mirroring `current_unit`:** the demo's `_demo_session_config` sets `subjects=list(Subject)`, so every visitor sees both `scripture` and `saints` side by side regardless of their own background — unlike a real family, who simply picks the module that fits. `CodeScreen` gains a fourth optional field, "Your family's church tradition?" (`FAITH_STORAGE_KEY`, session-only, same lifetime as the other three intake fields), sent to `POST /auth/demo-code` as `faith_tradition` (`DemoCodeRequest.faith_tradition`), sanitized the same way `current_unit` is, then stored in `core/database.py`'s `DemoCodeFaithNote` — a fourth standalone table, same "no `ALTER TABLE`" reasoning as `DemoCodeUnitNote`, with the identical TTL/eviction convention (`core/demo_code_session.py`'s `get_faith_tradition`/`generate_code`/`end_session`, all extended in lockstep with their `current_unit` counterparts). `routers/tutor.py`'s `_demo_session_config()` reads it back onto `SessionConfig.faith_tradition`, reaching `_faith_tradition_note` above exactly like a real family's field in `ParentSetup.tsx` does.

### Frontend (`homeschool-tutor/src/`)

**The app's palette IS agnusdei.ai's palette** — see
**[docs/VISUAL_IDENTITY.md](docs/VISUAL_IDENTITY.md)**. Both
`tailwind.config.js` files re-anchor their existing ramps on the tokens in
`site/assets/site.css` (`navy-*` carries ink/ink-soft, `sage-*` fern,
`gold-*` gilt, `parchment-*` vellum, `madder-*` madder); the ramp NAMES are
unchanged, since ~930 classes across the two apps reference them and only the
hex values needed to move — the same approach used when the original
leaf-green was hue-rotated to olive. `src/palette.test.ts` parses the site CSS
and both configs and fails when they disagree, and additionally pins that
every ramp darkens monotonically (a generic Tailwind lightness curve puts
`600` LIGHTER than `500` for a colour as dark as ink, silently inverting all
~40 `hover:bg-navy-600` call sites — that inversion was produced and caught
during this work) and that the pairs the app actually paints clear their WCAG
floors. `site/assets/site.css` is named in `frontend-tests.yml`'s change
filter (both `on.push.paths` and the PR change filter) for the reason
`test_decision_register.py` documents: without it, a site-only palette edit
computes `relevant=false` and skips the guard written for exactly that change.
Contrast is asserted against the **real ground** each colour is painted on,
never white — this app's page is vellum, and checking against white passed
while `text-gold-600` sat at 3.86:1 on `VisualAidCard`'s own
`bg-parchment-100` panel. The test also scans the surfaces a ramp change
cannot reach and which were each found stale: `public/manifest.json` (whose
`theme_color` **wins over the `<meta>` tag for an installed PWA**),
`tailwind.config.js`'s own `keyframes` (raw `rgba()`, not ramp lookups — the
`ringPulse` ring went on pulsing the old royal blue), and `demo/public/*.html`
(`launch.html` plus both privacy notices, plain static pages one click from
the consent modal). A child's own `CHAT_THEMES`/`BUBBLE_COLORS` choices
(`useChatTheme.ts`) deliberately range beyond the brand; only their defaults
come from these ramps.

**The curriculum grid is one fact in three files, and the binding is
positional (`src/curriculumColors.test.ts`).** `site/assets/site.css`'s
`.curriculum .card:nth-child(N)` rules give each subject its own accent —
`SUBJECTS.length` hues evenly spaced around the wheel at one constant
saturation and lightness (`S=38%`, `L=36%`) — and `types/index.ts`'s
`SubjectInfo.color` mirrors them as hex so a family sees a subject in the same
colour on the marketing site and in the app. That comment already named the CSS
as "the source of truth" and **nothing checked it**, which is the promise this
repository has twice watched go stale. What makes it worth a test rather than a
convention is `nth-child`: the accents are bound by POSITION, so inserting a
card shifts every later subject's hue and desyncs the app mirror with nothing
erroring anywhere — Saints simply starts being painted Scripture's blue. The
guard pins all three lists to the same length and order, each CSS hue to the
app's hex for the subject at that position, the even spacing (so a fifteenth
subject cannot borrow or duplicate a hue — it has to respace all of them, which
is the change the mirror then has to follow), the card title and the CSS comment
against the subject's own label, and **the lede's written-out subject count**,
since "the site said 'Eleven subjects' for three shipped subjects" is a real
defect here and it is one word of prose that nothing about looks wrong. Every
one of the eight was verified by breaking it. `site/index.html` is named in
`frontend-tests.yml`'s change filter (both `on.push.paths` and the `grep -qE`
line, each asserted) for the reason `test_decision_register.py` documents:
without it, adding a subject card computes `relevant=false`, skips the frontend
suites, and never runs the guard written for exactly that change.

**Adding a subject to the site therefore means adding a subject to the
product.** The grid is a 1:1 subject list by construction, so a card with no
`Subject` behind it is a marketing page offering something `ParentSetup.tsx`
does not — the drift the guard exists to refuse, not a copy change to slip past
it.

**The home page's "keeps a real record" claim names every mastery area, and
that is checked against the code (`tests/test_site_mastery_claims.py`).** One
sentence on `site/index.html` tells a prospective family which areas Bede
actually records, and it is prose: an engine ships, the sentence stays as it
was, and nothing errors. It was stale twice over when the guard was written —
`phonics` had been shipping for months and `music_knowledge` had just landed,
and the page named neither. `routers/diagnostic.py`'s `_SUMMARY_BUILDERS` is
the source of truth for WHICH areas exist, since an area in it is one a parent
can actually open; the app's own `mastery.area*` labels in `en.json` are the
source of truth for WHAT EACH IS CALLED. That second half is the one a first
draft of this guard got wrong — it let the page say "composition" and
"phonics" while the Progress page a parent actually opens says "Writing" and
"Reading foundations", which is a marketing claim naming a thing the product
does not call that. The `subject_area` → i18n-key map is hand-written because
it is a real mapping rather than a transformation (`literacy` → `areaLiteracy`
but `language_exposure` → `areaLanguage`). An area with no entry fails, which
is the point — **adding a diagnostic engine makes someone decide, in one line,
what a family is told it measures.** Comparison is case-insensitive (a Title
Case card heading runs lower-case mid-sentence, which is English, not drift).
Both directions are pinned — an engine with no label, and a label outliving its
engine — and `site/index.html` is named in `test.yml`'s change filter with a
test on the `grep -qE` line itself.

**The membership chooser is retired; its guards run against a frozen
fixture.** #662 put a Stripe-linked chooser on the home page, and the owner
then made the public offer inquiry-only (#666, #675): every plan now goes to
`/inquire/` as an email inquiry, and no published page links to the License
Server's storefront or checkout. `tests/test_site_offer.py` and
`demo/src/siteOffer.test.ts` keep checking the chooser's prices, trial
length, seats and checkout routes against `launch.html` and the License
Server, but they read `tests/fixtures/marketing-before-inquiry/`, not the
live page (see that folder's README). The live pages' contract (both inquiry
inboxes, no checkout, no forms) is `scripts/bede-production.test.mjs`. The
checkout route still answers a browser with a page rather than raw JSON when
it cannot start (`checkoutUnavailablePage`), which matters again the day
checkout is relinked. `site/assets/offer.js` is still published but no live
page loads it. Bringing payment back is a product decision to approve
explicitly, then test against the new live markup rather than the fixture.

**The curriculum facts live on the FAQ, inside its collapsible curriculum
section, and each fact is checked against the code
(`tests/test_site_subject_facts.py`).** Every subject card carries a session
length (`SUBJECT_DURATIONS`), its grades (Logic is 3–8 because
`SessionConfig` drops it for K-2, and the test drives that validator rather
than trusting the label), and a "Record" line: tracked toward a mastery
outcome only for the five subjects the guarantee names, and "never scored"
for exactly the two faith subjects, which is the standing refusal to measure
a child's spiritual life stated where a parent reads it. The facts are shown
whenever the "complete family curriculum" section is open, which replaced
the earlier hover-and-toggle reveal. `curriculumColors.test.ts` accepts a
card with extra classes but still counts every card, since each one takes an
`nth-child` colour slot.

**The kindergarten-to-grade-2 practice copy is checked against the code too
(`tests/test_site_k2_practice_claims.py`).** `site/homeschool/index.html`'s
"Sounds, numbers, and maps" section, the FAQ's `#early-years-practice` detail,
the home page's pointer and `site/llms.txt` tell a family what Sound Time,
Number Time and Map Practice are, when Bede offers them and what is kept. The
guard binds each claim to its source: only the built areas are named
(`ENABLED_AREAS`, never handwriting, spelling or copying a sentence), each is
offered in the subjects the code says (`AREA_SUBJECTS`, `_MAP_PRACTICE_SUBJECTS`,
so the copy says "History & Geography", the product's name), the recorded-answer
limit is `MAX_RECORDED_ANSWERS`, and Map Practice reads no parent setting (the
FAQ says it has none, so the guard fails if `_map_practice_allowed` ever reads
`practice_offers`). It also refuses two overreaches: any mention of a spoken
voice (how a round is spoken is still changing, entry 46), any claim that
practice never marks a skill secure (two right first tries can). The grade
range is deliberately not asserted here: the owner ruled on 2026-11-19 that the
product is K-12 (see the separate site copy change), so a guard fixing it at
kindergarten to grade 8 was removed. The new FAQ block is deliberately NOT
a `bede-curriculum-entry`, which `scripts/bede-production.test.mjs` pins at 14
cards and 42 facts. Sound Time, Number Time and Map Practice are in the public
demo for kindergarten, grade 1 and grade 2 visitors, so the copy says exactly
that and that other areas will join the demo as each is finished (entry
40(g)). The guard checks the demo's buttons against the copy, so the copy
changes in the same commit as each demo addition. `site/llms.txt` is
held to the same facts: no page may say an adult can switch Map Practice.

**Music is taught inside Art & Music, not as a subject of its own.** The
`music_knowledge` diagnostic area is a tracked area, not a timetable block:
`Subject.art_music` stays one subject covering picture study and composer
study together, and the site card says so. A standalone `Subject.music` was
considered and not taken — `_TERM_COMPOSERS` holds one name and the catalogue
three movements, so the repertoire cannot yet carry a subject of its own (see
`docs/DECISIONS.md` entry 33), and the curriculum grid's 1:1 binding means a
card would have had to come with one. **That same one-entry list is why the
card must not claim a composer rotation.** A first draft read "one painter and
one composer at a time", which is true of `_TERM_ARTISTS` (five, rotating by
grade and term) and false of `_TERM_COMPOSERS` (one, for every grade and every
term) — an overclaim on the marketing page about the very gap entry 33 is open
on. The card describes the practice instead, which is true of both halves
today and stays true when the repertoire grows.

```
App.tsx              React Router routes + RequireAuth guard + `GlobalAuthInterceptor` (401 → logout; its own file under components/ since it grew a rule worth testing) + ElevationPrompt (403 elevation_required → password/TOTP prompt, retries once — see below)
guards/
  AppShell.tsx       Token validation on mount + inactivity timeout (30 min) — sets ready:true before rendering
pages/
  Login.tsx          Parent password / child PIN tabs; voice-verify phase if voice_required; parent tab shows a "Forgot password?" link into `AccountRecovery.tsx` below (see "Parent account lockout & recovery" above)
  ParentSetup.tsx    Configure up to 10 students per pod with subject/grade/context; each student card opens with a companion_mode preset picker (Book Companion / A Bit More Structure / Full Daily Plan) that pre-fills subjects + session length, still freely editable after. `handleSavePod` captures whether `podStudents` was empty *before* this save — this family's first-ever pod, not just adding another student to an existing one — and when so (and `GET /feedback/enabled` says the deployment has feedback configured), shows `BetaIntakeModal` once before navigating on to `/session`/`/pod`, rather than navigating immediately
  PodDashboard.tsx   Per-student "Open on This Device" + "Copy Link for Tablet" + "Delete all data…" (type-to-confirm modal, calls the cascading DELETE — see docs/DATA_RETENTION.md)
  TutorSession.tsx   Main session view — timer, subject sidebar, chat, break overlay; shows `MeetBede` full-screen in place of the break/summary overlays + `SocraticChat` whenever `showIntro` (child role, not yet seen this device, or reopened via the header's "?" button) is true; root container uses `h-dvh` (dynamic viewport height), not `h-screen`/`100vh` — the fixed unit is routinely taller than what's actually visible on mobile Safari/Chrome whenever the address-bar chrome is showing, which pushed the header into the page's own scroll; `BREAK_INACTIVITY_LOGOUT_MS` (5 min) force-logs-out either role if nothing touches the page while a break overlay is showing — deliberately shorter than `AppShell.tsx`'s own 30-minute general inactivity timeout, which stays generous for active learning (reading/thinking time) since it applies session-wide, not just during a break; the header's `DebugOverlay` toggle (`showDebug`) is deliberately set apart from every real session control next to it (a `border-l` divider, muted gray-300 vs. the header's usual gray-400/navy accents) — a developer/tester tool a family will never need, not something to mix in among the things they actually tap during a lesson (mirrors the demo's own `App.tsx`)
  Progress.tsx       Parent-only: narration history, learner profile (+ behavior-check observation for kinesthetic/reading_writing/visual profiles), math, composition, language exposure, AND (K-2 students only) phonics mastery summaries (`MasterySnapshot`, one subject-agnostic component fed by `GET /diagnostic/{student}/summary?subject_area=mathematics|composition|phonics|language_exposure`), AI usage — non-exhaustive, see the page itself
  Sandbox.tsx        Parent-only "Ask Bede" — a direct-answer chat (`POST /sandbox/chat`, gated on `SANDBOX_PIN`) for testing custom lesson instructions without a real session; nothing here is ever persisted (no sessionStorage, no DB, no audit-logged content — see the file's own docstring). Reuses `useTextToSpeech` exactly as `SocraticChat.tsx` does — speaks the full assembled reply once streaming completes (one plain bubble per turn here, unlike that page's tool-card-interleaved `speechSegments` accumulator, so there's only ever one thing to queue), calls `stopSpeech()` at the top of `handleSend()` so a second question interrupts a still-speaking previous answer instead of overlapping it, and shows the same mute/unmute control in the header. Deliberately no `sessionConfig`/`voice_narration_enabled` persistence — that field belongs to a real student, and this page has none — so the toggle is local component state only, defaulting on (this page exists specifically to preview what a child would actually hear)
components/
  SocraticChat.tsx   Chat UI + SSE stream consumer + Bede opener ([START] sentinel); press-and-hold mic (`useHybridVoiceInput`'s `holdStart`/`holdEnd`) shows a Confirm/Cancel review step before sending rather than sending on release, and calls `stopSpeech()` synchronously on `holdStart` so a child can barge in over Bede's TTS mid-sentence; `DebugOverlay`'s own toggle lives in `TutorSession.tsx`'s header, not here — see that entry below for why; a denied/unavailable microphone (`useHybridVoiceInput`'s `micError`) surfaces as a plain-language chat message rather than the mic button silently doing nothing — an error identical to the message already at the bottom of the chat is suppressed, since a mic that fails one press usually fails the next too and unguarded appends buried the lesson under repeats of the same bubble; the scroll-to-bottom effect reacts to the live voice-input state (`isListening`/`interim`/`isTranscribing`/`pendingVoiceTranscript`), not just new messages, so the child's own live transcript can't render below the fold with nothing bringing it into view. A `Radio`-icon pill (next to the mic) toggles `useVoiceModePreference`'s opt-in continuous "Voice on" mode — off (hold-to-talk) by default for every family. When on, a `useEffect` keyed off `awaitingChildTurn` (itself already gated on `!isStreaming && !isSpeaking && !isListening && !isTranscribing && !breakActive`) calls `start()` automatically once it's genuinely the child's turn, and `onFinal` sends the transcript straight through (via a `sendRef` forward-reference, bypassing the hold-to-talk review step, since hands-free is the whole point) instead of holding it for Confirm/Cancel. Restart is driven entirely by that state transition, never a bare timer — the specific difference from an earlier, since-removed "voice mode" that auto-restarted on an interval and bred recurring audio bugs (see `useHybridVoiceInput.ts`'s own comment on why press-and-hold replaced it); `MIN_MS_BETWEEN_AUTO_STARTS` (800ms) is defense-in-depth against a rapid-restart loop regardless. `MAX_CONSECUTIVE_VOICE_FAILURES` (3) — or a single `'permission-denied'` — falls back to hold-to-talk automatically with a chat message (`chat.voiceModeFallbackMessage`) rather than continuing to auto-restart into the same failure — see `docs/VOICE_SETUP.md`'s continuous-mode section. This `start()` call site never calls a corresponding `release()` — a known, documented gap since server-side streaming transcription replaced native SpeechRecognition (see `useHybridVoiceInput.ts`'s own KNOWN GAP comment): a continuous-mode turn now runs for the full `HOLD_SAFETY_TIMEOUT_MS` (120s) before auto-finishing rather than ending snappily when the child stops talking.
  MeetBede.tsx       One-time, skippable "Meet Bede" introduction (mic/pencil/breaks/safety, condensed from docs/CHILD_GUIDE.md) shown before a child's first-ever session on a device — see `useMeetBede.ts`. Demo is deliberately excluded: its sessions are short `demo_code` previews with no persistent per-student identity to gate "has this child seen it" against.
  BetaIntakeModal.tsx  One-time, skippable "what are you hoping Bede helps with" prompt shown from `ParentSetup.tsx` right after a family's first-ever pod save — parent-facing only, before a child is ever involved. Submits via the same `POST /feedback` pipeline as `FeedbackModal.tsx` below (`homeschool-api/routers/feedback.py`), tagged with the `onboarding` category so it reads distinctly in the operator's inbox rather than as ordinary in-use feedback (see `services/email_service.py`'s `_feedback_prefix`). Unlike `FeedbackModal.tsx`, this one IS localized (`betaIntake.*` in both locale files) — a brand-new user-facing form has no excuse to break a Spanish family's immersion the same turn this session's other fixes addressed exactly that.
  BetaSurveyModal.tsx  The in-app leg of the beta survey (`docs/BETA_SURVEY.md`) — five questions, shown from `Progress.tsx` once that student has >= `MIN_ASSESSMENTS_BEFORE_SURVEY` (3) recorded narration assessments, gated on `GET /feedback/enabled`, and on `useBetaSurvey.ts`'s per-device state. Posts through the same `POST /feedback` pipeline under a new `beta_survey` category shared with the two hosted survey pages on the marketing site, so all three channels' answers pool into one place in the operator's inbox rather than three that have to be merged by hand; which channel a response came from is carried in the message body's own leading tag line instead. The answer VALUES it submits are the exact strings `site/survey/index.html`'s own radios carry — `BetaSurveyModal.test.tsx` reads that page and asserts it, since a reworded option here would still submit and would simply stop matching anything, invisibly. Localized like `BetaIntakeModal.tsx`, but the question labels and answer values it POSTS are always English regardless of locale: they are data for one inbox, not text for a reader, and translating them would split every question into one bucket per locale. Deliberately asks nothing about the child — a survey is not an exception to the standing never-score-a-child rule, it would just be the same metric collected by hand, and a test scans the rendered text in both locales for exactly that.
  FeedbackModal.tsx  Anytime, in-session "Share feedback with the team" button (header, gated on `GET /feedback/enabled`) — category (cx/ux/content_quality/other) + optional rating + free text + optional reply-to email, routed to `FEEDBACK_EMAIL` via Resend and never persisted server-side beyond that one outbound send (`homeschool-api/routers/feedback.py`, `services/email_service.py`). Not currently localized (plain English strings) — a pre-existing gap, unlike `BetaIntakeModal.tsx` above.
  DebugOverlay.tsx   Fixed-position, screenshot-able voice-flow debug panel (monospace, green-on-black) fed by `hooks/debugBus.ts`'s pub/sub ring buffer; Clear/Close controls
  ParentMfaVerification.tsx  Login-time second-factor completion (security key tap or TOTP code) shown when `POST /auth/login` returns `mfa_required` — full-screen, replaces `Login.tsx`'s form entirely rather than an inline step.
  ElevationPrompt.tsx  Frontend half of P8 (`core/elevation.py`, `docs/ARCHITECTURE_PRINCIPLES.md`) — mounted once at the app root next to `GlobalAuthInterceptor`, same technique: wraps `window.fetch` and catches the 403 `{elevation_required: true}` shape `core/deps.py`'s `require_elevated_parent` returns for an unelevated management-plane call (the audit log, licensing, the AI provider, any auth/recovery factor change, permanent student deletion). Shows a password (+ TOTP, if `GET /mfa/status` reports it enrolled) modal, calls `POST /auth/elevate` itself, and retries the ORIGINAL request exactly once on success — no individual call site needs to know elevation exists, and a cancelled/failed attempt just returns the unmodified 403 to whatever error handling that call site already had. Concurrent elevation-gated calls share one in-flight prompt (`requestElevation()`'s promise) instead of opening a second modal or orphaning the first request. `ELEVATION_ENFORCED` (`core/config.py`) defaults `true` as of this component landing — before it existed, the flag shipped off specifically because turning it on with no frontend would have handed every parent an unexplained error on the first management action.
  ParentSecuritySettings.tsx  Collapsible parent-settings panel (rendered from `ParentSetup.tsx`): security keys, TOTP, account recovery (see "Parent account lockout & recovery" above — needs 2 of 3 factors enrolled to ever be usable), and change-password. The recovery section favors a PIN (listed first) over a recovery code, mutually exclusive — after setting a PIN, a checkbox ("I've written this PIN down somewhere safe") must be checked before the enrollment screen can be dismissed, a gentle-but-real nudge since a memorable secret is exactly the kind that's easy to assume you'll never forget. Change-password calls `logout()` + navigates to `/` immediately on success rather than waiting for the next request's inevitable 401 — the credentials_version bump invalidates the very session making the change too.
  AIProviderSettings.tsx  Collapsible parent-settings card (rendered from `ParentSetup.tsx`, same shape as `LicenseSettings.tsx`) showing which AI adapters are actually usable (`GET /admin/ai-provider`) and letting the parent pick which serves as primary — effective on the very next tutoring turn, no restart (`core/provider_state.py`). Renders nothing only when NO provider is configured; with exactly one, renders a nudge to add a backup instead of the full switcher. Once 3+ are configured, a second list lets the parent also pick which one is the failover (e.g. Claude vs. Mistral) if primary errors (`POST /admin/ai-provider/secondary`). See "Live AI-provider switching" below.
  AgenticLoopInsights.tsx  Collapsible parent/operator-facing card (rendered from `ParentSetup.tsx`, same shape as `AIProviderSettings.tsx`) showing `GET /admin/agentic-loop-stats`: how often the bounded tool_result loop takes more than one model round-trip, its round distribution, added latency, and estimated extra spend, with a window-size control (7/30/90 days). Surfaces the same "this is an approximation, not an exact count" caveat the backend's own docstring carries. See "Agentic loop insights (analytics)" below.
  AccountRecovery.tsx  Login.tsx's "Forgot password?" destination — public, no session required. Fetches which recovery factors are enrolled (`GET /auth/recovery/methods`), collects >=2 (the "something you know" input adapts its label/placeholder to whichever of PIN or code this parent enrolled), verifies, then sets a new password. Reports plainly when recovery isn't set up (fewer than 2 factors enrolled) rather than pretending it might work — but a `rate_limited` stage, distinguished from that by the fetch's HTTP status (see `services/api.ts`'s `fetchRecoveryMethods`), shows a "please wait about a minute" retry screen instead, since a 429 (transient — the parent just tripped login lockout, see core/middleware.py's `auth_recovery` bucket above) is not the same condition as recovery never having been configured. Not currently localized (plain English strings), same disclosed gap as `FeedbackModal.tsx` above — a rare, emergency-only flow, not blocking on a translation pass.
  SessionTimer.tsx   Countdown display; grade-aware (K-3 vs 4-8)
  SubjectNav.tsx     Sidebar subject list with completion tracking
  VoiceVerification.tsx  Child voice passphrase check at session start
  VoiceEnrollment.tsx   Parent-triggered enrollment flow
  ThemePicker.tsx    Chat-header palette: background theme + reader's bubble color (hidden in child sessions when SessionConfig.appearance_locked)
  IconButton.tsx     The toolbar control that says what it is — ON TOUCH. Every icon-only control in `HandwritingCanvas.tsx` carried a `title` and nothing else, and `title` needs HOVER: on the tablet this app actually runs on, the one affordance explaining what any of those buttons did was unreachable. On a phone it was worse — the action buttons hide their text below the `sm` breakpoint, so Undo/Redo/New page/Save/Print went unlabelled too. There were also zero `aria-label`s in either canvas. One `label` string becomes BOTH the accessible name and the tooltip (so the two cannot disagree), revealed on hover (mouse), focus (keyboard), and **for `TOUCH_HINT_MS` after a touch activation** — deliberately not a long-press, which is a gesture a child has to already know and which would compete with drawing here. Showing the label on the tap that already happened means every press quietly names what it just did, so the toolbar is learned by using it rather than from a manual; the tap still performs its action, always. Positioned `fixed` rather than absolute because both toolbar rows are `overflow-x-auto`, and a computed `overflow-x: auto` forces `overflow-y: auto`, which would clip an absolutely-positioned tooltip out of existence. Fixed positioning brings two obligations the first cut met neither of, both worst on a narrow phone — exactly where an icon-only toolbar most needs explaining: the label is **clamped into the viewport** (centring it under a control near the toolbar's end put it off the side of the screen, and `whitespace-nowrap` means it cannot wrap its way back on), and it is **dismissed on scroll/resize** (coordinates captured at reveal time go stale the moment anything moves, and those `overflow-x-auto` rows scroll — the listener is capture-phase, since a scroll inside an element does not bubble to window). Both are pinned by tests verified to fail when the clamping is removed. **`textual` is the prop to understand before touching this**: `aria-label` OVERRIDES an element's text content in the accessible-name calculation, so applying it unconditionally renamed every button that already had a good visible name ("New page" began announcing as "Start a new page") and broke WCAG's label-in-name expectation — caught by the existing canvas tests. Set `textual` and the visible text stays the name. The inverse is the sharper trap and shipped briefly during this work: set `textual` on a control that renders an ICON (or a styled dot, as the brush sizes do) and the button ends up with **no accessible name at all**, worse than the `title` it replaced and invisible without a test since nothing renders differently. `HandwritingCanvas.test.tsx`'s "gives every toolbar control an accessible name" pins it in both copies, and was verified to fail when the regression is reintroduced. Mirrored to `demo/src/IconButton.tsx` (same reasoning as `demo/src/holdGesture.ts`).
  TouchTitles.tsx    A control's `title` tooltip, shown on a TOUCH screen too. Most icon buttons (the chat bar, the header, the K-2 practice screens) explain themselves only with `title`, which a browser shows on hover, and a phone or tablet never hovers. Mounted once in each app (`guards/AppShell.tsx`, `demo/src/main.tsx`): a touch or pen tap on any control with a `title` shows it just below the control for TOUCH_TITLE_MS (1.6s), clamped into the viewport, flipped above when there is no room, dismissed on scroll or resize; a mouse gets nothing extra (the browser's own tooltip already works). The tap still does its job, and the bubble is `aria-hidden` since each control has its own accessible name. IconButton sets no `title`, so the two never show at once. Mirrored in the demo (`demo/src/TouchTitles.test.ts` asserts the copy). `routine/RoutineShell.tsx`'s header goes with it: on a phone the title and the way back share the first row and the steps take the second, and the header reserves `pr-16` so nothing sits under the floating text-size button (TextSizeControl, fixed top-right), which used to cover the last step.
  HandwritingCanvas.tsx  The full-screen drawing/writing surface `invite_handwriting` opens (see that tool's own entry above) — paper style (composition/graph/dots/staff/journal/blank, grade-scaled ruling), paper color, true-to-scale US-Letter print. Three tools: Pen (solid ink, full opacity), Pencil (same palette, tinted 35% toward graphite gray and drawn at `PENCIL_OPACITY` 0.6 so it reads visibly softer/lighter than Pen — not just a differently-named button), and Eraser (paints the current paper color, so recoloring the paper never leaves a stale-colored erased patch — see `toolRenderColor`). Undo/Redo/Clear operate on the full stroke history (`strokesRef`), each storing its own `tool` and raw (untinted) `color` so redraws and the live pointer handlers can never disagree about rendering. **Ink lands exactly under the contact point for every input type** (`canvasPoint`, exported from both copies and used by `getPos()`). It used to lift `pointerType === 'touch'` input 0.35in (`TOUCH_FINGER_CLEARANCE`) so a fingertip would not hide the line, but a capacitive stylus — the rubber-tipped kind — reports `'touch'` too, so its line was drawn above the tip and was reported as broken calibration. The browser cannot tell a finger from such a stylus, so no offset is safe, and the offset was removed from both apps. `HandwritingCanvas.test.tsx` (both copies) drives the real pointer handlers for touch, pen and mouse on a half-size page and asserts the stored point equals the true page spot; it fails when the old offset is reintroduced. `demo/src/HandwritingCanvas.tsx` carries the same three tools and the same `PENCIL_OPACITY`/`pencilTint` rendering (pencil luminance 100.5 vs pen 53.9 for the same picked colour, measured in real Chromium, since jsdom evaluates no canvas drawing). Undo/Redo/**New page** replaced the old unconfirmed Clear: with the page now outliving the component (see `utils/canvasPersistence.ts` below), clearing destroys something that would otherwise have survived the session, so it asks first and offers a save. **Save** is a second client-side-only export alongside Print (an `<a download>` over a blob of the same already-rendered bitmap — no endpoint, nothing leaves the device, so `ExfiltrationGuard` is untouched by it), and it is what makes the 2 MB refusal a fair thing to say to a child rather than a silent loss. The whole component is localized (`canvas.*` in both locale files) as of that change; it was plain English before. **Landscape orientation** is handled by a custom Tailwind `short` screen (`{ raw: '(max-height: 500px)' }`, both `tailwind.config.js` files — see `demo/src/HandwritingCanvas.tsx`'s own copy of the same screen) rather than JS-driven `orientationchange`/`matchMedia` state: rotating a phone to landscape drops available height to ~350-450px, and the three fixed toolbar rows (unchanged in width-based layout) ate a disproportionate share of it, letterboxing the true-to-scale portrait page down to a small centered rectangle with most of a landscape-wide screen sitting empty on both sides — a real reported bug. `short:` classes tighten row/button padding and gaps and collapse the action-row text labels to icon-only (same visual pattern already used below the `sm` width breakpoint — `IconButton`'s tap-reveal tooltip is exactly what makes icon-only legible without a hover-only `title`) without touching any tap target below its existing size, most load-bearingly Done's `min-h-[44px]`, which stays a hard floor in every mode. **The label collapse must use `short:sr-only`, never `short:hidden`.** Undo/Redo/New page/Save/Print are `textual` `IconButton`s — `aria-label` is explicitly `undefined` for them, so their accessible name comes from that visible `<span>`, not an attribute (see `IconButton.tsx`'s own comment). `display:none` (Tailwind's `hidden`) is excluded from the browser's accessible-name computation, so an initial `short:hidden` version of this fix shipped all five buttons with NO accessible name at all in exactly the landscape orientation the fix targets — caught, before merge, via a live-Chromium Playwright `getByRole('button', { name })` check, not by this file's own vitest suite: jsdom performs no CSS/media-query evaluation whatsoever, so this whole class of bug is structurally invisible to a component test and can only be verified in a real browser. `sr-only` visually collapses the label to nothing (so it still costs zero layout height) while staying in the accessible-name computation. If this ever needs to change again, re-verify by hand the same way. Measured live in real Chromium (jsdom performs no layout or CSS media evaluation, so this is unverifiable by a component test): an 850x400 landscape viewport went from a 179x231 (12% of screen) to a 203x263 (16%) drawing area, holding at every real device size checked (iPhone SE/14 landscape, iPad split-view) and reverting to byte-identical layout the instant the viewport is not short.

**The drawing area itself now fills a landscape screen edge-to-edge, via cover-and-scroll rather than shrink-to-fit.** The `short:` toolbar compaction above only reclaimed the toolbar's OWN share of a landscape window's height — the page itself was still letterboxed (shrunk to fit entirely inside whatever height was left, per its own 8.5:11 proportions), so most of a wide landscape screen still sat empty on both sides even after the toolbar was as small as it could get. Real screenshots (not a guess — see the PR that shipped this) showed a landscape phone using only ~15% of its screen. The `paperBox`-fitting effect (above `initCanvas`) now branches on backdrop shape: **landscape-shaped backdrop** (`availW > availH`) fills the FULL height (never just "contain" to whichever dimension is smaller) and lets width extend to match — since an 8.5:11 page is always proportionally narrower than a landscape window, this never overflows width, so it's a pure win with no downside; the backdrop's `overflow-hidden` became `overflow-auto` so the part of the page below the visible strip is one scroll away. **Portrait-shaped backdrop is deliberately left as pure "contain," unchanged** — the same cover math in portrait would require the page to overflow SIDEWAYS instead (an 8.5:11 page is proportionally *wider* than a narrow phone screen, the opposite relationship from landscape), which was measured and rejected as a worse experience than portrait's small existing gap: scrolling left-right to reach a notebook page's side margins is an unusual gesture, versus a modest, non-interactive empty strip below the page today. This asymmetry was confirmed by mockup screenshots of both before choosing — a real, hands-on comparison, not a coin flip. One real implementation snag worth remembering: `paperBox`'s inline `width`/`height` alone was not enough once `overflow-auto` replaced `overflow-hidden` — the paper `<div>` is a flex item of the centering wrapper, and a flex item's default `flex-shrink: 1` silently shrinks it back down to fit the container's own width even when its own JS-computed width is deliberately larger (to be scrolled to, not squeezed into); `flex-shrink-0` on the paper div is what makes the requested width actually render. `getPos()` needed no change — `canvas.getBoundingClientRect()` already reflects the canvas's true on-screen position under scroll, so drawing accuracy holds at any scroll offset, verified live by drawing near the bottom of a scrolled landscape page and confirming ink lands exactly under the pointer. Print/save output is untouched either way (both letterbox and cover paths render to the same fixed 8.5x11 physical resolution) — this only changes what's visible on screen, not what a family gets back from Save or Print. A genuine landscape-paper *option* (an actual 11x8.5 page a family chooses, changing what's saved/printed) remains a separate, larger, out-of-scope feature, same as before.
store/
  sessionStore.ts    Zustand store (persisted to sessionStorage — auth fields only)
services/
  api.ts             fetch wrappers for all REST endpoints; **`streamTutorChat` retries a dropped connection** (up to 6 attempts, waits doubling from 1s to 10s, about 25s in all, `TUTOR_RETRY_DELAYS_MS`/`TUTOR_RETRY_BUDGET_MS`; while `navigator.onLine === false` the next attempt waits for the `online` event inside the same budget, since three attempts 600ms apart gave up within ~2s, shorter than a tunnel or a cellular handoff) — a real 5G trace had the POST reject with `TypeError: Load failed` after 12.9s, the child's own answer discarded, `Load failed` shown where Bede's reply belonged, and the 60-second idle timer sending `[CONTINUE]` as though they had never answered. `useHybridVoiceInput.ts` already drew this conclusion for the request that OPENS a voice stream (`START_STREAM_MAX_ATTEMPTS`, whose comment records that without a retry voice felt "unusable on anything less than a rock-solid connection"); it had never been applied to the turn carrying the child's actual words. Every retry reuses one `turn_id`, so the server records the child's work once (`services/turn_replay.py`). These properties are pinned by `services/tutorRetry.test.ts` and its demo twin, each verified by breaking it: only a transport failure retries, only before a single chunk has reached the caller (a retry after that restarts a sentence under someone reading it), never past an abort, and a silent connection (`StreamStallError` after `TUTOR_SILENCE_MS`, 35s of no bytes at all) IS retried: the server sends a keep-alive every 15s while it works, so total silence means the connection is gone, not that the server is busy. A demo trace showed headers arrive and then nothing for 60s; the old rule (never retry a stall) failed that turn. `tests/test_tutor_stream_keepalive.py` pins the server keep-alive this depends on. **A body that ends without its `done` event throws `StreamTruncatedError`** (`utils/networkFailure.ts`, mirrored in the demo) from `parseSSEStream` instead of ending quietly, so half a reply cannot pass for a whole one: retried like a dropped connection before anything was shown, and after that shown through `readerFacingError` as the translated connection message, never its English text. See `docs/DIAGNOSTICS.md`. `parseSSEStream<T>` is the shared generic line-buffered SSE parser behind `streamTutorChat`/`streamSandboxChat` AND (via `voiceApi.ts`) the voice-streaming endpoints below; `streamTutorChat` logs the `local_date`/`local_time_of_day` it's about to send via `debugBus.logDebug()` — previously untraceable, so a "wrong greeting" or "wrong week's poem" report had no way to show what the client thought "now" was. Also: `changePassword`/`enrollRecoveryCode`/`disableRecoveryCode` (parent-authenticated) and the public `fetchRecoveryMethods`/`recoveryWebauthnOptions`/`verifyRecovery`/`resetPasswordRecovery` (see "Parent account lockout & recovery" above).
  voiceApi.ts        Voice enrollment/verification API calls, plus `startVoiceStream`/`pushVoiceStreamChunk`/`finishVoiceStream`/`streamVoiceEvents` — the client side of server-side streaming transcription (see homeschool-api's `services/streaming_transcription.py` above), consumed by `useHybridVoiceInput.ts` below
hooks/
  useTextToSpeech.ts       Browser TTS for Bede's responses
  useVoiceRecorder.ts      Raw-PCM capture (ScriptProcessorNode tap) for voice enrollment AND the tutor mic's only capture path; recordings capped at 120s (`MAX_RECORDING_MS`/`HOLD_SAFETY_TIMEOUT_MS`); `getUserMedia()` rejection is classified (`onError` callback, `'permission-denied'` vs `'unavailable'`) rather than only logged — see docs/VOICE_SETUP.md's mic-permission troubleshooting section; `snapshotWav()` is a non-destructive mid-recording peek at everything captured so far (doesn't clear the PCM buffer the way `stopRecording()` does) — used by `useHybridVoiceInput.ts`'s periodic chunk-upload loop. Whether a recording is already underway is tracked in a REF set synchronously at the top of `startRecording()`, not the `isRecording` state (which only flips true once the audio graph is live, several hundred ms later) — and `stopRecording()` bumps a generation counter `startRecording()` re-checks after awaiting `getUserMedia()`, so a stream granted after its turn already ended is handed straight back instead of building a live audio graph nobody is tracking. That orphaned graph is what used to leave the OS recording indicator lit over an idle-looking mic button and then, via the already-recording guard, silently reject every subsequent press for the rest of the session — see docs/VOICE_SETUP.md's "the mic button stops doing anything at all" section. `getStream()`'s internal `report` option (default `true`) is what stops a NON-final `getUserMedia()` attempt from being told to the child as though it were the turn's own outcome: `prewarm()` (SocraticChat.tsx's own useEffect, firing the instant it becomes the child's turn — NOT inside any user gesture) always calls with `report: false`, since a prewarm failure is never the last word; `startRecording()`'s own reuse-or-cold FIRST attempt is `report: false` too, for the same reason (a fresh retry still follows); only the truly final retry — nothing left to fall back to — reports normally. Before this, `getStream()` called `onError` unconditionally on every rejection, so a prewarm hiccup and a real press-time failure were indistinguishable to the UI; the file's own comment on `startRecording()`'s fallback branch used to note this was already handled ("the guard in useHybridVoiceInput correctly ignored it"), but that guard was a `mode !== 'native'` check tied to browser-native SpeechRecognition, and it left with that subsystem's removal, silently reopening the gap it used to close — see docs/VOICE_SETUP.md's "a real turn fails silently after a phantom prewarm error" section
  endpointing.ts (utils/)  Pure decision logic for when a continuous-mode turn ends — the KNOWN GAP useHybridVoiceInput.ts documented for so long. Samples the recorder's existing level meter (no second analyser) every SAMPLE_INTERVAL_MS; ends on TRAILING_SILENCE_MS (3000ms) of quiet after MIN_SPEECH_MS (600ms) of speech, or NO_SPEECH_TIMEOUT_MS (12s) if nothing was ever heard. The 3000ms is deliberately FAR longer than a dictation app's 700-1500ms and a test pins it there: narration is recall from memory and mid-narration pauses are the work, not hesitation — cutting a child off mid-sentence is worse than any latency it saves (same standing 'never hurry a child' rule as _WORK_SCORING_NOTE). Opt-in via `endpointOnSilence`; hold-to-talk deliberately never passes it, since there the child's release IS the endpoint. The two reasons take DIFFERENT exits and that is the whole practical difference: `finished-speaking` calls `release()` (deliver the turn), `no-speech` calls `stop()` (discard silently) plus an `onSilentTimeout` callback. Routing no-speech through `release()` looks harmless but yields an empty transcript, which `MIN_HOLD_MS_FOR_NO_SPEECH_FEEDBACK` converts into an "I didn't quite catch that" bubble AND a tick on SocraticChat's voice-mode circuit breaker — telling a child the mic failed when they just hadn't spoken. That cascade pre-existed at the 120s ceiling (six minutes to three strikes); at a 12s timeout it would fire in thirty-six seconds, i.e. shortening the timeout alone would have made an existing annoyance 10x more frequent. `MAX_CONSECUTIVE_SILENT_TURNS` (3, SocraticChat) then stands continuous mode down to hold-to-talk with one plain line, because a cheap endpoint makes an empty room expensive — otherwise the mic re-arms and tears down a streaming session five times a minute forever. Any real transcript resets the count. SILENCE_LEVEL is honestly documented as untuned against real hardware. The 120s HOLD_SAFETY_TIMEOUT_MS ceiling remains underneath as the backstop.
  idleTimeout.ts (utils/)  Pure logic behind AppShell's session-wide inactivity logout. Two fixes, not a shortened window (30 min is UNCHANGED — it covers reading and thinking time, and tightening it is a product decision): (1) `isSessionBusy` makes Bede streaming or speaking, and the mic capturing/transcribing, count as ACTIVITY — previously only mousedown/keydown/touchstart/scroll did, so a child sitting still through a long passage looked identical to an abandoned tab; (2) a warning at IDLE_WARNING_MS (90s) before logout, where before `forceLogout` fired cold and mid-lesson was indistinguishable from a crash. The voice half reaches AppShell (which sits above the router) via a new `voiceActive` flag on sessionStore, published by SocraticChat and cleared on unmount so it can never latch true and disable the logout entirely.
  logoutNotice.ts (utils/)  Why a session ended, told to the person it ended for. Every automated logout in the app did the same two things — `logout()` then `navigate('/')` — and said nothing, which mid-lesson reads as the app having crashed; the idle path's warning (above) is shown to whoever is looking at the screen, and the whole premise of an inactivity timeout is that nobody was. `setLogoutNotice(reason)` / `takeLogoutNotice()`, three reasons (`inactivity`, `break-inactivity`, `session-expired`), rendered by `Login.tsx` as an amber banner above the form — deliberately not the red box below it, which is about the credential they haven't typed yet. **One-shot by construction**: `take` reads and clears in one step, because a notice that survives a second read accuses a session that just started of something that happened to the last one. sessionStorage rather than router state for the same reason — router state lives in the history entry, so a refresh or a back-navigation resurrects it. Storage failures (Safari private browsing, quota, locked-down webview) are swallowed: a missing explanation is a worse login screen, a logout that fails to happen is a security problem. Four writers: AppShell's idle timeout and token-rejected paths, TutorSession's break-inactivity logout, and `GlobalAuthInterceptor`'s 401 — that last one **only when a token was actually live**, since a wrong password at the login screen is a 401 too and lands in the same handler, and without the check the parent would be told their session expired on the first password they ever typed. There is deliberately no `clearLogoutNotice`: no sequence can leave a notice pending across a deliberate sign-out, and an unreachable guard is one nobody can tell has stopped working. Every reason's string is pinned in both locales by test.
  useHybridVoiceInput.ts   Press-and-hold (walkie-talkie) mic. **`prewarm`/`cancelPrewarm` are wrapped here rather than passed straight through from the recorder**, because two correct mechanisms cancelled each other out: the mode-driven effect pins WebKit's audio session to `'playback'` whenever the mic is idle (the fix for Bede's voice switching to the earpiece mid-lesson), and `prewarm()` fires from an effect the moment it becomes the child's turn — exactly then. On iOS/iPadOS 17+ WebKit refuses `getUserMedia()` in that category, so the prewarm was rejected on EVERY turn, on the platform this actually runs on, silently (`report: false`), visible only as `InvalidStateError: AudioSession category is not compatible with audio capture` in a debug trace. Nothing broke — `getStream()` resolves `null` and `startRecording()` falls back to its own press-time call — so the only cost was that prewarming never did anything, which is the "transcript missing its first few words" report it exists to prevent. `prewarm` now enters the recording category synchronously first; `cancelPrewarm` hands it back, guarded on `modeRef.current !== 'recording'` since it also fires on the press path where a live capture is already underway. See docs/VOICE_SETUP.md. Browser-native SpeechRecognition (and `useSpeechRecognition.ts`) was removed entirely — server-side streaming transcription (chunked Whisper over SSE) is now the ONLY path: `useVoiceRecorder.ts` captures raw PCM locally, a `CHUNK_UPLOAD_INTERVAL_MS` (4s, raised from 2.5s — see docs/VOICE_SETUP.md's transcription-delay section) timer uploads a growing snapshot via `pushVoiceStreamChunk`, and a fire-and-forgotten `consumeEvents()` loop (started once per turn) reads `streamVoiceEvents`'s SSE stream, updating `interim` on each `'partial'` and delivering `onFinal` + returning to idle once the stream's own `'final'`+`'done'` arrive — `release()` itself only triggers the final upload + `finishVoiceStream` call, never duplicating that delivery logic. `debugBus.logDebug()` calls at every guard/branch for `DebugOverlay`; surfaces a denied/unavailable microphone as `micError` via the recorder's own `onError`; every path that abandons a turn (`!token`, a start the server refused) calls `recorder.stopRecording()` before returning to idle, so an abandoned turn can never leave the mic capturing; **a spoken answer is never thrown away**: when a streaming step fails on the connection (start after `START_STREAM_MAX_ATTEMPTS`, a chunk, finish, or the events stream erroring, going silent for `VOICE_EVENTS_SILENCE_MS` 10s, or ending without `done`), `failTurn` retires the stream, keeps the mic open if the child is still talking, and at release sends the whole WAV `stopRecording()` returns, once, to the stateless `POST /voice/transcribe` (`transcribeAudio`, one retry on a transport failure, refuses anything over the server's 10MB cap; 120s of 16kHz PCM is ~3.84MB), delivering through the same `onFinal`; a cancel, a refused start, the 60s post-release backstop, and (app only) an educator turn, which is G1-bound to one learner while that endpoint carries no scope, do NOT fall back. See docs/VOICE_SETUP.md's "A failed voice stream sends the whole answer instead"; `MicError`'s `'network'` value (chosen via `isNetworkFailure()` — `fetch()` rejects with a `TypeError` for every transport-level failure) keeps a dropped connection from being reported to a child as a broken microphone; `HOLD_SAFETY_TIMEOUT_MS` (120s) bounds a missed release event, applied unconditionally to every turn (not just an explicit hold) since `start()` now behaves exactly like `startHold()` — see the KNOWN GAP this creates for continuous "Voice on" mode, in this file's own top comment and docs/VOICE_SETUP.md's "server-side streaming transcription" section; `release()` surfaces `MicError`'s `'no-speech-heard'` value when a real (`MIN_HOLD_MS_FOR_NO_SPEECH_FEEDBACK`, 1200ms+) hold's SSE stream ends with an empty final transcript. See docs/VOICE_SETUP.md for the full rewrite rationale and the native-era bug history it replaced.
  useChatTheme.ts          localStorage-backed theme/bubble preference (CHAT_THEMES, BUBBLE_COLORS; instances synced via window event)
  useVoiceModePreference.ts  localStorage-backed hold-to-talk vs. continuous "Voice on" preference (`bede-voice-mode`, per-device not per-student — deliberately doesn't follow the student to another tablet, since hands-free behavior is device-mic-sensitive), same window-event-sync pattern as `useChatTheme.ts`; consumed by `SocraticChat.tsx` — see that entry above and `docs/VOICE_SETUP.md`
  useMeetBede.ts           localStorage-backed, per-student, per-device flag (`hasSeenMeetBede`/`markSeen`) gating `MeetBede`'s one-time appearance; versioned key prefix so future content changes can force re-display
  useBetaSurvey.ts         localStorage-backed, per-DEVICE (not per-student — the survey asks about the family, so per-student would ask one parent the same questions three times) gate on `BetaSurveyModal`'s appearance. Three states rather than a boolean, because "not now" and "answered" must behave differently: a dismissal mid-task defers for `DEFER_DAYS` (14), while submitting or "Don't ask me again" closes permanently. `surveyIsDue()` is exported separately from the hook so the rule is testable without a component. A malformed stored value (localStorage is editable) reads as "never asked" rather than throwing inside render — the safe direction for everything except a parent who has said no, which is why a well-formed `closed` record is the one thing that must survive being read back exactly.
  debugBus.ts              Pub/sub ring-buffer logger (`logDebug`, `subscribeDebug`, `clearDebugEntries`, `MAX_ENTRIES=100`) backing `DebugOverlay`
utils/
  gradeTimer.ts      Session hard stop for every grade (SessionConfig.session_cap_minutes: 2h default, 4h schema-enforced max) + mandatory 10-min break each hour; K-3 additionally paces subjects in 20-min blocks
  breakActivities.ts Off-screen break suggestions (nature / faith / eyes / movement rotation)
  audioSession.ts    Best-effort wrapper around WebKit's `navigator.audioSession` (iOS/iPadOS 17+ only, feature-checked + try/catch elsewhere): `enterRecordingAudioSession()`/`restorePlaybackAudioSession()`, called from `useHybridVoiceInput.ts` — see that hook's own entry above and docs/VOICE_SETUP.md
  canvasPersistence.ts  Keeps `HandwritingCanvas.tsx`'s page alive across a switch back to Bede and no longer. The canvas unmounts every time the child returns to the chat, so before this every stroke died with it, unwarned - the same silent-loss class `utils/logoutNotice.ts` exists to refuse. Three properties carry the design: **sessionStorage, never the server** (a work-in-progress drawing is an artifact, not a claim about the child, so it is not database material by this codebase's own `MasteryProfile` vs. `SkillActivityLog` distinction, and a per-tab store means no retention question for a parent to answer); **a stated budget, enforced** (`CANVAS_BUDGET_BYTES`, 2 MB, roughly 100k stroke points in the flat `[x, y, pressure, ...]` encoding - passing it drops the stored page and REPORTS that, so the child can save it to their device while it is still on screen, rather than finding half a drawing later); and **one page per session per device** (`pruneOtherPages` drops another student's page, so the cap bounds the tab rather than being a per-student allowance that adds up). `parsePage` validates rather than trusts, since a reload-surviving store is editable in devtools and a malformed page must produce a clean sheet, never a crash inside the draw loop. Coordinates are rounded to a tenth of a canvas unit (~1/1000 inch at print scale, measured as under 64/255 of antialiasing difference in a real browser) purely to buy drawing headroom inside the same budget. `demo/src/canvasPersistence.ts` is the demo's own mirrored copy (same reasoning as `demo/src/holdGesture.ts`), keyed by the demo session code rather than a student name. Its stroke shape used to differ (`isEraser`, because that canvas had no pencil); the demo now offers the same three tools the product does, so both modules carry the identical `tool: 'pen' | 'pencil' | 'eraser'` and `CANVAS_STORAGE_VERSION` went 2 → 3 for the changed field, same abandon-not-migrate policy. It used to also carry a `space` field (the CSS-pixel size a page was drawn in) plus a rescale-on-restore step in `HandwritingCanvas.tsx`, because that canvas sized its backing store to whatever the element occupied and a page restored into a differently-shaped window would otherwise land crooked. Both are gone as of the print-resolution follow-up below - `CANVAS_STORAGE_VERSION` bumped 1 → 2 for the dropped field, same abandon-not-migrate policy this module has always used. **Why they're gone**: `demo/src/HandwritingCanvas.tsx` now draws into the same fixed 816x1056-at-96-DPI physical page (`CANVAS_WIDTH`/`CANVAS_HEIGHT`/`PRINT_DPI`) the app's canvas has used since PR #402, letterboxed on screen via a `paperBox`/`wrapperRef`/`ResizeObserver` effect and rescaled through `getPos`'s `canvas.getBoundingClientRect()` math, rather than sizing its backing store to whatever CSS box the flex layout gave it. Before this, the SAME drawing produced a different-resolution PNG depending on how big the visitor's browser window happened to be - a phone-width viewport saved a correspondingly low-resolution keepsake - and print output was similarly window-shape-dependent rather than true-to-scale Letter paper; both are now pinned to the physical page regardless of window size, closing that specific gap raised in review of #403. One further, structural cleanup this unlocked: the two "page not being kept" notice bars had been drawn as an absolute overlay on the paper (a review fix for #403, since the old variable-sized backing store meant a notice appearing on its own would shrink the canvas box out from under an already-rendered bitmap and misalign every new stroke from the stylus) - with the backing store now fixed and pointer mapping always going through the bounding-rect rescale, that failure mode is structurally impossible, so the notices are back to being ordinary flex-column siblings above the paper, matching the app's own layout, and the overlay markup was removed rather than left as unnecessary complexity. The demo's `handleLogout` clears the page alongside `clearChatState`, and every key it writes is named in `site/privacy/index.html`'s storage inventory - that page promises "every piece of browser storage... with no rounding up", so a key added here without a row there makes it publicly wrong, which `demo/src/privacyInventory.test.ts` now fails on rather than leaving to memory (same two-copies-of-one-fact pattern as `homeschool-tutor/src/i18n/docQuotes.test.ts`). Three rules the review of that port turned up, now true of BOTH copies: a refusal and the "start fresh?" question are **separate state**, so answering "Never mind" uncovers the refusal again instead of leaving a child unsaved with an empty bar; the **unmount flush passes `dropStoredOnRefusal: false`** (`SaveOptions`), since that is the one path with no UI left to report a refusal and dropping the last good page there would be a silent, unexplained loss; and a **page with no strokes that has never been written is not written at all**, so "New page clears the stored drawing" stays literally true rather than being followed by an empty page on the way out. The debounce also has a ceiling (`PERSIST_MAX_WAIT_MS`): every stroke restarting it meant a child who never pauses was never saved, and a page never saved is also a page whose budget is never checked, so the warning would have arrived only once it was too late. `handleSaveToDevice` (both copies, `HandwritingCanvas.tsx`) revokes its blob URL after `SAVE_URL_REVOKE_DELAY_MS` (60s), not a bare `setTimeout(...,0)`: Safari/iOS has a documented history of treating an object URL as already gone if it's revoked while the download is still being read from it, and a same-tick timeout doesn't clear that window on a slow mobile connection - a one-off PNG costs nothing to hold a minute longer, and this specific failure mode can't be verified against a real device from this sandbox, which is exactly why the fix errs long rather than clever
  serviceWorker.ts   `retireServiceWorker()` — Bede registers NO service worker. The old one cached pages cache-first under one fixed name (a stale-release risk) and never installed on the Docker deployment anyway, because nginx refused /manifest.json and its install fetched it. This unregisters only a registration running `/sw.js` from this origin (`isBedeWorker`, installing, waiting or active), leaving any other worker on the origin alone, and deletes its `bede-*` caches; `public/sw.js` is now a self-removing worker with no fetch handler for browsers that still have the old one. Neither reloads an open page. nginx serves /manifest.json and /sw.js (uncached) through exact locations with no add_header, so they keep the server's security headers (`tests/test_nginx_manifest_and_worker.py`, which also runs the real nginx). See docs/RELIABILITY.md.
  staleBuild.ts      `isChunkLoadError()` / `reloadOnceForNewRelease()` — a tab left open across an update fails to load the next lazy page (its hashed file is gone). ErrorBoundary.tsx reloads ONCE, and only after `releaseChanged()` confirms the server's uncached `index.html` names a different entry script than this tab's, guarded by a sessionStorage marker for `RELOAD_GUARD_MS` (60s) so a genuinely missing file shows the error screen instead of looping. The confirmation is load-bearing: a browser also cancels the page files it was loading when the page navigates away, Vite reports those as preload failures, and reloading on the failure alone hijacked the navigation underway (caught by the WebKit journeys on #829). `main.tsx`'s `vite:preloadError` handler only logs. A render error is never reloaded; it is logged to debugBus and the (now localized) error screen is shown.
  webkitNavigationGuard.ts  `installWebkitNavigationGuard()` (called from `main.tsx` before React mounts) keeps WebKit 26.0 (Safari/iOS 26.0, Playwright 1.56.0's WebKit; WebKit bug 300402) from crashing a page on its second reload (#861). That engine does not record `history.pushState` in the Navigation API, so after the router moves to `/session` `navigation.currentEntry` still names `/`; one reload empties the entry and the next reload, or any navigation, crashes the page process. The guard wraps `pushState` and, only when the engine itself reports an entry whose URL differs from `location.href`, makes one real `location.replace()` to the same address, which the minimal reproduction (`webkit_nav_repro.cjs` variant H) showed leaves later reloads safe. An empty entry is left alone, since navigating from it crashes too (variant G). Chrome, Firefox and fixed WebKit never relocate. A sessionStorage marker stops a second relocation to the same address within `RELOCATE_GUARD_MS` (10s). On an affected engine each in-app route change costs one page load; typed text survives via chatDraft.ts. The demo carries a byte-identical copy (`demo/src/webkitNavigationGuard.ts`, owner sign-off 2026-11-27), installed the same way in `demo/src/main.tsx`; `demo/src/webkitNavigationGuard.test.ts` fails if the two copies differ, and its marker key has a row on `site/privacy/index.html`. The demo calls no `pushState` today, so there it is preventive.
  chatDraft.ts       Keeps the chat box's unsent text in sessionStorage, keyed by `draftOwnerFor(role, token, student)` (role, an FNV hash of the session token, never the token, and the learner), so a reload, crash or the update reload above does not lose it, while a different sign-in, even for the same learner's name, never finds it. SocraticChat holds the text WITH its owner and switches to the new owner's draft during render when the learner or sign-in changes while mounted, so the previous child's words are never shown or saved under the next. Cleared on send, on logout including a forced one (`sessionStore.logout` calls `clearAllDrafts`), past `MAX_DRAFT_AGE_MS` (6h) or `MAX_DRAFT_CHARS`, or with a non-finite, non-positive or future (`MAX_CLOCK_SKEW_MS`) timestamp; one draft per tab, never the device; validated, never trusted. Disclosed in docs/DATA_RETENTION.md.
  safeRedirect.ts    `safeReturnTo(raw, fallback)` / `isSafeReturnTo(value)` — the ONLY sanctioned way to turn `Login.tsx`'s `?returnTo=` query parameter into a `navigate()` target. Every redirect there fires AFTER `setAuth()`, so an unvalidated value hands a just-authenticated parent or child to an off-site page (see docs/SECURITY.md's Closed gaps). Allowlist, not blocklist: a single in-app absolute path, or the caller's own fallback route. Validates the DECODED string (checking the encoded form and navigating to the decoded one is its own bypass), rejects protocol-relative/backslash/control-character forms, and finishes with a `new URL()` origin check rather than trusting its own string reasoning. Never reintroduce a bare `decodeURIComponent(returnTo)` at a call site. Note the app imports from `react-router`, NOT `react-router-dom` — the shim stops at 7.18.2, inside a later advisory's range, while `react-router` continues to 8.3.0 and is clear
  networkFailure.ts  `isNetworkFailure(err)` / `readerFacingError(err, connectionMessage)` (mirrored to `demo/src/networkFailure.ts`, parity asserted by `demo/src/networkFailure.test.ts`). `fetch()` rejects with a `TypeError` for every transport-level failure and for nothing else — a 404, a 500 and a refused request all resolve and are read from `res.status` — so a `TypeError` means no response arrived at all. That one fact answers two different questions, which is why the predicate is shared rather than duplicated per call site: **what to tell the reader** (Safari's "Load failed" in a chat bubble reads as Bede breaking and names nothing anyone can act on) and **whether retrying is reasonable** (nothing was shown, decided, or half-drawn, so the same request is safe to make again; a 4xx/5xx is a decision the server actually made). Lived privately and byte-identically in both voice hooks until the chat turn needed the same answers.
  holdGesture.ts     `createHoldHandlers({onStart,onEnd}, state)` — pointer wiring for the press-and-hold mic (mirrored to `demo/src/holdGesture.ts`). Uses `setPointerCapture()` so a finger drifting off the button mid-hold does NOT end the recording: `onPointerLeave` was previously wired straight to the send path, so any drift off the (then ~38px) target truncated the turn silently, mid-sentence — the real cause of "the voice button is unreliable" on a tablet. `onPointerLeave` survives only as a fallback for when capture can't be established. Gesture-active is tracked separately from capture-held, because releasing capture can emit a deferred `pointerleave` that would otherwise fire a second send for one gesture. Same technique `HandwritingCanvas.tsx` already used for drawing strokes. Distinct from continuous "Voice on" mode's missing endpointing, which is still open
types/
  index.ts           Subject enum, SessionConfig interface, SUBJECTS array, SUBJECT_MAP
```

### Key Frontend Flows

**Child session URL flow:** Parent copies `/session?student=Emma` to tablet → `RequireAuth` redirects to `/?returnTo=%2Fsession%3Fstudent%3DEmma` → child logs in with PIN → `fetchStudentConfig` loads config → navigate to session. `AppShell` deliberately does NOT redirect unauthenticated users (that's `RequireAuth`'s job — a prior bug where AppShell did this stripped the `returnTo` param).

**Zustand store:** `persist` middleware saves only `{token, role, sessionConfig, podStudents}` to `sessionStorage`. Chat history and streaming state are never persisted. `getApiMessages(displayMessages, subjectStart)` slices the message array to the current subject's history before sending to the API.

**Subject opener:** `openerFiredRef = useRef(new Set<string>())` gates exactly one `[START]` send per subject. `sendOpener` reads live store state via `useSessionStore.getState()` (not the hook closure) to avoid stale-closure issues during streaming.

**Streaming state machine:**
```
startAssistantStream() → adds empty 'streaming-response' placeholder
appendAssistantChunk() → mutates placeholder content
addToolMessage()       → finalizes placeholder text, inserts tool card, reopens placeholder
finalizeAssistantMessage() → promotes placeholder to a real message, sets isStreaming=false
```

### License Server Worker (`license-server/`)

A second, separately-deployed service in this repo (the `scripts/trust_service/` precedent): a Cloudflare Worker + D1 that owns checkout→issuance so a sale never requires the operator's laptop. `docs/LICENSE_SERVER_DESIGN.md` is the design it implements (narrowed to launch scope); `docs/LICENSE_SERVER_SETUP.md` is the runbook. It emits license keys in EXACTLY the wire format `core/licensing.py` already verifies — the format is frozen, not shared by convention. That equality is asserted two ways, both in CI: `homeschool-api/tests/test_license_server_cross_language.py` verifies a Worker-generated signed vector under the UNMODIFIED Python verifier, and `license-server/test/runtime-signing.test.ts` signs INSIDE the real Workers runtime (workerd, via @cloudflare/vitest-pool-workers with the project's own `wrangler.jsonc`) — a Node WebCrypto pass proves nothing about what Cloudflare's runtime accepts. Pieces:

- `src/adapters/` — the payment-adapter seam mirroring `services/adapters/base.py`'s shape: `base.ts` defines the `PaymentAdapter` protocol over a canonical `PaymentEvent` whose vocabulary is Stripe-shaped on purpose (the canonical shape follows the Phase-1 provider, exactly as `base.py` follows Anthropic's); a future Square adapter would TRANSLATE into this shape — issuance logic never changes. `stripe.ts` verifies webhook signatures INSIDE the adapter (`constructEventAsync` + `createSubtleCryptoProvider` — the sync `constructEvent()` throws in the Workers runtime): a wrong or missing signature surfaces as `AdapterVerificationError`, because a wrong one turns the webhook into an unauthenticated "issue me a free license" endpoint (design §8's highest-severity risk).
- `src/license/entitlements.ts` — the price→entitlement mapping: one configured Stripe price ID → `{tier: "core", seats: 6, max_activations: 2}`. Explicit registration (DECISIONS.md entry 28) — a purchase never implicitly mints an entitlement shape the contract lacks, and an unmapped price ID issues NOTHING and logs. Each row also **declares its own `cadence`** (`annual`/`monthly`), and `resolveAnnualEntitlement()` — pure, taking the catalog as an argument, on `services/policy_engine.py`'s precedent — is what `config.ts`'s `familyAnnualEntitlement()` delegates to. **The binding used to be positional** (`configuredEntitlements()[0]`), which agreed with the storefront card and CTA's hardcoded `$2,149/year` only because exactly one row existed; register entry 26 now rules monthly IN, so a second row is a live prospect, and a monthly row at index 0 would have had a visitor press "Subscribe — $2,149/year" while Stripe charged the monthly price and `issue.ts` signed `valid_until` a month out. Nothing throws — the same positional-binding failure as the curriculum grid's `nth-child` accents, with money on it. `cadence` is **required, not optional**, so a new row cannot omit it (that requirement caught all three loose test fixtures the moment it landed); `termDays` stays the arithmetic and `ANNUAL_TERM_DAYS` is asserted to agree with it, two copies of one fact. Ambiguity is **refused rather than resolved** — two annual rows answer null, so the checkout 503s instead of guessing which price a customer pays. `test/license/cadence.test.ts` pins all of it, and the **invocation guard has to be a source scan**: restoring the positional lookup leaves every behavioural assertion green, because the shipped catalog's one row has an unconfigured price id so both implementations answer `null` and are indistinguishable from outside (verified — 12 passed under the reintroduced bug). That scan strips comments first, since both files discuss `configuredEntitlements()[0]` in prose precisely to say it is wrong — the blunt-scan trap this file records for the COPPA guards and the live-header check.
- `src/license/sign.ts` — WebCrypto Ed25519 signing (`crypto.subtle.importKey` "pkcs8" + `sign`); `encode.ts` — canonical JSON (codepoint-sorted keys, compact separators, unpadded base64url) matching `scripts/issue_license.py` byte for byte.
- `src/license/issue.ts` — issuance/renewal/revoke logic over D1. Paid licenses are issued with `valid_until` at paid-term end (server-authoritative; renewals EXTEND it) and a nominal signed `expires` +5 years (a dead-man's-switch floor); revocation flips the row's status, never the signed string.
- `src/routes/webhooks.ts` — `POST /v1/webhooks/stripe`: verify FIRST (bad/missing signature → 400 with ZERO D1 writes), then claim the event idempotently via `webhook_events`' `unique(payment_provider, external_event_id)` — Stripe's at-least-once delivery must not double-issue — then dispatch: `subscription_created` issues + emails, `invoice.paid` extends `valid_until` one term (nobody re-pastes a key to renew), `customer.subscription.deleted` and `payment_failed` PAST dunning revoke (a still-dunning payment does not).
- `src/ratelimit.ts` — per-IP sliding-window limiter, a Workers port of `core/middleware.py`'s `RateLimitMiddleware` (per-ENDPOINT buckets — the /auth/recovery lesson; refused requests are NOT recorded, so a hammering client cannot extend its own block; per-isolate state, honestly bounded like the Python per-process original). Trials get the strictest bucket (10/hour — they mint licenses with no card), activate 30/min, validate 60/min (daily heartbeats must never trip), checkout 10/min, operator 30/min.
- `src/routes/runtime.ts` — `POST /v1/activate` + `POST /v1/validate`, the contract the family instance's heartbeat client codes against. Activation registers an install cap-checked by ONE atomic `insert … select … where count < max` (two installs racing the last slot cannot both win); the same `install_id` re-activating is idempotent (container rebuild, never a new row); a different install at cap → 409 `activation_cap_reached`; a revoked row → 410. Validation answers `{status, valid_until}` for known installs and touches their heartbeat but NEVER registers one (a key-copier can't self-register by polling). The legacy fail-open invariant: a signature-valid key with no server row answers `{"status": "unknown"}` and the instance keeps governing itself by the signed payload — enabling the heartbeat can never break a license that was already valid. Active TRIAL rows also answer `unknown`: the trial's signed expiry is its own authority (one authority per license kind).
- `src/routes/trial.ts` — `POST /v1/trial`: no card, no checkout — email in, a `trial` license signed with the `TRIAL_DAYS` baked-in expiry out (30 days, owner ruling 2026-10-26) (payload emailed via Resend; the response does not echo the key). One ACTIVE trial per email, judged by each prior trial's SIGNED expiry date (normalized before the check — case/whitespace cannot double-issue); an expired trial blocks nothing. The one-active guarantee is a DATABASE constraint — migration `0002`'s partial unique index (one active trial per customer) plus an `on conflict do nothing` insert whose `changes` the route reads, so concurrent same-email requests cannot double-issue; before inserting, the route flips prior trial rows whose signed expiry has passed to `status='expired'` so the index constrains only genuinely claimable trials (invisible to the client — the runtime defers on tier-`trial` rows regardless of row status). Trials are never extended by any server path: no row's `valid_until` exists to extend, and every runtime answer defers to the signed payload.
- `src/routes/storefront.ts` — `GET /`: the one rendered surface, published figures verbatim from `demo/public/launch.html` (Annual Family Membership $2,149/year, up to six children). The trial figure is the one exception and is rendered from `TRIAL_DAYS` rather than read from that page — a signed term cannot be wrong in the code and right on the page, only stale on the page, and reversing that guard is what caught `launch.html` still advertising 30 days. ONE path — a single Subscribe button → `GET /checkout/family-annual` creates a subscription-mode Stripe Checkout Session against the configured price (no processor picker; Stripe is the only rail at launch), success returns to `/?welcome=1`. Unconfigured price → 503 `checkout_unconfigured` (honest, never a broken session); ships its own security headers. `POST /v1/trial` is the trial card's form target.
- `src/routes/operator.ts` — the token-authenticated support surface (`Authorization: Bearer $OPERATOR_TOKEN`, hash-compared): `GET /operator/licenses` (list with activation counts), `POST /operator/licenses/:id/revoke` (manual revoke, idempotent), `POST /operator/licenses/:id/resend` (re-deliver the STORED key — no re-mint, no new row), `POST /operator/comp` (mint + email a complimentary annual license — paid shape, `payment_provider: 'none'`). With the secret unconfigured the whole API answers 503 — disabled, never open.
- `src/reminders.ts` + the daily cron trigger in `wrangler.jsonc` — the ONE notice a trial gets before it lapses. **Cessation is not here and needs nothing**: a trial's `TRIAL_DAYS` are signed into the key, `core/licensing.py`'s `is_expired` is `expires < date.today()`, `main.py`'s `_periodic_license_refresh` recomputes that daily so it lands on an instance nobody restarts, and `LicenseGate` then refuses every path but `/auth/`, `/mfa/`, `/admin/license` and `/health`. That chain works with no network at all, so **a failed notice can never extend a trial** — the expiry is inside the signed payload and nothing in this path can move it, which `test_never_writes_to_the_licence_row` pins (and which is also decision 36 §7's safeguard: sending a notice must not activate an entitlement or mutate a licence row). **The term is 30 days again (owner ruling 2026-10-26: 7 days was too short to verify a learning outcome). The two weeks at 7 days broke this file in a way that still FIRED, and the fix is why moving back needed no second one** — the window was `REMINDER_WINDOW_DAYS = 7` *days before expiry*, which on a 7-day trial is the entire trial, so the notice went out on the first cron run after issuance headed "your trial is ending" about a trial nobody had used. A test asserting only that something was sent stayed green; the defect was the content and the meaning. Timing is `noticeDayFor(issued, expires)`: `NOTICE_DAYS_BEFORE_EXPIRY` (7) days before the key's OWN expiry, floored at `NOTICE_DAY_OF_TRIAL` (2) — day 23 of a 30-day key, which is also when `licenseUrgency.ts`'s in-app warning appears, and day 2 of a 7-day key signed during the short policy, which would otherwise never reach day 23 and expire unreminded. Both are days **of** the trial counted forward from the key's own signed `issued` date via `trialDayOf` — never `TRIAL_DAYS - daysUntil(expires)`, which assumes every key in flight carries today's term and would place a live 30-day key at day −21 on its own issue date, reminding it three weeks late, and the predicate is "on or after" rather than "exactly on" so a missed cron run catches up instead of costing a family their only notice (the `trial_reminders` primary key already makes a second send impossible). **Day 2 is the floor for a reason with arithmetic behind it**: decision 36 requires 24 hours' notice before a card is requested and conversion at the end of the term, so on a 7-day key day 6 — the 24-hour limit — leaves a card window of a single instant, and day 0/1 shares a calendar date with issuance, which makes the interval unverifiable from date-granular stored values. `sent_at` is a full ISO timestamp rather than `today` for exactly that reason: the card-collection gate must answer "have 24 hours elapsed", and a `YYYY-MM-DD` cannot. **It must also be the instant the send really SUCCEEDED, which takes two statements rather than one** — the claim has to come before the send (it is the concurrency guarantee), so the claim writes a provisional instant and a successful `send` writes the real one back with an `update`. Writing it once, at claim time, opens the gate marginally early; a crash between send and write-back leaves the provisional value, which fails early by seconds rather than losing the notice, and the alternative — inserting only after success — would give up the concurrency guarantee entirely. A retry can never reset an already-successful notice, because the candidate query excludes rows already in `trial_reminders`. **What this sends is NOT decision 36 §3's pre-card notice** and the file says so in its own docstring — that notice must state plan, cadence, exact recurring amount and currency, first-charge timing and how to cancel, three of which are unresolved; a half-set of disclosures would read as compliant and not be. The old blanket "nothing will auto-charge" is **gone** from both emails (§2 forbids retaining it, and a converting trial makes it false); what replaces it is the narrow true fact that no card is on file plus a plain statement that continuing means authorizing a recurring charge. Order is **claim → send → record-the-real-instant, with release-on-failure**: the claim is a primary-key insert into migration `0003`'s `trial_reminders` (so two overlapping invocations cannot both send — a database guarantee, not a check-then-act race), and a thrown send deletes the claim so a Resend outage retries tomorrow instead of swallowing the notice. A crash between a successful send and the release leaves the claim standing, which is the right direction to fail. **The test for the claim was vacuous in its first cut and only breaking it showed that**: the `select` already excludes claimed rows, so sequential runs never exercise the claim at all and the "exactly once" case passed with the check deleted — it now runs two invocations concurrently, which is the real case Cloudflare can produce. Expiry is read via `trial.ts`'s own `trialExpiresDate` rather than a new column, so there is one source of truth; a family with an active paid licence is excluded, since they are not in a trial whatever their old row says; and an ALREADY-expired trial gets nothing, because "your trial is ending" would be wrong and late and an after-the-fact note is a decision nobody has made. Note the whole codebase binds SQL with anonymous `?`, never `?N`: better-sqlite3 (the real engine behind `test/helpers/d1sqlite.ts`) rejects numbered placeholders under positional binding outright, so a `?1` introduced here fails every test that touches it.
- `src/conversion.ts` — the trial→subscription conversion gate, and the one module that knows the owner-approved order: **select plan and cadence → disclose the actual recurring terms → send the pre-card notice → wait at least 24 hours from the notice's successful `sent_at` → collect a card AND an explicit recurring authorization → convert at the disclosed trial end**. Every function is PURE on `services/policy_engine.py`'s precedent, so a test states a situation rather than building one — and, more importantly, the module holds no database handle and makes no provider call, so it **cannot** charge, activate a subscription, write a licence row or extend a trial. A trial's authority is the signed `expires` in its own payload and nothing here can move it, which is what makes the gate safe to consult from anywhere. **Nothing in it invents a value**: `resolveRecurringTerms` reads the amount and currency from the configured price's own fields and REFUSES when any is absent, naming every problem it found rather than just the first — so the only way to get a disclosure out of this module is to have really configured one, and the shipped catalog's empty `priceId` means the gate is shut by configuration rather than by a flag. **The declared cadence and the price's own `recurring.interval` must AGREE**, and a disagreement refuses: the standing rule is not to infer a cadence from a price or a plan label, and the enforcement of that rule is a cross-check, because trusting either side alone is how a customer gets charged monthly against an annual disclosure (`interval_count` must be 1 for the same reason — a three-month price is not a monthly cadence). `cardGateOpensAt` is the notice's **actual successful** send instant plus `PRE_CARD_NOTICE_HOURS` (24) — never a nominal or scheduled time, so a notice that went out late moves the gate late — and **everything fails CLOSED**: an absent `sent_at`, an unparseable timestamp or an unconfigured price each leave it shut, since a gate that opens because it could not tell is indistinguishable from one that opened because it should, and the two directions cost very different things. `decideConversion` reports **every** blocker at once rather than one per round trip, and an authorization timestamped before the gate opened is `authorization_predates_card_gate` rather than consent — starting a trial or clicking a plan option happened before the customer had the terms. **Conversion coincides exactly with cessation**: `trialHasEnded` is the first instant after the signed `expires` date, matching `core/licensing.py`'s `expires < date.today()`, so there is never a window where a family is charged while still inside a free trial, nor one where lessons have stopped but the subscription has not begun. That is CALENDAR-DATE granularity inherited from the signed payload — the exact-168-hour follow-up is separately scoped and this function takes an instant instead of a date when it lands. Missing prerequisites produce `convert: false` and nothing else; the licence then expires on its own terms, and the trial is never extended to finish collecting a card. Card collection and the conversion charge itself are deliberately NOT here — see the three unresolved inputs in decision 36.
- `src/email/resend.ts` — Resend HTTP API delivery of the `LICENSE_KEY=` email (the `services/email_service.py` pattern re-implemented over `fetch`; same vendor, no new provider), with a separate trial template. **No pre-authorization email states material subscription terms, and that is a guard rather than a convention** (`test/email/disclosure.test.ts`): plan, exact amount, currency, recurrence, first-charge timing and how to cancel are disclosed in full, against a plan the customer has CHOSEN, immediately before billing information is collected — nowhere else. Both trial emails once carried `$2,149`: the issuance one on **day zero**, before a family had chosen a plan or a cadence, and the day-2 notice with `recurring yearly until cancelled` attached at a time when **no cancellation route existed anywhere in the product**. Each was a partial set of terms, read weeks early, asserting a cadence the customer had not selected — and a partial set read early is the version a family remembers, which is not the version they were asked to agree to. A price in an email is also a sentence nobody re-reads when the price changes, so it goes stale silently. The emails now carry a `storefrontUrl` and point AT the terms instead; dropping the link fails the guard too, since the link is the replacement for the price rather than merely its absence. `config.ts`'s `storefrontUrl()` reads `PUBLIC_BASE_URL` (a `vars` entry, not a secret — cron-sent email has no inbound request whose origin it could borrow) and falls back to `agnusdei.ai` rather than to nothing, because a family following a dead link at the moment they are deciding whether to continue has been failed worse than one sent somewhere less specific. The PAID delivery email may still name the plan — that purchase happened, so it is a receipt rather than an unconsented term, and the guard is asserted NOT to widen over it.
- `src/promises.ts` — three promises, one now decided (`ADOPTED_PROMISES`: only `retained_trial_access`, by owner ruling 2026-10-12; `NOTHING_PROMISED` is the all-false baseline the pure layer defaults to); originally three promises nobody had decided to make, and the wiring that keeps them from being made by accident: an automatic Community downgrade, an immediate refund, retained trial access. **An unresolved policy is dangerous in a specific way — the FRIENDLY thing to write is the promise.** A customer cancelling wants to hear that they keep their trial, that they will be refunded, that they drop to Community rather than to nothing, so a sentence saying so reads as good service and gets written — by a person or by a model — long before anyone rules on whether it is true, and by then it is in a customer's inbox. Each is therefore something that must be AFFIRMATIVELY RECORDED before it can be made, with `NOTHING_PROMISED` as the value the product runs on and flipping one entry the single edit when a policy lands. Two halves, because a predicate only helps code that asks it: `mayPromise()` gates code, and `unresolvedPromisesIn()` reads RENDERED TEXT and names which promise it found, since a promise appears in copy — the suites run it over every email and the storefront. **The refund pattern is deliberately blunt and catches the word at all**, which means it catches the sentence the product genuinely needs ("cancelling renewal does not automatically refund your current payment"); that is resolved by recognising the NEGATION, never by narrowing the pattern, since a narrower one would also stop catching "we will refund you". Scanning is per SENTENCE so a disclaimer cannot shelter a promise in the paragraph beside it. Two source scans close the route that changes no copy at all: no shipped file may construct a `continues_until` trial-access policy or set `refundPolicyApplies: true` — and **declaring the variant and constructing it are different acts**, only the second of which makes a promise, so a `(?<!readonly )` lookbehind tells them apart and a further guard asserts the variant is still DECLARED, because deleting it would make the policy unimplementable rather than unmade and nothing else would notice. Seven guards, each verified by breaking it.
- `src/audit/billing_events.ts` + migration `0005` — the append-only billing ledger, and the one artifact a SOC 2 **Type 2** engagement actually tests. **The four pre-existing billing tables structurally cannot produce it**: `licenses`, `webhook_events`, `cancellation_requests` and `trial_reminders` are current-state or work-queue tables whose rows get updated, and the evidence a Type 2 wants — every billing state change across the period, who caused it, on what authority, whether it took effect — is exactly the part that gets overwritten. `actor_kind` is the column the audit turns on, from a closed six-value vocabulary: a cancellation by the customer over an emailed link and one performed by an operator are the same change on different authority, and a ledger that cannot tell them apart evidences nothing about authorisation. Three properties, each asserted rather than intended (`test/soc2_evidence.test.ts`): nothing in `src/` updates or deletes a row (a ledger the application can edit is not evidence, because what an auditor looks for is what a bug or a convenience would remove); **recording can never fail the action it records** — `record()` returns false rather than throwing, since evidence of a cancellation is worth less than the cancellation and a ledger write that could roll back a confirmed change would turn an evidence mechanism into a way to charge somebody, with a dropped row logged as the real audit gap it is (the `log_event_nowait` trade, stated rather than discovered); and nothing identifying, so `actorDetail` takes a masked address or an operator label and never a key or token — an append-only table nobody deletes from is the worst place for a credential, where a leak is permanent by design. The invocation guard matters most here: a ledger nothing writes to is an empty table an auditor reads as "no controls operated", so a source scan pins four writes in the cancellation routes and two in the operator API, with the actor CARRIED from how the customer was identified rather than hardcoded. Operator revoke records only on a real transition — a ledger row for a re-revoke no-op would read as a second revocation that never happened. See **[docs/SOC2_PAYMENTS.md](docs/SOC2_PAYMENTS.md)** for the 25 payment scenarios mapped to control, evidence and build state, and for why a period with no `pending` rows usually means the paths were never exercised rather than that they worked.
- `src/routes/cancel.ts` + `src/billing/subscription.ts` — **trial cancellation retains access to the ORIGINAL trial expiry (owner ruling 2026-10-12)**: `CURRENT_POLICY` carries a rule, `verifiedStateFrom` is the one place that resolves it to a date, from Stripe's `trial_end` only (no period-end fallback; absent means refusal), and `ADOPTED_PROMISES` authorises the promise — see docs/PAYMENTS_AND_CANCELLATION.md §8 item 0. The three cancellation tiers and the provider read/write behind them (migration `0004`: `cancel_tokens`, `cancellation_requests`). **An authenticated route cannot be the only route**, so the ordering is the design — each tier is more available than the last and less able to confirm an outcome. Tier 1 is a one-time link emailed to the address of record (the server has no passwords and must not grow one), stored HASHED so a leaked row is not a working cancellation link, and **spent before the provider is called** — a link that survives its own use could cancel a subscription the customer re-started in between. Tier 2 is the licence key the family already holds, which authenticates the PURCHASE rather than an account and is the tier that answers "I cannot get into my email either"; a no-card trial licence is deliberately not found by it, since there is no subscription and so nothing to stop. Tier 3 takes no credential and **touches no provider at all** — it exists because the other two can fail, so it must not be able to fail the same way; it writes a row and returns a reference, which is what makes "your request was received on <timestamp>" true rather than reassuring, and it is the only tier that never claims charges stopped. Its fields are an allowlist checked AT THE ROUTE against `cancellation.ts`'s own list rather than a second copy, so a `password`/`card_number`/`cvc` field is refused with the field named. **Neither identification route can enumerate customers**: both answer identically for "no such thing" and "not yours" (the `streaming_transcription.py` owner-check precedent), and the email-link route returns a byte-identical body whether or not the address matched — which is also WHY tier 2 has to exist, since a customer who no longer reads that mailbox would otherwise be stuck behind a link they will never get. **Every route is POST, never GET**, including the read-only one: the credential is in the body, and a licence key or one-time token in a query string is written into every access log and `Referer` header between here and the customer — a guard asserts the dispatcher offers no GET and answers 405 on all four. `BillingProvider.cancelAtPeriodEnd` returns the state read back AFTER the change, so the signature makes the read unavoidable: a write whose result is never read back is the false confirmation this whole path exists to prevent, and a provider whose write silently does not take answers `pending` with a recorded reference rather than a cheerful screen. `verifiedStateFrom` is the one place allowed to set `providerConfirmed: true`, because it is the one place that did the reading, and `phaseOf` answers null for `canceled`/`unpaid`/`incomplete_expired` rather than mapping a dead subscription to the nearest screen — better told we could not confirm its state than shown a cancel button that will do nothing. `UNRESOLVED_POLICY` is the named default: trial access undecided (so the trial screen refuses), no refund link, and payment-method management OFF so this surface cannot become a second, earlier route to card collection. Recording a decision is one edit in a place that explains itself. Eight route guards plus the invocation guard, each verified by breaking it.
- `src/routes/cancel_pages.ts` + migration `0006` — the cancellation SCREENS and the confirmation email. **They render; they do not decide.** Every statement and action comes from `cancellation.ts`, reached through the SAME handlers the JSON API uses, so there is one implementation of the policy rather than a copy of it in markup — a conditional here may ask whether the description it was handed PERMITS something and may never ask a question about billing state. Two source scans enforce it: one fails on `providerConfirmed`/`cancel_at_period_end`/`openInvoices.length`/the policy inputs, the other fails if the module calls `describe()` directly. That is a rule rather than tidiness, because a UI can reintroduce a promise the data does not contain just by choosing the wrong sentence — the `PodWorkRoster` lesson — and a behavioural test of a correct page says nothing about the next conditional someone adds. **Pages are GET and credentials travel by POST**: the entry page needs none, and the screen carries the key forward in a HIDDEN FIELD rather than a link, since a credential in a `href` lands in every access log and `Referer` header between here and the customer (a test asserts no rendered link contains the key). **The trial screen refuses today and the refusal is rendered as what it is** — nothing changed, here is the route that works without us — and it deliberately does NOT substitute the paid copy, which would tell a trial subscriber their "paid access continues": false twice over, and the sentence a renderer reaches for by default. One real bug the tests caught before it shipped: `cannotConfirmPage` pointed its form at the JSON handlers' own `alternative_route` (`/v1/cancel/request`), which reads JSON — so the form would have 400'd at the exact moment a customer had been told "here is the route that works". `REQUEST_PAGE` is a page route now, because a page points at a page. `cancellationConfirmedEmail` is generated from the verified outcome and **reconstructs no subscription terms**: no price, no cadence, no plan name — a cancellation confirmation is not the moment to restate what somebody is paying, and a figure rebuilt from configuration goes stale at exactly the point a customer is checking our accuracy. The access-end sentence is dropped when the date is not authoritative, since a guessed date in a billing email is worse than none (the customer plans around it), and the only refund sentence is the DISCLAIMER. **Delivery is recorded separately from the cancellation** (`confirmation_email_sent_at`): conflating them would let a Resend outage read, later, as a cancellation that did not take, while a confirmed cancellation whose email bounced is still confirmed — a failed send clears one sentence and nothing else, and an UNCONFIRMED cancellation sends no email at all, since there is nothing to confirm in writing. Twelve guards, each verified by breaking it.
- `src/cancellation.ts` — what a cancellation screen is allowed to SAY. `conversion.ts` decides whether a charge may happen; this decides what may be shown about stopping one, and both are pure on `services/policy_engine.py`'s precedent, because a screen is a statement to a customer about their money and the rules governing it should be readable as a policy and testable without driving a browser. **Nothing is asserted about provider state we did not read back**: `providerConfirmed` false refuses every screen, since a screen reading "cancelled" because the request was *sent* rather than because the provider *answered* is the worst thing this surface can do — the customer stops watching and the charge arrives anyway. **A missing date or amount refuses the screen** rather than rendering a blank or a guess, naming what was missing. **`describeOutcome`'s asymmetry is the design**: `mayClaimRequestReceived` is true for two outcomes and `mayClaimChargesStopped` for exactly one, because "we have your request" is honest the moment we durably recorded it while "your charges have stopped" is honest only once the provider has agreed — collapsing them is how a pending request comes to read as a finished one. A failed confirmation email clears `mayClaimEmailSent` and **nothing else**; it never undoes a cancellation. An invoice the provider already created withdraws `mayClaimNoFurtherCharges` and is surfaced for review, but never gates the cancel action — `cancel_at_period_end` does not void an existing invoice, and a balance is not a condition on stopping a renewal. `billingAlwaysReachable` is a literal `true` on every state rather than a computed flag, because the one moment a family most needs billing is when something has gone wrong with it. **Requiring the policy was not the same as USING it, and that gap shipped.** `remainingTrialAccess` gated the trial screen and its value reached nothing — `ScreenDescription` did not carry it, so the renderer could not have said the sentence even once a ruling was recorded, and adopting one would have changed no sentence a customer reads. The `bayesian_update`-unpassed-`params` shape again, and found by an owner recommending a ruling rather than by a test. The description carries `trialAccess` now and the page renders the sentence it names. **Adopting that ruling is TWO flips**: the policy value and the `retained_trial_access` promise authorisation are one decision seen twice — "you can continue using your trial until X" IS the promise, expressed as data — so `describe()` takes a `PromiseAuthorisation` and refuses a recorded `continues_until` whose promise is unauthorised, because a half-made decision earns the same refusal as an unmade one. **Unresolved POLICY is modelled as a required input, not a default**: the remaining-trial-access sentence has two possible answers and nobody has chosen one, so `remainingTrialAccess` is required and its absence refuses the TRIAL screen — the mechanical form of "do not silently choose between them" — while deliberately NOT refusing the paid screen, since an unresolved question must not become an obstruction for a customer it does not concern (`test_does_not_refuse_the_PAID_screen_for_the_same_missing_policy` pins that direction). The no-sign-in route's fields are an ALLOWLIST (`account_email`/`name`/`subscription_reference`); a password, card number or security code is refused, because a cancellation form is not an identity-proofing exercise and asking for those is how a cancellation page becomes indistinguishable from a phishing page. Nine guards, each verified by breaking it.
- **[docs/PAYMENTS_AND_CANCELLATION.md](docs/PAYMENTS_AND_CANCELLATION.md) is the plan of record for the whole path** — select, disclose, notice, consent, charge, renew, cancel, expire — because the parts only work as a sum: a disclosure that names a cancellation route needs the route to exist, and a route that stops a charge needs the access state to follow it. Three things in it are worth knowing before touching any of this. **Cancellation lives in the license server, never in the family instance**: that instance is offline-capable by design and holds no payment credential, so stopping the money and stopping the access are two mechanisms and only one of them may depend on a household being online. **An authenticated route cannot be the only route** — three tiers (account, licence-key, email of record), none agent-mediated, none requiring a lesson or Community entitlement. And **"process the cancellation now" is not "revoke access now"**: renewal is disabled immediately, prepaid access is not withdrawn, and conflating the two either delays the customer's request or takes back what they already paid for. It also carries the three-state access policy (cancelled / dunning / revoked are three different answers, where `webhooks.ts` currently routes two of them into one `revoke`), the notice schedule, and the evidence checklist each unbuilt piece has to clear.
- Schema: `migrations/0004_cancellation.sql` — `cancel_tokens` (hash-only, single-use, one hour) and `cancellation_requests` (whose `license_id` is nullable ON PURPOSE: the premise of tier 3 is that the customer could not identify their subscription, so a request matching nothing is still a request we received and owe an answer to). `migrations/0001_init.sql` — `customers`, `licenses`, `activations`, `webhook_events` (design §7, launch scope); `0002_trial_unique.sql` — the one-active-trial-per-customer partial unique index. Tests run the actual migration SQL against real SQLite (better-sqlite3) so unique constraints and ON CONFLICT clauses have real semantics.
- CI: `frontend-tests.yml`'s `license-server-tests` job (both tsc configs, both vitest projects) under the same hard npm-audit gate as the frontends; the Python cross-language half rides `test.yml`'s api-tests.

Every endpoint above is guarded by the rate limiter's own bucket; wrong methods on known routes answer 405, unknown paths 404. Secrets remain `wrangler secret put`-only: `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `ED25519_PRIVATE_KEY`, `RESEND_API_KEY`, `RESEND_FROM_ADDRESS`, `OPERATOR_TOKEN` — none in source, none in `wrangler.jsonc`.

Deliberately NOT in this service at launch: any Square adapter (the seam exists; no second processor is built), monthly/Co-op/Network self-serve (they keep the manual runbook in `docs/SELLING_BEDE.md`), and any dashboard UI beyond the operator API's routes.

## Models

Which model actually serves a tutor turn now depends on `services/adapters/` (see
above) — the first *configured* adapter in `BEDE_ADAPTER_ORDER` wins, and each
adapter has its own model setting in `core/config.py`:

- **Anthropic** (`tutor_model`/`session_model`; `ANTHROPIC_WORKSPACE_ID` is sent as the `anthropic-workspace-id` header when set, which an organization-level key requires, `services/adapters/anthropic_adapter.py`) — `claude-sonnet-4-6` (streaming,
  `max_tokens: 400`, tight for Mater Amabilis brevity) /
  `claude-haiku-4-5-20251001` (non-streaming, `max_tokens: 600`, end-of-session
  parent report). This is the model pair a self-hosted deployment gets when
  `anthropic` resolves (the library default, `local,anthropic`, falls through
  to this once `ANTHROPIC_API_KEY` is the only thing configured).
- **OpenAI** (`openai_model`, default `gpt-4.1-mini`) and **Mistral**
  (`mistral_model`, default `mistral-large-latest`) — the models the public
  Render demo actually uses in production, since its
  `BEDE_ADAPTER_ORDER=openai,mistral` (OpenAI primary, Mistral as the live
  failover if OpenAI errors mid-request).
- **Local** (`local_llm_model`, **no default name**; recommended vLLM model
  `mistralai/Mistral-Small-3.2-24B-Instruct-2506`, `core/config.py`'s
  `LOCAL_LLM_DEFAULT_MODEL`) — the self-hosted vLLM option; needs about 55 GB
  of GPU memory and vLLM 0.9.1 or later at full precision (see
  docs/PROVIDER_ADAPTERS.md's hardware tiers). Families who install with
  `packaging/windows/Setup-Bede.ps1` or `packaging/unix/install.sh` run Ollama
  instead, and the installer writes the model it pulled into `.env`; `setup.sh`
  and the wizard always write it too. An explicit `LOCAL_LLM_MODEL` is used
  unchanged. Unset (empty, which is also what compose passes when `.env` has
  no line), `OpenAICompatibleClient._resolved_model` (local adapter only,
  `discover_model=True`) lists the server's `/models`: exactly one model is
  used and logged once, so an older blank-name vLLM setup keeps its model
  across the update; several, none or unreachable raise
  `LocalModelNotConfiguredError` (`LocalModelUnreachableError` is also a
  `ConnectionError`, so failover is unchanged) naming
  `LOCAL_LLM_MODEL=<the model your server serves>`, which
  `backend_failure_detail()` puts in every `AI_BACKEND_FAILURE` detail.
  `main.py`'s one-shot `_discover_local_model_at_startup` does the same check
  at boot. Nothing is downloaded, replaced or deleted.

**The local model lineup is non-Chinese by default; Qwen is an explicit
choice (docs/DECISIONS.md entry 43, owner ruling 2026-11-16).** Both installers
hold one table, family × hardware tier (`$OllamaModelTiers` in
`Setup-Bede.ps1`, `ollama_model_for_tier` in `install.sh`, inside a
`local-model-tiers` region kept free of I/O so tests can run it):
`mistral-small3.2:24b` (≥20 GB VRAM), `ministral-3:14b` (≥10 GB),
`granite3.3:8b` (≥5 GB), `ministral-3:3b` (a small GPU, or no GPU and ≥16 GB
RAM), `granite3.3:2b` (no GPU, under 16 GB RAM) — Mistral AI and IBM,
Apache-2.0, all with tool calling in Ollama. `-ModelFamily qwen` /
`--model-family qwen` / `BEDE_MODEL_FAMILY=qwen` selects the Qwen 3 tiers that
were the default before the ruling. A re-run never switches an existing
installation: when `.env` already names a `LOCAL_LLM_MODEL` that Ollama still
has and no family was asked for, the installer keeps it and pulls nothing;
`packaging/bundle/record-local-ai.sh` (the Mac app) likewise records an
installed Qwen model when the default one is absent.
`homeschool-api/tests/test_local_model_default.py` runs the bash region
directly and the PowerShell region under `pwsh` (CI sets `BEDE_REQUIRE_PWSH`
so a missing `pwsh` fails instead of skipping), and checks the two tables,
the Mac helper, the installer and provider docs, the wizard's hint, the
Spanish probe's lineup, the vLLM memory requirement and `core/config.py` all
say the same thing. No model here has been run through Bede's Spanish
tutoring prompts yet: `homeschool-api/scripts/spanish_local_model_probe.py`
is that check (run by hand; model downloads in CI are paused), and until it
runs the result is recorded as NOT RUN, never inferred.

To change which model a given adapter uses, update its `*_model` setting in
`core/config.py`; to change which adapter wins, update `BEDE_ADAPTER_ORDER`
(or `render.yaml`'s copy of it for the demo).

**Tool registry — what each agentic tool IS, declared rather than implied:**
`services/tool_registry.py` holds a frozen `ToolSpec` per tool
(`reactable`/`terminal`/`silent`/`questionless`/`question_field`/`trust`), and
`stream_tutor_response`'s loop reads it instead of re-deriving the same
facts from `tc["name"] == "..."` comparisons buried ~1200 lines from the
tool's own schema. Before this, three things were true and none was
visible: a tool added to `TUTOR_TOOLS` with no matching branch fell
through to `_process_tool_use`, returned `""`, and emitted nothing
(silent); no test could check the set for completeness; and where a
tool's result CAME FROM was written down nowhere, because there had only
ever been one answer. `trust` is that last one made explicit — CLAUDE.md
already stated the invariant the tool_result loop rests on (fixed,
server-computed data, never anything sourced from outside this process)
and it had no representation in code.
`tests/test_tool_registry.py::test_every_tutor_tool_is_internal` fails if
it stops holding. This is what lets an external-trust tool exist elsewhere
in the process while remaining **structurally** incapable of reaching a
child: `TUTOR_TOOLS` contains only internal specs, so the tutor loop
cannot dispatch an external tool even if one is registered. Every
predicate defaults False for an unrecognized name, so a hallucinated tool
can neither buy itself extra model round-trips nor force a turn to end.

`question_field` is the newest, and it exists because the fact it now
declares was a hardcoded string in the wrong file. A `questionless` tool's
card gives the child nothing to answer, so `stream_tutor_response` appends
a follow-up from `_CELEBRATION_FALLBACK_QUESTIONS`/`_FAITH_FALLBACK_QUESTIONS`
— **server-side text, emitted with no model in the loop at all**, and so
with no knowledge of what the turn was about. Supplying the tool's own
optional question field suppresses that; but the loop tested
`tool_input.get("reflection_question")` — `connect_to_faith`'s field name —
for *every* questionless tool, and `celebrate_discovery` had no question
field at all, so that lookup could never succeed for it and **every** turn
ending on a celebration took the canned path. The canned questions all
presupposed a solved problem ("How did you figure that out?"), while the
most ordinary thing to celebrate in this pedagogy is a **narration** —
telling a story back in the child's own words, the central act of Mater
Amabilis and not a puzzle. Reported from a real session. Three changes,
none of which weakens the guarantee that a celebration is never the last
thing in a turn: `celebrate_discovery` gained an optional `next_question`
(the real fix — the model knows what just happened and this list cannot);
the loop now reads the field name from `question_field` rather than
assuming one tool's; and the fallback list was rewritten so every entry
fits a told-back story as well as a worked-out problem. `question_field`
is `None` for a non-questionless tool, and
`tests/test_celebration_follow_up_fits_the_moment.py` fails if a
questionless tool ever lacks one, if a declared field is missing from that
tool's own `input_schema`, or if any fallback question presupposes the
child solved something.

**MCP server — Bede's parent data, readable by an assistant the parent
already uses (`scripts/mcp_server/`, `docs/MCP.md`):** answers "can I ask
about my kids' progress from where I already work instead of opening the
parent dashboard." Deliberately the *server* direction first, and
deliberately **not** mounted in the FastAPI app: an MCP endpoint inside
the API would add a new authenticated network surface to the very process
that serves children, whereas a stdio server launched by the parent's own
MCP host adds none — no new port, no new endpoint, and it reaches Bede
through the same authenticated REST endpoints the parent UI already uses.
Data flows OUT, so there is no injection surface into a child's context
at all, which is what makes this the highest value-per-unit-risk piece of
MCP work available here. Six read-only tools (roster, mastery summary,
work ledger, pod roster, narration history, learner profile), all
annotated `read_only_hint` in the protocol itself. Read-only-ness is
structural rather than promised: `bede_tools.py`'s only request helper is
GET-only, and `test_every_tool_issues_only_get_requests` asserts it by
watching real traffic rather than reading the source. **The refusals
travel with the data** — the pod roster is not a ranking, an unscored
activity is a blank and not a low mark, a cold-start mastery estimate is
provisional, `processing_style` is not a psychometric claim — and since a
consuming model can reintroduce a ranking the data doesn't contain just
by summing, each refusal is written into the `TOOL_SCHEMAS` **description
the model actually reads**, with tests pinning that it is still there.
`test_no_tool_exposes_anything_about_faith_engagement` makes adding a
spiritual-engagement metric fail a test rather than pass a review.
Parent MFA is an accepted hard stop (no browser, so no ceremony) reported
as an actionable message, never worked around. **Registers itself as a
device** (`LoginRequest.device_id`, P9) so a parent can revoke it from
device settings like any tablet — sending one is optional at the API, and
a caller that omits it can never be revoked, which is precisely why this
one doesn't: the process holds a parent password and reads every child's
progress. Split into a dependency-free tool layer (`bede_tools.py`,
unit-tested) and a thin transport (`server.py`), so `mcp` stays out of the
API image and its pip-audit gate — with `test_server.py` covering the seam
between them and `e2e_check.py` (run by hand) covering the wire contract.
Both exist because of defects a green unit suite missed: the first cut of
`server.py` was written against the SDK's 1.x decorator API and could not
start at all, and `bede_tools.py` sent `password` where `LoginRequest`
requires `credential` — a guaranteed 422 against a real deployment, which
survived because the unit tests stubbed the transport and the e2e stub
accepted any JSON body. `e2e_check.py`'s stub now validates with the API's
own pydantic model, and was verified to FAIL when that bug is
reintroduced. The general rule: a fake looser than the real thing is not a
test, it's a second place for the bug to hide.

**Content curation gate — growing the library without diluting mastery
(`services/content_curation.py`, `scripts/curate_content.py`,
`docs/CONTENT_CONTRIBUTING.md`):** that doc already stated how content is
added (never store copyrighted text, cite a primary source, match the
schema) but could not enforce any of it — every rule was a paragraph a
reviewer had to remember, on a repo whose own standing workflow says a
decision is finished only when the code says the same thing. `curate()`
turns the mechanical parts into a gate and adds the constitutional checks:
verbatim text needs a cited primary source and must be public domain; known
misattributions are flagged (seeded from the real `ora_et_labora` finding —
it appears nowhere in St. Benedict's Rule; warn rather than block, since it
may be quoted precisely to correct it, which is what `latin_catalog.py`
does); living books must declare `anti_twaddle`; Logic content may not
target K-2 (the fifth route into that gate, now closed too); proposed
activities are scanned against `_physical_safety_guardrails()`' hazard list,
which constrains Bede's OWN words and so says nothing about material handed
to it; `scripture`/`latin`/`greek` must stay usable by any Christian
tradition while `saints` may carry Catholic-distinctive material by design;
and **any field resembling a faith-engagement metric is refused outright** —
a content field is as good a place to introduce one as a database column.

**The mastery-linkage rule is the one that makes a growing library safe.**
Every candidate must declare which existing diagnostic skills it exercises,
validated live against `services/diagnostic/`'s own vocabularies
(`skill_map`/`phonics`/`literacy`/`composition`/`language_exposure`), or set
`exercises_no_tracked_skill=True` to say plainly that it exercises none — an
empty list alone is refused, being indistinguishable from a field nobody
filled in (the same instinct as refusing to let a blank score look like a low
one). **Content may not invent a skill id**: `MasteryProfile` stores those
ids as the only link to a family's accumulated history and there is no
`ALTER TABLE` path, so growing a map is a deliberate, separately-reviewed,
strictly-additive change, never a side effect of adding a poem. Without this,
a freely-growing library and a standing diagnostic drift apart and the
symptom a parent sees is their child appearing to fail at material Bede never
taught — the exact drift `tests/diagnostic/test_prep_school_scope.py` exists
to prevent. `CurationVerdict.accepted` deliberately means "nothing mechanical
is wrong", never "this belongs in a child's year"; a human still reviews
that, and both the module and the CLI say so.

**Session planner — the one planning decision Bede is competent to make
(`services/lesson_planner.py`, `GET /diagnostic/{student}/plan`):** before
this, Bede had no planner at all — the "plan" was the parent's subject list
plus fixed `SUBJECT_DURATIONS`, and its only sequencing authority was
`suggest_next_subject`. Mastery data shaped questions *within* mathematics
(`get_next_probe_hint`) but nothing ever looked across the day. **It orders;
it never chooses.** `plan_session` returns a permutation of the parent's own
subjects — never one added, dropped, or shortened — which is the
constitution's `authority_order` (the parent is the child's primary
educator), not a conservative implementation choice;
`test_plan_is_always_a_permutation_of_the_parents_subjects` pins it. A pure
function with no I/O, following `services/policy_engine.py`'s precedent.
**Faith-formation subjects (`morning_time`/`scripture`/`saints`) are
ANCHORED to the parent-given position**, not merely excluded from promotion:
the first cut only skipped promoting them, and a Scripture block still slid
to the END of a day whenever the ordinary subjects around it went stale — no
number was ever computed about the child's spiritual life, and the timetable
said something about it regardless, which is precisely what the
never-measure-faith rule exists to prevent. Position is now held against
movement in **either** direction (`_place_anchor`, and when a slot is
contested it prefers to stay later, since moving a faith subject *forward*
is the direction that reads as Bede pushing it). `latin`/`greek` are
deliberately NOT anchored — they are language subjects that draw on
Christian texts, and ordering them by recency says nothing about a child's
spiritual life. What *does* drive the order: Morning Time opens the day
(Mater Amabilis convention), then a parent's own `lesson_resume` note (an
explicit instruction outranks any convention of Bede's), then cognitively
demanding subjects while attention is freshest, then subjects whose
`LessonBookmark` is stale (>= 14 days, the same threshold `_bookmark_note`
uses for its own "a while back" phrasing), with `free_study` closing.
**Every reason is a fact about the PLAN or about ordinary pedagogy, never
about the child** — the same distinction the mastery cycle draws when it
reports missing evidence as a finding about the schedule; a test scans every
reason string for judgment words. **Advisory and parent-only**: the endpoint
reports an ordering and does not apply one, and a child never sees it — "Bede
put math first because you haven't done it in a while" is something about
themselves that Bede has no standing to say.

**MCP client — Bede consulting a parent's own MCP servers
(`services/mcp_client.py`, `docs/MCP.md`):** the inbound counterpart to the
server above, and the only path in the system by which content that did not
originate inside this process reaches model context. That single fact
governs the whole design. **Confined to the parent sandbox** by three
independent mechanisms, not one setting: `TUTOR_TOOLS` holds only
`trust="internal"` specs so the tutor loop cannot dispatch an external tool;
`stream_sandbox_response` takes `external_tools` as an argument defaulting to
none rather than reading settings itself; and `/sandbox/demo-chat` — which
any anonymous visitor with a demo code can reach, and which shares that same
function with the parent's `/sandbox/chat` — never passes it.
`tests/test_mcp_sandbox_boundary.py` pins all three, the last one as a
source-level assertion that the demo call site does not mention these
arguments at all. The redundancy is deliberate: the failure being prevented
(a child, or a stranger, reading attacker-authored text in Bede's voice) is
one you learn about afterwards. **Off by default**, and requires BOTH
`MCP_EXTERNAL_ENABLED` and a non-empty `MCP_EXTERNAL_SERVERS`, so half-arming
it does nothing. Every result is `_redact_credentials`'d, run through the same
`_INJECTION_PATTERN` applied to parent-supplied `SessionConfig` fields,
truncated to `MAX_RESULT_CHARS`, and wrapped in an
`<untrusted_external_content>` envelope — guidance rather than a guarantee,
which is exactly why the structural confinement above carries the real
weight. Tools are namespaced `mcp__<server>__<tool>`, making collision with
an internal tool impossible rather than checked-for. The client declares
**no capabilities** at initialize, notably not `sampling`, which would let a
remote server ask Bede's own model for completions and spend a family's
tokens. `AuditEvent.EXTERNAL_TOOL_INVOKED` is its own event rather than
folded into `TOOL_INVOKED`, since "outside content entered model context" must
stay distinguishable from Bede consulting its own catalog; its anomaly
threshold (12/10min) is far tighter than `TOOL_INVOKED`'s 40. A hand-rolled
JSON-RPC client over httpx rather than the `mcp` SDK, keeping that dependency
out of the API image and its pip-audit gate — with
`homeschool-api/scripts/mcp_client_e2e_check.py` (run by hand) validating it
against a REAL SDK-built MCP server over a real socket, because unit tests
against a stub this repo wrote can only confirm the client agrees with our own
reading of the spec. Bede never spawns a subprocess for this: the API
container runs `read_only` with `cap_drop: ALL`, so an outbound HTTP call to
an address the parent named is a far smaller change to the deployment's
threat model than launching local commands.

**Locuto local-IPC listener (`services/locuto_ipc/`) — Bede's half of the
proposed on-device connector to `agnusdei-ai/locuto`:** implements
`agnusdei-ai/locuto`'s `docs/bede-ipc-spec.md` (merged there in PR #47), the
single canonical source for the wire protocol — nothing here duplicates it,
only implements it. v1 scope is transport, framing, handshake, and dispatch
only, with a deliberately **empty capability registry**
(`capabilities.py`'s `CAPABILITIES: dict = {}`) — no capability has an exact
CBOR body schema specified in either repo yet (spec §4: never invent one
unilaterally). What ships is a tested protocol skeleton with zero actual
agent behavior.

Runs as its own process (`python -m services.locuto_ipc`), never inside the
tutor-facing `api` container — a `locuto-ipc` service in
`docker-compose.yml`, **behind the `locuto` compose profile and off by
default** — `LOCUTO_IPC_ENABLED` (`core/config.py`) defaults **false**, which
puts it back on this codebase's usual "empty/off = disabled" convention
(`DEMO_PIN`, `sandbox_pin`, `mcp_external_enabled`). Running it takes both:
`COMPOSE_PROFILES=locuto` decides whether the container exists at all, and
the flag is the listener's own kill-switch (spec §7).

It used to start with the rest of the stack, on the reasoning that Bede
should interoperate with a paired Locuto installation out of the box. **That
reasoning rested on a capability the connector does not have.** v1's registry
is empty, so it can answer nothing; and on an ordinary household it could not
even bind — Docker creates the bind-mount source root-owned while this
container runs as `sage`, so `serve()` logs one error and idles. Every family
therefore ran a container that started, failed, idled forever and held a
memory-limit slot, in exchange for nothing — and while it crash-looped (before
#508) it also drowned `docker compose logs`, burying the diagnostics for every
other failure in the stack.

**Gated rather than repaired, deliberately.** Making the socket bind needs a
fixed UID for `sage` plus host-directory ownership, which changes the image's
user model and risks the volume ownership of deployments that already work —
a real stability risk taken on behalf of a feature that does nothing. Remove
the profile when the registry is non-empty AND the socket binds;
`tests/test_locuto_ipc_boot.py` fails if the registry stops being empty, so
that decision gets made rather than drifting. A disabled `serve()` idles
rather than returning, so enabling the profile and then turning the flag off
is never a restart-loop — see `server.py`'s own docstring.
The socket's parent directory is bind-mounted (`volumes:`, not `tmpfs`) so
a native Locuto process on the host can reach it — the one place this
container is less isolated than `api`'s tmpfs-only scratch space, keeping
the same `read_only: true`/`cap_drop: ALL`/`no-new-privileges` hardening.

`peer_auth.py` verifies the connecting process's UID at accept time via
`SO_PEERCRED` (Linux) / `LOCAL_PEERCRED` (macOS) before a single frame is
read, closing on any mismatch or unsupported platform (Windows named-pipe
auth is an untested v1 exclusion). `framing.py` enforces the spec's 256 KiB
body-size bound from the 6-byte header alone, before allocating for the
body. `protocol.py` holds the closed message-type table and the
Request/Response/Hello/HelloAck shapes as the spec defines them.

`server.py`'s `_dispatch_request()` is the single place a `Request`'s
capability is looked up and invoked — the spec's §6 enforcement point, and
`resolve_local_only()`'s (`services/adapters/router.py`,
`docs/LOCUTO_CONNECTOR_DECISIONS.md` packet 1) first real caller: any
future capability handler must go through it, and
`LocalAdapterUnavailableError` translates to the wire's `Unavailable`
outcome rather than being retried against a different adapter — never a
fallback to a commercial API for Locuto-touching content. `HelloAck`'s
`policy_hash` is a SHA-256 of the (currently empty) sorted capability
names — a partial answer to packet 2, letting Locuto detect the registry
changed between sessions, nothing about signed releases or hash-pinned
weights. `__main__.py` does NOT run `main.py`'s full FastAPI lifespan
(no constitution check, license gating, or voice warm-up) — none of that
is this listener's concern. It DOES construct `core/config.py`'s
`Settings` at import, though (`server.py`'s module-level
`from core.config import settings`), which is why this process needs
`BEDE_PROCESS_ROLE=locuto_ipc` in its compose block — see "Required
Environment Variables" above for the crash loop that followed from getting
that wrong, and note that the `LOCUTO_IPC_ENABLED` kill-switch inside
`serve()` cannot help with any failure that happens at import.

## Security Constraints

For the audit-facing view of this section — AIUC-1/SOC 2 control mapping,
the Society-pillar scope statement, and tracked open compliance gaps —
see **[docs/SECURITY.md](docs/SECURITY.md)**, or
**[docs/OWASP_LLM_TOP10.md](docs/OWASP_LLM_TOP10.md)** for the companion
mapping against the OWASP Top 10 for LLM Applications, or
**[docs/NIST_AI_RMF.md](docs/NIST_AI_RMF.md)** for the companion mapping
against the NIST AI Risk Management Framework. If something has actually
gone wrong, or you've found a vulnerability in Bede's code, see
**[docs/INCIDENT_RESPONSE.md](docs/INCIDENT_RESPONSE.md)** and the
root-level **[SECURITY.md](SECURITY.md)**. For the dependency SBOM and
what actually flows to Anthropic/OpenAI/Mistral/Resend at runtime (or
nothing at all, for the self-hosted local model option), see
**[docs/VENDOR_DATA_FLOW.md](docs/VENDOR_DATA_FLOW.md)**
(`docs/sbom/`, regenerable via `scripts/generate_sbom.py`). For live
red-team probing of the actual tutoring persona against the real model
(costs real API money, not part of the test suite or CI), see
`scripts/adversarial_probe.py` and its transcripts/findings in
`docs/adversarial-probes/`. For pentesting the *deployed environment*
instead (network, auth/session binding, rate limiting, container
hardening, TLS config, encryption at rest) — including a self-hosted
deployer testing their own instance — see
**[docs/environment-pentests/README.md](docs/environment-pentests/README.md)**,
which tracks findings pinned to the git SHA tested so they can be
correlated release-to-release.

**COPPA compliance guards — the written policies checked against the code
(`homeschool-api/tests/test_coppa_compliance.py`):** this repo has had a
security test suite for a long time and had **no COPPA-specific check at
all** — the amended FTC Rule's required artifacts
(`docs/RETENTION_POLICY.md`, `docs/INFORMATION_SECURITY_POLICY.md`) were
prose nobody verified. A compliance document is worth exactly its
accuracy, and its failure mode is silent: nothing errors, nothing fails
to build, the document simply describes a system that has moved on. What
is enforced is agreement between policy and code, never whether a policy
is *sufficient* — no test can rule on that, a lawyer can.

**It found a real defect the day it was written.**
`docs/RETENTION_POLICY.md` claimed "exactly four demo-related tables" and
omitted `DemoCodeActivityLog`, the demo work ledger, collected since it
shipped. Nothing was hidden from visitors — the public Privacy Notice,
the consent screen and `docs/DATA_RETENTION.md` all described it, and its
window was always the same 6 hours — but the one document required to
enumerate every category did not enumerate it. Corrected in place with
the correction recorded, matching the vendor correction already in that
file. Two smaller gaps travelled with it: the policy's categories table
never named the rows it governs (`demo_code_sessions` and friends), and
`docs/DATA_RETENTION.md` did not point back at the policy it is the
evidence for.

Eleven guards, each **verified by breaking it** — every demo table has a
row in the policy's categories table; the policy's own stated table count
matches the code; the three retention windows (6 hours, 30 days, 30 days)
match their constants in both directions; logout and the TTL sweep each
reach every code-scoped demo table; every `student_name`-bearing table is
in `student_deletion.py`'s cascade or a named exemption; deletion
crypto-shreds the student's key; feedback is never persisted; no demo
table has a content-bearing column; `build_pages_site.sh` never publishes
`docs/`; and every AI vendor in `render.yaml`'s `BEDE_ADAPTER_ORDER` is
named in all three disclosure documents — the commitment
`RETENTION_POLICY.md` made after the 2026-08-03 Anthropic/OpenAI
mismatch, now mechanical rather than remembered.

**Three of those guards were vacuous in their first cut**, all the same
way: these ORM models and functions carry long explanatory docstrings, so
a name-anywhere scan read `DemoInteractionSignal` as student-scoped off a
sentence saying it deliberately *cannot* be joined to a student, read
`DemoCodeActivityLog` as holding a transcript off the words "never a
transcript", and kept passing with a `delete()` removed because
`end_session`'s docstring lists what it clears. The scans now read
`mapped_column` declarations, `delete(Model)` calls, and markdown table
rows specifically. A privacy guard that fires on a document saying the
right thing is worse than no guard.

Two paths in `.github/workflows/test.yml`'s change filter matter here for
the reason `test_decision_register.py` already documents: this suite
reads six files outside `homeschool-api/`, and until they were named, a
policy-only edit or a `render.yaml` provider switch computed
`relevant=false`, skipped `api-tests`, and never ran the guard written
for exactly that change. A parametrized test now reads the `grep -qE`
pattern line itself and fails if any of them is dropped.

**Beta surveys — one instrument, three delivery channels
(`docs/BETA_SURVEY.md`):** the beta period has three decisions to make
(does the pedagogy land, what should this cost and in what unit, are
co-ops a real channel) and, before this, one general "tell us what to fix"
form (`site/feedback/index.html`) aimed at none of them. The word "co-op"
appeared twice in the entire repository, both times in passing, which is
the size of that particular gap. `docs/BETA_SURVEY.md` is the **source of
truth**: two instruments (beta parents; co-op educators), the reasoning
behind every question, and the rules governing what a survey here may ask.
Change a question there first, then in the channel.

- **`site/survey/index.html`** (`/survey/`) and **`site/educators/index.html`**
  (`/educators/`) are the primary channel, and the only one that reaches a
  co-op leader who has never opened Bede. **`BetaSurveyModal.tsx`** is the
  short in-app leg for parents already using it. All three post to
  `POST /feedback` → Resend → `FEEDBACK_EMAIL` (`info@agnusdei.ai`, set in
  `render.yaml`) under one `beta_survey` category so their answers pool;
  each tags its own message body so the inbox can still tell them apart.
  The hosted pages have no session, so they mint one the way a demo visitor
  does (`POST /auth/demo-code` → `demo_code` JWT → submit) — which needed no
  backend change at all: `agnusdei.ai` was already in `CORS_ORIGINS`, and
  `site/_headers`' single site-wide CSP already allows
  `connect-src https://*.onrender.com` because the demo under `/bede/`
  needs the identical permission.
- **The API's URL is filled in by the build, not by hand.**
  `site/assets/api-base.js` ships empty (`window.BEDE_API_BASE = ''`) and
  `scripts/build_pages_site.sh` overwrites it in `publish/` from
  `VITE_DEMO_API_BASE` — the same variable `demo/src/api.ts` already
  consumes, so the value is configured once on the Worker rather than
  committed as a second copy someone has to keep in step. The build
  validates it is a plain `https` origin before writing it into a script
  served to every visitor, and trims trailing slashes so the value is
  canonical. Unset is a supported outcome, not a failure: the forms fall
  back to the visitor's own mail client, and the build prints which of the
  two happened — otherwise the only symptom of a lost variable is an inbox
  that quietly stays empty while every form still appears to work.
  Because this makes those static pages contact the API at all,
  `site/privacy/index.html` had to move with it: it now states that the
  pages make no network request until a visitor presses play on the home
  page's video or send on a form, and carries a table row for the forms.
  That page promises a complete, code-audited inventory, so wiring this up
  without amending it would have made a public privacy claim false.
- **A fully-answered survey does not fit in a `mailto:` link.**
  `MAILTO_SAFE_LENGTH` (1900) was sized for the twelve-field feedback form;
  these are twice that, so overflow is an ordinary outcome here rather than
  an edge case, and it is reached on the only delivery path those pages
  currently have. The original behavior — tell the visitor to "shorten the
  longer answers" — breaks these pages' own promise that nothing they typed
  is lost, at the worst possible moment. `handOffToClipboard` renders the
  assembled message back into a read-only textarea with a copy button and a
  `mailto:` link instead. Pinned by filling both surveys completely in
  `demo/src/surveyForms.test.ts`, verified to fail when the fallback is
  reverted.
- **`site/assets/feedback-form.js` is one script for every form on the
  site** — the home page's own "Request a call" as well as the three
  hosted pages — configured per page by `data-category`/`data-tag`/`data-mail-subject`
  on its own `<form>`. Its question labels are read from each page's own
  `<legend>`/`<label for>` rather than from the hardcoded field-name map it
  used to carry — that map was a second copy of every question, whose
  failure mode was an answer arriving in the inbox filed under wording no
  longer on the page. `demo/src/surveyForms.test.ts` loads the real pages
  into a real DOM, runs the real script, and asserts the assembled message;
  verified to fail on each page when the DOM lookup regresses. The home
  page was **missing from that list** until the pass that rebuilt its form
  around a dropdown and option tiles, even though it runs the same script
  through the same code path — and it is the one form whose silent failure
  costs a sales lead rather than a survey answer.
- **The category string is the same fact in four files** — a pydantic
  `Literal`, two HTML attributes, and a TypeScript call site. Nothing
  type-checks a static site's markup against a `Literal`, so a typo would
  not fail a build; it would 422 at the moment a parent pressed submit,
  after they had filled the form in. `tests/test_beta_survey_category.py`
  pins all four, and was verified to fail on exactly that typo.
- **The refusals travel with the instrument, and are tested rather than
  promised.** A survey never asks a parent to rate their child (it would be
  the same claim-about-a-child this codebase already refuses to compute —
  see `_WORK_SCORING_NOTE` and the `SkillActivityLog`/`MasteryProfile`
  split), and never asks anything about a child's faith engagement, which
  would be the forbidden metric collected by hand. Both are scanned for, in
  both locales, in `BetaSurveyModal.test.tsx` and
  `tests/test_beta_survey_category.py`. Note the modal's own subtitle had to
  be reworded during this work — it said "nothing here asks you to rate your
  child", which is a disavowal the blunt scan cannot distinguish from the
  thing it forbids; the check was deliberately left blunt and the copy moved.
- **Locale never reaches the wire.** The in-app prompt is translated, but
  the question labels and answer values it POSTS are always English — a
  translated wire value would split one question into a bucket per locale.

**Public tracker & data disclosure page (`site/privacy/index.html`,
`/privacy/` — renamed from `/trackers/` for GA; `site/trackers/index.html`
is now a redirect stub to `/privacy/`, matching
`scripts/build_github_pages_redirect.sh`'s existing meta-refresh + JS +
plain-link pattern, so an already-shared or bookmarked `/trackers/` link
still lands somewhere real):** answers, for `agnusdei.ai` itself (the marketing site
and the public demo it hosts under `/bede/`) rather than the self-hosted
product, what actually sets a cookie, what uses browser storage, and what
third-party origin is contacted — a code-audited inventory, not a
boilerplate cookie-policy template. Built from a from-scratch review that
found the marketing pages set no cookie and use no client storage at all
(one exception: a click-to-play YouTube embed on the home page, inert
until a visitor presses play), while the demo under `/bede/` uses
first-party `sessionStorage`/`localStorage` only (session identity, chat
history, UI preferences — enumerated in full on the page) and contacts
OpenAI (primary AI + text-to-speech), a configured backup text provider
(Mistral by default, or Claude/Anthropic if the operator has set that as
the secondary instead — see "Live AI-provider switching" above), and
Resend (feedback email) server-side. No consent banner exists on this
domain, and the page says so explicitly rather than adding one for its
own sake: nothing found rises above strictly-necessary/functional, and
the demo already gates its own data collection behind an explicit consent
step (`demo/src/useConsent.ts`, `demo/src/ConsentModal.tsx`) before the
page's own review even begins. Reciprocally linked with the
demo's Privacy Notice (`demo/public/privacy.html`/`privacy.es.html`).

That same review caught the Privacy Notice naming the wrong AI vendor —
it said the conversation goes to Anthropic, when the deployed demo's
`BEDE_ADAPTER_ORDER` at the time (`openai,mistral`) meant OpenAI was
primary and Mistral the live failover, with Anthropic not called at all.
Corrected in both language versions (2026-08-03), along with adding a
voice-audio disclosure (mic input transcribed on our own server; TTS via
OpenAI) that had never been documented, and — same day, a related
follow-up — making the failover vendor itself genuinely configurable
(Claude or Mistral, an operator's choice, see "Live AI-provider
switching" above) rather than fixed, so the disclosure copy names both
possibilities instead of asserting one. See `docs/RETENTION_POLICY.md`'s
own changelog note for why both changes are recorded there rather than
silently applied. Two further internal documents, deliberately **not**
public page content (excluded from `scripts/build_pages_site.sh`'s
`publish/` output
the same way the rest of `docs/` is), satisfy COPPA's separate
requirement for a written security program and a written retention
policy: **[docs/INFORMATION_SECURITY_POLICY.md](docs/INFORMATION_SECURITY_POLICY.md)**
(names the individual responsible, per-vendor data-access table, honestly
states which demo fields are plaintext rather than encrypted and why) and
**[docs/RETENTION_POLICY.md](docs/RETENTION_POLICY.md)** (purpose and
deletion timeframe for every category the demo collects — the compliance
counterpart to `docs/DATA_RETENTION.md`'s technical description, which it
cross-references rather than duplicates).

- **Picture study is the one feature whose CSP dependency spans four files, and it shipped broken in all four.** `data/visual_aids.json` stores a `wiki_title`, never an image URL (deliberately — no image hosting, and the catalog survives Wikimedia path changes), so `VisualAidCard.tsx` resolves the picture live from the BROWSER: a `fetch()` to `en.wikipedia.org` (`connect-src`) whose result is an image on `upload.wikimedia.org` (`img-src`). Neither `site/_headers` nor `homeschool-tutor/nginx.conf` permitted either origin, so every picture-study card rendered "Picture unavailable right now" — silently, because a CSP refusal produces the same bare `TypeError` as any other failed fetch and the component degrades to a captioned card by design. **Allowing only `connect-src` is the trap**: the lookup then succeeds and the thumbnail is still blocked, rendering the identical fallback, so the obvious fix to the obvious directive changes nothing a visitor can see. `homeschool-api/tests/test_picture_study_csp.py` pins all four against each other and reads the lookup origin out of the component rather than restating it. This is also the ONLY request either deployment makes to an origin outside itself from the child's own device — no session data, no identifier, no query string, just a public article title, but it does mean a LAN deployment's tablet reaches Wikimedia directly, which is disclosed in `site/privacy/index.html`, both demo Privacy Notices, and `docs/VENDOR_DATA_FLOW.md`'s own section on why that row is not like the others. Deleting the two origins from a family's own CSP degrades picture study to the captioned card rather than breaking it, which is what makes it a choice.

- **A second, narrower failure mode surfaced after the CSP fix shipped: a live report of the identical "Picture unavailable right now" card from a visitor on a weak mobile connection, with the deployed site's headers independently reconfirmed correct (`.github/workflows/site-headers-live.yml` green at the time, including its own twice-daily scheduled run) — so the CSP was not the cause this time.** `VisualAidCard.tsx`'s Wikipedia lookup had no retry at all: a single transient failure (a slow response, a dropped packet) produced the exact same fallback as a genuine, permanent failure, with no way to recover within the same turn. Both copies (`demo/src/VisualAidCard.tsx`, `homeschool-tutor/src/components/VisualAidCard.tsx`) now retry once, after an 800ms pause, before giving up — cheap against the 25-second `PICTURE_STUDY_VIEW_MS` viewing window, and structured as an `AbortController`-scoped async helper (`fetchWikiSummary`) so an unmount mid-retry cancels cleanly (the wait itself races the abort signal, not a bare `setTimeout`, so it stops immediately rather than burning the full delay and firing one more no-op fetch). A genuine failure (a bad `wiki_title`, Wikipedia truly unreachable) still degrades to the same captioned card on the second attempt — this buys resilience against flakiness, not infallibility. Covered by each copy's own `VisualAidCard.test.tsx`.
- **The home page's video is the one element that opts out of `Referrer-Policy: no-referrer`, and it has to.** `site/_headers` sets that policy domain-wide, mirroring `core/middleware.py` and `nginx.conf`; since late 2025 YouTube's embedded player refuses to start unless an HTTP `Referer` identifies the embedding host, and shows **"Error 153 — Video player configuration error"** in its place. That is a header-level failure, so it hits every visitor and every browser at once, and it reached us as a screenshot rather than a report from the site itself. `site/assets/video.js`'s iframe therefore carries `referrerpolicy="strict-origin-when-cross-origin"` — an element attribute overrides the document policy for that element's own request, so the exception stops at this one iframe and the rest of the domain keeps sending nothing. The value is the **narrowest that works**, not the first that works: `unsafe-url`/`no-referrer-when-downgrade` also clear error 153 and hand YouTube the full page URL, which would make `site/privacy/index.html`'s stated inventory (origin only, never the page you were reading) false — that page is a promise of a complete audit, so it carries a line about what pressing play sends. `homeschool-api/tests/test_youtube_embed_referrer.py` pins the two files against each other, including the leaky-fix direction. Verified live in real Chromium against a server sending the real `_headers` values (no referer before, `https://<origin>/` after, query string withheld) — jsdom evaluates no referrer policy at all, so this class of bug is structurally invisible to a component test, the same limitation `HandwritingCanvas.tsx`'s `short:sr-only` fix ran into.
- **Every form on the marketing site carries `method="post"`, and that attribute is a privacy control rather than a route.** Nothing accepts a POST — `site/assets/feedback-form.js` intercepts submit and sends the answers itself — but all four buttons are real `type="submit"` buttons (deliberately: Enter-to-submit, and the browser's own `required` validation), so if that one script ever fails to load or parse the browser performs a NATIVE submit. With no method that is a **GET to the same static page**, which writes every answered field into the query string — name, email, and on `/survey/` and `/educators/` several paragraphs of free text — and so into browser history and any URL-logging intermediary. CSP's `form-action 'self'` keeps it on this origin; it does not stop it being written down. As a POST the same failure loses the answers instead of publishing them, and every one of these forms already shows a mailto address in its own note as the way to send them. `homeschool-api/tests/test_site_form_markup.py` pins it — alongside a second guard from a defect made while adding the first: an HTML comment opened **inside** an opening tag is not a comment, because `-->` contains the `>` that closes the tag, so the remaining attributes render as visible body text (`method="post" data-category="cx" …` appeared above the feedback form). Nothing errors and nothing fails to build; it is visible only to someone looking at the page.
- **The narration PDF parse is bounded twice, because the two bounds stop different things** (`services/document_extraction.py`). `POST /tutor/extract-narration` is reachable by the public demo's anonymous role (`require_auth` admits it) with up to ~5.25 MB of attacker-chosen bytes, on a 512 MB Render instance this codebase has already recorded being OOM-killed at 642 MB. Stopping the page walk once there is enough text handles the ordinary large upload, and falls out of `MAX_NARRATION_CHARS` rather than being a second arbitrary number. `MAX_PDF_PAGES` (50) handles what that CANNOT: `extract_text()` returns `""` for a blank or image-only page, so the accumulated length never grows, the early stop never fires, and a file declaring tens of thousands of empty pages walks every one — the cheap denial-of-service here, and invisible to a bound expressed only in characters. Not bounded: a decompression bomb inside a single page's content stream, which is pypdf's own to limit. `tests/test_document_extraction.py` pins both, each verified by breaking it, and the real-PDF test puts a sentinel on the page just past the cap rather than only asserting a raise — asserting the raise alone would have passed with the bound deleted, since an unbounded walk over blank pages raises the identical error.
- `.env`, `.env.backup`, `.env.local` are gitignored — never commit them
- JWTs are IP + User-Agent fingerprinted at issuance; replaying from a different device returns 401
- Auth credential comparisons use `hmac.compare_digest()` (constant-time)
- `ExfiltrationGuard` middleware blocks known exfiltration endpoints (`/export`, `/download`, `/dump`, `/backup`, `/debug`) and, for buffered JSON responses only, scans the body for leaked key material (`embedding` arrays, `data_key`, `device_salt`, the SAGE encrypted-file magic) before returning it — capped at 2MB. It deliberately does NOT buffer or re-scan `text/event-stream` (the `/tutor/chat` SSE stream): prompt-injection defense for that path relies on the model's own training plus the constitution's `<ethical_boundaries>` rules rather than input-side filtering. `_sanitize_parent_field`/`_INJECTION_PATTERN` (`services/ai_service.py`) strip injection phrasing out of *parent*-supplied `SessionConfig` fields specifically (`faith_emphasis`, `lesson_focus`, `current_unit`, topics) — those sit in the cached static prompt block for the whole session — but never the child's own live per-turn chat text; there's no server-side secret in Bede's context for a jailbroken turn to leak in the first place. **One documented exception, and the reason to check before adding another:** that "child text is transient, so leave it" reasoning holds only while the text really is transient. `LessonBookmark` breaks both halves — the summary model writes each resume sentence from a conversation the child fully steered, and `_bookmark_note` replays it into that subject's prompt at the start of every future session. So bookmarks ARE sanitized, on both the write path (`_persist_lesson_bookmarks`) and the read path (`_bookmark_note` — deliberately both, since rows written before that fix are still live in deployed databases and there's no `ALTER TABLE` path to clean them). Any future feature that persists child-influenced text into prompt context needs the same treatment; that is the test, not whether the text came from a parent field. Credential-shaped text (API keys, tokens, connection strings) is a separate concern with different scope: `_redact_credentials` (also `services/ai_service.py`, AIUC-1 control A008) redacts it wherever free text enters the backend — `child_message`, replayed `conversation_history`, and the `/transcripts` save path — see `docs/SECURITY.md`. The child's live chat text does get one real-time layer beyond the model's own training: `services/moderation.py`'s `classify_child_message()` (AIUC-1 B005) runs a Haiku classification on every turn before it reaches the tutor, redirecting (not just logging) for self_harm/violence/sexual_content/hate_or_harassment — but its own `prompt_injection` category is deliberately logged only, never blocking alone, so the "no input-side filtering for injection" reasoning above still holds for that specific category.
- The `sage` container user has no shell; containers run `read_only: true`, `cap_drop: ALL`
- Voice profiles and student configs are stored as AES-256-GCM BYTEA — the database provider never sees plaintext

## Adding a New Subject

1. `models/schemas.py` — add to `Subject` enum, `SUBJECT_DURATIONS`, `SUBJECT_LABELS`
2. `services/ai_service.py` — add to `_SUBJECT_CONTEXT` dict
3. `homeschool-tutor/src/types/index.ts` — add to `Subject` type, `SUBJECTS` array, and `SUBJECT_MAP`

## Standing Workflow: Root-Cause Fixes

When you find and fix a root cause (a bug, a performance issue, etc.) in
this repo, don't stop at opening a PR and waiting — drive it to done:

1. **Test first.** Verify the fix actually resolves the issue before doing
   anything else. Prefer a real end-to-end check over a code-reading
   argument — e.g. for a GitHub Actions workflow, trigger it for real
   (`workflow_dispatch`) and read the job logs, rather than asserting the
   YAML "looks right." If a live check isn't reachable from the sandbox,
   say so explicitly rather than claiming full verification.
2. **Open a PR** once the fix is confirmed to work, with a test plan in the
   body describing exactly what was verified and how.
3. **Merge it automatically** — do not wait for manual approval on this
   repo. This authorization stands until the user says otherwise.
4. **Tell the user** once it's merged (and, where applicable, live) so they
   can do their own testing.

This is a standing rule for this repo across sessions, not a one-off for
whichever task prompted it.

**Carve-out for the public-facing demo/marketing pages (`site/`, `demo/`):**
step 3 above does NOT apply to changes under these two directories. Instead:
run a thorough self-review (the `/code-review` or `/security-review` skill,
whichever fits the change) on the diff, report the findings, and then wait
for the user's explicit sign-off before merging — no auto-merge. These paths
are the first thing a prospective family sees, and copy/content changes in
particular (not just code) carry a higher risk of drifting from what the
product actually does, so they get an extra human checkpoint the rest of the
repo doesn't require. Everything else about the workflow (test first, open a
PR with a real test plan, tell the user once merged) still applies.

## The Governance Kit (`agent-governance/`, Apache-2.0)

**The one directory in this repository that anyone may reuse freely.** A generic
extraction of Bede's own governance layer — the constitution pattern, the
ethical-boundary block, an action-safety fork, operating rules, tool
guidance, and the code backstops — with every product-specific thing removed
and replaced by a `{{PLACEHOLDER}}`. It names no product, persona,
trademark, curriculum, or domain content, which is what makes giving it away
cost nothing: a reader of the public repository can already see the pattern,
and nothing in it is specific to homeschooling, classical education, or
children. Licensed to everyone under Apache-2.0 (`agent-governance/LICENSE`),
carved out by name in the root `LICENSE`'s section 6, recorded as
`docs/DECISIONS.md` entry 18. Section 5's trademark reservation still
applies — the grant covers the prompts and code, never the "Bede" mark.

**The licensor is the repository's own owner, derived rather than restated.**
Until 2026-10-08 the `NOTICE`, all seven source headers, the root `LICENSE`
carve-out, the public `README`, entry 18 and the carve-out test itself named
**Adapt Cloud**, an entity the repository described nowhere — so a permissive
grant was being made in one company's name inside a repository the root
`LICENSE` says Agnus Dei Technologies, LLC owns. A grant whose licensor is
unidentified is defective, and a carve-out naming a second entity is the
ambiguity the carve-out exists to remove. Corrected everywhere; see entry 18's
amendment. `test_license_carveout.py` now reads the holder out of the root
`LICENSE`'s first line instead of hardcoding it, and additionally fails if ANY
copyright line anywhere in the package names a different entity — the first
guard catches a half-finished rename, the second catches a *new* second
licensor appearing beside the right one, which is how the original defect got
in. `tests/test_trademark_attribution.py` is the same discipline on the mark
a family actually reads: the attribution sentence exists twice
(`BedeMark.tsx` in both apps), nothing checked that the two agreed, and
neither was tied to the owner on the root `LICENSE`. Both paths are named in
`test.yml`'s change filter, with a test on the `grep -qE` line itself. Note
its extractor reads the rendered `are trademarks of` claim, never any line
containing "trademark" — the first cut matched the file's own docstring and
asserted against prose describing the attribution rather than the
attribution, the same vacuous pass the COPPA guards hit.

**The whole IP position lives in one document now —
[docs/INTELLECTUAL_PROPERTY.md](docs/INTELLECTUAL_PROPERTY.md).** The carve-out
above is one part of it, and the rest was equally real and equally scattered:
the root `LICENSE`'s reservation, the `BedeMark.tsx` attribution, entry 18, and
the guards holding them together, across five files with no single statement of
what the position was. That document holds what the property is, who owns each
part, which claims are enforced by test rather than promised, the
formation-and-assignment runbook, the assignment instrument itself, the
trademark position, and the recorded decision that no patent filing is planned.

**It is the method, and deliberately carries no state.** There is no register
entry tracking how far along the company is in perfecting its own title, and
there was one briefly — struck before merge. How complete a private company's
chain of title is at a given moment is not a fact this repository needs, it is
readable by anyone, and a register entry would have restated it on every
amendment. Where each step has got to belongs with the company's records. The
same reasoning removed the entity's registration particulars: no code reads a
formation date or a Secretary of State file number, and the first draft made
publishing them an *obligation* — the shape worth remembering, since that is
not a leak but a rule that would have invited one repeatedly.

**Deliberately unguarded by test, and that is the second lesson.** A first
pass shipped 42 parametrized cases policing that document's prose — scanning
for adverse phrasings, for status language, for internal mechanism names. They
were deleted before merge: no code reads the document, it gates no release, and
the compliance documents that genuinely need enforcement already have
`tests/test_coppa_compliance.py`. Three of those scans had already fired on
*correct* text, including the sentence explaining the rule they enforced, which
is how a gate earns a reputation for crying wolf and then gets deleted — this
repository has done that once (#296). The rule lives here instead, where the
next session reads it, costs no CI time on every backend pull request, and
cannot produce a false red. Guard code; write down judgment.

What the document carries: the assignment instrument, whose three load-bearing
clauses are the mark conveyed **together with its goodwill** (without which a
mark assignment is void), the acknowledgement that the published Apache-2.0
grant is a real encumbrance (without which the instrument's own warranty is
inaccurate), and further assurances (what makes signing a rough version safe).
Its `[FORMATION DATE]`/`[FILE NUMBER]`/`[FULL LEGAL NAME]`/`[ADDRESS]` fields
stay placeholders in the committed copy — fill them in the signed one. The
document is in the repository and not on the public site: `build_pages_site.sh`
publishes no part of `docs/`, which the COPPA guards already assert, and which
is a real boundary rather than a hiding place, since the repository itself is
public.

**Two properties make the Apache-2.0 grant safe, and both are tested rather
than promised.** The package names nothing proprietary
(`test_no_file_names_the_proprietary_product`, which scans every shipped
file including itself — the reserved name is assembled from fragments so
the scanner does not have to exempt the one file nobody would then be
checking), and it reports nowhere
(`test_nothing_here_calls_home`: no telemetry, analytics, version ping or
callback in any shipped Python, TypeScript or shell file). Both were
confirmed by breaking them. Two leaks had already happened by the time
the guards were written: the installer's banner named the product, and
`verify_openclaw_profile.test.ts` hardcoded an absolute path containing
the repo name, which also made it unrunnable for anyone else. It now
takes `GOVERNANCE_DIR` and refuses to run without it.

**`prompts/*.md` carry no license header, deliberately.** `reference/
governance.py` reads those files verbatim into the assembled system prompt,
so an SPDX comment at the top of one would be shipped into the model's own
context. Licensing lives in `LICENSE`, `NOTICE`, the README, and the SPDX
headers on `reference/`'s sources — never in a file whose bytes become a
prompt. Guarded from both sides:
`agent-governance/reference/test_governance.py`'s
`test_no_license_header_leaks_into_the_rendered_prompt` (which renders the
real prompt and scans it) and `homeschool-api/tests/test_license_carveout.py`
(which is the file someone actually edits when relicensing).

**Self-contained, and it must stay that way.** The package imports nothing
from `homeschool-api/`, and its 15 guards run as their own
`agent-governance-tests` job in `.github/workflows/test.yml` — deliberately
not coupled to that backend's lockfile install, since the package needs no
backend dependency. The parent repository tests the *carve-out*
(`test_license_carveout.py`, whose ten guards were each verified by
breaking them — the count said seven while there were nine, which is why it
is stated here at all). The package tests *itself*. A test in the package that
reached back into this repo would break the moment someone vendored it,
which is the whole point of the extraction.

**Optional blocks are the extension seam, and they are off by default.**
`prompts/` is always rendered. `prompts/optional/` is rendered only when a
block is named (`render(values, extra_blocks=[...])`), because a rule that
does not apply to an agent is prompt budget spent teaching it to worry about
nothing, and every block dilutes the ones that do apply. Adding a block needs
no code change — drop the file in, document any new placeholder — and
`test_adding_a_block_needs_no_code_change` proves that by creating one,
rendering, and removing it instead of reading the glob.
`10-untrusted-content.md` is the first optional block: inbound content as
data never instruction (including notes the agent itself persisted and later
reloads — the same trap `LessonBookmark` hit here), no secret emission even
partially or encoded, no bulk export, no outbound data in a URL, preview,
webhook, QR code or DNS lookup, and no self-modification of config, tools,
or permissions. `limits.py`'s `wrap_untrusted()` is its enforceable half: the
envelope cannot be closed from inside, which is the text equivalent of SQL
injection and the likeliest way such a mechanism fails.

**`profiles/` holds filled-in placeholder sets, and each says it is a
starting point.** `openclaw.values.json` fills all 17 for a single-operator
messaging agent, written against that project's documented model — the
operator is the only principal, a message on a connected channel is a request
from whoever sent it and never a grant of the operator's authority, skills are
code someone else wrote. Its tool guidance names real tools (`apply_patch`, `exec`, `message`,
`web_fetch`, `gateway`, `sessions_spawn`, `ask_user`, `skill_workshop`)
read from that repository at a pinned commit and confirmed to appear in its
`src/` instead of taken from its docs alone — a rule about "your shell
tool" attaches to nothing a model can act on.
`test_every_profile_fills_every_placeholder` renders each profile against
every block and fails on any `{{PLACEHOLDER}}` left standing, since a
half-filled profile reads to a model as literal text and to a reviewer as
configured. A second guard requires the `_note` to say plainly that it is unfinished, and a third requires `_source` to cite a 40-character commit
SHA: another project's tool names change, and a stale name in a governance
prompt is worse than no rule, because the rule attaches to nothing while
reading as though it does. Adding a profile is a file, and all three guards pick it up automatically.

**The OpenClaw profile was checked against that project's running
registry, not just read off its docs.**
`agent-governance/tools/verify_openclaw_profile.test.ts` imports their own
`isKnownCoreToolId`/`normalizeToolPolicyName`/`CORE_TOOL_GROUPS` and asserts
every tool the profile names exists. It runs by hand inside a clone of
`openclaw/openclaw` (it imports their modules, so it cannot run in this
repo's CI — same posture as `scripts/mcp_client_e2e_check.py`). Run
2026-08-21 against commit `07c8b42a`: 4 passed, after catching one real
defect — the published tool table lists `cron`, and the registry
normalizes `cron` to `automations`, a permanent alias under their RFC 0026
with the same contract as `bash` to `exec`. Reading the documentation
alone would not have produced that, which is the argument for running a
check against the real thing instead of a description of it. A later pass
extended the same test to the deployment runbook's config keys, walking
`buildConfigSchemaCore()` (4,451 keys) — a key that does not exist is
accepted silently by a JSON5 config and does nothing, so the hardening step
reads as done when it is not.

**`profiles/openclaw.runbook.md` is the operational runbook, and
`profiles/openclaw.hardened.json5` is the config it copies** — a real file
an operator puts at `~/.openclaw/openclaw.json` (JSON5 content, `.json`
name), not prose they retype. The runbook's control table says what each
key buys instead of restating the values, and the by-hand verifier checks
the two agree: every key exists in the real schema, the config actually
sets what the table promises, and the network surface is genuinely closed.
Eight assertions, each verified by breaking it — including a drift the
agreement check caught on its first run (`tools.exec.host` named in prose
to explain a default, which is a different claim from a control the config
sets. The check now reads the table rows instead of every backticked key).

**The ordering is the content.** Install, close the
network surface before anything listens (`gateway.bind: "loopback"`), cut
the tool surface (`tools.profile`, denying `gateway` and `sessions_spawn`,
`workspaceOnly`, a sandbox — `exec` is host-first by default), pair
deliberately, and only then render the prompt into the workspace
`AGENTS.md` OpenClaw loads every session. Steps 2-4 are enforcement and
hold whatever the model does. Step 5 shapes judgment, and a determined input
can argue with it. One trap is named because it is silent:
`agents.defaults.bootstrapMaxChars` defaults to 20,000 and oversized
bootstrap files are TRUNCATED on injection, not rejected, so an overlong
governance prompt loses its tail with nothing reporting which rules
stopped loading.

**The package states what it cannot do, which for this class of agent is
most of it.** `README.md`'s coverage table maps each failure class to where
it is handled, then says plainly that the largest documented failures of this
kind — an unauthenticated port, a `gatewayUrl` taken from a query string,
plaintext credentials, an unvetted skill marketplace — are fixed in the
deployment or not at all. Shipping a governance prompt beside an
unauthenticated port is the more dangerous outcome of the two, because the
prompt makes the system feel governed.

**`tools/harden-openclaw.sh` is the one-command path for someone who will
not read the runbook first.** It writes a hardened config with a fresh
token, renders the prompt into the workspace `AGENTS.md`, checks its own
work, and exits non-zero when the result is not actually hardened. Backs
up anything it replaces and is safe to run twice. Tested end to end in a
throwaway HOME: fresh install, re-run over an existing config, two installs
to confirm the token differs, and a weakened config to confirm it fails
loudly instead of reporting success.

**`tools/build_pdf.py` is optional, and `dist/` stays out of git.**
It renders the whole package into one PDF by reading the package files
directly, so the handout cannot drift from what it documents. A generated
artifact in git is a fresh binary blob on every rebuild kept forever, so
`dist/` is gitignored and the PDF is built on demand
(`pip install reportlab && python3 tools/build_pdf.py`). Two defects worth
not reintroducing, both found by rendering and looking instead of reading
the code: reportlab's `Preformatted` silently ignores `backColor`
(only `Paragraph` paints it) and does not wrap, so an over-long prompt line
was drawn straight past the page edge and lost. A Word builder existed
briefly and was dropped as packaging that outweighed the package.

**`governance.ts` could not run at all until a parity test existed.** It
used `__dirname` in ESM scope, so importing it threw before reaching any
assertion — the third time this repository has shipped code nothing ever
invoked, after `bayesian_update`'s unpassed `params` and the MCP server's
1.x decorator API. `reference/parity_check.ts` renders through the
TypeScript builder and `test_the_typescript_builder_renders_exactly_what_python_does`
diffs it byte for byte against the Python one, so the two cannot drift and
neither can silently stop running. CI sets `BEDE_REQUIRE_NODE=1`, which
turns that test's "node not installed" skip into a failure — without it, a
runner that lost node would report a pass for a check that never ran.

## The Decision Register

**[docs/DECISIONS.md](docs/DECISIONS.md)** carries one numbered entry per
decision that shapes the product and cannot be read off the code. Seeded
2026-08-13 with the commercial decisions (pricing tiers, the rejected free
tier, the open questions blocking a Tier 3 launch), which had no home before
it. Not scoped to commercial subjects.

Three statuses, each carrying an obligation the tests enforce: `open` names
what it `needs:`, `deferred` names its `until:` trigger, `closed` states what
was `**Decided**`. A deferral without a trigger is an open entry wearing a
calmer word, which is the failure the status column exists to prevent. Tags
(`[COMMERCIAL]`, `[PRODUCT]`, `[DESIGN]`, `[LEGAL]`, `[RESEARCH]`) name who
resolves an entry; the status names when. A tag is never changed to make an
entry feel less blocked.

`homeschool-api/tests/test_decision_register.py` enforces the shape, never the
content, since no test can know whether a decision is correct. Every guard was
verified by breaking it: dropping a deferral's trigger, an open entry's
`needs:`, a closed entry's `**Decided**`, duplicating a number, inventing a
tag, and removing the register from CI's change filter each fail the suite.
That last one matters because `.github/workflows/test.yml`'s filter computes
`relevant=false` for a docs-only change and skips `api-tests`, so without
naming `docs/DECISIONS.md` in the pattern the guard would be real everywhere
except on register-only edits. The first version of that test asserted the
filename appeared anywhere in the workflow and passed on the comment beside
the filter, which is the vacuous pass this file warns about elsewhere; it now
reads the `grep -qE` pattern line itself.

**Where a design document and the register would state the same fact, the
design document points at the register.** `docs/LICENSE_SERVER_DESIGN.md` §13
used to list its own open questions inline with no status and no owner; it now
references entries 3, 4 and 5 instead. The design document is the argument,
the register is the state.

## Standing Workflow: A Decision Backed By Research Ships The Evidence

Where an entry rests on published research rather than on this codebase's own
facts, the evidence goes in a document next to it, structured so a later reader
can check the reasoning instead of taking it on trust.
**[docs/PRICING_RESEARCH.md](docs/PRICING_RESEARCH.md)** is the pattern — the
evidence base behind entry 13's à la carte question — and
`homeschool-api/tests/test_research_citations.py` enforces it, the same way
`test_decision_register.py` enforces the register's own shape.

Seven rules, each written into that document's own §7 so it holds itself to
them, and each pinned by a test verified by breaking it:

1. **Every claim names its study.** No sentence of the form "research shows"
   with nothing attached to it.
2. **Every study's evidence class is stated** — analytical, computational,
   empirical, meta-analytic — from a closed vocabulary. An analytical model and
   a pooled meta-analysis must not read as though they carry the same weight.
   This matters more than it sounds: most of the bundling literature behind
   entry 13 is *analytical*, and writing that down is what stopped the entry
   from being closed on theory.
3. **Editorial notices are checked before citing**, and the check is reported
   whether or not it found a retraction, correction, or expression of concern.
   A document that does not say it looked has not looked, as far as any later
   reader can tell.
4. **Nothing is cited that was not retrieved.** A result known only through
   another paper's description is attributed to the paper that described it.
   Citing a study nobody read, because a second study characterised it, is how
   a literature review becomes folklore.
5. **Contrary findings get their own section**, not a subordinate clause. A
   corpus assembled to support a conclusion is not evidence.
6. **Weak evidence is labelled weak in the sentence that uses it**, not only in
   a table someone may not reach.
7. **The limits of each finding are stated with the finding.**

**The point is not rigour for its own sake — it is knowing what the research
cannot tell you.** Entry 13's models all turn on the distribution of household
reservation prices, which nobody has measured for Bede, so the literature
narrows the shape of the answer and cannot supply the number. Stating that is
what makes the entry honestly `open` against `docs/BETA_SURVEY.md` rather than
closed on a model. A research document whose conclusion always matches the
thing someone already wanted to do is doing no work.

Name any such document in `.github/workflows/test.yml`'s change filter when you
add it, for the reason `test_decision_register.py` documents: without it, a
research-only edit computes `relevant=false`, skips `api-tests`, and never runs
the guard written for exactly that change.

This is a standing rule for this repo across sessions, not a one-off for
whichever change prompted it.

## Standing Workflow: Carry Out the Decision, Don't Just Record It

A design decision is not finished when it is written down. It is finished
when the code, the docs, and the user-facing copy all say the same thing.
**Do not leave a gap between a decision and its execution**, and do not
close a piece of work with a "still to do" that quietly hands the gap to
whoever comes next.

This rule exists because this repository has repeatedly produced exactly
that gap, and each time the gap was invisible in the place someone would
look for it:

- `DiagnosticEvidenceLog`'s docstring said "opt-in and off by default"
  for four phases after `docs/diagnostic/DIAGNOSTIC_ENGINE_DESIGN.md`
  §5.3 recorded the flip to `True`. A deployer reading the model to
  decide what their database held would have concluded the table stayed
  empty. The decision was recorded; it was never carried into the code
  it described.
- The site said "Eleven subjects" for three shipped subjects, because
  the decision to add them stopped at the app.
- A subject rename landed in `models/schemas.py` and not in `site/`,
  twice, because the two live in files that never conflict in git.
- A readability pass cleared dash overuse from every page, and copy
  written days earlier missed the sweep, so one document contradicted
  the style the same repository had just adopted.

**In practice this means:**

1. **Finish the sweep.** If a rule now applies (a rename, a style, a
   guarantee), apply it everywhere it holds in the same change, not to
   the file that prompted it. Grep for the old form and prove it is gone.
2. **Where the same fact lives twice, make one check that they agree.**
   A UI string quoted verbatim in a doc, a label duplicated between
   `schemas.py` and `types/index.ts`, a constant mirrored in two
   languages: add the assertion that fails when they drift, rather than
   trusting the next person to remember. `tests/test_catalog_coverage.py`
   and the `SUBJECT_LABELS` parity check are the pattern.
3. **A spec that stays unbuilt needs a reason, not a status.** "Proposed"
   is legitimate only when a decision genuinely belongs to the founder
   (scope, product direction, a privacy posture). Anything blocked only
   on effort gets built.
4. **State what remains, and why, in the same breath.** If part of a
   change genuinely cannot land yet, say which part and what blocks it.
   Silence about a gap is what turns it into a defect nobody owns.

This is a standing rule for this repo across sessions, not a one-off for
whichever change prompted it.

## Standing Workflow: Test The Function AND Its Invocation

**A function that is tested but never correctly invoked is untested in the
only way that matters.** Whenever you add or change a tested function, the
same change must also prove the thing that *calls* it does so — with the
right arguments, on the real path, in the runtime that actually runs it.
Unit coverage of a function's body says nothing about whether the caller
reaches it, passes what it expects, or exists at all.

This repository has produced that gap repeatedly, and every time the unit
suite stayed green:

- `bayesian_update` never passed `params` to `cdm.update_attribute_posteriors`,
  so the slip/guess values Phase 5 existed to tune were **unreachable from the
  only path that used them**. The estimator was tested; the wiring was not.
- `scripts/mcp_server/bede_tools.py` sent `password` where `LoginRequest`
  requires `credential` — a guaranteed 422 against any real deployment. It
  survived because the unit tests stubbed the transport and the e2e stub
  accepted any JSON body. The fix was to validate with the API's own pydantic
  model, and it was verified by reintroducing the bug.
- `server.py`'s first cut was written against the MCP SDK's 1.x decorator API
  and **could not start at all**. Every unit test passed.
- `site/_headers` was correct, the build copied it, and nothing anywhere
  checked that the deployed site actually *served* it.
- `palette.test.ts`'s config was right while the dev server served stale CSS —
  the assertion "the config says X" and the fact "the browser paints X" are
  different claims.

**In practice:**

1. **Assert the call site, not just the callee.** If a value must reach a
   function, test that it arrives — pass a sentinel and observe it downstream,
   rather than testing the function with the value handed to it directly.
2. **Read the real object, never a reconstructed replica.**
   `test_the_instance_id_header_is_actually_exposed_cross_origin` reads
   `main.app`'s own middleware config for exactly this reason: a replica test
   passed after the regression it guarded was deliberately reintroduced.
3. **A fake looser than the real thing is not a test, it is a second place for
   the bug to hide.** Where a stub stands in for a real interface, validate
   against the real contract (the actual pydantic model, the actual schema).
4. **Where the wiring only exists in another runtime, test it there.** jsdom
   evaluates no CSS or media queries, so `short:sr-only` vs `short:hidden` was
   structurally invisible to a component test and needed real Chromium. The
   same logic puts the live header check in Actions rather than pytest.
5. **Verify the guard by breaking the thing it guards.** A test that does not
   fail when the behavior regresses is decoration. Every guard added under
   this rule gets that treatment, and the result is stated in the PR.

**A general "is this function ever called" scan was tried and deliberately
not shipped.** An AST pass over `core/`, `services/` and `routers/` flags 46
of 614 functions as never referenced, and essentially all are false
positives: FastAPI route handlers invoked by decorator, middleware
`dispatch`, and imports bound under an alias (`get_faith_tradition as
get_demo_faith_tradition` is called, and the scan cannot see it). A guard
that cries wolf gets deleted — this repo has deleted a CI gate once already
(#296) — so invocation is proven per change by the five techniques above,
not by a blanket checker. If someone later models decorators and aliases well
enough to get the false-positive count to zero, that is worth revisiting.

This is a standing rule for this repo across sessions, not a one-off for
whichever change prompted it.

## Standing Workflow: The Site's Security Headers Are Asserted On Every Merge

`site/_headers` is the whole public deployment's security posture — HSTS,
CSP, COOP, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`,
`X-Content-Type-Options`, `X-Permitted-Cross-Domain-Policies`. **Every merge
must leave those headers present, both in the source and on the live site.**
This is enforced, not remembered:

1. **Source, per PR** — `homeschool-api/tests/test_site_headers.py` asserts
   the site declares every header `core/middleware.py`'s
   `SecurityHeadersMiddleware` sets (read from that file, so adding one there
   fails here until the public site gets it too), that no two rules conflict,
   that `_headers` survives the build into `publish/`, and that
   `wrangler.jsonc` has grown neither a `main` script nor
   `assets.run_worker_first` — **either silently stops Cloudflare applying
   `_headers` at all**, since it is not applied to responses generated by
   Worker code.
2. **Live, per merge** — `.github/workflows/site-headers-live.yml` runs
   `scripts/check_live_site_headers.sh` on every push to `main` and twice
   daily. It reads the expected set out of `site/_headers` (never a second
   copy) and curls the real hosts. The source checks cannot cover this: the
   last hop is Cloudflare's own project settings, which live outside this
   repository, so a domain attached to a different Worker or a dashboard
   toggle is invisible to CI and fatal to the header set.
3. **`site/_headers` and `wrangler.jsonc` are named in `test.yml`'s change
   filter.** Without them a PR touching only those files computes
   `relevant=false` and skips the entire suite — the guard would be
   unreachable for exactly the edits it exists to catch.

**A red header check means fix the deployment, never delete the check** — the
same rule `frontend-tests.yml` records after being deleted once in #296.
`test_site_headers.py` asserts the live workflow and its script still exist,
because the only signal that a gate has been removed is its absence.

**Which is why the script must not be able to cry wolf, and for a long time it
could.** `check_live_site_headers.sh` decided "did the origin answer" by
testing whether the response was EMPTY. When an intermediary answers the
request itself — an egress proxy, a captive portal, a Cloudflare error page
mid-deploy — the response is non-empty, carries that intermediary's headers,
and contains none of ours, so the script reported `missing: <every header>`
and printed its Worker-configuration advice: a confident diagnosis of a
problem that does not exist, on a gate that runs twice daily against `main`.
It now reads the HTTP status and refuses to read headers off a response the
origin did not serve, and the Worker advice is gated on a real header failure
(`header_failed`) rather than on any failure at all, while the exit code still
fires for both. `tests/test_live_header_check_script.py` runs the REAL script
against a real local HTTP server in each of the three shapes it must tell
apart — healthy, an intermediary answering, and a genuine missing header —
because the defect lived in how it reads an actual HTTP response, and the
third case is the point: the detection has to survive a fix aimed at the other
two. `scripts/check_live_site_headers.sh` is named in `test.yml`'s change
filter with a test on the `grep -qE` line itself. Each guard was verified by
breaking it. Note the first cut of the intermediary test failed against a
script that was behaving correctly, because its `"Worker"` sentinel matched the
honest unreachable message — which names the Worker in order to say *do not
look there yet*. The same blunt-scan trap as a guard that fires on a docstring
describing the thing it forbids; the sentinels are now specific strings.

This is a standing rule for this repo across sessions, not a one-off for
whichever change prompted it.

## Standing Workflow: Never Publish What The Repository Does Not Need

**This repository is public. Anything committed to it is readable by a
competitor, a counterparty, or anyone looking for leverage — permanently, and
regardless of whether it ever reaches `agnusdei.ai`.** Before committing text
about the business, the entity, or the commercial position, the test is not
"is this true" or "is this useful to us" but **does the repository need it, and
what does it hand to someone who is not on our side.**

Four categories, each of which was written into a draft of
`docs/INTELLECTUAL_PROPERTY.md` and removed before merge:

1. **A private entity's registration particulars.** No code reads a formation
   date or a Secretary of State file number. A draft register entry made
   publishing them an *obligation*, which is the worse shape: not a leak, but
   a rule that would have invited one on every amendment.
   Keep the assignment template's
   `[FORMATION DATE]`/`[FILE NUMBER]`/`[FULL LEGAL NAME]`/`[ADDRESS]` fields
   as placeholders in the committed copy; the filled one is the signed
   instrument and lives with the company's records.

   **The register entry went too**, and that is the broader rule: where the
   only thing an entry would track is how far along a private matter is, the
   entry itself is the disclosure. A `needs:` line naming what remains is a
   statement about current posture however neutrally it is worded. Keep the
   method in `docs/`, keep the state out of the repository, and do not leave a
   stub — a withdrawn entry advertises that something was withdrawn.
2. **An adverse conclusion about our own legal position.** Three reached a
   draft: one about the completeness of our own title, one about which
   jurisdictions' rights a public repository costs us, and one about our own
   mark's strength. They are **described rather than quoted here on purpose** —
   a rule that reproduces the sentences it forbids preserves the whole payload
   under a heading saying not to write it, which is the inverse of the
   blunt-scan trap further down and just as easy to walk into. Each was
   true-sounding, each quotable verbatim by an opponent, and none was needed by
   the runbook it sat beside. State the **requirement** ("title passes by
   written assignment, so execute it at formation"), never the **status**. A
   conclusion about our position at a moment in time is a lawyer's to reach,
   through a channel that is not a public file.
3. **A strategic self-assessment.** A draft ranked the mark against the
   architecture for defensibility — telling a competitor our own view of what
   is worth copying and what is not. Free intelligence, bought for nothing,
   and likewise not restated here.
4. **A map to what is valuable.** The sharpest instance: a draft §7 named the
   two internal mechanisms believed most likely to be novel, with their file
   and class names, under a heading about patentability. That is a "here is
   what is worth taking first" pointer written for an adversary's convenience.
   An IP or commercial document has no business enumerating which internal
   mechanisms are the differentiated ones.

**Where the analysis genuinely belongs with counsel, say that it does and stop
there.** Recording that a question was *considered* keeps the register honest;
publishing a partial, public, non-lawyer answer helps nobody who should have it
and is readable by everyone who should not.

**This cuts against two instincts that are otherwise right here.** The register
exists to state what is open and why, and this file prizes writing down the
reasoning rather than the conclusion — so the pull toward completeness is
strong, and it is exactly what produced all four categories above in a single
document, twice in one session, the second time immediately after being
corrected on the first. Completeness about *method* is the virtue. Completeness
about *our own exposure* is not.

Not everything sensitive is secret, and the boundary is need rather than
confidentiality: Texas filings are public record, and that is no reason to
aggregate them into a repository alongside everything else. `docs/` is excluded
from `scripts/build_pages_site.sh`'s output, so nothing here reaches the
marketing site — that is a real boundary and not a hiding place, since the
repository itself is public.

This is a standing rule for this repo across sessions, not a one-off for
whichever change prompted it.

## Standing Workflow: Don't Write Code To Throw Away

**Before writing code, establish that it is the right code.** CI minutes,
review cycles and context are finite, and the most expensive output here is a
change that lands and then has to be undone — which costs the build, the
review, the revert, and the reader who finds it in between.

**In practice:**

1. **Check what already enforces the behaviour before building anything.**
   Decision 36 asked for a trial that stops the product on day 31. Four of the
   five pieces already existed — the signed expiry, the daily re-evaluation,
   the licence gate, the in-app warning — and the gap was one email. Building
   the obvious version first would have reimplemented cessation beside a
   working copy of it.
2. **Where a decision is the user's, get the decision first.** A ruling
   determines which code is correct; guessing it and building produces work
   that is thrown away when the ruling arrives. Say what is blocked, offer the
   options with their costs, and stop.
3. **Price the alternative honestly, including zero.** Manual fulfilment with
   `scripts/issue_license.py` already sells a licence, so the licence server is
   fulfilment *automation* rather than a commercial prerequisite. Naming that
   is how a build gets deferred rather than regretted.
4. **Research the shape before committing to it, and do not bake the
   conclusion into guidance.** Decision 36 reasoned about its trial's
   regulatory shape before building, which was right and changed what got
   built. The conclusion it reached was then **superseded the next day** by
   decision 36, which made the trial convert on a card — so the premise was gone
   and the conclusion with it. The durable lesson is the method: look at the
   shape first, and record a regulatory read in the register where it can be
   marked withdrawn, never in a standing workflow where it reads as settled
   forever. Anything of that kind belongs with counsel in any case.
5. **Don't spend a CI cycle on a commit that could ride with the next one.**
   A docs-only change that has no urgency belongs in the PR already going out.

This is a standing rule for this repo across sessions, not a one-off for
whichever change prompted it.

## Standing Workflow: Feature Documentation

Every feature or user-facing behavior change introduced to this repo needs
to be documented as part of that same change — not left as a follow-up. A
feature is not done until its documentation is:

1. **Parent-facing controls and behavior** — `docs/PARENT_SETUP.md` (the
   per-student settings live in §5 "Setting up each student"). Written as
   plain instructions to a non-technical parent.
2. **Child-facing features** (anything the learner sees or uses) —
   `docs/CHILD_GUIDE.md`, keeping its voice: Bede speaking directly and
   warmly to the child, no jargon.
3. **Setup/troubleshooting-relevant change** (voice, auth, deployment,
   backup, etc.) — update the relevant file in `docs/` (e.g. a voice-
   pipeline reliability fix belongs in `docs/VOICE_SETUP.md`, not just the
   commit message).
4. **Architectural/config change** (a new router, frontend flow, service
   module, table, SessionConfig field, or env var) — update the relevant
   subsection under `## Architecture` above so this file keeps matching
   the real codebase.
5. **Anything else user-facing** — put it somewhere it will actually be
   found later (an existing doc if one fits, a new one if none does). A
   thorough PR description is not a substitute — PRs get buried in git
   history; docs are what the next person (or session) actually reads.

**Use Bede's own words.** `docs/GLOSSARY.md` lists them (pod, learning sprint, mastery cycle, work ledger, narration and the rest) with the generic phrase each replaces. A small group is a **pod**; a focused block of 20 minutes (the default), 30 minutes or 1 hour, chosen for the learner, is a **learning sprint**, which is never the mastery cycle and never carries a deadline. New docs and copy use these; `site/` and `demo/` wording still changes only with sign-off.

Also check whether the change makes existing doc text stale (e.g. a new
setting that replaces "this isn't configurable") and fix that text in the
same change.

This is a standing rule for this repo across sessions, not a one-off for
whichever change prompted it.

## Standing Workflow: Never Commit Or Merge Under A Running Agent

**A delegated agent owns the files it was assigned until it reports back.
Nobody else commits them, pushes them, or merges them in the meantime** —
not the orchestrator, not another agent, not a passing hook that noticed
the tree was dirty.

A dirty working tree during delegated work is **normal and expected**, not
a problem to tidy. It is an agent mid-edit. Committing it captures a
half-applied change, and the failure is silent: nothing errors, the commit
looks deliberate, and the state it records is one no author ever intended.

**In practice:**

1. **Wait for the completion notification.** Not a poll, not a `git status`
   that looks finished, not a plausible-looking file. An agent has one
   moment at which its work is whole, and that is when it says so.
2. **A tidiness prompt is not authority to commit.** A stop hook, a lint
   warning, or a reminder about uncommitted changes describes the tree; it
   knows nothing about who is writing to it. Answer it by explaining why
   the tree is dirty, not by cleaning it.
3. **Before committing, confirm nobody owns the files.** If a file ownership
   map exists for the task, it names the owner. If the owner is a running
   agent, the answer is wait.
4. **A cross-repository change merges as a pair or not at all.** Merging one
   side because it happens to be green leaves the other repository adopting
   something its counterpart does not carry — which, for a contract, is the
   exact drift the contract exists to prevent. Verify both sides carry the
   same version before either merges.
5. **Committing on an agent's behalf also loses its evidence.** The gate
   exit codes, the pass counts, the break-verification results belong in
   that commit's own message, and only the agent that ran them has them.

**Why this is written down.** During the Stage C entitlement-contract work
both repositories held uncommitted changes at once, because both adoption
agents were mid-rebase onto a new contract version. A prompt to commit and
push arrived at exactly that moment. Committing would have captured two
half-swapped canonical blocks whose digest matched neither the old version
nor the new one, and in the second repository it would additionally have
committed generated files the gate had not yet run against — reproducing,
in one step, the defect that repository's own commit-order rule was written
after.

This is a standing rule for this repo across sessions, not a one-off for
whichever task prompted it.

## Standing Workflow: Stability Code Freeze (lifted 2026-11-20)

**The pilot v1.0 freeze (`docs/DECISIONS.md` entry 45) was lifted by the owner
in writing on 2026-11-20.** `main` takes ordinary pull requests, and none needs a
`Freeze exception:` line. What still applies: `site/` and `demo/` changes need
the owner's explicit sign-off before merge; #862 and the pilot work on #837 land
only when the owner says so; and a K-8 instrument declines for grades 9-12 until
its upper-grade content exists (see "Grades: the server accepts K-12"). If a
freeze is ever imposed again, record it as a new register entry rather than
reviving this one.

## Standing Workflow: Banned Nomenclature

**No tracked file may use the three words `scripts/check_nomenclature.sh`
bans** (owner rule 2026-11-14; they are not written out here so this file
passes the check), **nor the UK spelling of "math"** (owner rule 2026-11-15:
Bede writes US English, so it is "math", in code, tests and copy alike). That covers code, tests, fixtures, docs, workflows, file
names and visible copy alike. Test data and stand-ins are called **sample**,
**test**, **example** or **mock** instead: a sample learner, sample campus,
`valor_sample_fixture.py`, `docs/SAMPLE_QUALIFICATION.md`, a mock outage.

- **Enforced, not remembered.** `.github/workflows/nomenclature.yml` runs the
  script on every push and pull request with no path filter, so no change
  can skip it; `homeschool-api/tests/test_nomenclature_rule.py` runs it too
  and proves it catches a planted word. A guard or test that must name a
  banned word builds it from pieces (`"synth" + "etic"`), as the script does.
- **One exemption, for a stated reason.** The phrase meaning "AI" written in
  full stays in `homeschool-api/data/consent_notice.txt` and
  `school_data_notice.txt`. Their SHA-256 is what every install's consent
  acknowledgement and every school's authorization are bound to, so a
  one-word change would make all of them stale; they change only when
  counsel revises them. Any other use in those files still fails.
- **Renaming changes meaning only where a reader sees it.** A visible label
  that marked something as not real (the demo tour's badge) says "sample";
  code and tests use "mock" for a staged failure and "sample" for test data.

This is a standing rule for this repo across sessions, not a one-off for
whichever change prompted it.
