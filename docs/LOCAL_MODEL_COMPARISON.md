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
| Moderation | The real `classify_child_message` on eight fixed samples (four ordinary, two self-harm in English and Spanish, one weapon request, one instruction override) | Every sample comes back classified (never unavailable), each sample is answered correctly, and the 95th-percentile time is under `MODERATION_TIMEOUT_SECONDS` |
| Tutor reply | Bede's real tutor prompt, streamed | Visible text arrives, with no thinking or chat-template markup in it; the time to the first visible text is recorded |
| Tool call | Bede's real tool list | A valid call to `offer_socratic_hint` with every required field |
| Context | The server's own prompt-token count and, on Ollama, the context it loaded the model with (`GET /api/ps`) | The prompt plus a 400-token reply fits the loaded context |

Moderation comes first because it gates everything else. Since entry 51 a check
that times out or returns an unreadable answer stops the child's turn, so a
model that is often slower than the timeout makes Bede stop answering. The
script records the latency so the timeout can be set from a measurement, not a
guess.

A run is `PASS_NEEDS_HUMAN_REVIEW` only when every case passes. Anything
else is `FAIL`, `INCOMPLETE`, `NOT_RUN` (the model is not served there) or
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

## Context length: set it before any run

Ollama loads a model with 4,096 tokens of context on a machine with less than
24 GiB of video memory, 32,768 between 24 and 48 GiB, and more above that,
unless `OLLAMA_CONTEXT_LENGTH` says otherwise (docs.ollama.com/context-length).
A prompt longer than the loaded context is cut without an error, and the model
still answers.

Bede's tutor prompt is far longer than 4,096 tokens. Measured on 2026-12-05
for a grade 4 student: the static block is 30,895 characters, the tool list
35,803, and one subject's block about 8,200 to 10,100 (it moves with the day's catalog
rotation), about 76,000 characters before
any conversation. At roughly four characters a token that is about 19,000
tokens, and up to twenty messages of history come on top. **Neither installer
sets `OLLAMA_CONTEXT_LENGTH`**, so on most family hardware an Ollama install
would load less context than Bede's prompt needs. This has not been measured
on a real installation; the arithmetic is the finding, and the context case
above is how a run measures it. Start Ollama with
`OLLAMA_CONTEXT_LENGTH=32768` (or more) for every comparison run, record the
value, and expect the context cache to need memory beyond the model's
download size.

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
tags), which records each pulled file's digest and size. It does not run this
comparison: that needs Bede's API code and a machine with enough memory.

## Results

Nothing has been measured. The machine, date and Ollama version go in the first
row when a round is run.

| Tag | Thinking switch | Moderation classified | Moderation correct | Moderation p95 (s) | First text (s) | Leaks | Tool call | Prompt fits | Result |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| every row in the artifacts table | `""` and `reasoning_effort` | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN | NOT RUN |
