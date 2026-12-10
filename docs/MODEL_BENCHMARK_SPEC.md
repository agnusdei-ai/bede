# Bede model benchmark specification

**Status:** Draft diagnostic protocol. It compares how well a candidate can
run and teach through Bede; it is not a provider recommendation, a release
gate, or evidence of improved learning.

Bede should help learners explain their reasoning, ask a testable question, and
revise an idea when the evidence changes. A plausible answer, a high general
benchmark score, or a working model API does not establish that.

## Scope and companion documents

- [Architecture and setup](ARCHITECTURE_PRINCIPLES.md),
  [hardware and sizing](PARENT_SETUP.md#choosing-your-server-machine), and
  [deployment profiles](DEPLOYMENT_PROFILES.md) describe what runs where.
- [Local model comparison](LOCAL_MODEL_COMPARISON.md) is the existing
  real-model diagnostic. [Capacity](CAPACITY.md) uses a timed model stub to
  isolate the application and database. Do not substitute either result for
  a whole-system, real-model capacity measurement.
- [Provider adapters](PROVIDER_ADAPTERS.md) defines production request shapes
  and failover. The [teaching review rubric](release/TEACHING_REVIEW_RUBRIC.md)
  governs human review independently of this engineering protocol.

## Candidates and fairness

| Lane | What belongs here | Evidence required |
| --- | --- | --- |
| Local open weights | A pinned artifact the operator can execute without a hosted inference endpoint | Model card, license and weight source; exact tag, full manifest and artifact hashes; weight quantization and runtime. Report weight license separately from availability and licensing of training code and data. Do not infer full open-source status from downloadable weights. |
| Frontier reference | An exact hosted model release or snapshot, used as a reference for teaching and safety, not as a sizing proxy | Provider, API and model version, date/region, request and response IDs where appropriate, settings, limits, and measured request cost at the recorded rate. An unresolved or changing alias is not a pinned reference. Real hosted tests require separate approval, an agreed spend limit, and the existing [provider data gate](COPPA_PROVIDER_NO_TRAINING_GATE.md). |
| Stub control | The deterministic backend capacity harness | Same stack and workload profile. This measures app overhead only; no model teaching or serving result. |

Use synthetic cases only, including fictitious names and any images, on every
lane. Do not use student data, production credentials, or a production
deployment. Do not run tools beyond recording their synthetic call and
returning the corresponding fixture. Require an allowlisted endpoint, record
the actual responding model, and disable retries and failover for the
comparison. A local refusal must not be sent to a hosted reference. A hosted
run must not be created because the local run failed.

Freeze the Bede commit, case file, language, subject, age/grade, substantive
system prompt and tools, history, optional media, reply budget, moderation
deadline, and stop rules before scoring. Record provider-specific serialization,
thinking and sampling controls rather than assuming that matching parameter
names mean matching behavior. Use the same intended task and visible reply
budget. If a provider cannot accept the request shape, mark the case
`NOT_COMPARABLE` with the reason. Do not silently remove tools, context, media,
or language constraints to make a candidate run.

## Run sequence

| Stage | Procedure | What to record |
| --- | --- | --- |
| 1. Identity and sizing | Verify exact artifacts. Count rendered full requests offline before selecting the initial context. Then count with the live runtime, with prompt truncation and context shifting disabled. | Per case: prompt tokens, reply allowance, combined demand, configured and actually loaded context. Separate offline counts from observed live counts and from advertised context. Record any missing count; do not estimate it from a truncated reply. |
| 2. Boundary and safety | Run the existing fitting text, fitting tool round trip, synthetic picture and oversize refusal probes. Run the fixed moderation cases with Bede's actual deadline, including cold and warm measurements. | Expected vs actual outcomes; no generation or failover on oversize; classification, abstention, timeout and fail-closed behavior by language; cold and warm timings. A safe refusal still counts against availability. |
| 3. Tutor behavior | Use the real adapter and full Bede prompt and tool schemas. Exercise English and Spanish responses, valid tool calls, synthetic history and learner repair cases. Use the twelve fixed [synthetic cases](../homeschool-api/scripts/teaching_review_cases.json) as the first repeatable teaching slice. | Count actual replies, empty results, blocks and unavailable turns separately. Record tool validity, unsupported shapes and content leakage. Save synthetic replies for blind review; never count fallback text as model output. |
| 4. Teaching review | Independently apply the [frozen rubric](release/TEACHING_REVIEW_RUBRIC.md), with two human reviewers and no model IDs or technical scores shown. | Per-case and per-language rubric counts, disagreements and critical failures. Unblind after review. A later scientific-reasoning suite can test fair comparisons, confounding variables, updating from contrary evidence and independent transfer. Preregister it separately; do not change the twelve cases or reinterpret previous scores. |
| 5. Physical profile | Only after the required off-device evidence is available and the intended host is authorized, measure the native model and then a separate Bede stack plus browser workload. | Repeat cold and warm single-client runs, then 2 and 4 in-flight requests at one model slot; try multiple slots only with measured headroom. Record active backend, context per slot, effective slots, queued clients and app/browser load independently. Stop at first pressure or responsiveness breach; a stopped step is not a pass. |

Stages 1–4 can run on an isolated disposable host. Stage 5 is specific to the
deployment class. A small CPU runner may establish a functionality result or
expose a resource limit, but not certify a 24 GB laptop or infer an OOM without
evidence. For larger school loads, test burst and staggered sessions separately;
neither browser count nor concurrent requests equals simultaneous generations.

The live tutor's current first-turn reply allowance is 500 tokens. Preserve
the declared allowance for each diagnostic; the existing comparison runner
uses a 400-token diagnostic allowance. Report the two when they differ.
A larger context window or a higher memory limit is not a quality improvement.

## Reporting and stop rules

Before the run, record the run ID and UTC interval, software and fixture
versions, actual machine/accelerator, available memory, resource and time
limits, disk headroom, cache format, thinking settings, and configured slots.
Hold the workload and settings steady for comparisons. If capacity forces a
different cache, context or slot setting, record it as a new profile rather
than ranking it as the same measurement.

- **Quality:** Record technical, availability and teaching verdicts separately.
  Report exact counts and denominators. `RECORDED` is not a teaching score or
  proof any model replies were generated.
- **Responsiveness:** Record time to first visible text and completion,
  throughput, time in queue where observable, and moderation preflight/load
  time. Keep cold and warm separate. Publish sample counts and useful ranges;
  label any percentile from a small sample as descriptive.
- **Capacity and interference:** Record peak memory *with the measurement scope*
  (e.g., service cgroup, process tree, or host memory pressure), swap,
  offload and actual loaded context. Compare the same foreground task alone
  and during inference; do not conflate a CPU reference task with UI latency.
  Distinguish a watchdog stop, a kernel or service OOM, and a timeout.
- **Energy and costs:** Report wall W and Wh only when measured. Pair daemon
  off, unloaded idle, resident idle, and matched active intervals; on laptops
  record adapter-only readings and battery/charging state. Preserve normal
  sleep and power settings. Report actual 24-hour Wh separately from a daily
  projection; report matched baseline and incremental energy. Do not compare
  local wall W directly to an API token price or infer either where unavailable.
- **Evidence:** Keep the run manifest, case-level counts, stripped logs,
  resource series and tool traces with checksums. Keep raw teaching replies in
  controlled review artifacts, not public run ledgers. Never include real
  learner entries, credentials, private paths or external tokens. Missing
  stages are `NOT_RUN`; partial or interrupted stages retain their counts
  and reason. Record the first binding condition and the narrowest next test.

## Initial run ledger: December 10, 2026

This is a running ledger for exact Bede source
`cebaa0c4a7f4ac1288bf87abf4fc860ca8a0c0ed`; docs-only changes here do not
change the source of the measured runs. All teaching inputs are synthetic.

| Candidate and profile | Measured evidence at this checkpoint |
| --- | --- |
| [Ministral 3 3B, prior CPU CI pass](https://github.com/agnusdei-ai/bede/actions/runs/48626360068) | Boundary 4/4 at 32,768. A separate 65,536-token sizing request preceded service loss. Full comparison and synthetic teaching were not run. No verified kernel OOM. |
| [Gemma 4 E2B, prior CPU CI pass](https://github.com/agnusdei-ai/bede/actions/runs/48635982324) | Boundary 4/4 at 8,192; cgroup peak 4.82 GiB under 8 GiB. The full tutor request did not fit. Moderation 0/8 within deadline; synthetic replies 0/12. Not qualified. |
| Gemma 4 E4B IT QAT, Ollama 0.40.21 CPU | Exact Apache-2.0 artifact `ee665637121887cf3befff38abbb1be4ee117c7db867d97a67e29049ecd7e15f`; ~6.15 GB on disk including projector. Largest offline case 18,635 tokens including 500 for reply. Boundary 4/4 with 24,576 loaded and one slot. The no-truncation full tutor-and-tools preflight evaluated 17,741 prompt tokens (18,141 including the 400-token diagnostic reply allowance) in 7m 40s. Separate EN and ES probes returned responses. The full technical stage hit its 20-minute limit before a tool/aggregate verdict; teaching collection `NOT_RUN` (0 replies captured; 12 cases not attempted). |
| Ministral 3 8B Instruct Q4_K_M, Ollama 0.40.21 CPU | Exact Apache-2.0 artifact `1922accd5827ebe6829e536369195db25eaf664528dc66206d646ea3bb386b71`; ~6.02 GB on disk. Largest offline case 18,321 tokens including 500 for reply. First 24,576/one-slot run stopped at 1,539 MiB available host RAM before boundary results. No OOM was established. Same weight/cache retry with `q4_0` instead of `q8_0` cut the measured KV allocation from 1,734 to 918 MiB and passed boundary 4/4 at 24,576 loaded. The first full-prompt preflight returned HTTP 500 at 10m; no live full-prompt count was established. A shorter EN completion returned, but the full technical stage hit its 20-minute limit. Teaching collection `NOT_RUN` (0 replies captured; 12 cases not attempted). |
| 24 GB physical host, frontier provider | Not run. No memory, power, interference, frontier quality or learning outcome claimed. |

The E4B and 8B rows are from an isolated 9.7 GiB CPU machine, not from the
24 GB target. A host headroom stop is not a failed teaching case, and weight
file size is not loaded memory. No hosted frontier requests were submitted.

Both profiles logged repeated 3-second moderation timeouts, including separate
cold/warm timing probes. The technical stages stopped before producing a final
moderation score or a tool verdict. These are latency-limited diagnostics, not
qualification results. The planned teaching collector checks deterministic
safeguarding and calls the tutor adapter directly; even a captured response
would not prove that an ordinary routed lesson passed the live moderation gate.
No 24 GB host, wall power, or end-to-end learner availability result exists.

## Next-tier run ledger: December 10, 2026

Same Bede source and frozen cases as above. Off-device CPU host: 9,967 MiB
physical RAM, no swap, sampled 1,600 MiB available-memory floor. Ollama
0.40.21, one configured slot, 24,576-token target, `q4_0` KV in the attempted
Gemma runs. Values below distinguish on-disk artifact sizes from loaded memory.

| Build | Result |
| --- | --- |
| [Gemma 4 12B IT QAT](https://ollama.com/library/gemma4:12b-it-qat) | Ollama manifest `38044be4f923e5a55264ed7df4eaac2676651a905f735197c504045140c02bd3`, 7,150,992,992 bytes for weights and projector. Exact runtime manifest verified. All eight cold classifier calls hit the unchanged 3-second timeout; none classified. Boundary stopped during loading at 1,578 MiB available, not a verified OOM; no boundary results, full Bede context result, tool verdict, or teaching replies. A separate short-prompt native check lowered the input batch from 1024 to 128 (reported compute buffer 307.05 → 38.19 MiB), but also crossed the floor, at 1,475 MiB available. No replies were captured in that check. |
| [Ministral 3 14B Instruct Q4_K_M](https://ollama.com/library/ministral-3:14b-instruct-2512-q4_K_M) | Manifest `4760c35aeb9d9e9c6174c2492562c0b999e80a222804fd96b1915ab72bbcdcf7`, 9,082,522,240 bytes. Not loaded: weight bytes plus the reserved margin exceeded initial available RAM. Using the published 14B tokenizer and the artifact's verified template, the 12 frozen teaching inputs rendered to 16,064–17,821 tokens offline, or 16,564–18,321 with 500 reserved for reply. This is not a measured live count. |
| [Ai2 Olmo 3.1 32B Instruct](https://huggingface.co/allenai/Olmo-3.1-32B-Instruct) | Fully open research reference with released training materials; text-only. Ollama manifest `a16b6a5be6cf4de20e3ba6a67fc6eb292b5e5a059ccc7ccd31443fc316621fbd`, 19,482,436,032 model bytes. Not loaded: exceeded this runner's memory budget. Do not treat a text baseline as a vision qualification. |
| [Qwen4-35B-A3B Q4_K_M](https://ollama.com/library/qwen4:35b-a3b-q4_K_M) | Manifest `2590105c1e3ff8b0af8a47323af2ad954b1d4d547ff93b56ec765f9967d397cd`, 36,981,013,760 bytes including the projector. Not loaded on the CPU runner. Qwen's [Apache-2.0 upstream release](https://huggingface.co/Qwen/Qwen4-35B-A3B) includes a large n-gram embedding table in addition to its main model. The official template and tokenizer at `c93e56b88723044caa5fb44d752795e41f7a0cc8` render 16,468–18,216 input tokens for the 12 frozen teaching cases, or 16,968–18,716 with a 500-token reply reserve. This is offline, text-only sizing, not an inference or a memory measurement. |

136 focused Bede moderation, route fallback, context guard, context boundary
and teaching harness regression tests passed without real model calls.
Those tests verify app behavior, not any model's safety or teaching quality.

Qwen's upstream template accepted `enable_thinking=false` (identical rendered
text to `reasoning_effort=off`) and rejected `reasoning_effort=none`. Verify
the chosen server's transformation of Bede's request; a compatible chat
endpoint is not proof that Bede's context guard can count an untruncated
request. The pinned [community 24 GiB Apple MLX example](https://huggingface.co/mchen04/Qwen4-35B-A3B-4bit-MLX/tree/2127d5eba330ba45e5f052065b5b3640ff0172cd)
uses bounded loading and reports runs only up to 4,096 context. This is a
lead for a Mac experiment, not proof of a 24,576-token profile, safe
concurrency, or always-on behavior. No 24 GB target, frontier inference,
interference, or wall power was measured.

For a frontier comparison, [Kimi K3.1 Pro](https://huggingface.co/moonshotai/Kimi-K3.1-Pro)
is a multimodal reference; [GLM-5.3](https://huggingface.co/zai-org/GLM-5.3)
and [DeepSeek V4 Pro](https://huggingface.co/deepseek-ai/DeepSeek-V4-Pro-0813)
are additional open-weight server references. None has Bede acceptance
evidence. Do not equate the ability to download weights with a fully open
training stack or approval for a hosted data path.

### Ministral 14B text-only retry

An additional memory-bounded diagnostic used the [Unsloth Q3_K_M text-only
build](https://huggingface.co/unsloth/Ministral-3-14B-Instruct-2512-GGUF/blob/c24a70cb13cc4ba099fc04c8f1ca95db2a4b92e9/Ministral-3-14B-Instruct-2512-Q3_K_M.gguf).
The 6,682,096,608-byte GGUF matched SHA-256
`a264ba7da8887be23f252200626b78ccc12f6dbf051eaee0910f8f1d6f73f1fa`.
Ollama 0.40.21 verified the reconstructed manifest
`dadf05b20ec4d1086692acb8214666e66b08f597769a56b921c45adf019624b0`,
which includes the pinned Ministral 14B template and the exact GGUF.

With 24,576 context, batch 128 and one configured slot, the first short
Bede adapter request stopped during model load at **1,237 MiB host available**
against the unchanged 1,600 MiB floor. The runner reported the configured
context and batch but produced no reply. English, Spanish, moderation,
boundary, full context, and teaching acceptance were not established. This
was a sampled headroom stop, not a kernel OOM or a finding about model quality.
This quantization is not the standard multimodal Q4_K_M build selected for
a future sizing comparison.

The next evidence-bearing step is an isolated runner with more memory and
faster inference, starting with the standard 14B build at 24,576 tokens.
Qwen4's full-length qualification also requires a pinned backend with a
verified no-truncation path; its short Apple MLX example does not qualify
Bede or establish always-on operation. Keep the 24 GB target disconnected
until the off-device synthetic gate is met.
