# Backup and recovery: decision packet

Candidate: branch `claude/simple-setup-wizard`, the commit that adds this
file (its parent is `d40e2998`). Local only; not pushed. Contains no recovery
key, no setting value and no learner data.

The objective is a recoverable customer journey, not passing tests. A
graceful refusal (nothing changed, the adult told what to do) is kept apart
from a successful recovery (records back and usable) throughout.

## 1. Customer-journey acceptance map

| Journey | Starting state | Failure or interruption | What the adult sees | Records and settings | How the adult resumes | Evidence | Remaining limitation |
|---|---|---|---|---|---|---|---|
| First installation, eligible | Fresh Bede folder, Docker running | none | Consent, a short form, a review page, then Bede starts | `.env` written only after Confirm | n/a | `scripts/setup_wizard/test_wizard.py` (146 passed, sandbox, no Docker); `production-regression.yml` boots the full stack in CI | Mac native launcher NOT RUN |
| First installation, refused (graceful refusal, not success) | No qualified private AI on this computer | Eligibility check fails | "Setup paused", why, a short code; Check again / Exit / Remove | Nothing written; online providers refused even by a direct request | Install the AI it names, then Check again or run setup-gui again | `test_with_nothing_qualified_setup_pauses_in_the_owners_words`, `test_nothing_can_be_written_while_paused`, `test_an_online_provider_is_refused_even_by_a_direct_post` | Real local-model qualification is the model workstream's gate |
| Setup interrupted and resumed | Part-way through setup | Cancel, Exit, tab closed, 24 h auto-close | "Setup stopped" / "paused", nothing lost | Nothing written until Confirm; a re-run keeps every earlier choice and secret | Double-click setup-gui again | cancel and re-run tests in `test_wizard.py` (e.g. `test_cancel_does_not_require_license_or_save_configuration`, `test_rerunning_the_wizard_shows_the_choices_already_in_env`) | Power loss during `docker compose up` not tested |
| Normal launch and relaunch | Bede set up | none | Bede opens; the backup tool opens on its first page | unchanged | n/a | rerun tests above; the tool's start rule (`recovery_core.on_start`) | Mac native NOT RUN; relaunch after a finished recovery is a code path, shown only in the Mac session (step 11) |
| Backup success | Bede running, a separate drive | none | "Backup made and checked" with the checks listed | Backup written to the drive under hidden names, read back, then published | n/a | `test_backup_wizard.py` (24 real-Postgres tests) | Real removable drives NOT RUN |
| Backup visibly fails | as above | Drive unplugged, read-only, full; check fails | What happened and what to try; a failed backup's files renamed `.check-failed`, "not counted" | Live records never changed | Try again or choose another place | `test_backup_wizard.py` | **D2:** after a later failed check, the parent's card says no recoverable backup exists although an earlier checked one does |
| Recovery, app unavailable | Bede's app stopped or failing | App down, database up | The tool works normally; Get my records back is offered | Nothing changes until confirmed | Use the tool | 16 recovery tests run with no app until the tool asks for it | "App failing to start by itself" is not separately shown |
| Recovery, database unreachable (graceful refusal, not success) | Database will not start | Database down | Tool opens in recovery mode; the backup can be chosen, unlocked and checked; replacement refused with the help line | Nothing changed | Support case | `test_when_the_database_cannot_be_reached_the_backup_can_still_be_checked`; launcher stand-in test | Damaged database storage: support case, not tested |
| Replacement interrupted | Replacement confirmed | See section 4 for each point | A page that updates itself; on the next double-click the tool finishes or undoes | Old records and `.env` put back, or the restore completed | Double-click backup-setup again (the launcher stops the app and finishes) | SIGKILL during staging; SIGKILL between the renames; app not answering; count mismatch; app still connected | G1 to G5 in section 4; SIGKILL is not power loss |
| Successful return to usable records | Replacement done | none | "Your records are back", the checks, "open Bede and check your learners" | Old records kept as a separate copy; old `.env` kept | n/a | Restored learners read through Bede's real app over HTTP in tests | **D3:** in the field the tool checks counts, the data key and the app's health, not a record read through the app |
| Update failure or rollback | Bede running | An update that fails | n/a | n/a | n/a | `make update` is `git pull` and `docker compose up --build`; no rollback exists | **HOLD:** not implemented in this scope |

## 2. Acceptance-session isolation evidence

Resolved with `docker compose config --format json` (Compose CLI v5.7.1, no
daemon needed) on this branch's `docker-compose.yml` in a folder named
`bede-acceptance`, every profile on (`local-db,backup,locuto`):

- project name `bede-acceptance`, derived from the folder: no `name:` in the
  file, and no `COMPOSE_PROJECT_NAME` or `-p` in `setup-gui`,
  `setup-gui-common.sh`, `setup.sh`, the Makefile or `launch.sh`;
- volumes `bede-acceptance_pgdata`, `bede-acceptance_caddy_data`; none
  external, none explicitly named;
- binds: `Caddyfile` (read-only) and `locuto-ipc/` (profile `locuto`), both
  inside the folder; no `env_file`; no `container_name`;
- ports 80 and 443 on 0.0.0.0 (caddy): the only shared resource, so another
  Bede must be stopped, with the owner's approval;
- the setup launcher mounts only the folder (`-v "$(pwd)":/repo`); the backup
  launcher mounts the folder (`/bede`), the chosen drives and the
  removable-drive folders; recovery points are databases on this copy's own
  database server and `.env.before-restore-*` inside the folder.

The preflight (`scripts/backup_wizard/acceptance/check-sample-copy.command`
plus `preflight.py`) repeats those checks on the Mac from Docker's own
resolved settings and running state, and prints PASS or BLOCKED. It never
stops, removes or edits anything, and other copies' settings are compared
only as SHA-256 digests.

## 3. Tests, grouped once

| Group | File | Tests | What is real |
|---|---|---|---|
| Backup setup, real Postgres | `test_backup_wizard.py` | 24 | Postgres 16, Bede's migrator and encryption |
| Backup setup, no database | `test_backup_wizard.py` | 19 | key, destinations, pages |
| Recovery, real Postgres and Bede's real app | `test_recovery.py` | 16 | plus the FastAPI app under uvicorn, read over HTTP |
| Recovery, pure guard | `test_recovery.py` | 1 | only-the-staged-copy drop rule |
| Launcher, stand-in Docker | `test_launch_recovery.py` | 4 | real `launch.sh`; no container started |
| Isolation preflight, real Compose resolution | `acceptance/test_preflight.py` | 10 | `docker compose config` on the real file |
| Preflight wrapper, stand-in Docker | `acceptance/test_preflight.py` | 1 | real `.command`; no container |
| **Total** | | **75** | |

The earlier "64 passed" is the first five rows (24 + 19 + 16 + 1 + 4). It
already included the 4 stand-in tests; they are not additional.

Commands: as user `bedetest` with
`BEDE_REQUIRE_BACKUP_PG=1 PATH=/usr/lib/postgresql/16/bin:...`,
`/usr/bin/python3 -m pytest -q scripts/backup_wizard/` gave 64 passed. The
preflight tests, `pytest -q scripts/backup_wizard/acceptance/test_preflight.py`,
gave 11 passed. Repository checks: `test_user_guide.py` with
`test_installer_palette.py` gave 46 passed, and `check_nomenclature.sh` exited 0.

Deliberate breaks, each caught: recovery 10 of 10, launcher 3 of 3,
preflight 5 of 5.

## 4. Destructive transitions not tested

| # | Transition | Reading of the state machine | Disposition |
|---|---|---|---|
| G1 | After the second rename, before the journal records it | Journal says `swapping`; the next start runs `undo`, which sees both the restored and the kept databases, sets the restored one aside and renames the kept one back, then restores `.env` from the copy made before `swapping` | **A, composed:** the `swapping` path is tested (SIGKILL between the renames) and the both-databases-exist path of `undo` is tested (the app-not-answering rollback); this exact point is not killed |
| G2 | During settings replacement | `.env` is written to a temporary file, fsynced, then renamed over the old one, so a killed process leaves the old or the new file whole; the journal is still `swapping`, so the next start restores `.env` from the saved copy | **B:** untested; proposed test T2: SIGKILL with a pause just before that rename, then resume; `.env` byte-identical to before |
| G3 | During rollback | `undo` decides from the databases that exist, so a second run after a partial one completes it (renamed back, or nothing to rename); `.env` restored last | **B:** untested; proposed test T3: SIGKILL between `undo`'s two renames, then resume; old records read through the app |
| G4 | Database lost during replacement | A rename is one catalog transaction; the error leaves the journal unfinished; the next double-click finds it, stops the app and undoes | **B:** untested, and the adult is not told to run backup-setup again before Bede will start; proposed test T4: stop the test database immediately between the renames, start it again, resume |
| G5 | Disk exhaustion while copying | Staging fails and its copy is dropped; but the staged copy and the live database share one disk (on a Mac, Docker Desktop's single disk image), so the live database can stop until space is freed; the room check covers staging only and passes when free space is unknown | **B, release-blocking uncertainty:** proposed test T5: a size-limited filesystem under the test database, filled near full, then staging; expect a refusal, the copy gone and the live database answering. With it, a decision to fail closed when free space is unknown and to count the temporary check too |

SIGKILL tests a stopped process; they say nothing about power loss.

## 5. Defects found in this round (need a repair decision)

- **D1 (power loss):** `.env.before-restore-*`, the new `.env` and the
  staged settings are fsynced as files but their folder is not, so after a
  power loss the saved `.env` copy may be missing while the journal says
  `swapping`. Repair: fsync the folder after each.
- **D2 (status):** after a later backup fails its check, the parent's card
  says no recoverable backup exists although an earlier checked one does,
  and the last-check field holds the failed attempt's level beside the
  successful backup's date. Repair: record the last successful backup and
  its check separately from the last attempt, and show them on two lines.
- **D3 (claim):** the result page says "Your records are back" from counts,
  the data key and the app's health. Repair: either read one record
  through the app before saying so, or change the words to "put back; open
  Bede and check".

## 6. Gates

| Gate | Status |
|---|---|
| Engineering close-out | See section 9 |
| Mac native acceptance | PENDING: the owner's session, at a time the owner sets (section 10) |
| Non-technical usability | PENDING: observed in the same session |
| Signed/notarized distribution | HOLD; distribution waits for the Mac session and any other adopted release requirement |
| Model qualification | Separate workstream (packet B) |
| Other platforms | Linux native NOT RUN; Windows NOT QUALIFIED. These restrict claims for those platforms; they do not block a Mac-only release unless a release requirement says so |

The release freeze (decision 50) applies to merging this feature.

## 7. Proposed PR update (superseded by section 9's push target)

Push `ea6fdd85..` this commit to `claude/simple-setup-wizard` (draft PR
#1023, which stays a draft, "Not for merge"), and add a section to its body
that links this file and `BACKUP_RECOVERY_MAC_ACCEPTANCE.md`, states the
test grouping above, and lists D1 to D3 and G2 to G5 as open. Known red
check on #1023: `packaging/tests/test_g3_evidence_script.py` (an earlier
commit removed a form field the G3 script posts).

## 8. Repair cycle (owner approval 2026-12-07), expected outcomes recorded before coding

One bounded cycle, sample data only. Each item states the safe outcome the
change must produce and the test that shows it. First-attempt failures are
recorded in section 9, not rewritten.

| Item | Expected safe outcome | Shown by |
|---|---|---|
| D1 | Every settings file the tool writes (`.env.before-restore-*`, the new `.env`, the staged settings) is fsynced, then its folder is fsynced, before the journal moves on. A leftover `.env.recovery-tmp` from an interrupted write is removed when the replacement is undone. | A test that records every `fsync` during a real restore and fails if any file write is not followed by a sync of its folder. Physical power-loss safety stays unproved: this is the ordering the file system needs, not a power-cut test. |
| D2 | A backup whose check fails never changes the parent's card from the last checked backup. The card keeps "last checked backup" (date and check) and shows the failed attempt on its own line, "Most recent attempt, <date>: did not pass its check; it is not counted." | Real-Postgres test: a good backup, then a failed one; the status row and `GET /admin/backup-status` keep the good backup; the app card test shows both lines. |
| D3 | "Your records are back" is said only after Bede's own code, in Bede's running app container with its own settings, has opened every saved learner plan in the restored records (`homeschool-api/scripts/recovery_readback.py`, the same decryption `GET /pod/configs` uses, read-only transaction, counts only). The number opened must equal the number in the checked backup. Any failure puts the old records back. | The restore tests read the result through this step; a test where one plan cannot be opened puts the old records back. |
| Empty backup | A backup with no learner plans is verified by: every table's count matching (all zero where empty), the data key opening, the app answering, and the readback reporting zero plans with zero failures. The review page says before replacement that the backup holds no learner records; the result says "put back" and "this backup held no learner records", never "your learners are back". | Test restoring an empty installation's backup over one with learners: warned at review, verified, worded as above. |
| G5 / T5 | Replacement is refused, before anything is copied, when the free space where Bede keeps its database is unknown, or smaller than the room for the temporary check copy plus the staged copy plus a margin. Backups and recovery points are never removed to make room. | Tests: unknown free space refused; too little refused; and, on a size-limited file system made for the test, a near-full disk refused with the live database still answering. |
| T2 | Killed just before the new `.env` is renamed into place: the next start undoes; `.env` byte-identical to before; old records open through the app. | SIGKILL test with a pause at that point. |
| T3 | Killed between undo's two renames: the next start completes the undo; old records under the live name and readable through the app; the restored copy kept as `_failed_restore_`. | SIGKILL test with a pause between undo's renames. |
| T4 | The database stops between the two renames: the replacement stops with the journal unfinished; the tool says Bede will not start until it is finished and to double-click backup-setup again; after the database returns, the next start puts the old records back. | Test stopping and restarting the test database between the renames. |
| G3 | The setup wizard's current contract (owner ruling 2026-12-06: the AI comes from the qualified configuration; the form posts `provider=private` and no model fields) is the correct one. The G3 evidence script still posts `provider=local`, `local_base_url` and `local_model`, which the wizard ignores. Repair the script, and keep the test checking every field the script posts against the wizard. | `packaging/tests/test_g3_evidence_script.py`, with a guard that the script posts no field the wizard ignores. |

Interruption tests stop a process; they do not show what a power cut does
to the disk.

## 9. Repair cycle results (2026-12-07)

**Engineering close-out: READY.** Sample data only. The final run was one run
of the affected suite against the final tree:

`BEDE_REQUIRE_BACKUP_PG=1 BEDE_SMALL_FS=<400 MB tmpfs> python3 -m pytest scripts/backup_wizard/`
as a non-root user with Postgres 16: **92 passed, 0 failed, 0 skipped**.

| Group | Tests |
|---|---|
| Backup setup, real Postgres and no-database (`test_backup_wizard.py`) | 44 |
| Recovery, real Postgres and Bede's real app (`test_recovery.py`, incl. 2 on a size-limited file system) | 31 |
| Launcher, stand-in Docker (`test_launch_recovery.py`) | 6 |
| Isolation preflight (`acceptance/test_preflight.py`) | 11 |
| **Total, counted once** | **92** |

Also on the final tree: the parent's backup card (`BackupStatusNotice.test.tsx`) 9 passed;
`tests/test_backup_status.py`, `test_user_guide.py`, `test_installer_palette.py`
57 passed; the G3 evidence script (`packaging/tests/test_g3_evidence_script.py`)
30 passed; `tsc --noEmit` clean; `check_nomenclature.sh` clean.

| Item | Disposition |
|---|---|
| D1 | Fixed: every settings file is followed by a sync of its folder; a cut-short `.env` write is removed on undo. Tested by recording every fsync in a real restore. Physical power loss: not tested, not claimed. |
| D2 | Fixed: a failed check is recorded only as the latest attempt; confirming a key when setup is run again no longer resets the card either (found in this cycle). The card keeps the last good backup and shows a failed later attempt on its own line, labelled as not counting. |
| D3 | Fixed: "Your records are back" only after Bede's own code, in the running app container, opened every learner's plan (`homeschool-api/scripts/recovery_readback.py`, read-only, counts only); otherwise the old records go back. |
| Empty backup | Two states kept apart. Never started (no keys yet): no backup is made, nothing is written, "Bede needs to finish setup before you can make a backup." Started, no learners: warned before replacing, verified (counts, key, app, zero plans opened), "Your backup has been restored. It contains no learner records." |
| G5 / T5 | Fixed: copying refused while the live database runs unless free space is known and enough (check copy, staged copy, 512 MB margin). On a 400 MB file system filled near full: refused, live database answering. With the rule bypassed by a wrong measurement: staging failed, its copy dropped, live database answering. |
| T2, T3, T4 | Pass: killed before the settings rename, killed between undo's renames, and the database stopped between the swap's renames each end with the old records and `.env` back and readable through the app. T4's page now says Bede won't start until this is finished and to double-click backup-setup again. |
| Lingering connection (found in this cycle) | T2 and T3 each failed once, intermittently, with "still running" while no app was running. A just-closed connection is counted for a moment; the tool now counts only client connections and waits up to 15 seconds for them to close. A test shows the wait matters (removing it fails the test) and a connection that stays is still refused. Autovacuum was checked directly and not observed. |
| G3 | The wizard's contract is correct (owner ruling 2026-12-06: the AI comes from the qualified configuration). The evidence script posted stale model fields; it now posts `provider=private` and no model fields, and its test checks every posted field against the wizard. 30 passed. |

**First attempts, kept as found:** the version-mismatch test lacked the
free-space measurement launch.sh provides (test setup); the empty-backup test
used a never-started install, which was correctly refused (test setup; led to
the two-state definition above); the interrupted single-test rerun is UNKNOWN
(no output, no test left running); full run 1, 4 failed of 91 (two assertions
on HTML-escaped apostrophes and one assuming a fresh status row: test fixes;
T2: product, above); full run 2, 1 failed (key confirmation reset the card:
product, fixed); full run 3, 1 failed (T3: product, above); full run 4,
92 passed.

**Not claimed:** physical power-loss safety; any platform other than the
sandbox's Linux; a non-technical adult's experience (the Mac session).

**Branch owner:** this session maintains `claude/simple-setup-wizard`
(draft #1023). The diagnostic branches (#1016, #1017) are owned by the
session already maintaining them; others hand over exact commits.

## 10. Mac session handoff

Plan: `BACKUP_RECOVERY_MAC_ACCEPTANCE.md`, unchanged in scope.

- **Candidate:** the head of `claude/simple-setup-wizard` after the push
  named in the close-out (the commit that adds this section), cloned into a
  new folder `bede-acceptance` with GitHub Desktop. Unsigned development build.
- **Isolation:** `scripts/backup_wizard/acceptance/check-sample-copy`, after
  the clone and again before step 6; any BLOCKED ends the session.
- **Records and drive:** Sample Learner One, Two, Three; a spare USB stick
  labelled SAMPLE ONLY; a made-up parent password used for nothing else.
- **Every step is a double-click, a click or typing in a page:** setup-gui,
  backup-setup, Get my records back. No terminal.
- **Real Bede:** stopped only at the time the owner sets (Docker Desktop,
  Containers, its group, Stop; never Delete) and started again the same way
  afterwards. No real-data restore and no failure injected on the working
  installation.
- **Result:** the Result line of the plan (PASS / FAIL / BLOCKED, date,
  commit, isolation results attached), copied into this packet's section 6.
