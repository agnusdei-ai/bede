# Acceptance report for `d1cdcb97d29587f6c60307c15c5a0ec3642510c6`

Generated 2026-12-22 19:48 UTC by `scripts/acceptance/acceptance.py`. Results count for this commit only.

**Not complete: 13 pass, 16 not run.**

## Checked by: GitHub

| Check | Result | Applies to | Evidence |
| --- | --- | --- | --- |
| Backend tests | NOT RUN | release | test.yml has no run for this commit |
| No unallowed dependency advisory | NOT RUN | release | test.yml has no run for this commit |
| App and demo tests and dependency audit | PASS | release | run 50633268263, 2026-12-20 |
| License server tests | PASS | release, family | run 50633268263, 2026-12-20 |
| Code scanning | PASS | release | run 50633268366, 2026-12-20 |
| Setup wizard, full stack boot, license gate and database restore | NOT RUN | release, family, school | production-regression.yml has no run for this commit |
| Parent and child journeys in the main browsers | NOT RUN | release, family, school | cross-platform-browser-journeys.yml has no run for this commit |
| School pilot journeys on sample campuses | NOT RUN | school | qualification.yml has no run for this commit |
| Mac installer built | PASS | release | run 50653017716, 2026-12-20 |
| Mac app signed and notarized by Apple | NOT RUN | release, family | macos-trusted-distribution.yml has no run for this commit |

## Checked by: Script on the Mac

| Check | Result | Applies to | Evidence |
| --- | --- | --- | --- |
| The downloaded installer is the candidate's own build | PASS | release | 6/6 from verify-candidate-build.sh (Mac session, 2026-12-20) |
| What is running is the candidate's own build | PASS | release | 6/6 from verify-candidate-build.sh (Mac session, 2026-12-20) |
| Updating from the previous build keeps every record | PASS | release, family, school | scripted update from 877a102e; every table count and record digest unchanged (Mac session, 2026-12-20) |
| Lessons, grade 4 and grades 9-12 | PASS | release, family, school | grade 4 science and grades 9, 10, 11 and 12; every turn finished (Mac session, 2026-12-20) |
| Bede opens a lesson properly | NOT RUN | release | no result for this commit |
| Children learning at once on the qualification Mac | NOT RUN | release, family, school | no result for this commit |
| Bede recovers when its server hangs | PASS | release, family, school | recovered at 92 s and 194 s, then stopped retrying; reinstall restored it in 11 s (Mac session, 2026-12-20) |
| Scripted family run | PASS | release, family | second attempt with an existing learner; scripted, not watched by the owner (Mac session, 2026-12-20); 1 earlier failed attempt on record |
| License keys: apply, refuse a bad key, learner limit, fallback, gate | PASS | release, family, school | 20/20 scenarios; original license restored (Mac session, 2026-12-20) |
| A campus key is refused on a household install | PASS | school, family | 4/4; location mismatch, license unchanged (time is that evening's licensing pass) (Mac session, 2026-12-20) |
| An expired key is refused when pasted | PASS | release, family | 5/5; refused with the 12-month license unchanged (Mac session, 2026-12-22) |
| A running install locks when its license lapses | NOT RUN | release, family, school | no result for this commit |
| No lesson content leaves the computer in local mode | NOT RUN | release, family, school | no result for this commit |
| A backup restores onto a clean install | NOT RUN | release, family, school | no result for this commit |

## Checked by: Person

| Check | Result | Applies to | Evidence |
| --- | --- | --- | --- |
| Install from the app window, with Gatekeeper and Keychain | NOT RUN | release, family | no result for this commit |
| Adult sets up sign-in on a fresh install | NOT RUN | release, family, school | no result for this commit |
| Bede's voice sounds right | NOT RUN | release | no result for this commit |
| Bede comes back after the Mac restarts | NOT RUN | release, family, school | no result for this commit |
| Lesson scenarios 1-10 | NOT RUN | release | no result for this commit |

## Still to do

- **Backend tests**: run `test.yml` for this commit. Passes when the job succeeds on the candidate.
- **No unallowed dependency advisory**: run `test.yml` for this commit. Passes when the job succeeds; an advisory can be published later, so rerun it just before release.
- **Setup wizard, full stack boot, license gate and database restore**: run `production-regression.yml` for this commit. Passes when every job succeeds.
- **Parent and child journeys in the main browsers**: run `cross-platform-browser-journeys.yml` for this commit. Passes when every browser and device profile succeeds.
- **School pilot journeys on sample campuses**: run `qualification.yml` for this commit. Passes when the job succeeds.
- **Mac app signed and notarized by Apple**: run `macos-trusted-distribution.yml` for this commit. Passes when the job succeeds.
- **Bede opens a lesson properly**: bash homeschool-api/scripts/local_model_check/run_on_mac.sh. Passes when in all four cases: no cut prompt, a greeting by name and a closing question; tool calls are reported, not required.
- **Children learning at once on the qualification Mac**: several learners take turns at the same time on the test install. Passes when the number Setup promises is served with no lost turn; time to first answer is reported.
- **A running install locks when its license lapses**: leave an install running past its key's last day. Passes when lessons lock within a day, and a renewed key unlocks them with no restart.
- **No lesson content leaves the computer in local mode**: capture network traffic during a lesson, a voice turn, an upload and a quiz. Passes when only the documented connections appear, and none carries lesson content.
- **A backup restores onto a clean install**: make a backup, restore it into a clean install, compare the records. Passes when every record matches.
- **Install from the app window, with Gatekeeper and Keychain**: open the DMG and install as a family would. Passes when installed with no Terminal command.
- **Adult sets up sign-in on a fresh install**: enroll a passkey, sign out, sign back in. Passes when works with no password at any point.
- **Bede's voice sounds right**: listen to one English and one Spanish line. Passes when clear, and no word a child would mishear.
- **Bede comes back after the Mac restarts**: restart the Mac and sign in. Passes when healthy with nobody starting anything.
- **Lesson scenarios 1-10**: docs/release/MAC_ACCEPTANCE_1.0.md, Run 2, on a tablet or phone. Passes when all ten behave as written.
