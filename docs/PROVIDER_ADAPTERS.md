# Provider adapters — a vendor-agnostic tutor backend

Bede's tutor engine (`homeschool-api/services/ai_service.py`) was originally
written directly against the Anthropic Messages API: a single module-level
`_client = anthropic.AsyncAnthropic(...)` whose `.messages.stream(...)` /
`.messages.create(...)` it called with Anthropic-shaped requests and whose
streaming events it consumed by their Anthropic wire-protocol `.type` strings.

That hardcoded a single vendor into ~2000 lines of prompt/tool/streaming logic.
If the Anthropic account is closed, rate-limited, or otherwise unreachable, the
whole tutor goes down with it. The `services/adapters/` package removes that
single point of failure **without rewriting the engine**.

## The design in one sentence

`_client` is still one object exposing `.messages.stream()` / `.messages.create()`
with Anthropic-shaped inputs and outputs — but *which* concrete object it is now
comes from a provider-adapter router instead of being hardcoded to Anthropic.

Because the shape is identical, none of ai_service.py's call sites changed, and
none of the ~20 tests that monkeypatch `ai_service._client.messages.stream`/
`.create` changed either.

## The package

```
homeschool-api/services/adapters/
  base.py                       Anthropic-shaped vocabulary a translating adapter emits
                                (StreamEvent, AdapterMessage, TextBlock, ToolUseBlock, AdapterUsage)
                                + the ChatAdapter Protocol.
  anthropic_adapter.py          Trivial: returns a real anthropic.AsyncAnthropic
                                (it already IS the target shape).
  openai_compatible_adapter.py  ONE class, OpenAICompatibleClient, parameterized by
                                base_url + api_key + model, that TRANSLATES the Anthropic
                                Messages shape to/from OpenAI /v1/chat/completions.
  router.py                     get_default_client() (single resolved _client) and
                                resolve_with_failover() (Phase-6 failover router).
```

### Ollama's context length (why a `-bede-ctx32k` model appears)

Bede's first turn of a lesson is about 17,000 to 19,000 tokens before the
conversation starts: its rules and constitution are about 8,500 and the 19
tool descriptions about 8,800 (measured 2026-12-04 with Mistral's own
tokenizer on the real tutoring call, grades K, 3, 6 and 10, English and
Spanish). Ollama gives a model **4,096 tokens of context** on any machine with
less than 24 GB of GPU memory (docs.ollama.com/context-length), which is every
family machine below the largest tier, and the OpenAI-compatible endpoint has
no way to ask for more. So on those machines most of Bede's instructions did
not fit.

`services/adapters/ollama_context.py` fixes it the way Ollama documents
("Setting the local context size"): for the local adapter only, Bede asks the
server (`POST /api/show`) what context the model runs with, and when that is
under 32,768 tokens it creates a copy with `num_ctx` set (`POST /api/create`
with `from` and `parameters`) and sends lessons to the copy. It does this once
at startup, before a child's first turn, so a running install picks it up on
its next restart or `make update` with nothing to edit.

- The copy is named `<model>-bede-ctx32k`, for example
  `ministral-3:3b-bede-ctx32k`. It **shares the model's files**: nothing is
  downloaded, and `ollama list` shows it beside the original. `ollama rm` on
  the copy removes only the copy; Bede makes it again on the next start.
- A model already set to 32K or more is used as it is. A model trained for less
  gets what it was trained for, and Bede logs that lessons may be cut short. A
  model trained for under 20,480 tokens cannot hold Bede's first turn at all,
  so Bede refuses lessons on it.
- A server that is not Ollama (vLLM, LM Studio) has no `/api/show`, so nothing
  is changed there. vLLM uses the model's full context unless told otherwise.
  No other provider is ever asked.
- If the copy cannot be made, or Ollama still reports too little context for
  it, Bede does **not** send the lesson: the server would silently drop the
  start of the prompt, which holds the constitution. The child hears the usual
  "let a grown-up know" line, `AI_BACKEND_FAILURE` is audited with the fix, and
  after three in ten minutes a parent is emailed. Bede logs the manual fix once
  (a Modelfile with `FROM <model>` and `PARAMETER num_ctx 32768`, then
  `LOCAL_LLM_MODEL=` the new name) and tries again on the next turn. Not
  covered: a server that is not Ollama (it has no `/api/show`) and a server that
  cannot be asked at all (the lesson request then fails on its own). A separate
  check of every request against the loaded context is the runtime guard in
  #1016 (`services/adapters/context_guard.py`, called from
  `openai_compatible_adapter.py` line 521 on that branch); this change does not
  depend on it and does not touch it.
- With `LOCAL_LLM_MODEL` unset, a server serving one model plus Bede's copy of
  it still counts as serving one model.
- **Memory**: 32K of context costs memory beside the model's files, roughly
  3 to 5 GB for the default lineup's models (an estimate from each family's
  published shape, not yet measured). A machine at the bottom of its tier may
  run some of the model on its processor, which is slower but works. Apple
  Silicon Macs are now sized for this (`docs/UNIX_INSTALLER.md`); NVIDIA tiers
  are unchanged.

Covered by `tests/test_ollama_context.py`, which drives the real adapter and
the real startup hook against a stand-in Ollama over HTTP. **Not yet run
against a real Ollama**: the build environment cannot download a model, so
the first real check is on a family or pilot machine (`ollama ps` shows the
`CONTEXT` column).

### Checking a local model on a Mac

`homeschool-api/scripts/local_model_check/run_on_mac.sh` measures how a model
runs Bede's real lesson turn on the Mac it is run on, with nothing to set up
first:

```bash
bash homeschool-api/scripts/local_model_check/run_on_mac.sh
bash homeschool-api/scripts/local_model_check/run_on_mac.sh --models ministral-3:3b gemma4:12b granite4.2:8b
```

It installs Ollama if the Mac has none (Ollama's own download, the way
`install.sh` does), picks the model `install.sh` would pick for this Mac unless
`--models` names others, downloads what is missing (several GB each), makes the
same 32K-context copy Bede makes, and sends Bede's real first turn and a
follow-up for four sample cases (grade 3 math, grade 4 Morning Time in
Spanish, kindergarten language arts, and grade 4 Saints & Catechism in English
for a Catholic family, the largest first turn; the learner is the sample "Sam"). It needs
only the Mac's own Python 3.9 or later (`xcode-select --install` if missing),
and talks only to the Mac's own Ollama.

The report (`./bede-local-model-check/check-<time>.md`, plus a `.json` with
every reply) gives, per turn: load time, time to the first word, how many prompt
tokens the model read (**Cut? YES** means fewer than Bede's first turn holds),
prompt and reply speed, how much of the model sits in the GPU, whether the reply
ended on a question, and whether every tool it called is a real Bede tool.
These are measurements, not a quality verdict: read the replies before deciding
anything, and run `spanish_local_model_probe.py` for the Spanish check.

The prompt it sends is a saved copy, `scripts/local_model_check/requests.json`,
built from the real code by `export_requests.py` with the date fixed;
`tests/test_local_model_check.py` fails when the copy no longer matches the
code (run the exporter again), and also runs `check.py` against a stand-in
Ollama and `run_on_mac.sh` with stand-in macOS commands. It has not been run on
a real Mac yet.

### The one OpenAI-compatible class covers every non-Anthropic provider

`OpenAICompatibleClient` talks to any endpoint that speaks OpenAI's
`/v1/chat/completions` — which is nearly everything that isn't Anthropic:

- **OpenAI** itself (no `base_url` override needed)
- a **self-hosted vLLM** server running
  `mistralai/Mistral-Small-3.2-24B-Instruct-2506` (start vLLM with
  `--tool-call-parser mistral --enable-auto-tool-choice` so it emits tool
  calls in the OpenAI `tool_calls` shape the adapter reads back)
- **Ollama** on the family's own computer, which is what the installers set
  up (`docs/WINDOWS_INSTALLER.md`, `docs/UNIX_INSTALLER.md`)
- **Mistral**'s API
- any other OpenAI-compatible or HF Inference endpoint (Together, LM Studio, TGI…)

It translates symmetrically:

| Direction | Anthropic shape | OpenAI shape |
|-----------|-----------------|--------------|
| request | `system` list of cache-controlled text blocks | a single `system` role message (cache_control dropped) |
| request | `tools[].input_schema` | `tools[].function.parameters` |
| request | `tool_choice` auto / any / tool | `auto` / `required` / named function |
| response | streamed `content_block_delta` (`text_delta`) | `choices[].delta.content` |
| response | streamed `tool_use` + `input_json_delta` + `content_block_stop` | `choices[].delta.tool_calls` fragments |
| response | `.usage.input_tokens` / `.output_tokens` | `usage.prompt_tokens` / `completion_tokens` |
| request | a user turn's `{"type":"image",...}` block (invite_handwriting's drawing submissions) | `{"type":"image_url","image_url":{"url":"data:<mime>;base64,<data>"}}` |

**The image translation needs a vision-capable model on the far end.** OpenAI's
default (`gpt-4.1-mini`) is vision-capable, so a child's handwriting/drawing
submission (`invite_handwriting`) reaches it intact. The recommended vLLM
model, Mistral Small 3.2, accepts images, and so does
`ministral-3`. `gpt-oss:20b`, which the installers pull on the largest tier
(entry 63), is **text-only**, as are the `granite3.3` Ollama models, and Mistral's API
default `mistral-large-latest` is text-only — configuring one of those as
primary means a drawing submission may be rejected or ignored by that
backend rather
than silently dropped the way it was before this translation existed. If a
non-vision model is your primary, `BEDE_ADAPTER_ORDER` should still list a
vision-capable adapter (Anthropic or OpenAI) as a fallback so handwriting
submissions keep working through failover.

## Configuration

All in `homeschool-api/core/config.py` (env vars via `.env`):

| Env var | Default | Meaning |
|---------|---------|---------|
| `BEDE_ADAPTER_ORDER` | `local,anthropic` | Comma preference list; first *configured* adapter wins. |
| `BEDE_FORCE_ADAPTER` | *(empty)* | Pin to one adapter, skipping order/failover. |
| `LOCAL_LLM_BASE_URL` | *(empty)* | vLLM/OpenAI-compatible `/v1` endpoint. Empty ⇒ local adapter skipped. |
| `LOCAL_LLM_API_KEY` | `not-needed` | Placeholder; vLLM's OpenAI server has no built-in auth. |
| `LOCAL_LLM_FALLBACK_MODELS` | *(empty)* | Optional, local models only. Models the same local server tries, in this order, when `LOCAL_LLM_MODEL` fails for a reason about the model (not found, out of memory, no answer in 20 seconds, an empty reply). Needs `LOCAL_LLM_MODEL`. Never a cloud provider, and never after the reply has begun. See "The local model lineup" below. |
| `LOCAL_LLM_MODEL` | *(not set)* | Model name the local server serves. Written by every installer and by setup. Not set: the server's only model, or an error naming this setting (see "When `LOCAL_LLM_MODEL` is not set" below). Recommended for vLLM: `mistralai/Mistral-Small-3.2-24B-Instruct-2506`. |
| `OPENAI_MODEL` | `gpt-4.1-mini` | Chat model for the OpenAI adapter (reuses `OPENAI_API_KEY`). |
| `MISTRAL_API_KEY` / `MISTRAL_MODEL` | *(empty)* / `mistral-large-latest` | Mistral secondary. |
| `ANTHROPIC_WORKSPACE_ID` | *(empty)* | Only for an **organization-level** Anthropic key. Sent as the `anthropic-workspace-id` header on every Claude request, naming the workspace to bill. Without it such a key is refused with "API key is not scoped to a workspace" (seen on the demo, 2026-11-17). A key created inside a workspace needs nothing here, and sending the header with one is harmless. Checked at boot: letters, digits, `_` and `-` only, since it becomes a header value. `tests/test_anthropic_workspace_header.py` reads the header off the wire. |

An adapter is **"configured"** when the credentials it needs are present:
`local` needs `LOCAL_LLM_BASE_URL`; `anthropic` needs `ANTHROPIC_API_KEY`;
`openai`/`mistral` need their API key. The router picks the first configured
adapter in the order and **skips the rest** — and never raises at import time
even if nothing is configured (construction is lazy; only a real request would
surface a misconfiguration), so the app always boots.

## Why the default is `local,anthropic` — the account-closure scenario

This refactor exists precisely for the case where **Anthropic access is gone**
(account closed or denied). So the default order deliberately does **not** put
Anthropic first:

- **`local`** — a self-hosted model server (Ollama or vLLM) — is the practical
  primary. A deployment that has lost Anthropic sets `LOCAL_LLM_BASE_URL`, and
  `local` wins.
- **`anthropic`** is kept in the code and last in the order so access can be
  restored instantly by just setting the key again — but the router **never
  requires `ANTHROPIC_API_KEY` to boot or serve**.
- A legacy deployment that only has `ANTHROPIC_API_KEY` set (and the test suite)
  falls through to `anthropic` and behaves exactly as before.

### Why OpenAI/Mistral are secondaries kept OUT of the default order

`OPENAI_API_KEY` already exists in this codebase to drive **OpenAI TTS**
(`services/voice_synthesis.py`). Auto-selecting the OpenAI **chat** adapter
merely because a TTS key is present would silently reroute the tutor to OpenAI on
any voice-enabled deployment. So `openai`/`mistral` are fully supported but must
be enabled explicitly, e.g. `BEDE_ADAPTER_ORDER=local,openai,anthropic`.

### Which text model serves tutoring says nothing about voice or transcription

A product install is local-only for Bede's voice and for transcription (owner
ruling 2026-11-30, `docs/DECISIONS.md` entry 46): whichever adapter is primary,
whether set by `BEDE_ADAPTER_ORDER`, pinned by `BEDE_FORCE_ADAPTER`, or picked
in the app (`core/provider_state.py`), no line Bede speaks goes to OpenAI TTS
and no child's audio goes to OpenAI's transcription API. On an installed Bede
`OPENAI_API_KEY` serves only the OpenAI chat adapter. Only the public demo
(`BEDE_DEPLOYMENT=public_demo`, set in `render.yaml` alone), which runs until
its beta ends on December 31, 2026 (`docs/marketing/PUBLIC_DEMO_CLOSURE.md`),
also uses the key for OpenAI TTS and transcription; forcing the local model
(`BEDE_FORCE_ADAPTER=local` or `BEDE_OFFLINE_INSTALLATION`) refuses a cloud
voice even there. See `docs/VOICE_SETUP.md`.

## Phase 6: failover / provider continuity

`router.resolve_with_failover()` returns a `FailoverClient` presenting the same
`.messages` surface but trying each *configured* adapter in order, catching
auth (401/403), rate-limit (429), connection/timeout and "bad request" (400)
errors and falling through to the next. A short in-memory circuit breaker
(per-adapter cooldown) keeps a downed provider from being retried on every
request. A 400 is the one exception to the cooldown: it moves the turn on but
does not mark the provider down, because a 400 can be about one request (an
oversized picture) rather than the provider, and a cooldown would then refuse
every other child's turn too. It is on the list because Anthropic reports an
empty account ("Your credit balance is too low") as a 400; before 2026-11-17 a
Claude provider with no credit ended the turn instead of passing it on. Any
other error (a bug in Bede's own code, for instance) still ends the turn rather
than being hidden by trying another provider. Streaming fails
over only *before* the first event is yielded (switching mid-stream to the child
isn't safe). It is an opt-in helper, not the default `_client`, so the
single-resolved-client contract the existing tests rely on stays intact. When a
non-primary adapter is used, it best-effort emails the operator
(`PARENT_EMAIL`/Resend, via the existing `services/email_service.py`) as an FYI.

## When a provider refuses: the reason, in plain words

`services/adapters/provider_errors.py`'s `classify()` turns a provider's
refusal into one code and a sentence a parent can act on: `no_credit`,
`model_not_on_plan`, `rate_limited`, `bad_key`, `needs_workspace` (an organization-level Anthropic key with no `ANTHROPIC_WORKSPACE_ID`), `unreachable`, `refused` or
`unknown`. It reads the exception's class, status and the provider's own
message, never the request. Billing words are checked before the status code,
because OpenAI reports "no credits" as a 429 and Anthropic reports an empty
balance as a 400.

- **The switch** logs each provider's reason as it moves on, and when every
  provider refused it attaches `(provider, code)` pairs to the exception it
  raises (`router.provider_failures(exc)`). Any status a provider answers
  with counts, not only 400/401/403/429: a 402 Payment Required (Mistral's
  empty account, classified `no_credit`), a 404, a 422 and a 5xx outage
  (`unreachable`) all move the turn to the next provider. A 402 or 5xx also
  rests that provider for the cooldown, since it refuses every request; any
  other 4xx may be about one request, so it does not. Before 2026-12-03 these
  statuses left the switch untouched, so the backups after them were never
  tried and the lesson said only "Something went wrong on my end" while
  OpenAI had no credit and Mistral answered 402 on every demo turn.
- **A lesson** whose providers all refused tells the child, in their language,
  that Bede can't reach its thinking and to let a grown-up know
  (`ai_unavailable_response`), instead of "Something went wrong on my end",
  which invited a retry that would fail the same way. The child never sees a
  provider name or a billing word. The `AI_BACKEND_FAILURE` audit detail gains
  `providers=openai:no_credit,...`. A failure that did not come from every
  provider refusing (a bug in Bede) keeps the old message.
- **Ask Bede** tells a signed-in parent or teacher which provider refused and
  why. The anonymous demo gets the child's plain notice instead, since the
  operator's billing state is not a visitor's business.
- **`POST /admin/ai-provider/check`** (parent) sends each configured provider
  the fixed prompt "Reply with the single word OK." with `max_tokens` 5 and
  returns each result. Fresh clients per check, so it never trips the circuit
  breaker real lessons use. One check per 30 seconds per server, since every
  check is billed. `AIProviderSettings.tsx` shows it as **Check AI providers**.
  It runs only on a press, never on a schedule.

Tests: `tests/test_provider_refusal_messages.py` (the classifier against the
exact errors of 2026-11-17, the real switch, a real `/tutor/chat` turn in both
languages, Ask Bede for a parent and for the demo, the check and its limit)
and `src/components/AIProviderCheck.test.tsx`.

## Live, in-app provider switching (no .env edit, no restart)

`BEDE_ADAPTER_ORDER`/`BEDE_FORCE_ADAPTER` above are read once at process
startup — changing them normally means an `.env` edit and a restart. For the
common case of "my local model is degraded, I want to move to a cloud
provider right now" that's an unnecessary amount of friction, so there's a
second, live way to change primary: the parent-facing **AI Provider** card
(`homeschool-tutor/src/components/AIProviderSettings.tsx`, in the same
settings panel as license renewal), backed by `GET`/`POST /admin/ai-provider`
(`routers/admin.py`) and `core/provider_state.py`.

- It only ever picks among adapters that are **already configured** —
  credentials still come exclusively from `.env`. Choosing a provider with no
  credentials set is rejected (422) before anything is stored.
- The choice is stored in the database (`AIProviderOverride`, one row) and
  cached in-process, the same "DB value wins over env, live, no restart"
  pattern `core/license_state.py`/`core/parent_credential.py` use for the
  license key and password. `services/adapters/router.py`'s `FailoverClient`
  — what `ai_service._client` actually is — checks this cache on every
  tutoring turn, so a switch takes effect on the very next message, not the
  next deploy.
- `BEDE_FORCE_ADAPTER`, if set, still wins unconditionally — a DB override
  can only reorder among configured adapters, and a force-pin leaves exactly
  one adapter in that set.
- Clearing the override (`provider: null`) reverts to the env-configured
  `BEDE_ADAPTER_ORDER` preference.

This is a manual switch a parent makes, distinct from Phase 6's *automatic*
failover above — use the failover order (`BEDE_ADAPTER_ORDER=local,mistral`,
say) for "keep working if my primary errors out," and the AI Provider card
for "I've decided the other one should be primary now."

### Choosing the failover itself, not just primary

With exactly two adapters configured, picking a primary already answers
"what's the failover" implicitly — the other one is the only fallback
there is. With **three or more** configured (e.g. `openai`, `mistral`,
`anthropic` all credentialed), that's no longer true: a family might
prefer Claude over Mistral as backup, or vice versa, and previously had
no way to express that short of editing `BEDE_ADAPTER_ORDER` and
restarting.

`POST /admin/ai-provider/secondary` (`routers/admin.py`, backed by
`core/provider_state.py`'s `set_secondary`/`clear_secondary`/
`current_secondary`) is the same "DB value wins over env, live, no
restart" mechanism as primary, applied one slot deeper: it picks which
configured adapter is tried FIRST if primary errors, leaving the rest of
the configured list to follow in its original relative order after that.
`AIProviderOverride`'s `key` column was always a string primary key
rather than a hardcoded singleton specifically so a second row
(`key="secondary"`) could be added later without a schema change — this
is that second row. The parent-facing AI Provider card
(`AIProviderSettings.tsx`) only shows this second picker once 3+ adapters
are configured, since with two it would have nothing meaningful to offer;
naming the current primary as secondary is rejected (422) as a no-op.
Clearing it (`provider: null`) reverts the failover-after-primary to
whichever adapter is next in the env order, exactly as before this
existed.

This is also what makes the public demo's disclosed failover choice
(`docs/RETENTION_POLICY.md`, `demo/public/privacy.html`) an actual,
codepath-backed configuration rather than a hardcoded claim: `render.yaml`
lists `openai,mistral,anthropic` for that deployment specifically so
Anthropic is a legitimate, already-in-the-order candidate the moment its
API key is filled in, and this endpoint (called directly against the
demo's own backend with its parent credentials — the demo's frontend
never renders this UI, but the same FastAPI backend code path exists
underneath it) is how an operator would actually pick Claude over Mistral
as that deployment's backup, live, without a redeploy.

**Practical example for a home-server local model (e.g. Ollama):** keep both
credentials populated in `.env` at all times —

```bash
LOCAL_LLM_BASE_URL=http://localhost:11434/v1
LOCAL_LLM_MODEL=granite3.3:8b
MISTRAL_API_KEY=your-key
BEDE_ADAPTER_ORDER=local,mistral
```

— and when the local model's hardware can't keep up, open the AI Provider
card and select Mistral. No SSH access to the server needed for that switch.

### The safety check on each message, and how long it may take

Before the tutor sees a child's message, Bede asks the model to check it
(`services/moderation.py`, `docs/DECISIONS.md` entry 51). If that check can't
finish in time, errors, or comes back in the wrong shape, the message is
treated as unchecked and never reaches the tutor: the child is asked to try
again, and after three in a row to let a grown-up know. The check is never
skipped and never passes a message because it ran out of time.

The time limit is `MODERATION_TIMEOUT_SECONDS`, 3 seconds unless you set it
(allowed range 1 to 20). That suits a cloud model. A local model on a Mac mini
or a home server can be slower, and with a limit that is too short every
lesson would stop on "try again in a moment". **On a local-model install,
measure how long the check takes on your model** (send a few ordinary
messages and read the "Moderation classifier timed out" lines in the API log,
or time a short chat call to the same model) **and raise the limit above the
slowest time you see**, with some room for a busy moment. Set it in `.env`
and restart. A slow check also adds that time before every reply, so if you
need much more than 10 seconds, choose a faster or smaller model for the
check instead.

## The local model lineup and its failover chain (docs/DECISIONS.md entry 59)

For a 24 or 32 GB Apple Silicon Mac mini the owner pinned: `gpt-oss:20b`
first, `ministral-3:14b` second, `gemma4:26b-a4b-it-qat` as the failback
(`homeschool-api/data/approved_local_models.json`, with every digest). Set it
with `LOCAL_LLM_MODEL=gpt-oss:20b` and
`LOCAL_LLM_FALLBACK_MODELS=ministral-3:14b,gemma4:26b-a4b-it-qat`.

How the chain behaves (`services/adapters/openai_compatible_adapter.py`):

- It tries the next model only when the failure is about the model: a 404, a
  5xx (Ollama answers a load failure or out-of-memory that way), no first piece
  of reply within 20 seconds (not applied to the last model), or an empty reply.
  A refused connection, a bad key or a rejected request is not retried on
  another model, because swapping loads gigabytes and cannot help.
- It decides before the child sees a word. Once the first piece of a reply has
  gone out, nothing restarts.
- It stays on the one local server (the offline boundary is unchanged) and never
  falls back to a cloud adapter. When all models fail, the lesson gets the same
  "let a grown-up know" as any other unreachable backend, and the audit entry
  says `cause=local_model_fallback models=<names>` (names only).
- The parent's AI provider card (`GET /admin/ai-provider`, `local_model`) says
  which model is answering, in plain words.
- The route's own 45-second stall limit still applies to the wait for the
  first piece of a reply (time queued for a model slot is not counted), so a
  slow swap may not fit in it. The safety check on each message (see "The safety
  check on each message" above) is untouched. It now fails closed, so a
  message whose check runs out of time is never passed on: the child is asked
  to try again. A slower fallback model, or a swap while the main model is
  failing, can exceed its 3-second default. **On the Mac mini, measure the
  check on each of the three models and raise `MODERATION_TIMEOUT_SECONDS`
  above the slowest time you see.**

**Unqualified.** None of the three has been measured on Apple Silicon. Memory
numbers are estimates. The installers do not write `LOCAL_LLM_FALLBACK_MODELS`.

## Infrastructure note — the local model needs a GPU, and Render has none

The backend is deployed on **Render**, which has **no GPU instance types**. The
local vLLM adapter running Mistral Small 3.2 therefore **CANNOT run inside the
Render web service container**. It must run on separate GPU hardware:

- a home/office GPU box or a LAN server, or
- a rented GPU instance (RunPod, Lambda, Vast.ai, etc.).

The Render-hosted API just points `LOCAL_LLM_BASE_URL` at that server's `/v1`
endpoint over the network. Because vLLM's OpenAI-compatible server has **no
built-in authentication**, expose it over a private tunnel/VPN (Tailscale,
WireGuard, an SSH tunnel) or at minimum put an authenticating reverse proxy in
front of it and set `LOCAL_LLM_API_KEY` accordingly — never hang it directly on
the public internet.

## Model weight integrity — self-hosted local models (OWASP LLM04)

Neither `packaging/unix/install.sh` nor `packaging/windows/Setup-Bede.ps1`
(nor the browser wizard, `scripts/setup_wizard/wizard.py`) adds any
checksum or signature verification of its own on top of `ollama pull
<tag>` — it's a plain call into Ollama's own pull mechanism.
This isn't an unverified download: Ollama's own protocol is
content-addressed (each model layer is fetched and checked against a
SHA256 digest named in its manifest, the same scheme container registries
use), so integrity is delegated to a well-known upstream tool's own
mechanism rather than skipped — the same posture this codebase already
takes toward `apt`/`pip`/`npm`. It just isn't independently re-verified by
Bede, and until now that delegation wasn't written down anywhere.

For a self-hosted vLLM deployment (the "rented/home GPU box" path above),
model sourcing is the deployer's own choice, which is inherent to a
bring-your-own-model architecture rather than something a checksum in
this repo could enforce. The rules this project sets for it (GGUF or
safetensors only, never pickle-based weights, never `trust_remote_code`)
are in `docs/SECURITY.md`'s "Local model files and network" section,
which also says which of them Bede enforces and which it only
recommends. See `docs/OWASP_LLM_TOP10.md`'s LLM04 section for the fuller
reasoning.

**Which models the installers pull, and why.** The default lineup, its
developers and licences, and the selection criteria are `docs/DECISIONS.md`
entry 43. The installers no longer offer a Qwen lineup (entry 63).

## Setup guide — configuring and installing each adapter

**For a first-time family install, `setup.sh`/`setup-gui` (see
`docs/PRODUCTION_SETUP.md`) ask which provider to use and write the right
`.env` lines for you** — no single vendor is required to get through
setup, and `core/config.py` rejects startup in production if none of the
four ends up configured. The steps below are for configuring an adapter by
hand afterward — adding a second one for failover, switching providers, or
setting one up outside the wizard (e.g. `render.yaml` for a cloud
deployment).

### OpenAI (cloud, no local install)

1. Create an account and API key at [platform.openai.com](https://platform.openai.com/api-keys),
   and add a billing method (pay-as-you-go).
2. Set `OPENAI_API_KEY=sk-...` in `.env` (or Render's dashboard for the demo).
   On the public demo this is the **same key** used for OpenAI TTS; on an
   installed Bede it serves tutoring only and never voices Bede.
3. Optionally set `OPENAI_MODEL` (default `gpt-4.1-mini`) to a different chat model.
4. Add `openai` to `BEDE_ADAPTER_ORDER`, e.g. `BEDE_ADAPTER_ORDER=openai,mistral`.
5. No package install needed — the `openai` Python SDK (`>=1.40.0`) is already in
   `homeschool-api/requirements.in` (it was already a dependency for TTS).

### Mistral AI (cloud, no local install)

1. Create an account and API key at [console.mistral.ai](https://console.mistral.ai/)
   ("La Plateforme") -> API Keys.
2. Set `MISTRAL_API_KEY=...` in `.env` (or Render's dashboard).
3. Optionally set `MISTRAL_MODEL` (default `mistral-large-latest`).
4. Add `mistral` to `BEDE_ADAPTER_ORDER`. No package install needed — Mistral's
   API is OpenAI-compatible, so it reuses `OpenAICompatibleClient` and the same
   `openai` SDK dependency, just pointed at `https://api.mistral.ai/v1`.

### Render demo/dev deployment — cloud-only, OpenAI + Mistral

`render.yaml` sets `BEDE_ADAPTER_ORDER=openai,mistral` for the `bede-demo-api`
service specifically (OpenAI primary, Mistral fallback), because Render has no
GPU (the `local` adapter can't run there) and this deployment should boot and
serve without needing Anthropic access at all. After a Blueprint deploy, fill
in `OPENAI_API_KEY` and `MISTRAL_API_KEY` from Render's dashboard (both
`sync: false`, per docs/DEMO_HOSTING.md's setup walkthrough) —
`ANTHROPIC_API_KEY` is left declared but optional/unused by default here.

`render.yaml` also sets `MISTRAL_MODEL=mistral-small-latest`. The default,
`mistral-large-latest`, is refused by the demo account's Mistral plan ("403 -
This model is not available in your subscription tier"). Nothing showed it
while OpenAI answered every turn; on 2026-11-17 OpenAI ran out of credit and
every lesson failed, because the backup could not answer either. **A backup
you have never seen answer is not a backup.** After changing a key or plan,
send one test request per provider (see the curl check below) rather than
waiting for an outage to find out.

To check a model without sending your key anywhere but Mistral:

```
curl -s https://api.mistral.ai/v1/chat/completions \
  -H "Authorization: Bearer YOUR_MISTRAL_KEY" -H "Content-Type: application/json" \
  -d '{"model":"mistral-small-latest","messages":[{"role":"user","content":"hi"}],"max_tokens":5}'
```

A reply with text means the plan allows the model; a 403 means it does not.
Do not rely on `/v1/models` for this, which can list models a plan still
refuses.

**This is live failover, not just a boot-time preference.**
`services/ai_service.py`'s `_client` is resolved via
`router.resolve_with_failover()` (Phase 6), which wraps every adapter in
`BEDE_ADAPTER_ORDER` behind a `FailoverClient`: if OpenAI errors with an
auth/rate-limit/connection failure on a request, that same request
automatically retries against Mistral before any content is streamed back —
no restart or key removal needed. A short in-memory circuit breaker then
skips OpenAI on subsequent calls for ~60s rather than re-paying its timeout
every time, and resets once a call to it succeeds again.

### Local self-hosted vLLM + Mistral Small 3.2 (needs a large GPU)

The recommended vLLM model (`core/config.py`'s `LOCAL_LLM_DEFAULT_MODEL`,
which `setup.sh` offers and writes) is
`mistralai/Mistral-Small-3.2-24B-Instruct-2506` (Mistral AI, Apache-2.0),
the full-precision build. **It needs about 55 GB of GPU memory and vLLM
0.9.1 or later**, both from Mistral's model card for the bf16/fp16 weights.
The ~15GB figure in the installer tables is Ollama's quantised build of the
same model, which is a different file. A household that does not have that
much GPU memory uses the Ollama path the installers set up instead.

**Hardware — vLLM is Linux/CUDA-only.** It does not run on Raspberry Pi (no
discrete GPU/CUDA) or on Apple Silicon Macs (no native vLLM support). It needs
NVIDIA GPUs on Linux (bare metal or WSL2):

| Tier | GPU memory | Notes |
|------|------------|-------|
| Recommended model | about 55 GB in total (one 80 GB card, or two 32 GB+ cards with `--tensor-parallel-size 2`) | Full precision, the model card's figure |
| Less GPU memory | — | Use the Ollama path (quantised GGUF builds, see the installer tables) |

If your household hardware is a laptop/tablet/Raspberry Pi without a suitable
GPU, skip this adapter and rely on Ollama, `openai`/`mistral` (or `anthropic`
if/when restored) instead — that's exactly what the adapter design is for. The
parent-facing version of this same decision (plus what modest hardware does and
doesn't affect elsewhere — voice transcription, encryption) is
`docs/PARENT_SETUP.md`'s "Choosing your server machine".

**Install/run** (on the separate GPU machine, not on Render). Use a vLLM
image at 0.9.1 or later; the `--load_format mistral` flag loads Mistral's
own safetensors file, and the command deliberately has no
`--trust-remote-code`:

```bash
docker run --gpus all -p 8000:8000 \
  -v ~/.cache/huggingface:/root/.cache/huggingface \
  vllm/vllm-openai:latest \
  --model mistralai/Mistral-Small-3.2-24B-Instruct-2506 \
  --tokenizer_mode mistral --config_format mistral --load_format mistral \
  --tool-call-parser mistral --enable-auto-tool-choice \
  --tensor-parallel-size 2
```

Then on the Bede backend (wherever it runs — laptop/Pi/tablet or Render), set:

```bash
LOCAL_LLM_BASE_URL=http://your-gpu-box.lan:8000/v1
LOCAL_LLM_API_KEY=not-needed
# The local model must be on this computer or the home network (localhost,
# host.docker.internal, a compose service name, a private address, or a name
# that resolves only to private addresses). A cloud service, including an
# OpenAI-compatible router such as OpenRouter, is refused as the "local" model.
# A model server you run yourself elsewhere (for example a GPU machine reached
# from a hosted backend) needs LOCAL_LLM_ALLOW_REMOTE=true; /admin/status then
# reports it as remote (local_model_remote), not local. Not allowed together
# with BEDE_OFFLINE_INSTALLATION=true.
# LOCAL_LLM_ALLOW_REMOTE=true
LOCAL_LLM_MODEL=mistralai/Mistral-Small-3.2-24B-Instruct-2506
BEDE_ADAPTER_ORDER=local,anthropic
```

**Qwen is still a choice.** `Qwen/Qwen3-Coder-30B-A3B-Instruct` (the vLLM
default before `docs/DECISIONS.md` entry 43) still works: serve it with
`--tool-call-parser qwen3_coder --enable-auto-tool-choice` and set
`LOCAL_LLM_MODEL` to its name. A deployment that already sets
`LOCAL_LLM_MODEL` keeps whatever it set.

**When `LOCAL_LLM_MODEL` is not set.** It has no default model name. An
explicitly set `LOCAL_LLM_MODEL` is always used unchanged. When it is not
set (absent or empty), Bede asks the local server which models it serves
(`GET /models`, which only lists; nothing is downloaded, replaced or
deleted) at startup and again when a lesson first needs the model:

- **Exactly one model:** Bede uses it and logs once which model it found,
  with the line to add to `.env` to make it explicit. This is how an older
  setup that left the name blank (for example a vLLM server running
  `Qwen/Qwen3-Coder-30B-A3B-Instruct`, set up before this change) keeps
  working after an update, with no edit.
- **Several models, none, or the server cannot be reached:** Bede does not
  guess. The local adapter fails with a configuration error that names the
  fix, `add LOCAL_LLM_MODEL=<the model your server serves> to .env and
  restart Bede`, in the log and in the `AI_BACKEND_FAILURE` audit detail
  (so the parent's backend-failure alert names it too). An unreachable
  server still fails over to a configured backup provider exactly as it did
  before.

The installers, `setup.sh` and the browser wizard all write
`LOCAL_LLM_MODEL`, so a new installation never relies on this. The same
rule applies to every process that uses the local model, including the
Locuto listener.

Put the vLLM server behind a tunnel/VPN (Tailscale, WireGuard) or an
authenticating reverse proxy before exposing it beyond your LAN — its OpenAI
server has no built-in auth.

### Anthropic (optional/legacy — kept for whenever access returns)

1. `ANTHROPIC_API_KEY=sk-ant-...` in `.env`, same as before this refactor.
2. Add `anthropic` to `BEDE_ADAPTER_ORDER` (or leave it there — it's in the
   default already) to use it again the moment it's set.
3. No install needed — `anthropic>=0.40.0` was already a dependency.

## Adding another provider

If it speaks OpenAI's `/v1/chat/completions`, you don't need new code — add a
branch in `router._build` / `router._is_configured` pointing an
`OpenAICompatibleClient` at its `base_url`, plus its config fields. Only a
provider with a genuinely different wire protocol would need a new adapter class
implementing the `base.ChatAdapter` shape.

## A second local model for pictures

`gpt-oss` takes text only. `LOCAL_LLM_PICTURE_MODEL` names a model on the same
server that can see (tried: `gemma4:12b`). It answers the content check on a
lesson picture, and describes the picture for the main model in a lesson turn.
It needs memory for both models at once. It does not hear music.

