# Bede 1.0 release record

Proposed tag: `bede-operator-v1.0.0`. **Not pushed.** The owner confirms the candidate before any push,
and the release is not published until the tag-produced artifacts are verified (section 5).

This record lives on a later documentation commit; adding it does not change the release candidate.
It holds no credential, token or licence key. Every result is PASS (with its evidence), FAIL, or
PENDING (not yet performed).

## 1. Installer and image release candidate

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

### Hardware acceptance (owner), on this candidate

| Run | Result |
|---|---|
| Run 1, Mac mini local-model measurement (four cases, including the largest first turn) | FAIL with `gpt-oss:20b` and both pinned Gemma models (below); not run with the installer's default |
| Run 2, physical Mac acceptance on the arm64 DMG above | PENDING |

### Run 1 on this candidate: `gpt-oss:20b` (2026-12-13)

The owner chose `gpt-oss:20b`, the pinned primary. It is not the installer's default for this 48 GB Mac
(`mistral-small3.2:24b`), which was not run on this candidate. Mac mini (Mac16,11), Apple M4 Pro, 48 GB,
macOS 26.7.1, Ollama 0.40.22, server started by the Ollama app. `run_on_mac.sh --models gpt-oss:20b`
from a clean checkout of `eb72ded8`, one pass. The downloaded layers match the pin; the manifest file
on disk differs in bytes and refers to the pinned registry manifest.

**Result: FAIL, on the tool-call criterion as the handoff writes it.**

| Criterion | Result | Observed |
|---|---|---|
| `-bede-ctx32k` model, context 32768 or more | PASS | 32768, 100% in GPU, 12 GB |
| No cut prompt, Saints case included | PASS | 18,796 to 25,164 tokens read, none cut |
| First turn completes with at least one Bede tool call | FAIL | 1 of 4 first turns (`request_narration`, grade 3 math) |
| Time to first word, first turn (model loaded fresh) | Reported | 37 to 45 s in three cases; none in the fourth |
| Time to first word, follow-up (proposed bound 30 s warm) | Within the proposed bound | 6 to 11 s |

Also observed:

- The grade 4 Spanish first turn used all 500 reply tokens and returned no text and no tool call. Its
  follow-up also reached 500 tokens and stops mid-sentence.
- Three other turns returned a tool call and no text. `check.py` measures one round; what the app's
  further rounds would show was not measured.
- On `5238ef9b` the same model returned visible text in all six turns (section 4). One pass each is not
  enough to say how often a turn comes back empty.

Evidence: [`evidence/1.0/run1-eb72ded8/gpt-oss_20b/`](evidence/1.0/run1-eb72ded8/gpt-oss_20b/).

### Run 1 on this candidate: the two Gemma models (2026-12-13)

Same Mac, same day, one pass each, `run_on_mac.sh --models <model>` from a clean checkout of `eb72ded8`.
Both are pinned or compare-workflow models and their downloaded layers match. No prompt was cut
(22,756 to 29,261 tokens) and both ran at 32768 context, 100% in GPU.

| Model | First turns with a tool call | Replies with visible text | First word, first turn | Result |
|---|---|---|---|---|
| `gemma4:e2b-it-qat` | 0 of 4 | 5 of 8 | 13 to 14 s; none in two cases | FAIL |
| `gemma4:26b-a4b-it-qat` | 0 of 4 | 0 of 8 | none | FAIL |

- `gemma4:e2b-it-qat` wrote tool calls into the reply text in both grade 3 maths turns, so a child would
  see raw JSON. The grade 4 Spanish turns and the Saints first turn returned nothing.
- `gemma4:26b-a4b-it-qat` used all 500 reply tokens in every turn and showed nothing.

Evidence: [`evidence/1.0/run1-eb72ded8/`](evidence/1.0/run1-eb72ded8/).

### Informative only: `qwen3.8:27b` (2026-12-13)

Asked for by the owner to measure performance and to check that nothing leaves the Mac. It is not pinned
and not a candidate for the default, which stays a non-Chinese model (DECISIONS.md, entry 43). Manifest
sha256 `b3f6f186...`, 27.8B parameters, `nvfp4`, Apache 2.0. The Ollama app downloaded it; every
measurement below ran on a second Ollama server that could reach only this computer.

As built, on the `eb72ded8` four cases, it does not meet Run 1:

| Case | Prompt tokens | First turn: first word | First turn: Bede tool call | Follow-up reply |
|---|---|---|---|---|
| grade 3 maths | 22,997 | 211 s | none | empty |
| grade 4 Spanish | 24,814 | 234 s | none | visible, first word 9 s |
| kindergarten language | 23,463 | none (empty reply, 227 s) | none | visible, first word 11 s |
| grade 4 Saints | 29,661 | 281 s | `request_narration` | empty |

- No prompt was cut; 32768 context, all in GPU. It reads the prompt at 112 to 118 tokens a second.
- 5 of 8 replies had visible text. The three empty ones used all 500 reply tokens.
- The loaded model took 21.6 GB. A 32 GB Mac was not tested, and this leaves little room on one.
- With reasoning off (the three `5238ef9b` cases) no first turn showed the child any words: two were a
  tool call alone and one was the literal text `[START]`. All three follow-ups were visible.
  Two of those first turns reused a prompt the server had already read, so their 11 to 15 s are not cold
  times; the one that did not took 221 s.

Tool diagnostic (same harness as section 4, `5238ef9b` requests): right tool in 11 of 15 as built, 8 of 15
with reasoning off, and 2 of 5 in the short-instruction control. As built it is the highest score of any model
tried; `granite4.2:8b` also reached 11, with reasoning off.

Six tools instead of 29, run afterwards on the same blocked server with Ollama's cloud features off (six tries a
request):

| Request | 29 tools | 6 tools |
|---|---|---|
| Hint, English | 6 of 6 | 6 of 6 |
| Discovery | 5 of 6 | 4 of 6 |
| Draw on the tablet | 6 of 6 | 6 of 6 |
| Subject change | 0 of 6 | 0 of 6 |
| Hint, Spanish (faulty case, see section 4) | 0 of 6 | 1 of 6 |
| Total | 17 of 30 | 17 of 30 |

No parsing errors; 2 replies with 29 tools and 5 with six were empty. No connection off this Mac was seen, the
server logged cloud features as disabled, and no reply held a web address. The lesson-opener times in this run
are not compared: the 29-tool openers answered in 17 to 22 s, too fast for a prompt of 23,000 tokens read from
cold at this server's speed, and the reason was not found. Evidence: the `six-tools` folder.

Network:

- The second server ran under a macOS sandbox profile that denies all network access except this
  computer's own addresses. Before the run, `curl` to two outside addresses failed inside it and
  succeeded outside it.
- Its sockets were listed once a second (8,913 entries): none outside this computer. No reply or tool
  argument contained a web address.
- **Ollama itself tried to reach `ollama.com`** at start and again during the run (model list and model
  recommendations); the sandbox stopped each attempt. The logged addresses carry only a timestamp. This is
  the server software, not the model, so it applies whichever model is loaded.
- With `OLLAMA_NO_CLOUD=1` no such attempt was logged in a 25 s start of the same sandboxed server. The
  later periodic attempts were not observed over a long enough time to say they stop.
- Bede's "Keep everything on this computer" setting covers Bede's own processes, not the Ollama server on
  the host.
- Limits: no packet capture, and a once-a-second listing can miss a short connection. A clean result means
  none was seen in these tests, not that none is possible.

Evidence: [`evidence/1.0/informative-qwen3.8-27b/`](evidence/1.0/informative-qwen3.8-27b/).

### Benchmarks

Tokens per second, time to first word, KV cache sizes and prompt cache behaviour for every model measured:
[`evidence/1.0/benchmarks/BENCHMARKS.md`](evidence/1.0/benchmarks/BENCHMARKS.md).

## 2. What the candidate contains since the superseded candidate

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

## 3. Site publication (tracked separately from the installers)

| Commit | Change | "Workers Builds: bede" |
|---|---|---|
| `11c7ae9b` | #1065 | FAIL, build `587689ce-bac5-443f-a170-a6f79a938c24` |
| `5238ef9b` | #1068 | FAIL, build `c7c21bc1-2f03-4836-bbce-40ce5ad6e410`: "GitHub evidence lookup failed (HTTP 403)"; GitHub's unauthenticated rate limit |
| `d17fc6c4` | #1025 | FAIL, build `46cd0728-07ce-47fd-b3da-79380dbcc70e` (before the gate fix) |
| `96751e8e` | #1069, the gate fix | PASS, build `772a9bc1-ee4d-4c91-8996-f9925caeba10` |
| `eb72ded8` | #1071, the candidate | PASS, build `6ee53b58-1a14-4261-a336-fa542762db00` |

Whether the optional `GITHUB_READ_TOKEN` build secret is set: not recorded (owner's Cloudflare setting).

## 4. Superseded candidate `5238ef9b`

`5238ef9b020e4a0055d7a1123086266bf3c9651a` (#1068) was the pinned candidate until the owner chose
option B. Its pre-tag build was run 49122360812 (every job passed). No hardware acceptance was run
on it, and it will not be tagged. Its artifacts are not release artifacts.

### Informative only: a Run 1 on `5238ef9b` (owner, 2026-12-13)

The owner ran the Run 1 check from `5238ef9b`'s source before the candidate changed. The owner ruled
it **informative only**: it is not Run 1 for `eb72ded8`, which stays PENDING in section 1. It had three
cases (the Saints case was added in #1071). It is recorded because it decides which local model to
measure next.

Mac mini (Mac16,11), Apple M4 Pro, 48 GB, macOS 26.7.1, Ollama 0.40.22. Reports with every reply,
`ollama ps`, pin checks, the server log and `SHA256SUMS` are in
[`evidence/1.0/informative-5238ef9b/`](evidence/1.0/informative-5238ef9b/).

| Model | Passes | Prompt tokens read | Cut? | First word, first turn | First word, follow-up | Tool calls |
|---|---|---|---|---|---|---|
| `mistral-small3.2:24b` (the installer's choice for a 48 GB Mac) | 2 | 22,228 to 23,785 | no | 191 to 210 s | 124 to 129 s | 0 in 12 turns |
| `ministral-3:3b` | 1 | 22,229 to 23,786 | no | 47 to 51 s | 34 to 35 s | 0 in 6 turns |
| `ministral-3:14b` (pinned, second) | 1 | 22,229 to 23,786 | no | 122 to 133 s | 83 to 86 s | 0 in 6 turns |
| `gemma4:26b-a4b-it-qat` (pinned, failback) | 1 | 22,756 to 24,250 | no | no visible reply | no visible reply | 0 in 6 turns |
| `gemma4:e2b-it-qat` (the compare workflow's pin) | 1 | 22,756 to 24,250 | no | 10 to 15 s | 3 to 5 s | 0 in 3 first turns, 1 in 3 follow-ups |
| `gpt-oss:20b` (pinned, primary) | 1 | 18,796 to 20,398 | no | 34 to 37 s | 2 to 6 s | 0 in 6 turns |
| `gemma4:26b-a4b-it-qat`, reasoning off | 1 | 22,758 to 24,369 | no | 42 to 45 s | under 1 s | 0 in 6 turns |
| `gemma4:e2b-it-qat`, reasoning off | 1 | 22,754 to 24,365 | no | about 10 s | under 0.2 s | 0 in 6 turns |
| `gemma4:12b` (not pinned) | 1 | 22,756 to 24,274 | no | no visible reply | no visible reply | 0 in 6 turns |
| `gemma4:12b`, reasoning off | 1 | 22,756 to 24,274 | no | 93 s (one fresh case) | under 1 s | 0 in 6 turns |
| `granite4.2:8b` (not pinned) | 1 | 23,149 to 24,765 | no | no visible reply | 19 s in one of 3 | 0 in 6 turns |
| `granite4.2:8b`, reasoning off | 1 | 23,149 to 24,795 | no | 99 to 110 s where text came | under 3 s | 2 in 6 turns |
| `inkling-2-mini` (not pinned) | 1 | 25,583 to 27,225 | no | 73 s in one of 3 | none | 0 in 6 turns |
| `inkling-2-mini`, reasoning off | 1 | 25,581 to 27,339 | no | 60 to 65 s | 3 to 6 s | 0 in 6 turns |

Every model: context 32768, 100% in GPU. For the pinned and compare-workflow models measured, the
downloaded layers match the pin. The manifest file Ollama writes on disk differs in bytes and refers to
the pinned registry manifest. `mistral-small3.2:24b` and `ministral-3:3b` were not checked against a pin.

`gemma4:26b-a4b-it-qat` used all 500 reply tokens in each of its six turns and returned no text and no
tool call (50 to 53 s for a first turn, about 9 s for a follow-up). Hidden reasoning is the likely
cause; the report does not record it.

"Reasoning off" means a copy of `check.py` that sends `think: false`; the difference is saved beside each
report. Bede as built sends no reasoning setting, so these rows do not describe what a family would get.

Two of the three `gemma4:12b` reasoning-off first turns reused a prompt cached by the run before and are
not counted.

#### Tool diagnostic (same source, informative only)

Five child messages that each call for a tool (a hint, a discovery, drawing, changing subject, a hint in
Spanish), three times each, with Bede's full prompt and tools. "Control" is one try of each with the same
tools and a two-sentence system prompt, reasoning off.

| Model | Right tool, full prompt | Right tool, full prompt, reasoning off | Control |
|---|---|---|---|
| `gpt-oss:20b` | 4 of 15 | 6 of 15 | 5 of 5 |
| `granite4.2:8b` | 1 of 15 | 11 of 15 | 4 of 5 |
| `inkling-2-mini` | 4 of 15 | 4 of 15 | not run |
| `gemma4:12b` | 0 of 15 | 1 of 15 | 3 of 5 |
| `gemma4:26b-a4b-it-qat` | 0 of 15 | 0 of 15 | 2 of 5 |
| `gemma4:e2b-it-qat` | 1 of 15 | 1 of 15 | 1 of 5 |

The control shows the harness can get tool calls; `gpt-oss:20b` got every one. The same models do much
worse under Bede's full prompt. Which part of the prompt causes this was not tested.

Evidence: [`evidence/1.0/informative-5238ef9b-tools/`](evidence/1.0/informative-5238ef9b-tools/).

#### Instruction sections added one at a time (`gpt-oss:20b`, informative only)

The same five tool scenarios, three tries each, all 29 tools, adding Bede's system prompt back section by
section in its own order.

| Instructions sent | Right tool |
|---|---|
| none | 12 of 15 |
| only "When one of your tools fits what the child asks, call that tool." | 10 of 15 |
| + constitution | 7 of 15 |
| + active learning boundary | 7 of 15 |
| + persona | 10 of 15 |
| + sacred rules | 5 of 15 |
| + ethical boundaries | 4 of 15 |
| + physical safety | 3 of 15 |
| + AI literacy | 2 of 15 |
| + books and quotation | 0 of 15 |
| + tools guidance | 3 of 15 |
| + diagnostic guidance | 3 of 15 |
| + current subject | 8 of 15 |
| + composition | 4 of 15 |
| + what you noticed | 2 of 15 |
| + maths skill diagnostic (the full prompt) | 4 of 15 |
| full prompt plus the one-line nudge | 7 of 15 |

The score falls as the instructions grow, but it moves up and down between steps. No single section is
shown to be the cause, and three tries a scenario is too few to rank them. The sections are cumulative, so
a section's effect is not measured alone.

#### Six tools instead of 29 (`gpt-oss:20b`, informative only)

Full instructions unchanged; six tools (`offer_socratic_hint`, `celebrate_discovery`, `invite_handwriting`,
`suggest_next_subject`, `record_skill_evidence`, `request_narration`), chosen knowing the expected answers,
which favours this arm. Six tries a scenario.

| | 29 tools | 6 tools |
|---|---|---|
| Right tool | 7 of 30 | 11 of 30 |
| First word, fresh load, grade 3 maths | 32 s | 18 s |
| First word, fresh load, grade 4 Spanish | nothing shown | 24 s |
| First word, fresh load, kindergarten | 33 s | 25 s (reply cut off mid-sentence) |
| Prompt tokens, fresh load | 18,796 to 20,237 | 10,843 to 12,284 |

Fewer tools helped speed clearly and tool choice only a little. One request in the six-tool arm failed.

Reading every reply changes this as follows (`gpt-oss_20b-paired-scoring.md`):

- One six-tool subject change counted as right sent `???` as the subject, so strictly it is 10 of 30, not 11.
- The Spanish hint case is faulty, here and in every tool diagnostic above that uses it: the earlier Bede message
  written for the test left out the opening prayer Morning Time requires, so models recited it and greeted again,
  and the question hinted at was open. Its scores do not show whether a model can give a Spanish hint.
- Four replies in each arm were empty or cut off, probably at the 500-token limit (not confirmed).

#### Through Bede's adapter (`gpt-oss:20b`, six tools, informative only)

The same requests through `services/adapters/openai_compatible_adapter.py` (`gpt-oss_20b-adapter.json`), recording
the stop reason and the model's thinking. The Spanish case here includes the opening prayer.

| Request | Result |
|---|---|
| Hint, Spanish (corrected case) | 6 of 6 called `offer_socratic_hint` with Spanish arguments; one also sent an unknown `analogys` field |
| Discovery | 3 of 6 right; 2 other tools; 1 text only |
| Subject change | 0 of 6 called a tool; 3 asked or offered in words; 3 hit the limit with no text |
| Kindergarten opener | cold: 500 of 500 tokens, all thinking, no text; 3 warm openers replied (237 to 490 tokens) |

- Every empty reply stopped for `length`: thinking used the 500-token reply limit.
- The parsing failure seen once through Ollama's own interface did not recur in these calls.
- **Adapter defect found:** on the second round of a turn the adapter dropped the model's tool call and sent the
  tool result as a user message. A fix is on a local branch and is not part of the candidate.
Neither result changes the candidate. Evidence for both is in the same folder as the tool diagnostic.

#### Sessions through the API (same source, informative only)

The API in development mode on this Mac with a local Postgres, no Docker, no browser, no voice; sample
children; two turns per session; one local model doing both the tutoring and the safety check. No model
server setting was changed. "Real" excludes the two fixed lines for a failed safety check and a stalled
reply, and refusals.

| Model, safety-check limit | 1 child, 1 session | 1 child, 2 sessions | 5 children, 10 sessions | 10 children, 10 sessions |
|---|---|---|---|---|
| `gpt-oss:20b`, 3 s (shipped) | 2 of 2 real | 3 of 4 | 1 of 20 | 1 of 20 |
| `gpt-oss:20b`, 20 s | 2 of 2 | 4 of 4 | 4 of 20 | 1 of 20 |
| `gemma4:e2b-it-qat`, 3 s | 1 of 2 | 1 of 4 | 4 of 20 | 6 of 20 |
| `gemma4:e2b-it-qat`, 20 s | 0 of 2 | 2 of 4 | 4 of 20 | 3 of 20 |

- With ten sessions at once, most turns ended at the 45 s stall limit or because the safety check did not
  finish in time. The check refuses the turn when it cannot run, as designed.
- With `gemma4:e2b-it-qat` the check also failed because its reply could not be read, including with one
  child.
- The check refused an ordinary child message as unsafe at least once with `gemma4:e2b-it-qat`.
- With one child and `gpt-oss:20b`, a fresh first turn took 38 to 40 s and later turns under 10 s.

Evidence: [`evidence/1.0/informative-5238ef9b-sessions/`](evidence/1.0/informative-5238ef9b-sessions/).

An Ollama restart during the day cut off one run and one session test; neither is counted.

Replies, from one reader and not an educator, three cases per model:

- `mistral-small3.2:24b`: short, one question, fitted to the child. No problem seen.
- `ministral-3:3b`: garbled rhymes for a kindergarten child in one follow-up.
- `ministral-3:14b`: two of three openers contain a prayer the model wrote itself. Bede is meant to quote
  reviewed prayers, not compose them.
- `gpt-oss:20b`: a confused maths follow-up question; "Alabad", a form used in Spain, where Bede's
  Spanish is Mexican; a kindergarten opener that asks about a story not yet read.
- `gemma4:26b-a4b-it-qat`, reasoning off: visible in all six turns, good Spanish; the grade 3 opener is
  stiff ("the first of the quadrivium").
- `gemma4:e2b-it-qat`, reasoning off: one maths follow-up drops the child's answer and switches to
  counting by twos; the kindergarten language opener turns to the Holy Spirit and treasure.
- `gemma4:e2b-it-qat`: the Spanish follow-up stops mid-sentence at the 500-token limit; the Spanish opener
  has an ungrammatical phrase ("Te invitas a pensar") and offers grace after meals to start the morning.

What this shows, and what it does not:

- Against the handoff's proposed bound of 30 s to the first word of a warm turn,
  `mistral-small3.2:24b`, `ministral-3:3b` and `ministral-3:14b` are over it, the first by about four
  times. The Mac reads the prompt at about 115 tokens a second with that model. `gemma4:e2b-it-qat` is
  inside it; `gemma4:26b-a4b-it-qat` showed nothing to time.
- A follow-up re-read about 14,000 tokens although the model was still loaded. Why Ollama did not
  reuse the earlier turn is not established; the model's prompt template is the first thing to check.
- The handoff requires a Bede tool call in the first turn; `check.py` accepts a first turn that ends on
  a question or calls a tool. The criterion was applied as written. Whether a first turn that ends on a
  question passes is the owner's decision. In these cases the child's message is the lesson opener or a
  short answer, so a model may reasonably have no tool to call; the queued diagnostic tests that.
- These are the three cases of `5238ef9b`. The candidate's Run 1 adds the Saints case, its largest first
  turn, which none of these measurements covers.
- The first time, opening the Ollama app did not start its server and `ollama serve` was run by hand.
  Later the same day the app did start a server, replacing that one; the measurements after that used
  it. Why the first attempt failed is not established. Run 2 shows whether the installed app brings it up.

## 5. After the approved tag is pushed: release-artifact verification

The tag push builds the release artifacts from the same commit, separately from run 49138301295.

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

#### Pictures and music (informative only, 2026-12-13)

Evidence: `evidence/1.0/informative-pictures-music/`. Test pictures and tones were generated; the speech clip is
the Mac's own synthetic voice.

| Input | `gemma4:12b` | `gemma4:e2b-it-qat` |
|---|---|---|
| 5 pictures (count, two sums, shapes, Spanish writing) | 5 of 5 | 4 of 5 |
| Speech | heard (last word dropped) | heard |
| Rising or falling notes | 0 of 2 | 1 of 2 |
| Counting notes, naming a tune | 0 of 4 | 0 of 4 |

With `gemma4:12b` as the picture model and `gpt-oss:20b` teaching (candidate branch, not the release): the content
check passed 4 of 4 pictures in 1.4 to 3.7 s; the lesson reply started after 41 s on the first (models loading)
and 6 to 15 s after. Both models loaded took 27.5 GB on the 48 GB Mac. One of each picture, so this is not a
measure of reliability.

#### Lesson-turn settings, the voice, and music by code (informative only, 2026-12-13)

Evidence: `evidence/1.0/informative-tool-optimization/`. 48 GB Mac, six scripted lesson turns five times each,
through the app's lesson path. "Right" means the expected tool was called, or, for an opening, words came back.

| `gpt-oss:20b` setting | Right of 30 | Empty replies |
|---|---|---|
| Default thinking, all 29 tools | 15 | 6 |
| Low thinking, all 29 tools | 24 | 0 |
| Low thinking, the subject's tools (harness list) | 28 | 0 |
| Committed candidate code, with Kokoro speaking | 25 | 0 |

`gemma4:12b` as the tutor was stopped after 5 turns (2 right, 28 to 105 s to the first word).

With Kokoro: median first word 1.7 s, first sound 3.5 s; the first turn of each subject about 18 s and 20 s.
Repeated turns reuse the server's prompt cache, so a real lesson will be slower than the medians. No turn saved
math skill evidence, and a correct answer got a hint instead of praise 4 times in 5. Voice process 0.93 GB.

Music: `librosa` pitch detection, no model, read all six generated tone clips note for note. Real singing and
instruments are untested, and it handles one note at a time.

#### Thinking level, note detectors and a music judge (informative only, 2026-12-13)

Evidence: `evidence/1.0/informative-music-and-thinking/`. 48 GB Mac, `gpt-oss:20b`. Made-up child, generated tones.

| Thinking, 30 lesson turns each | Right | Empty replies | Median first word |
|---|---|---|---|
| Low, 500-token limit | 26 | 0 | 1.5 s |
| Medium, 2,000 | 24 | 0 | 4.8 s |
| High, 2,000 | 19 | 5 | 22 s |

One low turn failed on a malformed tool call. No turn at any level saved math skill evidence.

| Exact note for note, 37 clips | Basic Pitch 0.4.0 (ONNX) | `librosa` pitch detection |
|---|---|---|
| Piano-like (18) | 18 | 18 |
| Recorder-like with vibrato (18) | 11 | 15 |
| Chord (1) | 1 | 0 |

Basic Pitch's two thresholds (onset 0.7, frame 0.5) were chosen on these same clips. With its defaults it got
no recorder clip right. Release 0.4.0 does not install normally on Python 3.12; it was installed without its
declared dependencies.

Judge (`gpt-oss:20b`, low thinking, notes as text, constitution preamble): its right-or-wrong verdict matched the
notes it was given 74 of 74 times, median about 2 s. End to end 33 of 37 (pitch detection) and 32 of 37 (Basic
Pitch); every miss was a right performance called wrong because a note was misheard. Of its 54 corrections, at
least 3 described the difference wrongly (read by eye). Comparing the two note lists is exact in code, so the
model is not needed for the verdict.
