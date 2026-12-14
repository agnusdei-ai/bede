# Bede 1.0 release record

Tag: `bede-operator-v1.0.0`, cut at the exact accepted release commit. **Not pushed yet.** The owner
directed on 2026-12-14 to finish 1.0 with #1078 included and to cut the tag once the existing acceptance
checks pass on that commit. The release is not published until the tag-produced artifacts are verified
(last section).

This record holds no credential, token or licence key. Every result is PASS (with its evidence), FAIL,
or PENDING (not yet performed).

## 1. Release candidate: #1078 merged into main

| Item | Value |
|---|---|
| Release commit | `62a205b16f8de882bd6d2d76a6ef12fbd8f25433` (main, the merge of #1078, which includes #1077) |
| Required CI on it | PASS: 59 checks succeeded, 1 skipped, none failed or running |
| Installer build of it | PASS: run [49215850079](https://github.com/agnusdei-ai/bede/actions/runs/49215850079), manual dispatch, every job succeeded |
| Public demo API | Not a release gate; recorded when Render deploys it |

### What 1.0 carries

- One shipping local model, `gpt-oss:20b`, with the Kokoro voice; `gemma4:12b` reads pictures on 48 GB
  Apple silicon (decision 63). The Qwen installer option is removed, and no Ministral model ships.
- How long Bede thinks, never above medium (decision 65 and its 2026-12-14 amendment): low or medium
  chosen reply by reply; the parent chooses Automatic, Quicker or Deeper; the learner may choose Answer
  faster, Let Bede choose or Think longer for their own sitting unless the parent switches that off; a
  sitting whose replies run slow drops to low and comes back up once replies are quick again.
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

### Artifacts for Mac acceptance (pre-tag, from run 49215850079)

| Artifact | ID | Bytes | Zip SHA-256 (from the run) |
|---|---|---|---|
| `bede-linux-native-standard-amd64-62a205b16f8de882bd6d2d76a6ef12fbd8f25433` | 16719541665 | 438,746 | `3ae5ba88a602a0f15b7914c433904c2761a60ec90cb664e03701ee46828971a0` |
| `bede-linux-native-standard-arm64-62a205b16f8de882bd6d2d76a6ef12fbd8f25433` | 16719777016 | 438,761 | `4fcfdf8fd528e25e9b8e3e5106cc1fe4da4b1597dd1bf9ebf746e7dd4f768edf` |
| `bede-mac-engineering-unnotarized-amd64-62a205b16f8de882bd6d2d76a6ef12fbd8f25433` | 16719767141 | 1,297,395 | `6a451612fec519642052ae199e92110adf1f283d3c538471a32a408994e2b29f` |
| `bede-mac-engineering-unnotarized-arm64-62a205b16f8de882bd6d2d76a6ef12fbd8f25433` | 16719836930 | 1,294,934 | `28218c78bc57d1066ffab2023e906b09fb070fe5d5486fbe38be80314ca2f797` |
| `bede-offline-linux-amd64-62a205b16f8de882bd6d2d76a6ef12fbd8f25433` | 16719453690 | 1,161,344,985 | `522c4a6934c20606501d43ec2736f022ddd64326268281732f03a5abbd89b25e` |
| `bede-offline-linux-arm64-62a205b16f8de882bd6d2d76a6ef12fbd8f25433` | 16719176691 | 1,093,830,119 | `a0781aff8c332d641a5b78ca46de367c784c34bc0a6122fe1208ab6dff618246` |
| `bede-standard-linux-amd64-62a205b16f8de882bd6d2d76a6ef12fbd8f25433` | 16719344166 | 36,447 | `88b0f4efe7ebad3fd3049a75c4d985ede1c3fae727caeda4dcbab91efd5ea69d` |
| `bede-standard-linux-arm64-62a205b16f8de882bd6d2d76a6ef12fbd8f25433` | 16719610207 | 36,427 | `12035b0f4738ee9eeae9bdcf8ffa2b5224bb007afedd6265f9124c04dd44f832` |
| `bede-windows-engineering-unsigned-amd64-62a205b16f8de882bd6d2d76a6ef12fbd8f25433` | 16718823743 | 2,125,409 | `25cbbe8dd0ebb767b4678318e873bffc8f968cf12ecd389382f9cf139218774f` |

GitHub keeps these until 2027-01-13. Source identity inside them
(`RELEASE_PROVENANCE.json` `source_sha`) is read on the Mac and is PENDING. The merge also started an
automatic build of the same commit (run 49215844540, succeeded). Its artifacts differ byte for byte and
are not the ones under test. Both runs push images under the same `sha-` tags, so take image digests from
the `IMAGE_DIGESTS` inside the artifact under test, not from the registry tag: PENDING.

### Acceptance on the release commit

| Check | Result |
|---|---|
| Artifact identity (DMG checksum, `RELEASE_PROVENANCE.json` `source_sha`) | PENDING |
| Run 1, local-model measurement on the Mac mini above (reported, as measured) | PENDING |
| Run 2, physical Mac acceptance and scenarios 1-10 | PENDING |

### Remaining work, in order

1. #1078's required CI passes on its final commit; #1078 merges.
2. The merge commit is promoted as the release commit and the installers are built from it.
3. The owner runs the acceptance checks above on the Mac with those installers.
4. `bede-operator-v1.0.0` is pushed at that exact commit; the tag build is verified (last section);
   the GitHub release "Bede 1.0" is published.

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
