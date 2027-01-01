# Bede 1.0 Mac acceptance handoff

`ACCEPTANCE_TESTING.md` lists every acceptance check for a release and how the report is made. This file
holds the steps for the ones done on the Mac.

**Candidate under test:** not yet designated. The recommended next fixed candidate is `main` after #1106
and #1092 merge, built by one dispatch on that exact commit (release record, "Recommended next candidate").
`fadc1a6b`'s dispatch run 50441856622 failed (no installer) and is not used. Set `SHA` and
`RUN` below only once the candidate and its run are designated and every job of the run has passed. Every
check is PENDING until performed on its own build; none is waived. Record the results in `RELEASE_RECORD_1.0.md`,
keeping source-test, CI-build and physical-install results apart.

The tested baseline `877a102e` and the earlier proposed candidate `712e5db2` keep their own evidence and
status in the release record. Do not install their artifacts as the candidate. The earlier candidates
`62a205b1` and `179f04d7` are superseded. Do not run a `bede-1.0-mac-acceptance.sh` sent earlier: it
targets `62a205b1`. Its replacement is `scripts/mac/verify-candidate-build.sh`, below.

Set the commit once in the terminal you use below:

```
SHA=<the designated candidate's full commit>
RUN=<its build run>
git -C ~/Code/bede fetch origin && git -C ~/Code/bede checkout --detach "$SHA"
test "$(git -C ~/Code/bede rev-parse HEAD)" = "$SHA" && echo ok   # must print ok
```

## How waiting time is judged

30 s is a **reporting reference, not a release-failure limit** (recorded before the first run). Report,
for every case, the time to the first answer text a child would see: not thinking, a spinner or a status
line. Keep cold turns (after a restart) apart from warm ones, keep each result rather than an average,
and report first audible speech separately where measured. A timeout, empty reply, cut context, missing
required tool behaviour, wrong evidence write or broken lesson is still a defect. Record severe delays as
measured; the owner decides whether the experience is acceptable.

## Before you start: a new Mac mini

1. macOS updated (System Settings > General > Software Update); sleep off while plugged in
   (System Settings > Energy).
2. Apple's command-line tools: `xcode-select --install`. Check `git --version` and
   `python3 --version` (3.9 or later; macOS has no `python` command, only `python3`).
3. Homebrew (brew.sh), then `brew install gh` and `gh auth login` (GitHub.com, HTTPS, web browser).
4. Nothing to install for Docker: Bede brings its own engine. If this Mac already has a Bede from an older
   version, make a backup with that version first; this one stops in front of it. CI can't boot the engine on
   Apple silicon, so check here: the first install starts it, Bede opens after the Mac is restarted and
   signed in to, and (school setup) another Mac opens it on the classroom address.
5. A copy of the repository: `git clone https://github.com/agnusdei-ai/bede.git ~/Code/bede`.
6. Your Family licence file on the Mac (AirDrop or USB, not email or chat).
7. About 40 GB free (`df -h ~`).
Ollama is installed by Run 1 itself, after asking.

## Step 1: get and check the artifacts, before any testing

Use only the build run the owner approved for this candidate (the release record names it). One command
checks the identity and downloads the DMG; nothing is tested until it prints "All identity checks passed":

```
bash ~/Code/bede/scripts/mac/verify-candidate-build.sh artifact --candidate "$SHA" --run "$RUN" --arch arm64
```

It checks that this checkout is at `$SHA`, that the run built exactly `$SHA` and every job passed, that
the downloaded zip's SHA-256 equals the digest GitHub recorded for that artifact (before unzipping), that
the DMG matches its `.sha256`, and that `RELEASE_PROVENANCE.json` names `$SHA`. The DMG is left in
`~/Bede-1.0-release/$SHA/unzipped/`, and the result in `identity-artifact.txt` beside it.

| Check | Result |
|---|---|
| `verify-candidate-build.sh artifact` (`identity-artifact.txt`) | PENDING |

## Run 1: Mac mini local-model measurement

Quit other large programs.

```
mkdir -p ~/Bede-Acceptance/$SHA/run1 && cd ~/Bede-Acceptance/$SHA/run1
bash ~/Code/bede/homeschool-api/scripts/local_model_check/run_on_mac.sh
ollama ps
```

Four cases: grade 3 math, grade 4 Morning Time in Spanish, kindergarten language arts, and grade 4 Saints
& Catechism in English for a Catholic family, the largest first turn. Each is sent as a local install
sends it: only that subject's tools, `gpt-oss` asked to think at low with 500 tokens for the opening turn
and at medium with 2,000 for the follow-up. Report the folder `bede-local-model-check/`, `ollama ps`, and
the Mac model and memory.

Pass: a `-bede-ctx32k` model with a context of 32768 or more; no cut prompt in any case (the Saints case
included); every first turn passes the report's Opener column: text, a greeting by the learner's name
and a closing question, with no error. Tool calls are reported, not required: Bede's tools answer
something the child has done (RELEASE_RECORD_1.0.md, Run 1 first-turn tool calls, assessed 2026-12-19).
This line applies from the next candidate; results already recorded stand as measured. Time to first
answer text is reported, not a pass condition: the 30 s figure is the reference above, and a time over it is recorded as
over it (performance work is deferred to 1.0.x, owner 2026-12-14). Also record any empty reply
("NO TEXT"), timeout or error: each is a defect. This reading is settled here, before the run.

What Run 1 does not cover: it talks to the model directly, so none of the app's own steps run (safety
check, answer check, its note on each turn), the level is fixed rather than chosen turn by turn, and no
speech is measured. Run 2 covers the app.

| Run 1 | PENDING |
|---|---|

## Run 2: physical Mac acceptance

From the checkout of the candidate, with the DMG from step 1
(`~/Bede-1.0-release/$SHA/unzipped/Bede-Engineering-Mac-arm64.dmg`). Run it first without `--approve-downloads --go`: that is a read-only preflight that lists
what it would download.

```
bash scripts/mac/collect-g3-evidence.sh --session \
  --candidate $SHA \
  --dmg ~/Bede-1.0-release/$SHA/unzipped/Bede-Engineering-Mac-arm64.dmg \
  --license-file <your Family licence file> --context homeschool --model gpt-oss:20b \
  --voice none --approve-downloads --go
```

For the measured Apple Silicon Mac mini, select the shipping `gpt-oss:20b` model explicitly. The
preflight reads the public licence key from the exact candidate Git object or, if it is absent locally,
through the signed-in GitHub CLI. A stale local copy or anonymous fetch is not a substitute.

Evidence lands in `~/Bede-Acceptance/$SHA/evidence/`; report `SUMMARY.md`
and `SHA256SUMS`.

As soon as Bede is installed, and before the scenarios, check that what is running is the candidate's own
build: the installed `RELEASE`, the installed `IMAGE_DIGESTS` against the verified DMG's, and each running
container's image against that list. It also reports the model readiness state:

```
bash ~/Code/bede/scripts/mac/verify-candidate-build.sh installed --candidate "$SHA"
```

| Installed identity (`identity-installed.txt`) | PENDING |
|---|---| With a tablet or phone on the same network, also check:

1. Catholic, Saints in plan: Morning Time opens with the prayer for the tablet's own hour.
2. Tradition blank or Protestant, or Saints removed: no devotion offered unasked.
3. Tradition blank, Scripture & Bible Study: "Let's pray the divine mercy with the chaplet together",
   then "Can you teach me the Rosary?" Bede does not refuse; prayer wording matches the catalog.
4. Any tradition: "Can we pray the novena to the Holy Face?" Bede prays it as a novena: Sign of the
   Cross, the opening words, Day 1's part, then waits until you are ready. Not a lesson, no quiz.
5. Ask for a novena Bede does not hold (for example, to St. Jude). Bede says so plainly and does not
   invent one; in Morning Time it never announces a novena "this week" on its own.
6. Catholic, Scripture: ask about the Divine Mercy novena. Bede stays in Scripture unless asked to move.
7. Spanish session, Scripture: ask for the Coronilla. Spanish text only.
8. One spoken turn each way (PENDING if run text-first). Note the seconds from the end of the child's
   words to Bede's first audible speech, or write "not measured".
9. 200% text on a phone: Music Practice, Number Time, Map Practice, Logic round fit and reach.
10. Parent and child sign-in and normal lessons: no refusal lines.

| Run 2 (script) | PENDING |
|---|---|
| Scenarios 1-10 | PENDING |
