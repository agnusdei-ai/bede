# Bede 1.0 Mac acceptance handoff

**Application candidate under test:** `179f04d711ed5f495a417a371faf4c4de70cb7ab`, proposed by the owner on
2026-12-16 and not yet accepted. [#1081](https://github.com/agnusdei-ai/bede/pull/1081) is not merged; its
content is already in `main` (see `RELEASE_RECORD_1.0.md`). Both runs are PENDING until performed; neither
is waived. Record the results in `RELEASE_RECORD_1.0.md`.

The earlier candidate `62a205b1` is superseded: on a household installation with its own model it could
not teach a lesson (see the release record). Do not install its artifacts, and do not run a
`bede-1.0-mac-acceptance.sh` sent earlier.

Set the commit once in the terminal you use below:

```
SHA=179f04d711ed5f495a417a371faf4c4de70cb7ab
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
4. Docker Desktop for Apple silicon, running, with at least 8 GB of memory in Settings > Resources;
   `docker run --rm hello-world` works.
5. A copy of the repository: `git clone https://github.com/agnusdei-ai/bede.git ~/Code/bede`.
6. Your Family licence file on the Mac (AirDrop or USB, not email or chat).
7. About 40 GB free (`df -h ~`).
Ollama is installed by Run 1 itself, after asking.

## Step 1: get and check the artifacts (by hand)

Start the build by hand: Actions > "Bede Standard and Offline operator bundles" > Run workflow, on `main`
while `main` is at the application candidate (a run builds `main` as it is when it starts; a push to `main`
that touches the build's paths also starts one by itself). Check that the run's `source_sha` equals `$SHA`
before accepting it. It also pushes that commit's container images to the registry. When every job has
passed, download the Mac artifact for your chip from the run page. Then, for
Apple silicon:

```
shasum -a 256 bede-mac-engineering-unnotarized-arm64-$SHA.zip   # equals the digest the run page shows
unzip it, then: shasum -a 256 -c Bede-Engineering-Mac-arm64.dmg.sha256     # expected: OK
grep '"source_sha"' RELEASE_PROVENANCE.json   # expected: the release commit
```

| Check | Result |
|---|---|
| Zip SHA-256 | PENDING |
| DMG SHA-256 and `shasum -c` | PENDING |
| `source_sha` | PENDING |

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
included); the first turn completes with at least one Bede tool call. Time to first answer text is
reported, not a pass condition: the 30 s figure is the reference above, and a time over it is recorded as
over it (performance work is deferred to 1.0.x, owner 2026-12-14). Also record any empty reply
("NO TEXT"), timeout or error: each is a defect. This reading is settled here, before the run.

What Run 1 does not cover: it talks to the model directly, so none of the app's own steps run (safety
check, answer check, its note on each turn), the level is fixed rather than chosen turn by turn, and no
speech is measured. Run 2 covers the app.

| Run 1 | PENDING |
|---|---|

## Run 2: physical Mac acceptance

From the checkout of the release commit, with the DMG from step 1. Run it first without `--approve-downloads --go`: that is a read-only preflight that lists
what it would download.

```
bash scripts/mac/collect-g3-evidence.sh --session \
  --candidate $SHA \
  --dmg ~/Bede-1.0-release/Bede-Engineering-Mac-arm64.dmg \
  --license-file <your Family licence file> --context homeschool --voice none --approve-downloads --go
```

Evidence lands in `~/Bede-Acceptance/$SHA/`; report `SUMMARY.md`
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
