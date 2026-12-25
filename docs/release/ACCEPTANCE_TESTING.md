# Acceptance testing for a release

The owner's release-readiness checklist is the acceptance document for Bede. It covers everything a
release needs, including business, legal and school items, and is kept outside this public repository.
This file covers the part that repeats for every release: the product checks.

- **The checks:** `config/acceptance/release-checks.json`. Each says how it is checked, which decision it
  applies to (the release, family sales or school deployment) and what a pass is.
- **The command:** `scripts/acceptance/acceptance.py`. It writes a report for one exact commit.
- **The results:** `docs/release/evidence/<version>/acceptance/<commit>/`, holding `results.tsv` (one row
  per attempt) and `report.md`.

## Rules

1. A release starts with every check at **Not run**. A pass on an earlier commit carries over only for a check
   that lists what it covers (`depends_on` in the checklist), and only while git shows none of those files
   changed since (owner, 2026-12-24: keep valid evidence instead of rerunning everything). The report says
   which commit it came from. GitHub checks, build identity, the app-window install and every check that
   runs a lesson are always done on the candidate itself.
2. Not run, skipped and still running are never a pass.
3. A failed attempt stays on record after a later pass.
4. A waiver needs a named person and a reason, and is shown as waived, not passed.
5. A green report is not a release. The owner decides.

## For each release

1. Fix the candidate: one full 40-character commit on `main`.
2. Start the GitHub checks for it. `test.yml` and `production-regression.yml` only start by themselves when
   certain files change, so a commit can reach `main` without them. Start them by hand while the candidate
   is still the newest commit on `main`, or from a branch or tag at exactly that commit. The browser journeys
   and the sample qualification take the commit as an input and can be started at any time. For the Mac
   installer, start `build-bede-operator.yml` with the targets `bundles mac-arm64`.
3. Do the Mac checks (`MAC_ACCEPTANCE_1.0.md` has the steps) and record each result:
   ```
   python3 scripts/acceptance/acceptance.py record --candidate SHA --results results.tsv \
     --check voice-heard --result PASS --by "Owner" --note "one English and one Spanish line, both clear"
   ```
4. Write the report:
   ```
   python3 scripts/acceptance/acceptance.py report --candidate SHA --results results.tsv --out report.md
   ```
   Add `--earlier <that candidate's results.tsv>` to consider an earlier candidate's results.
   It reads the GitHub checks itself. With `--identity-dir` it also reads the records
   `verify-candidate-build.sh` leaves on the Mac. It ends with what is still to do, and exits 0 only when
   every check is settled, 1 when one failed, 2 when one has not run, 3 when GitHub could not be read.

Notes are public. Never put a license, a credential, a child's words or a customer's name in one.

## Automating more

A check is one of three kinds: read from GitHub (`ci`), run by script on the Mac (`mac`), or done by a
person (`person`). Automating one means adding the script or job, then changing its entry in
`release-checks.json`. `homeschool-api/tests/test_release_acceptance.py` fails if an entry names a workflow
or job that does not exist. Checks that stay with a person: hearing the voice, the macOS security prompts,
and the tablet scenarios.
