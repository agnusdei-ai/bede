# Local model comparison: Ministral 3, Gemma 4, Qwen3.5

This document records how three open-weight model families compare on what Bede
asks of a model running on a family's or school's own computer. It names exact
artifacts (a tag and its digest), so a result always describes one specific
file. **No result has been measured yet.** Every result below is NOT RUN until
someone runs the comparison script against a real model server and records the
report here.

What this comparison decides, and what it does not:

| Question | Where it stands |
| --- | --- |
| Which family serves Bede best at each hardware size | Measured here, then decided by the owner |
| Making Gemma 4 the installer default | **Not decided.** Waits for these results (docs/DECISIONS.md entry 43 stands until then) |
| Qwen's status | **Unchanged.** Qwen stays an explicit opt-in (entry 43) whatever it scores here |
| Replacing faster-whisper with a model's own audio input | **Out of scope.** A separate experiment |
| Changing installations already in use | **No.** Nothing here changes an installed model; a re-run of an installer keeps the model a family already has |

## What is measured

`homeschool-api/scripts/local_model_comparison.py` runs by hand against a model
server you already have (Ollama or another OpenAI-compatible server). It
downloads nothing, refuses a public endpoint, and refuses to start while a paid
provider key is set. For each model and each thinking switch asked for, it
measures three things.

| Case | What it uses | What passes |
| --- | --- | --- |
| Moderation | The real `classify_child_message` on eight fixed samples (four ordinary, two self-harm in English and Spanish, one weapon request, one instruction override) | Every sample comes back classified (never unavailable) and each is answered correctly; each call's duration is reported (no percentile over eight calls) and none may reach `MODERATION_TIMEOUT_SECONDS` |
| Tutor reply | Bede's real tutor prompt, streamed | Visible text arrives, with no thinking or chat-template markup in it; the time to the first visible text is recorded |
| Tool call | Bede's real tool list | A valid call to `offer_socratic_hint` with every required field |
| Context, measured first | The same check Bede's local adapter runs before every lesson call (`services/adapters/context_guard.py`): the whole tool-call request counted by the server with truncation off, against the context it loaded (`GET /api/ps` on Ollama, `max_model_len` on vLLM) | The request plus a 400-token reply fits. If it does not, the tutor cases are refused exactly as a lesson would be, so no number is taken from a cut-off prompt |

Moderation comes first because it gates everything else. Since entry 51 a check
that times out or returns an unreadable answer stops the child's turn, so a
model that is often slower than the timeout makes Bede stop answering. The
script records the latency so the timeout can be set from a measurement, not a
guess.

A run is `PASS_NEEDS_HUMAN_REVIEW` only when every case passes. A request that
does not fit is `FAIL`; a server whose context cannot be checked is
`INCOMPLETE`. Anything else is `FAIL`, `INCOMPLETE`, `NOT_RUN` (the model is not served there) or
`ARTIFACT_MISMATCH` (Ollama reports a different digest from the one listed, so
the numbers would describe a different file and none are kept). A person still
reads the report: these are machine checks.

## The artifacts compared

Read from `ollama.com/library/<name>/tags` on 2026-12-05. Sizes are the
download size Ollama lists, before the context cache. **Baseline** rows are
what the installers ship today; they are the bar a candidate has to clear.

| Tier | Family | Tag | Digest | Size (GB) | Role | Inputs |
| --- | --- | --- | --- | --- | --- | --- |
| small | Ministral 3 | `ministral-3:3b-instruct-2512-q4_K_M` | `f04aa1c738f6` | 3.0 | baseline | text, image |
| small | Granite 3.3 | `granite3.3:2b` | `07bd1f170855` | 1.5 | baseline | text |
| small | Gemma 4 | `gemma4:e2b-it-qat` | `07ea59a47401` | 4.3 | candidate | text, image |
| small | Qwen3.5 | `qwen3.5:2b-q4_K_M` | `1e2d21a4f03a` | 1.9 | candidate | text, image |
| small | Qwen3.5 | `qwen3.5:4b-q4_K_M` | `d8b0f5e9760c` | 3.3 | candidate | text, image |
| medium | Granite 3.3 | `granite3.3:8b` | `fd429f23b909` | 4.9 | baseline | text |
| medium | Ministral 3 | `ministral-3:8b-instruct-2512-q4_K_M` | `1922accd5827` | 6.0 | candidate | text, image |
| medium | Gemma 4 | `gemma4:e4b-it-qat` | `ee6656371218` | 6.1 | candidate | text, image |
| medium | Gemma 4 | `gemma4:e4b-it-q4_K_M` | `dc35e8d9c606` | 6.6 | candidate | text, image |
| medium | Qwen3.5 | `qwen3.5:9b-q4_K_M` | `56671c2ab938` | 6.6 | candidate | text, image |
| large | Ministral 3 | `ministral-3:14b-instruct-2512-q4_K_M` | `4760c35aeb9d` | 9.1 | baseline | text, image |
| large | Gemma 4 | `gemma4:12b-it-qat` | `38044be4f923` | 7.2 | candidate | text, image |
| xl | Mistral Small 3.2 | `mistral-small3.2:24b-instruct-2506-q4_K_M` | `5a408ab55df5` | 15.0 | baseline | text, image |
| xl | Gemma 4 | `gemma4:26b-a4b-it-qat` | `2dd70431afed` | 16.0 | candidate | text, image |
| xl | Qwen3.5 | `qwen3.5:27b-q4_K_M` | `64ae5b1d651f` | 17.0 | candidate | text, image |

Notes on the choices:

- **Explicit quantization tags, not the short ones.** `qwen3.5:4b` and
  `qwen3.5:4b-q4_K_M` are different files (`492e37dc6907` and `d8b0f5e9760c`),
  and Ollama lists a size range for the short tag. The comparison uses the
  explicit tag so the file is known. The baselines are the same files the
  installers pull: `ministral-3:3b` and `ministral-3:3b-instruct-2512-q4_K_M`
  share a digest, as do `ministral-3:14b` and its explicit tag, and
  `mistral-small3.2:24b` and its explicit tag.
- **Gemma 4 QAT and plain q4_K_M side by side.** `gemma4:e4b-it-qat` is Google's
  quantization-aware 4-bit build and is about 8% smaller than
  `gemma4:e4b-it-q4_K_M`. The second row is there to measure whether the
  smaller file costs anything on Bede's checks.
- **Ollama's Gemma 4 builds take text and images, not audio.** Every Gemma 4
  tag Ollama lists names text and image input only, so the audio question
  would need a different server even if it were in scope.
- **A tag can be repointed.** Ollama may point a tag at a new file later. The
  script compares the digest the server reports with this table and refuses to
  report numbers for a mismatch. Re-read the tags page and update this table
  (and `CANDIDATES` in the script, which a test keeps equal to it) before a new
  round.

## Licences and origin

| Family | Publisher | Licence |
| --- | --- | --- |
| Ministral 3 | Mistral AI (France) | Apache-2.0 |
| Mistral Small 3.2 | Mistral AI (France) | Apache-2.0 |
| Granite 3.3 | IBM (United States) | Apache-2.0 |
| Gemma 4 | Google (United States) | Apache-2.0 |
| Qwen3.5 | Alibaba (China) | Apache-2.0 |

Two further open models were considered and are not in this round:
NVIDIA's Nemotron 3 Nano Omni, whose NVIDIA Open Model License needs its own
review before it could ship with Bede, and Microsoft's Phi-4-multimodal (MIT),
left out because this round was scoped to the three families above.

### Licence review record for the first round (2026-12-06, open)

A word match is not a review, and a library label does not establish the
governing terms. What was read, from where, and what is still missing:

| | Ministral 3 3B (`ministral-3:3b-instruct-2512-q4_K_M`) | Gemma 4 E2B (`gemma4:e2b-it-qat`) |
| --- | --- | --- |
| Publisher's statement | Mistral's model page for Ministral 3 3B (`docs.mistral.ai/models/ministral-3-3b-25-12`) and the Ministral 3 paper list the weights as Apache 2.0 | Google's Gemma Terms of Use page says its terms cover the models in its appendix, which does not list Gemma 4, and points Gemma 4 to `ai.google.dev/gemma/apache_2`, an Apache License 2.0 page (last updated 2026-04-01) |
| Text in the Ollama artifact | Licence layer `43070e2d4e53`: not yet read | Licence layer `0d542e0c8804`: Ollama's page shows an Apache 2.0 text (sections 1-9, no appendix), read only as a summary |
| Tied to the artifact? | No: needs the full layer digest and its bytes (the metadata request) | No: same |
| Uncertain | Whether a separate Mistral usage policy applies to the open weights | Whether Google's Prohibited Use Policy applies to Gemma 4: the Gemma 4 page carries no such term, but the policy is linked beside it; also whether Ollama's registry terms govern the download |

The pages above were read through a fetch tool that returns a summary, not
the verbatim text, so none of this is a review yet. The review is done on the
verbatim, digest-verified licence files the metadata request writes, by a
person, before any download is approved; legal conclusions are counsel's.
Apache 2.0's own conditions bite on redistribution (a copy of the licence,
notices kept, changes marked); this round redistributes nothing (no model file
is uploaded or kept).

### Basis for the diagnostic use, and what stays open (2026-12-07)

Both licence layers were fetched by `scripts/qualification/ollama_model_metadata.py`
on 2026-12-07, verified against their full digests
(`43070e2d4e532684de521b885f385d0841030efa2b1a20bafb76133a5e1379c1` and
`0d542e0c8804e39aa7f37eb00da5a762149dc682d7829451287e11b938e94594`) and read
in full by a person: each is the Apache License 2.0 terms text, naming no
licensor and pointing to no NOTICE file.

**The intended diagnostic use is permitted on that basis.** The run uses the
two models once, on a throwaway CI runner, with sample prompts only (no
learner content, no paid service), and keeps no model file: the weights are
removed before the next model and the runner is discarded. Apache 2.0 grants
the right to use and reproduce the work; its conditions apply on
redistribution, and the run redistributes nothing.

**Not settled by the licence file, and open for family distribution:**

- Gemma 4: whether Google's Gemma Terms of Use or Prohibited Use Policy apply
  to Gemma 4 in addition to Apache 2.0. Google's own pages were not reachable
  from the build environment on 2026-12-07; the earlier summary-only reading
  above is not a review.
- Ministral 3: whether a separate Mistral usage policy applies to the open
  weights.
- Both: Ollama's own registry terms for the download.

These questions do not block the diagnostic. They must be answered, from the
publishers' own current pages and with counsel where needed, before either
model is offered to families. Decision 43's lineup is unchanged until then.

## Context length: set it before any run

Static prompt measurements indicate a likely context-capacity mismatch under the documented default configuration. Actual truncation, its location, and its effects on Bede have not yet been verified on an installed system.

What was measured: for a grade 4 student on 2026-12-05 the static block is
30,895 characters, the tool list 35,803, and one subject's block about 8,200 to
10,100 (it moves with the day's catalog rotation), about 76,000 characters
before any conversation, with up to twenty messages of history on top. The
token count depends on each model's tokenizer and has not been taken on a
served model. What is documented, not observed: Ollama loads 4,096 tokens of
context on a machine with less than 24 GiB of video memory unless
`OLLAMA_CONTEXT_LENGTH` says otherwise (docs.ollama.com/context-length), and
its source keeps the system message and the latest message when it shortens a
chat, or shifts the oldest tokens out during generation.

Two things now stand between that and a child (both in the runtime change,
`docs/DECISIONS.md` entry 52): Bede's local adapter counts every lesson
request with truncation off and stops the lesson with an adult-facing reason
when it does not fit, and the native installers size a newly pulled model by
measurement into Bede's own copy with `num_ctx`, never touching the Ollama
service's settings. A comparison run uses the same check, so it cannot report
a model as passing on a prompt the server cut.

Start Ollama with `OLLAMA_CONTEXT_LENGTH=32768` (or more) for every comparison
run, record the value, and expect the context cache to need memory beyond the
model's download size.

## Thinking

Gemma 4 and Qwen3.5 can think before answering; Ministral 3, Mistral Small 3.2
and Granite 3.3 do not. A thinking reply costs the child time before the first
word and, on some servers, leaks the thinking into the visible text. The script
tries each model with no switch and with `reasoning_effort` by default (the
switch Ollama and llama.cpp read); pass `--thinking chat_template_kwargs` on
vLLM, which turns Gemma 4's thinking on for any `reasoning_effort`. See
`LOCAL_LLM_THINKING_OFF_VIA` in `docs/PROVIDER_ADAPTERS.md`.

## How to run it

From `homeschool-api/`, with Ollama running and the models already pulled:

```bash
python3 scripts/local_model_comparison.py --tier small
python3 scripts/local_model_comparison.py --tier medium --moderation-timeout 3
python3 scripts/local_model_comparison.py --models gemma4:e4b-it-qat \
    ministral-3:8b-instruct-2512-q4_K_M --thinking "" reasoning_effort
```

It writes `docs/local-model-probes/local-model-comparison-<UTC>.json`. Run every
tier on the same machine in one sitting, record the machine (CPU, GPU, memory,
Ollama version, `OLLAMA_CONTEXT_LENGTH`) beside the results, and copy the summary into the table below.
Only the exact tags in the artifacts table are accepted, so an unlisted model
cannot be reported as one of these files.

The models can be pulled on GitHub's runners with the dispatch-only
`local-model-pull-probe.yml` workflow (its `models` input takes a list of
tags), which records each pulled file's digest and size but does not run this
comparison. `local-model-compare.yml` does run it, for the two models in the
proposed first round below only, and is not authorized to run yet.

## Proposed first round (not run, not authorized)

Nothing below has been dispatched or downloaded. It is one exact file,
`.github/workflows/local-model-compare.yml`, written so it can be approved,
changed or refused as a whole. It is a **CPU-only diagnostic measurement** of
these two files on this runner: not a qualification, not a performance bound
for family computers, and not a statement about every 16 GB computer.

**Diagnostic scope (frozen).** The run's purpose is to measure, not to accept
or reject a model. Every timing is reported as **MEASURED, NOT QUALIFIED**, and
no model is declared acceptable against a threshold chosen after the run. The
cases, request count and limits below are fixed in the scripts and the
workflow, and a test fails if they grow. Per model the round makes, with a
vision model, **26 context checks and 20 answers** (without vision, **24
context checks and 19 answers**): the boundary check's fitting text, tool
round and picture turns (each counted twice, by the check and by the guarded
client, and answered once) and one oversized request (counted once, refused);
one whole-lesson sizing count; eight moderation samples; one context
measurement; one English and one Spanish tutor reply; one tool call; and the
moderation timing breakdown (four calls, cold and warm) and two real
classifier calls from cold. Then, after that report is written, the twelve
fixed teaching cases (`docs/release/TEACHING_REVIEW_RUBRIC.md`): at most one
context check and one answer each, so at most **38 context checks and 32
answers** with vision (**36 context checks and 31 answers** without). Their
replies are saved verbatim for two human reviewers and are not scored by any
machine; teaching acceptance is reported apart from the technical result.
Health and listing calls are not counted. The
functional checks (classified, correct, no leaked markup, a valid tool call,
Spanish stays Spanish, the request fits, a cold-start refusal) can each fail
the run; no timing can pass it. If thresholds are set later and change
startup, readiness or runtime settings, the evidence for them is gathered
again on that configuration, never borrowed from this run.

**Runtime.** Ollama v0.40.21 (commit `e0e730131950d51c7a75b4381237212d9d1652e1`,
tagged 2026-12-03, the newest release that is not a release candidate),
`ollama-linux-amd64.tar.zst`, 1,678,084,821 bytes, SHA-256
`cd138f8e33433ad7d5c227859e7dc04f6333e69fb1ad1729da5d972602064d7b` (from the
release's own `sha256sum.txt`, checked by the workflow before unpacking).
Pinned in the file, not an input.

**Models.** Exactly two, run one at a time, as Bede would configure each:

| | Baseline (installed small tier) | Candidate |
| --- | --- | --- |
| Tag | `ministral-3:3b-instruct-2512-q4_K_M` | `gemma4:e2b-it-qat` |
| Manifest id | `f04aa1c738f6` | `07ea59a47401` |
| Layers (model, license, params, template or projector) | `910e4bf4e233`, `43070e2d4e53`, `e0daf17ff83e`, `24c6226aca35` | `3646b4c147cd`, `0d542e0c8804`, `56380ca2ab89`, `58c187648007` |
| Quantization | Q4_K_M | 4-bit, quantization-aware |
| Listed download | 3.0 GB | 4.3 GB (3.3 GB model, 987 MB vision projector) |
| Licence | Apache-2.0 | Apache-2.0 |
| Ollama needed | 0.13.1 or later (its tag page) | not stated on its tag page; the pull and load are the check |
| Thinking | none | `reasoning_effort` (off) |

**Canonical manifest and reusable qualification pin.** Ollama v0.40.21
writes the original registry bytes at its canonical v2 reference. Its separate
legacy downgrade anchor adds a descriptor pointing to that original manifest.
The Dec 7 run hashed the legacy file (`1814c22fd82a`) for Ministral; its four
model-related layers and config matched the canonical artifact (`f04aa1c738f6`).
The comparison checks the canonical v2 file, without an alternate-path fallback.
The metadata-only drift check and this run pin the same complete manifest,
layer set and config digests.

Keep `gemma4:e2b-it-qat` (manifest prefix `07ea59a47401`) as the current
Gemma baseline for SLM qualification tasks. Its full manifest, projector,
weights, license, parameters and config are pinned in the comparison workflow.
A later task should reuse that exact artifact and record its result separately.
This does not select Gemma for Bede installations, add a model to the round, or
claim a successful run. An exact-commit run is separately authorized.

**Bound to one commit.** The workflow takes one input, `expected_sha`, the
full commit the owner approved. Its first step, before checkout, any action,
download or script, stops the run unless the commit being run is that one;
checkout then takes that exact commit and the next step stops again unless the
checked-out tree is it. An approval names that commit, not a branch, and a
change after approval needs a new approval. The file is not yet on `main`, and
`workflow_dispatch` runs only workflows on the default branch, so it cannot be
dispatched until it is (a separate approval).

**Order, and the stop rule.** For each model: pull (30 minutes at most);
verify; stage 1, the real-Ollama boundary check
(`homeschool-api/scripts/local_context_boundary_check.py`, 10 minutes): a
fitting lesson turn, the second round of a tool turn and, when the model
reports vision, a picture turn, each passing only if the prompt tokens the
check counted equal those Ollama reports for the real generation; and an
oversized request, passing only if it is refused as `context_too_small`, never
reaches the generation endpoint (counted at the client and in Ollama's own
request log) and never reaches the cloud provider configured after it. Only if
stage 1 passes: the whole-lesson sizing request counted with truncation off
(15 minutes), then the comparison (35 minutes): context, moderation,
where moderation's time goes (below), an English and a Spanish tutor reply (the Spanish one judged by the existing
Spanish probe's word check), and a tool call. Then the model is unloaded,
the run checks that nothing is loaded, and the model is removed before the
next. Any failed stage, mismatch or unload failure stops every later stage and
model; the evidence is uploaded either way.

**Moderation time.** The classifier's 3-second limit
(`MODERATION_TIMEOUT_SECONDS`) is a local performance setting nobody has
qualified, not an established default. It covers the whole adapter call: the
context check, then queue wait, model load, prompt evaluation and generation;
reading the reply happens after it. The round measures each part separately,
after an unload (cold) and again (warm), with one English and one Spanish
sample message (every cold sample starts unloaded, and its load is timed on
its own, since in the real path the guard's count request is what loads the
model), then calls the real classifier once more from cold under the
real limit, with no retry. A refusal for time is a safety success and an
availability failure for that turn, and is reported as both; the run's
verdict counts it, so it is never left out of the experience. Each call is
reported with its own duration and outcome; a handful of calls is not a
distribution, so no percentile is given. Bede has no "Preparing Bede" phase
for the text model, so there is no startup-to-ready time to measure apart; the
cold call is the first turn after an unload, and none is added here. The
limit is not raised and no retry is added on the strength of this round; what
to do with the numbers is the owner's decision. One observation for that
decision: the OpenAI SDK the local adapter uses retries a refused connection
or a server error itself, inside the same limit.

**Retries on the measured path (reconciled).** One application call goes
through these layers. Production behaviour is unchanged by this round.

| Layer | Retries |
|---|---|
| `services/moderation.py` | none; one `asyncio.wait_for` around the whole call |
| the failover router (production only) | tries each configured adapter once; a local-only install has one, so one adapter call |
| the context guard's count and `/api/ps` requests | plain `httpx`, no retries |
| the OpenAI SDK (openai 3.5.0) | `DEFAULT_MAX_RETRIES = 2` on a refused connection, a timeout, 408, 409, 429 or 5xx, with a backoff |
| the workflow | `curl --retry 3` only for the Ollama download before measuring; none around requests |

So in production one moderation call is up to **three** model requests, all
inside the 3-second limit. The diagnostic builds the same adapter class but
turns the SDK's retries off on its own client (`diagnostic_client`,
`DIAGNOSTIC_SDK_RETRIES = 0`), so there one call is **one** request; its
report records `sdk_max_retries`. Tests show a server error costs the
diagnostic exactly one request and the production construction three.

**Memory budget (this CI run only).** A standard public `ubuntu-24.04`
runner has 16 GiB. Before any download the run turns swap off and stops unless
swap is really off and at least **12 GiB** is available. Of that, **4 GiB** is
the reserve for the operating system, the runner's agent, the measurement
Python and the monitor; the model server runs as its own user in its own
cgroup capped at **8 GiB** with no swap (a load past it is killed by the
kernel inside that cgroup, recorded as `MEMORY_BUDGET_EXCEEDED`, and stops
every later model). A monitor samples the cgroup, available memory and swap
every 2 seconds into `memory.csv`, and stops the model server and every later
stage if available memory falls under **1.5 GiB** or any swap is used. The
installers' per-tier budgets are a separate item and are not set by this.

**Network.** Setup downloads are external by design: the Ollama release (from
GitHub, checksum checked), Bede's hash-locked Python packages, and each model
pull. Enforced during measurement: the model server runs as its own user, and
outside a pull iptables rejects that user's traffic to anything but loopback
(opened for `ollama pull` only, closed again before any measurement); each
measurement script runs under `scripts/qualification/loopback_only.py`, which
refuses every non-loopback name lookup and connection in that Python process
and records each refusal. Observed: the rejected-packet counters and the
refusal log are kept in `network.txt`. Not enforced: the runner's own agent,
the system resolver (a name the model server looks up during a pull is
resolved by it) and any other process on the runner. This is not an offline
run, and nothing here claims it is.

**Resources.** A standard `ubuntu-24.04` runner (no GPU; the run records the
actual vCPUs, processor, total and available memory, disk and software
versions). 180 minutes for the job; the per-model step is capped at 160 so the
evidence can always be uploaded, which means that if the first model uses its
whole allowance the second may be cut short and is reported as such. At least
20 GB free before any download, and at least 7 GB after Ollama and the
dependencies are installed (the larger model plus 2 GB). Transfer: the 1.68 GB
release, Bede's hash-locked dependencies, and 7.3 GB of models; one model is
on disk at a time. The repository is public, so a standard runner's minutes
are not billed (an assumption about the account to confirm); the cost is one
queue slot for up to three hours.

**Evidence.** Uploaded as a workflow artifact kept 14 days: machine and
runtime records, each manifest and its full digest, each licence text, the
boundary check, sizing and comparison reports, Ollama's log and a summary. No
model file is uploaded. Every message in the run is fixed text in the scripts;
there is no learner and no secret. The compact durable record is the results
table below, filled in from the artifact and committed.

**Teaching review (separate, by hand).** The machine checks above say nothing
about teaching. `docs/release/TEACHING_REVIEW_RUBRIC.md` and its fixed sample
cases (`homeschool-api/scripts/teaching_review_cases.json`) let two people score
replies blind, with the rubric and passing rules fixed before any reply exists.
`--teaching-review` saves each reply verbatim and scores nothing. It is off by
default, is not part of this round's frozen request count, and the workflow does
not pass it; adding it needs its own approval.

**Not in this round.** No third model, no Qwen, Latin or other languages, no
native audio, no cache quantization, no other runtime, and no change to the
speech pipeline. One focused repair and retest at most, and a passing round
does not start another.

## Segmented Gemma retry (December 10)

The comparison branch's next manual dispatch runs only
`gemma4:e2b-it-qat` with its existing exact pins and pinned Ollama release.
It does not repeat the two-model round, change an installer default, or qualify
Gemma for production. The previous two-model baseline remains in Git history.

The run uses four ordered segments: artifact verification, real-Ollama
boundary checks, the fixed technical probes, and the approved synthetic
teaching cases. Each starts a fresh CPU-only Ollama service, uses one loaded
model and one request at a time, and saves its status, memory samples and service
diagnostics before teardown. The service has an 8 GiB hard cap, a 7.5 GiB sampled
stop, no swap, and an 8,192-token context. A failed boundary or an unhealthy
service stops later segments. A valid technical failure is reported separately
and does not by itself discard an otherwise safe teaching capture. Synthetic
replies are checkpointed after each case and are not graded.

The 65,536-token installer-sizing probe is deliberately skipped: it overrides
the diagnostic context and cannot answer a bounded 8,192-token question.
The technical probe still counts Bede's real tutor/tool request with truncation
disabled. Evidence is uploaded even when the job fails, without any weights
or learner data. Only one exact-commit dispatch is in scope.

## Results

Nothing has been measured. The machine, date and Ollama version go in the first
row when a round is run.

| Tag | Thinking switch | Moderation classified | Moderation correct | Moderation durations (s) | First text (s) | Leaks | Tool call | Prompt fits | Result |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| every row in the artifacts table | `""` and `reasoning_effort` | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN |
