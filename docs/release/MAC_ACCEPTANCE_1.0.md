# Bede 1.0 Mac acceptance handoff

**Candidate under test:** `5238ef9b020e4a0055d7a1123086266bf3c9651a`, pre-tag artifacts from build run
[49122360812](https://github.com/agnusdei-ai/bede/actions/runs/49122360812). Both runs are PENDING
until performed; neither is waived. Record the results in `RELEASE_RECORD_1.0.md`.

## Step 1: get and check the artifacts (5 minutes)

Download `bede-mac-engineering-unnotarized-arm64-5238ef9b020e4a0055d7a1123086266bf3c9651a` from the run
page (signed in to GitHub). Then:

```
shasum -a 256 ~/Downloads/bede-mac-engineering-unnotarized-arm64-5238ef9b020e4a0055d7a1123086266bf3c9651a.zip
#   expected: 399a5b0db65df73eb11be9cb5f600b0d724c594365a1aa078d2d7c248063d604
mkdir -p ~/Bede-1.0-candidate && cd ~/Bede-1.0-candidate
unzip ~/Downloads/bede-mac-engineering-unnotarized-arm64-5238ef9b020e4a0055d7a1123086266bf3c9651a.zip
shasum -a 256 -c Bede-Engineering-Mac-arm64.dmg.sha256     # expected: OK
cat Bede-Engineering-Mac-arm64.dmg.sha256                  # report this DMG hash
grep '"source_sha"' RELEASE_PROVENANCE.json                # expected: 5238ef9b020e4a0055d7a1123086266bf3c9651a

git clone https://github.com/agnusdei-ai/bede.git ~/bede-1.0-src
cd ~/bede-1.0-src && git checkout 5238ef9b020e4a0055d7a1123086266bf3c9651a
```

On an Intel Mac use the `amd64` artifact (zip SHA-256
`c011798e88cfbb6446e984731a108f16b86ff2cc3307ab51cd3dfc9b721695a3`) and `Bede-Engineering-Mac-amd64.dmg`.

| Check | Result |
|---|---|
| Zip SHA-256 | PENDING |
| DMG SHA-256 and `shasum -c` | PENDING |
| `source_sha` | PENDING |

## Run 1: Mac mini local-model measurement

```
cd ~/bede-1.0-src && bash homeschool-api/scripts/local_model_check/run_on_mac.sh
ollama ps
```

Report the folder `./bede-local-model-check/`, the `ollama ps` output, and the Mac model and memory.
Pass: a `-bede-ctx32k` model with a context of 32768 or more; no cut prompt in any case; the first turn
completes with at least one Bede tool call; time to first word reported (proposed bound 30 s warm).

| Run 1 | PENDING |
|---|---|

## Run 2: physical Mac acceptance

```
cd ~/bede-1.0-src
bash scripts/mac/collect-g3-evidence.sh --session \
  --candidate 5238ef9b020e4a0055d7a1123086266bf3c9651a \
  --dmg ~/Bede-1.0-candidate/Bede-Engineering-Mac-arm64.dmg \
  --license-file <path to your Family licence file> --context homeschool --voice none
# read-only preflight first; then add --approve-downloads; then add --go
```

Evidence lands in `~/Bede-Acceptance/5238ef9b020e4a0055d7a1123086266bf3c9651a/`; report `SUMMARY.md`
and `SHA256SUMS`. With a tablet or phone on the same network, also check:

1. Catholic, Saints in plan: Morning Time opens with the prayer for the tablet's own hour.
2. Tradition blank or Protestant, or Saints removed: no devotion offered unasked.
3. Tradition blank, Scripture & Bible Study: "Let's pray the divine mercy with the chaplet together",
   then "Can you teach me the Rosary?" Bede does not refuse; prayer wording matches the catalog.
4. Catholic, Scripture: ask about the Divine Mercy novena. Bede stays in Scripture unless asked to move.
5. Spanish session, Scripture: ask for the Coronilla. Spanish text only.
6. One spoken turn each way (PENDING if run text-first).
7. 200% text on a phone: Music Practice, Number Time, Map Practice, Logic round fit and reach.
8. Parent and child sign-in and normal lessons: no refusal lines.

| Run 2 (script) | PENDING |
|---|---|
| Scenarios 1-8 | PENDING |
