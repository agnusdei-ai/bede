# Bede 1.0 Mac acceptance handoff

**Release commit under test:** `62a205b16f8de882bd6d2d76a6ef12fbd8f25433` (#1078 merged into main).
Both runs are PENDING until performed; neither is waived. Record the results in `RELEASE_RECORD_1.0.md`.

Use only the steps below. A `bede-1.0-mac-acceptance.sh` sent earlier was written for `eb72ded8`; do not
run it.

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
4. Docker Desktop for Apple silicon, running, with at least 8 GB of memory in Settings > Resources;
   `docker run --rm hello-world` works.
5. A copy of the repository: `git clone https://github.com/agnusdei-ai/bede.git ~/Code/bede`.
6. Your Family licence file on the Mac (AirDrop or USB, not email or chat).
7. About 40 GB free (`df -h ~`).
Ollama is installed by Run 1 itself, after asking.

## Step 1: get and check the artifacts (by hand)

Build run [49215850079](https://github.com/agnusdei-ai/bede/actions/runs/49215850079) (manual dispatch on the release commit, every job succeeded). Sign in to
GitHub, download the Mac artifact for your chip from the run page, then, for Apple silicon:

```
shasum -a 256 bede-mac-engineering-unnotarized-arm64-62a205b16f8de882bd6d2d76a6ef12fbd8f25433.zip
#   expected: 28218c78bc57d1066ffab2023e906b09fb070fe5d5486fbe38be80314ca2f797
unzip it, then: shasum -a 256 -c Bede-Engineering-Mac-arm64.dmg.sha256     # expected: OK
grep '"source_sha"' RELEASE_PROVENANCE.json   # expected: 62a205b16f8de882bd6d2d76a6ef12fbd8f25433
```

Intel Mac: `bede-mac-engineering-unnotarized-amd64-62a205b16f8de882bd6d2d76a6ef12fbd8f25433`, zip SHA-256
`6a451612fec519642052ae199e92110adf1f283d3c538471a32a408994e2b29f`.

| Check | Result |
|---|---|
| Zip SHA-256 | PENDING |
| DMG SHA-256 and `shasum -c` | PENDING |
| `source_sha` | PENDING |


## Run 1: Mac mini local-model measurement

Quit other large programs. Run the checker **from a checkout that has this document**: the copy at the
release commit stops its clock at any tool call, including one that shows the child nothing. It sends the
same saved requests (`requests.json`) as the release commit.

```
mkdir -p ~/Bede-Acceptance/62a205b16f8de882bd6d2d76a6ef12fbd8f25433/run1
cd ~/Bede-Acceptance/62a205b16f8de882bd6d2d76a6ef12fbd8f25433/run1
bash <checkout>/homeschool-api/scripts/local_model_check/run_on_mac.sh
ollama ps
```

Four cases: grade 3 math, grade 4 Morning Time in Spanish, kindergarten language arts, and grade 4 Saints
& Catechism in English for a Catholic family, the largest first turn (about 128K characters of request,
estimated at 22.5K tokens). Report the folder `bede-local-model-check/`, `ollama ps`, and the Mac model
and memory.

Pass: a `-bede-ctx32k` model with a context of 32768 or more; no cut prompt in any case (the Saints case
included); each first turn completes with at least one Bede tool call; no empty reply ("NO TEXT") and no
timeout or error. Time to first answer text is reported for the cold and warm turn of each case against
the 30 s reference.

What Run 1 does not cover: it talks to the model directly, at the model's own default reasoning level,
while Bede chooses low or medium turn by turn; and it measures no speech. Run 2 covers the app.

| Run 1 | PENDING |
|---|---|

## Run 2: physical Mac acceptance

From a checkout of the release commit (`git checkout --detach 62a205b16f8de882bd6d2d76a6ef12fbd8f25433`), with the
DMG from step 1. Run it first without `--approve-downloads --go`: that is a read-only preflight that lists
what it would download.

```
bash scripts/mac/collect-g3-evidence.sh --session \
  --candidate 62a205b16f8de882bd6d2d76a6ef12fbd8f25433 \
  --dmg ~/Bede-1.0-release/Bede-Engineering-Mac-arm64.dmg \
  --license-file <your Family licence file> --context homeschool --voice none --approve-downloads --go
```

Evidence lands in `~/Bede-Acceptance/62a205b16f8de882bd6d2d76a6ef12fbd8f25433/`; report `SUMMARY.md`
and `SHA256SUMS`. With a tablet or phone on the same network, also check:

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
