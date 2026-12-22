# Bede 1.0 release record

Tag: `bede-operator-v1.0.0`, cut at the exact accepted release commit. **Not pushed yet.** The owner
directed on 2026-12-14 to finish 1.0 with #1078 included and to cut the tag once the existing acceptance
checks pass on that commit. The release is not published until the tag-produced artifacts are verified
(last section).

This record holds no credential, token or licence key. Every result is PASS (with its evidence), FAIL,
or PENDING (not yet performed).

## 1. Release candidate

**Correction, 2026-12-19: three commits, three records.** Until now this section named one candidate,
`712e5db2`. Physical evidence was collected instead on `877a102e`, and `main` has moved to `fadc1a6b`.
Each commit keeps its own evidence and status. Nothing passes from one to another, and none is accepted.
Owner, 2026-12-19: preserve `877a102e` as the tested baseline.

| Commit | Role | Status |
|---|---|---|
| `712e5db2c670c12bfbc6c5de99857433d8b9081c` | Proposed private acceptance candidate (2026-12-18), build run 50296443123 | **Superseded for testing; not accepted.** Its build's checks on the Mac were never run (no download was made). The Run 1 results below were measured from a source checkout at this commit, not from its build |
| `877a102ec2918a6411376f319eea69e1aacf13a6` | **Tested baseline** (owner, 2026-12-19): #1102's merge, build run 50425249121 | **Physical evidence collected; not accepted.** It has FAIL results and NOT RUN checks (below) |
| `fadc1a6b9650bee55618cd98886e224e7f673d83` | Proposed next candidate (2026-12-19): `main` after #1073 | **Build FAILED; not tested; recommended superseded.** Build run 50441856622 (dispatched with the owner's approval, 2026-12-19 04:11 UTC) finished in failure: the Mac app, Windows and both Linux installer jobs failed at their download step, so it produced no installer (cause below). Its backend tests passed. It carries none of the confirmed capacity fix (#1106), so its packaged checks would be repeated on the next commit. Every check stays PENDING; none is run on this build unless the owner asks |
| next candidate, not yet a commit | **Recommended next fixed candidate:** `main` after #1106 and #1092 merge (below) | **PENDING.** Needs the owner's merges, then one build (a dispatch, because of the trigger gap below) |

### Run 1 on a source checkout of `712e5db2` (2026-12-19 01:24 UTC)

From `scripts/local_model_check`, unchanged by #1102. It ran on the Mac mini recorded below
(Mac16,11, M4 Pro, 48 GB, macOS 26.7.1, Ollama 0.40.22, `gpt-oss:20b`). This is a source-level measurement.
It is not a check of build 50296443123, and not of `877a102e`.

| Check | Result |
|---|---|
| Context: `-bede-ctx32k` model, 32768 or more | PASS |
| No prompt cut, Saints case included | PASS |
| The first turn makes at least one Bede tool call | **FAIL: 0 of 4 cases** |
| Time to first answer text, cold (reported, not gated) | 22.4 / 18.9 / 20.8 / 30.2 s |
| Time to first answer text, warm (reported, not gated) | 18.6 / 18.0 / 21.1 / 41.0 s |

### Tested baseline `877a102e`: physical evidence (2026-12-19)

The Mac mini is as recorded below. The install was a **scripted** Homeschool install: the DMG's sealed bundle,
its own `start.sh`, and the setup wizard's forms posted by script. It was **not** the app window and not
`collect-g3-evidence.sh` (Run 2), so Run 2 and scenarios 1–10 are NOT RUN on this commit. The install
ran alongside an existing household install, which it did not change. The licence was an existing trial
licence (6 learners), not a new purchase. Evidence stays on the Mac in
`~/Bede-Acceptance/877a102e/` and `~/Bede-1.0-release/877a102ec2918a6411376f319eea69e1aacf13a6/`. This
record holds no licence, credential or child content.

| Identity | Result |
|---|---|
| Run 50425249121 built `877a102e`, every job passed | PASS |
| Zip `bede-mac-engineering-unnotarized-arm64-877a102e…` (artifact 17284231818) SHA-256 `3b0e256d2e00175819d44f700dd3ee426dbb4e530f41693672c943b569cbbfbf` = GitHub's digest | PASS |
| DMG `Bede-Engineering-Mac-arm64.dmg` SHA-256 `3ed2ced0f783ec5277e1c05c10e8a63abad8c8a420dffbe97683ebc75f4a7891` (`shasum -c`) | PASS |
| `RELEASE_PROVENANCE.json` `source_sha` = `877a102e` | PASS |
| Installed `RELEASE`, `IMAGE_DIGESTS` = DMG's, running images (`verify-candidate-build.sh installed`, 01:39 UTC) | PASS: api `sha256:e1fd6dd0…99f8`, ui `sha256:c50008d4…dc7f`, trust `sha256:07bbc204…07e9`, voice `sha256:d9af9bcd…875e` (arm64) |

| Check | Result |
|---|---|
| Scripted install | PASS: 55 s, every stage done, the model reachable |
| Health; adult sign-in by API | PASS: `ready: true`; HTTP 200, no second factor demanded |
| Lessons: grade 4 science; grades 9 history, 10 science, 11 living books, 12 mathematics | PASS: openers' first text 17.1–18.7 s; replies ended in a tool card, or text at 42.2 s (grade 12) |
| Voice: audio generated | PASS: 5.2 s of audio in 0.9 s; 13.3 s in 2.2 s |
| Voice: listened to by the owner | PASS on both lines. Defect: "leaf" heard as "lay-f". The phonemes are correct (`lˈiːf`), so the voice model distorts the vowel. Owner: keep `bm_fable` for 1.0 |
| Fault 1: model server stopped 60 s | PASS: `model_server_unreachable` reported in 34 s; health stayed 200; a child turn got a friendly message in 1.3 s; ready 5 s after the model server reopened |
| Fault 2: API frozen three times | PASS: recovered in 92 s, then 194 s (the 120 s startup grace counts); the third freeze gave `recovery_budget_exhausted`, the supervisor stayed alive, and `start.sh` recovered in 12 s. The bound of 2 restarts in 15 minutes held. Finding: a hang inside the 120 s startup grace goes undetected until the grace ends |
| Fault 3: compose stop, then `start.sh` | PASS: 20 s |
| Fault 4: Docker Desktop stopped and started | PASS: Bede returned on its own 4 s after Docker Desktop started |
| Fault 5: child cancels mid-reply | PASS: the model request ended 0.2 s after the drop; the next turn took 1.4 s |
| False restarts | None, in lessons with turns up to 43 s and in the workload trials |
| Data kept through faults 3 and 4 | PASS, judged from row timestamps (the step-by-step counts were lost to a test-harness defect) |
| Scripted update to `148e93bc` (#1103's head), then rollback to `877a102e` | PASS: `start.sh` 12 s each way, healthy, expected images; every table's row count and the learner, licence and device-binding digests identical after each; `.env` unchanged. The first attempt's data comparison was invalid (a harness quoting defect) and was rerun |
| Update through the Mac app | **FAIL**: the app stops on a different installed `RELEASE` ("This Mac has another Bede pilot build. Review the installation before upgrading."), so there is no supported update path (DECISIONS row 31). Judged from the code, not run in the app window |
| Six learners at once, three trials | **FAIL**: the tutor answered 15 of 54 turns (28%); 34 stalled past the 45 s stall limit and 5 hit the safety-check timeout. Ollama serves one request at a time: queue wait median 18.1 / 9.7 / 18.0 s, p90 and max 45 s; generation median 1 s. No hang, crash or restart; every failed turn showed a recoverable message, and no unchecked message reached the tutor. The API log behind these counts was lost when the update test recreated the container; the per-turn client timings remain |
| Two, three and four learners at once (diagnostic, same script, no tuning, 3 trials each) | **Measured, no pass bound set.** Turns answered: 2 learners 15 of 18 (83%), 3 learners 21 of 27 (78%), 4 learners 29 of 36 (81%). Safety-check timeouts 2 / 3 / 5; 45 s stalls 1 / 3 / 2. Losses start at two learners and are mostly the safety check: with one model slot it queues behind other children's lesson replies and its 20 s timer runs out before the model starts on it (10 such timeouts in the API log). Confirmed defect, fixed in #1106; measured on this install before merging (below). Evidence: `workload-diag/` |
| Trial backup | PASS: restored into a throwaway database, and the counts matched |

NOT RUN on `877a102e`, each kept as NOT RUN:
- the install through the app window, and Gatekeeper;
- trusting Bede's certificate in Keychain;
- recovery after sign-in or a restart;
- a fresh self-service licence and its email;
- an off-Mac backup;
- Run 2 (`collect-g3-evidence.sh`) and scenarios 1–10;
- the drawing checks;
- Run 1 on this commit's build.

**Run 1 first-turn tool calls, assessed 2026-12-19.** The FAIL stands as measured against the criterion
set before the run. The assessment is that the criterion, not the product, is at fault: Sacred Rule 9 in
`services/ai_service.py` tells Bede to open a subject with a greeting, one sentence introducing it and a
Socratic question, and every first turn did exactly that. Bede's tools (hints, narration, drawing) answer
something the child has done, so a first turn without one is the intended behavior. The criterion for
the next candidate is set before its run, not fitted to this result: the first turn completes with the
opener (greeting by name and a question) and no error or safety-check message; tool calls are reported,
not required. This does not change any result recorded here.

### Next fixed candidate `fadc1a6b` and its rerun scope

`git log 877a102e..fadc1a6b` is four merges:

| Merge | Commit | Ships in | Rerun on `fadc1a6b`'s own build |
|---|---|---|---|
| #1103 | `f134487c` | Mac bundle (`docker-ready.sh`), Mac app (`BedeInstallerApp.swift`) | Artifact identity; scripted install; faults 3 and 4; the app-window install (human) |
| #1104 | `f28ee6a4` | Docs; licence-server test only | None |
| #1101 | `0b91be60` | Records; `verify-candidate-build.sh` and its test (acceptance tooling, never shipped) | The merged checker is used for both identity checks |
| #1073 | `fadc1a6b` | API image (`services/ai_service.py`, new `services/repeat_guard.py`); Run 1 requests regenerated | Installed identity; health; lessons (grade 4 and grades 9–12); Run 1, four cases, with the regenerated requests; fault 5 (later-round text is now held); fault 2 with its false-restart watch; the 2/3/4/6-learner workload with the same script |

These apply in every case, because each image is rebuilt and carries its own digest, and nothing is
inherited:
- installed identity for every image;
- fault 1;
- one voice line;
- the scripted update `877a102e` → `fadc1a6b` with the data comparison, which is also this candidate's update test.

`voice-service/` is unchanged since `877a102e`, so the owner's listening result applies to the voice
source, not to `fadc1a6b`'s build. Listening on that build is NOT RUN unless the owner repeats it. Every
NOT RUN item above stays NOT RUN until exercised. No FAIL above is cleared by this candidate: none of the
four merges addresses capacity, the in-app update path, first-turn tool calls or the startup grace.

**`fadc1a6b` had no build of its own.** The push trigger of `build-bede-operator.yml` lists `packaging/**`,
`voice-service/**` and a few named API files, but not `homeschool-api/services/**`. So #1073 started no
installer or image build, and no `sha-fadc1a6b…` images exist. The owner approved a `workflow_dispatch`
of that workflow on `main` while `main` was exactly `fadc1a6b`, with the default targets. It pushes
container images to the registry. It runs as
[50441856622](https://github.com/agnusdei-ai/bede/actions/runs/50441856622), with `head_sha` `fadc1a6b`
confirmed (2026-12-19 04:11 UTC). Until it finishes and passes, and its artifacts pass the identity
check, every check above is PENDING. The trigger gap means
an API-only change can reach `main` with no installer or image of its own.

**Run 50441856622 FAILED (2026-12-19 04:22 UTC).** The Linux packages built, but the Mac app, Windows and
both Linux installer jobs stopped at their download step: `Artifact not found for name:
bede-standard-linux-arm64-fadc1a6b…`. The dispatch's default targets (`mac-arm64 windows-amd64
linux-arm64`) leave out `bundles`, and only the `bundles` target uploads the bundle each installer job
downloads, so a dispatch with the default targets cannot produce an installer. This is a defect of the
build workflow, not of Bede. It needs no workflow change to work around: the next dispatch names `bundles`
with its targets (for the Mac mini, `bundles mac-arm64`). `fadc1a6b` is not rebuilt.

**Correction, 2026-12-16.** This record said the release commit would be the merge commit of
[#1081](https://github.com/agnusdei-ai/bede/pull/1081). That is no longer required, and the pull request
is not to be merged to create one. Its content is already in `main`: a trial merge of #1081's head
(`5a02fed3f0f2b80545fbeeb5e80475c6cbad5075`) into `main` at `179f04d711ed5f495a417a371faf4c4de70cb7ab`
gives a tree identical to `main`'s own (`83154f3ea64c6a4599738809262e48e4c8b1c6de`), so a merge would add
no content. The drawing-tool sentence entered `main` with #1083 (`cb26d034`). Of the other files #1081
changes, `main` holds the same content, except `ai_service.py`, where `main`'s version is newer and
contains the sentence. The checks on #1081's head (24 succeeded, 4 skipped) ran on its older base and are
not checks of `main`. Owner decision, 2026-12-16.

The release identity is a full 40-character commit SHA, resolved once its CI has finished and recorded
here. It is never written as "the tip of `main`".

| Item | Value |
|---|---|
| Proposed acceptance candidate | `712e5db2c670c12bfbc6c5de99857433d8b9081c`, the squash merge of [#1099](https://github.com/agnusdei-ai/bede/pull/1099) (model readiness), merged 2026-12-18 with the owner's confirmation at the reviewed head `3d9106a7d7576a9f7e5461dd630cd29f00ff0565`; same file tree (`857428e0995c836d90bb667dd9328c932eb32b82`). **A private acceptance candidate: not accepted, not the final candidate while a required shipping fix remains outside it.** Superseded for testing on 2026-12-19 by the tested baseline `877a102e` (correction above) |
| Release coordinator | One session chooses, builds and publishes the candidate (owner, 2026-12-18). Other sessions work in isolated branches and report commits and evidence to it |
| CI on #1099's head | PASS: 58 of 58 check runs succeeded on `3d9106a7` |
| CI on the candidate | PASS: 74 check runs succeeded, 23 skipped, none failed (read 2026-12-19 00:45 UTC, every run finished) |
| Independent review of #1099 | PASS: nothing blocking. Its two should-fix items (a readiness wait that could stop a successful install under Windows PowerShell 5.1, and "make sure Ollama is open" said when the model is not installed) were fixed in `3d9106a7`. Open nits: "ready" means the model is listed, not that its context-sized copy can be made; "fallback" assumes the backup provider works; a model that keeps dropping could trip the backend-failure email; no test boots the real app startup to start the check |
| Acceptance build | Run [50296443123](https://github.com/agnusdei-ai/bede/actions/runs/50296443123), started by the merge's push (pushes build every target), all 11 jobs succeeded. **Designated by the owner on 2026-12-19 00:44 UTC (2026-12-18 18:44 UTC−6) as the private acceptance build, subject to the identity checker.** This selects what is tested; it accepts and publishes nothing |
| Lifecycle recovery | The watchdog revision is **outside** this candidate. It merged afterwards as [#1102](https://github.com/agnusdei-ai/bede/pull/1102) (`877a102ec2918a6411376f319eea69e1aacf13a6`, 2026-12-19 01:26 UTC: Docker Desktop opened on start, an out-of-process API watchdog), merged outside the release coordinator; its push build is run 50425249121. Its follow-up, [#1103](https://github.com/agnusdei-ai/bede/pull/1103) (the Docker wait keeps its promised time), merged the same way at 2026-12-19 02:20 UTC as `f134487c`. Acceptance on `712e5db2` makes no claim about the revised watchdog contract. If #1102 is required for 1.0, a newer candidate is designated and the affected checks are repeated on it |
| Licence server | Production deployment of `bede-license-server` from `712e5db2` (its `license-server/` is identical to #1097's merge `46e9b146`): **approved by the owner 2026-12-19 00:34 UTC (2026-12-18 18:34 UTC−6), not executed.** Blocker: the release-coordinator session has no deploy tool, no Cloudflare credential and no network route to Cloudflare, and the owner is not running commands by hand. The live Worker (last modified 2026-12-17 01:41 UTC) predates #1094 and #1097. Cross-site refusal, plain-text refusal and health checks after deployment: PENDING |
| Tag target | `bede-operator-v1.0.0` at the accepted candidate, once acceptance passes. Not pushed |
| Public demo API | Not a release gate |

### Artifacts of run 50296443123

Zip SHA-256 as GitHub records each artifact (retained until 2027-01-17).

| Artifact | ID | Bytes | Zip SHA-256 |
|---|---|---|---|
| `bede-linux-native-standard-amd64-712e5db2c670c12bfbc6c5de99857433d8b9081c` | 17226799728 | 476,999 | `2c65b36313731c2eb856eb1273f92a6f43a01800e778e8c6bedde36c1ba15c65` |
| `bede-linux-native-standard-arm64-712e5db2c670c12bfbc6c5de99857433d8b9081c` | 17227571184 | 477,009 | `db8ebb56fb2c4a8c8720ff7a6f1a9123d2518f3eceb44dae329a74e7e5c28c2f` |
| `bede-mac-engineering-unnotarized-amd64-712e5db2c670c12bfbc6c5de99857433d8b9081c` | 17226599424 | 1,361,451 | `0f90058d6159fdb838a33f9d4818e967113fe103aead78509bd36b259628ed95` |
| `bede-mac-engineering-unnotarized-arm64-712e5db2c670c12bfbc6c5de99857433d8b9081c` | 17227420809 | 1,355,482 | `c86e90836d6984350da338a2e8316655032ed03d4e376e8de8328516512bf4a9` |
| `bede-offline-linux-amd64-712e5db2c670c12bfbc6c5de99857433d8b9081c` | 17227531840 | 926,949,522 | `fb23a6f753c868ed71afdfca06fdd689a70bb281a206ffe5060eb977cf8efec2` |
| `bede-offline-linux-arm64-712e5db2c670c12bfbc6c5de99857433d8b9081c` | 17226102868 | 890,374,799 | `2bffddc333bf87b24ab309eb6044739aae32131773e510158b46257d9aaaf091` |
| `bede-standard-linux-amd64-712e5db2c670c12bfbc6c5de99857433d8b9081c` | 17226539310 | 53,480 | `c47d641bff08656ef7f5eabe69ab89b04023e0f5969e00b39fc37ea0a7e1f4fb` |
| `bede-standard-linux-arm64-712e5db2c670c12bfbc6c5de99857433d8b9081c` | 17227475177 | 53,347 | `8780b4f971866dbb9d05423d405c5fa0ac6e7f401eee648fd834e6b81bd3ab08` |
| `bede-valor-prepilot-walkthrough-712e5db2c670c12bfbc6c5de99857433d8b9081c` | 17224729289 | 8,743 | `c00126714565259a91b04d4f78e305db1aabcad740669e0ffb38af8db1ff48b7` |
| `bede-windows-engineering-unsigned-amd64-712e5db2c670c12bfbc6c5de99857433d8b9081c` | 17225743691 | 2,150,798 | `56cdee3d8cb8d34769b89af8200e3f37c8e449c8b840e2ac7e1125d0d9bd7bb4` |

### Container images of run 50296443123

Tag `ghcr.io/agnusdei-ai/bede-<image>:sha-712e5db2c670c12bfbc6c5de99857433d8b9081c-<arch>`; manifest digests
as `docker push` reported them in the package jobs.

| Image | amd64 | arm64 |
|---|---|---|
| bede-api | `sha256:860e1d5877b8a09f7d0dfb2390c4fb6766e4c65a70074ba9792fc90cff03c947` | `sha256:7969a9148c1be7a91ed132a67e148f7fc3cfb6630aad1ee4917c2113bd854635` |
| bede-ui | `sha256:34ff2f73203c78fd47b72bbdadc2bc351c1af1587380581b04d383314ea3e17d` | `sha256:06a3993068656b7654f1d56dfed784f36b84caf42b48565a00e02f1bd4f02580` |
| bede-trust | `sha256:508356a28bcc7039c1fef539761cd8a326c91ede29ae8ad7263ed6dfaef6f9dd` | `sha256:25c87050df6ea8712397a6c2edff04de039acfe83d5a0ae9516286241fe51358` |
| bede-voice | `sha256:91cec0db5cc83e30c6d902bbec11b5aed20405265735629768bf24439a896eef` | `sha256:102b2ee3b1248462d8e29efd18cd3319e7bba56c5304d37b7321eec1fe68fd73` |
| bede-wizard | `sha256:98365db184be2d90c1f94ec900b364461a407a61dea960600b817d02a67af8bb` | `sha256:cd007c8053881beaa91a1cbd2dced0759fdc8a6805946b1e499293a28270e5e9` |

### Identity check of the acceptance build (`verify-candidate-build.sh artifact`)

Run from the release-coordinator session (Linux, CI-side, not the Mac) on 2026-12-19 00:45 UTC.

| Check | Result |
|---|---|
| checkout at `712e5db2` | PASS |
| run 50296443123 built `712e5db2` | PASS (event `push`) |
| every job of the run passed | PASS |
| zip download, zip SHA-256 against GitHub's digest, DMG `shasum -c`, `source_sha` | NOT RUN: the session cannot reach GitHub's artifact storage. Not run on the Mac either: testing moved to `877a102e` before this build was downloaded |

### Candidate history

None of these candidates has release acceptance. Each keeps only its own evidence; nothing is inherited
by a later commit.

| Candidate | Commit | Status |
|---|---|---|
| `62a205b1` | #1078's merge, 2026-12-14 | Superseded by #1082: a household install with its own model could not teach. Build run 49215850079 is its own record only |
| `179f04d7` | `main` after #1088, 2026-12-16 | Proposed by the owner, not accepted. Its CI had one failure (`Workers Builds: bede`, unread). No installer build or acceptance ran on it. Superseded by the merges below |
| `712e5db2` | #1099's merge, 2026-12-18 | Proposed acceptance candidate; superseded for testing 2026-12-19. Run 1 from its source only; its build never checked on the Mac |
| `877a102e` | #1102's merge, 2026-12-19 | Tested baseline (owner, 2026-12-19). Physical evidence above, with FAIL and NOT RUN results; not accepted |
| `fadc1a6b` | `main` after #1073, 2026-12-19 | Proposed; build run 50441856622 FAILED (no installer: dispatch targets lacked `bundles`); not tested; recommended superseded by `main` after #1106 and #1092 |

### What `712e5db2` carries since `179f04d7`

`git log 179f04d7..712e5db2` is seven merges. Five reach the installers or images:

| Merge | Commit | Ships in | Change |
|---|---|---|---|
| #1089 | `5aedf6cf` | the repository only | Records: the candidate named by full SHA |
| #1090 | `3832ea53` | API, setup wizard, Mac installer, licence server | Activation from the welcome email; onboarding links point at real addresses |
| #1091 | `cbcba1b6` | UI image, licence server | Vite advisory patched; G3 lockfile test fixed |
| #1094 | `86f07d79` | licence server, docs | Licensing pages, one per path, both prices |
| #1097 | `46e9b146` | licence server | Refuses cross-site posts that send email; security headers |
| #1098 | `d56405fd` | API | Six children in a lesson at once (`lesson_seats.py`); switches for the local-model speed experiments |
| #1099 | `712e5db2` | API, UI, every installer and launcher | Model readiness: Bede reports whether it can reach its model |

### Open pull requests the owner has not yet ruled on for 1.0

Until each is ruled required or deferred to 1.0.x, no candidate is the final candidate. #1073 merged on
2026-12-19 (`fadc1a6b`). Still open, with the assessment against what was observed (2026-12-19):

| PR | What it does | Observed failure it addresses | Recommendation |
|---|---|---|---|
| [#1106](https://github.com/agnusdei-ai/bede/pull/1106) | Local model: safety checks served first, then lessons, then background work; the check's limit starts once it has the model; four children at once by default, and Setup says so | Two to six learners at once (safety-check starvation) | **Required for 1.0.** In the next candidate. Ships in the API image |
| [#1092](https://github.com/agnusdei-ai/bede/pull/1092) | Setup screen's "Need a license?" goes to the trial page that emails a key, not the inquiry form; licence server address `licensing.agnusdei.ai` | 1.0 requires a self-service licence path; the setup screen sent families to a form that emails the owner (manual issuance). The fresh self-service licence is NOT RUN on `877a102e` | **Required for 1.0.** In the next candidate (it changes the setup wizard). Its licence-server half takes effect only when the owner deploys the licence server, a separate decision |
| [#1095](https://github.com/agnusdei-ai/bede/pull/1095) | One layout and a plain-text copy for every licence email; plainer wording. Built on #1092's commits | None observed; the trial email arrived as unstyled HTML. A plain-text copy helps the self-service email arrive | **Include with #1092's licence-server deploy**, merged after #1092. Its only shipped change outside the licence server is #1092's wizard line, so it does not move the candidate |
| [#1093](https://github.com/agnusdei-ai/bede/pull/1093) | Website: family offer and buttons go to the trial page | The site sent families to the inquiry form | **For the 1.0 launch, not the candidate.** Merge only after `licensing.agnusdei.ai` is live (the site deploys from `main`) |

### #1106 measured before merging (877a102e install, 2026-12-18 and 19)

#1106's changed API files were mounted read-only over the `877a102e` API image (no build; removed
afterwards, and the installed identity re-checked: PASS). Same scripts as the diagnostic above, no tuning;
a turn of 45 s or more counts as missed. Ollama `gpt-oss:20b` on the Mac mini.

| Run | Setup | 2 learners | 3 learners | 4 learners | Six at once |
|---|---|---|---|---|---|
| `877a102e` (above) | no queue, one model slot | 83% | 78% | 81% | 28% |
| A, `35c2b8d5` | one slot, limit 4 | 100% | 100% | 94% | 4 taught, 2 asked to wait, no failures |
| B, `35c2b8d5` | two slots, limit 6 | 89% | 93% | 86% | 43% (26 stalls) |
| C, `35c2b8d5` | one slot, `ministral-3:14b`, limit 6 | 1 of 6 in one trial | NOT RUN | NOT RUN | NOT RUN |
| V3, `6d7826d3` | one slot, limit 6 | 89% | 100% | 92% | about 35% (35 stalls) |

Safety-check timeouts: 10 on `877a102e`, none in any #1106 run. An earlier version of #1106 (`b8b73527`)
held the model's turn while tool calls were replayed and answered 64% at four learners; its run was stopped
and kept as aborted. Two B trials run with the earlier limit of 4 are kept apart and excluded. C was stopped
on the owner's instruction (the wrong model for this Mac: it read prompts about five times slower than
`gpt-oss:20b`). V3's change (background work after lessons, and low reasoning for the math-evidence check)
showed no measurable gain; it is kept because it is correct. The limit for 1.0: **four children in a lesson
at once**, one model slot. Evidence: `~/Bede-Acceptance/1106-v2/`, `~/Bede-Acceptance/1106-v3/SUMMARY.md`.

### Recommended next candidate and its rerun scope

`main` after #1106 and #1092 merge. Because of the trigger gap below, its build is a dispatch on that exact
commit. Valid `877a102e` evidence carries over where nothing it depends on changed: faults 1, 3 and 4,
the trial backup, scripted install and update tooling, the voice service (unchanged) and every NOT RUN item.
Rerun on the new build:
- artifact and installed identity;
- the scripted update `877a102e` → candidate with the data comparison, then rollback to `877a102e`;
- core smoke: health, sign-in, one lesson in grade 4 and one in grades 9–12, one voice line;
- the changed paths: two and four learners at once with the same script (#1106), Setup's line saying how
  many children can be in a lesson at once, checked as rendered (#1106), fault 2 with its
  false-restart watch and fault 5 (#1073), Run 1's four cases with the criterion above (#1073);
- the setup screen's licence link goes to the trial page (#1092), checked in the setup wizard's source and
  its page. The fresh licence email stays NOT RUN until the licence server is deployed.

**Application candidate and documentation commit.** Records changes land after the candidate and carry
no application change. Before the tag is cut, `git diff --stat <candidate> <documentation commit>` must
list only files under `docs/`, plus the acceptance tooling that never ships in an installer or image:
`scripts/mac/verify-candidate-build.sh`, its test `homeschool-api/tests/test_verify_candidate_build.py`
and that test's entry in `.github/workflows/test.yml`'s change filter (added 2026-12-18). The tag stays on
the candidate.

**Builds of earlier commits are not the candidate's build.** Run 49870181384 built `6e7e4baa` (the commit
before #1088). It and every other earlier build keep their own artifact and image identities and are not
substituted for the candidate's.

**Earlier evidence keeps its own identities.** None of it is moved onto the candidate. The installer built
from `c829cc09571a8f607df8603558ca9a9aa3525cfc` (run 49710164548) is evidence for that artifact only, and
the size work (decision 66) supersedes it; the earlier candidate `62a205b1` is described below.

The candidate's checksums and results are known only after its build. They are recorded with the evidence
in `~/Bede-Acceptance/<full 40-character SHA>/`; adding them here is a records-only change and does not
move the tag.

### What 1.0 carries

- One shipping local model, `gpt-oss:20b`, with the Kokoro voice; `gemma4:12b` reads pictures on 48 GB
  Apple silicon (decision 63). The Qwen installer option is removed, and no Ministral model ships.
- How long Bede thinks, never above medium (decision 65 and its 2026-12-14 amendment): low or medium
  chosen reply by reply; the parent chooses Automatic, Quicker or Deeper; the learner may choose Answer
  faster, Let Bede choose or Think longer for their own sitting unless the parent switches that off; a
  sitting whose replies run slow drops to low and comes back up once replies are quick again.
- A household that keeps everything on this computer can reach its own model, and the safety check gives a
  local model time to answer (#1082).
- Math answers checked in code after the reply; a right answer after a hint is recorded as helped.
- Play It Back melody round (decision 64).
- Evening prayers on request in every subject (#1077), and the novenas and Holy Face novena (#1071).

### Decisions for 1.0 (owner, 2026-12-14)

- The parent and learner reasoning controls and the adaptive low/medium behaviour ship as built. They
  are not redesigned for this release unless a reproducible correctness defect requires it.
- No 32 GB measurement hold and no new hardware requirement (decision 62's 2026-12-13 amendment stands).
  Every model measurement for 1.0 is from one machine: a Mac mini (Mac16,11), Apple M4 Pro, 48 GB,
  macOS 26.7.1, Ollama. Bede has **not** been measured on 32 GB, 24 GB or an Intel processor; that is
  stated as unmeasured, not as a gate.
- **Waiting time is reported, not gated** (recorded before any acceptance run). 30 s is a reference for
  1.0, not a release-failure limit. Run 1 reports, for every case, the time to the first answer text a
  child would see (not thinking, a spinner or a status line), cold first turns apart from warm ones, each
  result on its own, with first audible speech apart where measured. This waives no functional check: a
  timeout, empty reply, cut context, missing required tool behaviour, wrong evidence write or broken
  lesson is still a defect. Severe delays are recorded as measured for the owner's acceptance decision
  and are not by themselves marked acceptable.
- The measurements in `evidence/1.0/adaptive-reasoning/` were made on `86b5e555` and are historical.
- Deferred to 1.0.x: broader scheduling, memory-pressure admission, high-reasoning triggers and
  performance optimization.
- Acceptance is the existing final-candidate checks in `MAC_ACCEPTANCE_1.0.md` (artifact identity,
  Run 1 and Run 2), not a new qualification program.

### Acceptance on the next candidate (`fadc1a6b`)

The scope is in its rerun table above. Results for `712e5db2` and `877a102e` are in their own sections.

| Check | Result |
|---|---|
| Artifact identity: `scripts/mac/verify-candidate-build.sh artifact` (run, zip SHA-256 against GitHub's digest, DMG `shasum -c`, `source_sha`) | PENDING: build run 50441856622 in progress |
| Installed identity: `verify-candidate-build.sh installed` (installed `RELEASE`, `IMAGE_DIGESTS`, running image digests) | PENDING |
| Run 1, four cases, on the Mac mini above with `gpt-oss:20b` (time to first word reported, not a pass condition) | PENDING |
| Run 2, physical Mac acceptance (`SUMMARY.md`, `SHA256SUMS`) | PENDING |
| Scenarios 1-10 (scenario 8, a spoken turn each way, stays PENDING if Run 2 is text-first with `--voice none`) | PENDING |
| Drawing, tool path: an eligible child who asks to draw or write gets the canvas through the drawing tool, checked on the candidate's own build (the earlier 13 of 15 was measured on `gpt-oss:20b` at `5a02fed3`, on the older base) | PENDING |
| Drawing, oral-only exception: a child still at the oral-only stage is not sent to the canvas by the model. The unit test `test_foundations_stage_keeps_narration_oral_only` checks the stage guidance text only; no model behaviour has been measured | PENDING |

### Remaining work, in order

0. Run 50441856622 (`fadc1a6b`, owner-approved dispatch) FAILED: no installer, because the default
   targets lack `bundles`. Recommended: do not rebuild or test it; #1106 and #1092 are required, so the next candidate is `main` after both
   merge, built by one dispatch with targets `bundles mac-arm64`, with the rerun scope above.
1. PENDING: the owner rules each open pull request above required for 1.0 or deferred to 1.0.x. A
   required one goes in through review, and a newer candidate is designated before packaged acceptance.
2. PENDING: the owner approves the exact build (the push-started run 50296443123, or a dispatch) and its
   external effects (it pushes the candidate's container images to the registry).
3. PENDING: on the Mac, `scripts/mac/verify-candidate-build.sh artifact` passes for the candidate and
   that run, then the acceptance checks above, then `verify-candidate-build.sh installed` passes.
   Source-test, CI-build and physical-install results are recorded separately.
4. `bede-operator-v1.0.0` is pushed at that exact commit; the tag build is verified (last section);
   the GitHub release "Bede 1.0" is published.

## Findings before the release commit (2026-12-14)

Measured on the Mac mini named above, `gpt-oss:20b`, Ollama 0.40.22. These are not acceptance results:
acceptance runs on the release commit. Replies and raw timings stay on the Mac in `~/Bede-Acceptance/`.

### A lesson journey on `62a205b1` found two blocking defects

Run from source with "Keep everything on this computer" on.

| Defect | Cause | State |
|---|---|---|
| No reply to a lesson turn | The offline boundary refused the local model's own transport | Fixed in #1082 |
| Lessons refused under load | The safety check waited behind the previous turn's work and timed out | Fixed in #1082 |

After the fix, six math answers sent back to back were all answered, with no safety-check log lines.
Seen and not fixed: Bede praised a wrong answer ("6 groups of 7 is 36").

### Run 1 rehearsal on `3a99c882`, checker as it then was

It sent every tool (about 20,000 to 26,000 prompt tokens) at the model's default level with 500 tokens.
No prompt was cut; context 32768; all in the GPU. Cold first text 31.7 to 53.7 s, warm 2.7 to 3.9 s. No
first turn called a tool. The Saints case stopped mid-sentence, and its follow-up showed nothing.

### The same four cases with the corrected checker (#1081)

| Case | Prompt tokens | First text, cold | First text, follow-up | Tool call, first turn |
|---|---|---|---|---|
| Grade 3 math | 12,905 | 18.6 s | 21.8 s | none |
| Grade 4 Morning Time, Spanish | 12,900 | 20.0 s | 22.8 s | `request_narration` |
| Kindergarten language arts | 14,155 | 20.7 s | 21.0 s | none |
| Grade 4 Saints & Catechism | 18,867 | 28.9 s | 35.8 s | none |

No prompt was cut and no reply was empty. Against the settled pass line, a tool call in the first turn,
one case of four has one.

**A change of thinking level makes the model re-read the whole prompt.** Measured on one case: 0.2 s to
read it when the level stayed the same, 16.9 s when it went from low to medium, 0.1 s once it stayed at
medium. That is why the follow-ups above are as slow as the first turns. Recorded for 1.0.x; the
reasoning controls ship as built.

### Tool calls after a child's answer, through the app's own lesson path

| Set | Before #1081 | With #1081 |
|---|---|---|
| Six cases, 5 attempts each | 28 of 30 | 28 of 30 |
| The child asks to draw, 15 attempts | 8 | 13 |
| A hint is called for, 15 attempts | 15 | 14 |

#1081 changes one sentence of the drawing tool's description. The six cases are two hints (English and
Spanish), a right answer, a request to draw and two open turns. The samples are small.

These were measured on the Mac mini with `gpt-oss:20b` at `5a02fed3` (the head of #1081, on its older base
`3a99c882`), before the torch-free speaker encoder. They are historical evidence for that commit, not
measurements of the application candidate, whose drawing checks are PENDING (section 1).

### Choice of model

On the same lesson requests, with tools offered directly to the model: `granite4.2:8b` with thinking off
called one in 11 of 15 (about 100 s cold), `gpt-oss:20b` 6, `inkling-2-mini` 4, the `gemma4` sizes 0 or 1.
On a short prompt `gpt-oss:20b` scored 5 of 5. `gpt-oss:20b` stays the shipping model.


## Earlier candidate `62a205b1` (superseded by #1082)

Superseded on 2026-12-14: a lesson journey on the Mac mini found that a household installation with its
own model could not teach. Fixed in [#1082](https://github.com/agnusdei-ai/bede/pull/1082) (`3a99c882`).
It will not be tagged; its artifacts are kept below as a record and are not release artifacts.

| Item | Value |
|---|---|
| Release commit | `62a205b16f8de882bd6d2d76a6ef12fbd8f25433`, promoted 2026-12-14. It is #1078's merge commit as the pull request records it (`merge_commit_sha`, merged 04:57:04 UTC); its one parent is `ce8f46cc` (#1079), and its file tree is identical to #1078's tested head `41ef7b5454ab5262ae1c37823d005cf83e00d37a` (empty `git diff`) |
| Tag target | `bede-operator-v1.0.0` at `62a205b16f8de882bd6d2d76a6ef12fbd8f25433`, once acceptance passes. Not pushed |
| CI on #1078's final head | PASS: 63 of 63 check runs succeeded on `41ef7b54` |
| CI on the release commit | PASS: 59 check runs succeeded and 1 skipped (`repair`, the release-repair job, which runs only when a repair is scheduled), including `api-tests` and "Workers Builds: bede" |
| Installer build of it | PASS: run [49215850079](https://github.com/agnusdei-ai/bede/actions/runs/49215850079), manual dispatch on `main` at `62a205b16f8de882bd6d2d76a6ef12fbd8f25433`, targets `mac-arm64 mac-amd64 windows-amd64 linux-amd64 linux-arm64 bundles checks`, all 11 jobs succeeded (04:57-05:15 UTC) |
| Public demo API | Not a release gate |

### Artifacts of run 49215850079

Zip SHA-256 as GitHub records for each artifact.

| Artifact | ID | Bytes | Zip SHA-256 |
|---|---|---|---|
| `bede-mac-engineering-unnotarized-arm64-62a205b16f8de882bd6d2d76a6ef12fbd8f25433` | 16719836930 | 1,294,934 | `28218c78bc57d1066ffab2023e906b09fb070fe5d5486fbe38be80314ca2f797` |
| `bede-mac-engineering-unnotarized-amd64-62a205b16f8de882bd6d2d76a6ef12fbd8f25433` | 16719767141 | 1,297,395 | `6a451612fec519642052ae199e92110adf1f283d3c538471a32a408994e2b29f` |
| `bede-windows-engineering-unsigned-amd64-62a205b16f8de882bd6d2d76a6ef12fbd8f25433` | 16718823743 | 2,125,409 | `25cbbe8dd0ebb767b4678318e873bffc8f968cf12ecd389382f9cf139218774f` |
| `bede-linux-native-standard-amd64-62a205b16f8de882bd6d2d76a6ef12fbd8f25433` | 16719541665 | 438,746 | `3ae5ba88a602a0f15b7914c433904c2761a60ec90cb664e03701ee46828971a0` |
| `bede-linux-native-standard-arm64-62a205b16f8de882bd6d2d76a6ef12fbd8f25433` | 16719777016 | 438,761 | `4fcfdf8fd528e25e9b8e3e5106cc1fe4da4b1597dd1bf9ebf746e7dd4f768edf` |
| `bede-standard-linux-amd64-62a205b16f8de882bd6d2d76a6ef12fbd8f25433` | 16719344166 | 36,447 | `88b0f4efe7ebad3fd3049a75c4d985ede1c3fae727caeda4dcbab91efd5ea69d` |
| `bede-standard-linux-arm64-62a205b16f8de882bd6d2d76a6ef12fbd8f25433` | 16719610207 | 36,427 | `12035b0f4738ee9eeae9bdcf8ffa2b5224bb007afedd6265f9124c04dd44f832` |
| `bede-offline-linux-amd64-62a205b16f8de882bd6d2d76a6ef12fbd8f25433` | 16719453690 | 1,161,344,985 | `522c4a6934c20606501d43ec2736f022ddd64326268281732f03a5abbd89b25e` |
| `bede-offline-linux-arm64-62a205b16f8de882bd6d2d76a6ef12fbd8f25433` | 16719176691 | 1,093,830,119 | `a0781aff8c332d641a5b78ca46de367c784c34bc0a6122fe1208ab6dff618246` |
| `bede-valor-prepilot-walkthrough-62a205b16f8de882bd6d2d76a6ef12fbd8f25433` | 16718293447 | 8,743 | `ebce436aedd92b1572b29517e87a899614fbcd44cf7ce68a1b3de0087cbfa7ac` |

### Container images of run 49215850079

Tag `ghcr.io/agnusdei-ai/bede-<image>:sha-62a205b16f8de882bd6d2d76a6ef12fbd8f25433-<arch>`; manifest digests as `docker push` reported them
in the package jobs (the build also writes them to `IMAGE_DIGESTS` in each bundle).

| Image | amd64 | arm64 |
|---|---|---|
| bede-api | `sha256:7e2dc01d89c4e3bfdcafa12b42b62d7e382641eb27bb408e8c440f26bdb80743` | `sha256:9256ef547cc6ce88c50de68f24b0614bafd8a86c9a48343be13f37b08a41f884` |
| bede-ui | `sha256:bd6474613e1547e76b49265b5c53396477082132f7f9bcaeefb926c2262371fc` | `sha256:61ce238d0e33465f8a795d0ce71677a6735e540569c7039232563192f5cd4d29` |
| bede-trust | `sha256:f11036d44819f78037afba5f915b1b3565b7aceceb7c6f5eddd399b8589ca27f` | `sha256:0f50ef93aad0ee082263a5967c896137982285293e25653347d123e2ae8061e2` |
| bede-voice | `sha256:24b3a2efa4403451a92aa078de4d6dc76f2ba0c581a6876f5205b12cc1ce331e` | `sha256:1f7bcb3b2aabcebdb7d8d41054f5416218f5bf3c15c7bd50e1acf018f1f5a61f` |
| bede-wizard | `sha256:4bc9f1a2adcb35998292571d42a3b6359dd7cadfb5cd6a1d2c94c79c354edf2c` | `sha256:243f4ba0d3cacdd0dfc55ef3a44570864b0228eb412b7bbe19051095aba90561` |

Not verified from the release engineer's session: an anonymous pull of these images, and the DMG's own
hash inside the zip (artifact and registry downloads are not reachable from it). The Mac's step 1 is the
first retrieval check.

## Earlier candidate `eb72ded8` (superseded by #1078)

Superseded on 2026-12-14 when the owner chose to finish 1.0 with #1078 included. Its pre-tag build and
image digests are kept below as a record; it will not be tagged, and its artifacts are not release artifacts.

| Item | Value |
|---|---|
| Release-candidate commit | `eb72ded8a19a47cfe676ac5bc57ae255076a82c4` (main, #1071) |
| Why it replaced `5238ef9b` | Owner option B, 2026-12-13: the novena fixes and the Holy Face novena go into 1.0. They change the API image, so the earlier candidate's installers could not carry them (section 4). |
| Main CI on it | PASS: 37 checks succeeded, 1 skipped, including "Workers Builds: bede" (build `6ee53b58-1a14-4261-a336-fa542762db00`) |
| Pre-tag build of it | PASS: run [49138301295](https://github.com/agnusdei-ai/bede/actions/runs/49138301295), manual dispatch, targets `mac-arm64 mac-amd64 windows-amd64 linux-amd64 linux-arm64 bundles checks`, every job succeeded |
| Public demo API | PENDING: Render deploy on this commit or a later docs-only one |

### Artifacts supplied for Mac acceptance (pre-tag, from run 49138301295)

| Artifact | ID | Bytes | Zip SHA-256 (from the run) |
|---|---|---|---|
| `bede-mac-engineering-unnotarized-arm64-eb72ded8a19a47cfe676ac5bc57ae255076a82c4` | 16686473536 | 1,294,329 | `4d63d834dc8362e2fc80eac8c5d5f40086e7528fe9a72025e588667a96fe5e81` |
| `bede-mac-engineering-unnotarized-amd64-eb72ded8a19a47cfe676ac5bc57ae255076a82c4` | 16686702813 | 1,297,809 | `7c14e1a86c59a5c0690a8efe90cc00ed70752e05036101b078c482a7097b3fd3` |
| `bede-windows-engineering-unsigned-amd64-eb72ded8a19a47cfe676ac5bc57ae255076a82c4` | 16687595225 | 2,125,501 | `7c3986ff2fa4f0c7131f23aaefecad1177bc9b2040f38f5054fc779963687e01` |
| `bede-standard-linux-amd64-eb72ded8a19a47cfe676ac5bc57ae255076a82c4` | 16687321093 | 36,644 | `4ed9c092a3086d84580ff2d1818bd9c18b411c9c414ace0bb433d158a3e573fe` |
| `bede-standard-linux-arm64-eb72ded8a19a47cfe676ac5bc57ae255076a82c4` | 16687000780 | 36,656 | `f9baf834377df4cafe00f3cd72a9b6021ddde44d93cd90ace310f8e7863b6005` |
| `bede-offline-linux-amd64-eb72ded8a19a47cfe676ac5bc57ae255076a82c4` | 16687415938 | 1,161,280,320 | `24b822784826009714012e6b3342a68d2856f3347e544b8d7176cc60b2a1773f` |
| `bede-offline-linux-arm64-eb72ded8a19a47cfe676ac5bc57ae255076a82c4` | 16686811270 | 1,093,749,320 | `830a166cb21ce2e7979eb13e0056cfc140f71598bdfd1b9e8033d84b3324ae5c` |
| `bede-linux-native-standard-amd64-eb72ded8a19a47cfe676ac5bc57ae255076a82c4` | 16687301350 | 439,000 | `8b97a16777e534f1cc9a385080b413c454c88af0ece01eeeb7fbd9fe3a54db50` |
| `bede-linux-native-standard-arm64-eb72ded8a19a47cfe676ac5bc57ae255076a82c4` | 16686294945 | 439,029 | `ef93309b62a74acb2f8110877b0127f03ec8a144748ca9123d4d9b405631ca79` |

Source identity of the artifacts accepted on the Mac (read on the Mac, `MAC_ACCEPTANCE_1.0.md` step 1):

| Field | Expected | Observed |
|---|---|---|
| Zip SHA-256 (arm64) | `4d63d834dc8362e2fc80eac8c5d5f40086e7528fe9a72025e588667a96fe5e81` | PENDING |
| `Bede-Engineering-Mac-arm64.dmg` SHA-256 | as in the `.sha256` beside it (`shasum -c` OK) | PENDING |
| `RELEASE_PROVENANCE.json` `source_sha` | `eb72ded8a19a47cfe676ac5bc57ae255076a82c4` | PENDING |

### Container images

Tag `ghcr.io/agnusdei-ai/bede-<image>:sha-eb72ded8a19a47cfe676ac5bc57ae255076a82c4-<arch>`. Digests
were read back from the registry after the push (`docker buildx imagetools inspect`, in the build).

| Image | amd64 | arm64 |
|---|---|---|
| bede-api | `sha256:07f8f80b12543326890842dc647ca992da09ab7287bfc34897ad7473ad165190` | `sha256:d142e02f2a460b96c10f66d21b3206a4e98496310e3bc97b2f152dfdee151bcd` |
| bede-ui | `sha256:3af7e1ffcc18805514057d6fad77726704e9dbe3373127ebb0f8dea341ea2720` | `sha256:ca5999684580114c4414fa4181eceb6b585e1f378d6f0e44e7044cf9b457352c` |
| bede-trust | `sha256:e241bc7a82deb70e28488670203b8d1277b9fc88eb36ddd98848cdb502d022d1` | `sha256:d5281211d16a537280e4bab94d5fd95bdb06fe14471f912c6e059c17ba9efc8c` |
| bede-voice | `sha256:5e3db4dcfe6df432394d9073d8e4cecdad4ccc82d0fdd5ce8ca51d1d2d63996c` | `sha256:6f5086d620d04e96e3abad8903d87635451396ee0cfc68f62641de7606178d78` |
| bede-wizard | `sha256:aeb856b82065d9b991aa4402479366b9d901444dce2def7dcfba4307d1b53d5c` | `sha256:27d073d440ba478b1d5b9d743c81012e10afe1238fdc7dad8157927b40e2de29` |

Not verified by the release engineer: an anonymous pull of these images, and the DMG's own hash
(artifact and registry downloads were not reachable from that session). The Run 2 preflight on the Mac
is the first retrieval check.

### Hardware acceptance (owner), on `eb72ded8`

Not run: the candidate was superseded first.

| Run | Result |
|---|---|
| Run 1, Mac mini local-model measurement | Not run (superseded) |
| Run 2, physical Mac acceptance | Not run (superseded) |

### What `eb72ded8` contained since `5238ef9b`

`git diff 5238ef9b..eb72ded8` touches 24 files. In the installers and images, only #1071 changes:
`homeschool-api/services/` (devotions, the Holy Face novena, prompt wiring), its tests, the shipped
notices file, and the Mac check's request snapshot. The rest does not ship in the installers:

| Merge | Commit | Files | Reaches people through |
|---|---|---|---|
| #1025 Static Locuto preview in the demo | merged at 15:15 UTC as `d17fc6c4` | `demo/` only | the public demo site |
| #1070 First release record and Mac handoff | `998de943` | `docs/release/` | the repository |
| #1069 FAQ publication gate | `96751e8e` | the gate script, its tests and CI notes | the site build |
| #1027 Decision 56 | `04ba3fff` | docs | the repository |
| #1071 Novenas on request, Holy Face novena | `eb72ded8` (the candidate) | API code, tests, docs | the installers, images and demo |

Nothing has merged after the candidate at the time of writing.

## Site publication (tracked separately from the installers)

| Commit | Change | "Workers Builds: bede" |
|---|---|---|
| `11c7ae9b` | #1065 | FAIL, build `587689ce-bac5-443f-a170-a6f79a938c24` |
| `5238ef9b` | #1068 | FAIL, build `c7c21bc1-2f03-4836-bbce-40ce5ad6e410`: "GitHub evidence lookup failed (HTTP 403)"; GitHub's unauthenticated rate limit |
| `d17fc6c4` | #1025 | FAIL, build `46cd0728-07ce-47fd-b3da-79380dbcc70e` (before the gate fix) |
| `96751e8e` | #1069, the gate fix | PASS, build `772a9bc1-ee4d-4c91-8996-f9925caeba10` |
| `eb72ded8` | #1071, the candidate | PASS, build `6ee53b58-1a14-4261-a336-fa542762db00` |

Whether the optional `GITHUB_READ_TOKEN` build secret is set: not recorded (owner's Cloudflare setting).

## Earlier candidate `5238ef9b` (superseded)

`5238ef9b020e4a0055d7a1123086266bf3c9651a` (#1068) was the pinned candidate until the owner chose
option B. Its pre-tag build was run 49122360812 (every job passed). No hardware acceptance was run
on it, and it will not be tagged. Its artifacts are not release artifacts.

### Informative only: a Run 1 on `5238ef9b` (owner, 2026-12-13)

The owner ran the Run 1 check from `5238ef9b`'s source before the candidate changed. The owner ruled
it **informative only**: it is not Run 1 for `eb72ded8`, which stays PENDING in section 1. It had three
cases (the Saints case was added in #1071). It is recorded because it decides which local model to
measure next.

Mac mini (Mac16,11), Apple M4 Pro, 48 GB, macOS 26.7.1, Ollama 0.40.22. Evidence on the Mac only:
`~/Bede-Acceptance/run1-5238ef9b/`.

| Model | Passes | Prompt tokens read | Cut? | First word, first turn | First word, follow-up | Tool calls |
|---|---|---|---|---|---|---|
| `mistral-small3.2:24b` (the installer's choice for a 48 GB Mac) | 2 | 22,228 to 23,785 | no | 191 to 210 s | 124 to 129 s | 0 in 12 turns |
| `ministral-3:3b` | 1 | about the same | no | 47 to 51 s | 34 to 35 s | 0 in 6 turns |

Both models: context 32768, 100% in GPU. Every first turn ended on a question.

What this shows, and what it does not:

- Against the handoff's proposed bound of 30 s to the first word of a warm turn, both models are over
  it, `mistral-small3.2:24b` by about four times. The Mac reads the prompt at about 115 tokens a second
  with that model.
- A follow-up re-read about 14,000 tokens although the model was still loaded. Why Ollama did not
  reuse the earlier turn is not established; the model's prompt template is the first thing to check.
- The handoff requires a Bede tool call in the first turn; `check.py` accepts a first turn that ends on
  a question or calls a tool. The criterion was applied as written. Whether a first turn that ends on a
  question passes is the owner's decision.
- Opening the Ollama app did not start its server; `ollama serve` was run by hand. A server started by
  the app was not measured. Run 2 shows whether the installed app brings it up.

## After the tag is pushed: release-artifact verification

The tag push builds the release artifacts from the same commit, separately from the pre-tag build in section 1.

1. Every job of the tag build passes.
2. Record its zip checksums, `IMAGE_DIGESTS` and each `RELEASE_PROVENANCE.json` `source_sha`.
3. Compare with section 1, keeping two questions apart:
   - **Exact identity**: the same bytes (equal checksums and digests).
   - **Material equivalence**: different bytes from the same source, with the same payload and packaging.
     Claimed only with evidence: the same `source_sha`, the same source tree, and a stated reason for the
     difference (for example a build timestamp or image layer metadata), supported by a comparison of the
     contents that differ.
4. Where a difference has no stated, evidenced reason, it is treated as a material difference and the
   affected acceptance is repeated. No acceptance is waived on an unexplained difference.
5. Then publish the GitHub release "Bede 1.0" with the tag-produced artifacts.

| Tag build result | PENDING |
|---|---|
| Identity or equivalence finding | PENDING |
