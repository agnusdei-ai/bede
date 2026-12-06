# Token compaction and storage on a local install

This is an investigation, not a change. It asks where the bytes and tokens go
when Bede runs on a family's or school's own computer, and which reductions
are worth making. Nothing here changes an installed system; every proposal at
the end waits for the owner.

The short answer: **storage is dominated by model weights, not by anything
Bede writes.** A child's saved conversations come to a few megabytes over the
whole retention period, while one model is several gigabytes. The token cost
that matters is not storage at all but the length of the prompt Bede sends on
every turn, which sets how much memory the model server needs and how long a
child waits for the first word.

## Where storage goes

### Model weights

One model file is the largest thing on a local install, and its quantization
decides its size. From Ollama's tag pages (read 2026-12-05):

| Model | 4-bit | 8-bit | 16-bit |
| --- | --- | --- | --- |
| Gemma 4 E4B | 6.1 GB (QAT) / 6.6 GB (q4_K_M) | 9.0 GB | 16 GB |
| Ministral 3 8B | 6.0 GB | 9.9 GB | 18 GB |
| Qwen3.5 4B | 3.3 GB | 5.2 GB | 9.3 GB |
| Ministral 3 14B | 9.1 GB | 15 GB | 28 GB |

Four-bit files are a third of the 16-bit size. Gemma 4's quantization-aware
(QAT) build is about 8% smaller again than its ordinary 4-bit file, and is
built to lose less at 4 bits; `docs/LOCAL_MODEL_COMPARISON.md` measures
whether it costs anything on Bede's checks. The installers already pull 4-bit
files, so the remaining saving is in the choice of model, not its format.

Ollama stores model files by digest, so two tags for the same file
(`ministral-3:3b` and `ministral-3:3b-instruct-2512-q4_K_M`) take the space
once. A model that is no longer used is not removed automatically; a family
that tried several tiers keeps every one until `ollama rm`.

### What Bede writes

Saved lesson conversations are off unless a parent turns them on
(`save_lesson_conversations`), are kept 90 days (`RETENTION_DAYS`), and are one
encrypted row per subject. Measured on realistic conversations:

| Messages | Plain JSON | zlib level 6 | lzma | Encryption overhead |
| --- | --- | --- | --- | --- |
| 20 | 6.6 KB | 2.6 KB (2.5x) | 2.7 KB (2.5x) | 28 bytes |
| 60 | 19.9 KB | 7.1 KB (2.8x) | 6.9 KB (2.9x) | 28 bytes |
| 120 | 40.0 KB | 13.7 KB (2.9x) | 13.0 KB (3.1x) | 28 bytes |

These are measured on constructed transcripts written to look like lessons,
not on any family's saved conversations. Projected from them, assuming six
subjects a day, 20 to 60 messages a subject, saving turned on, and a lesson
every day for the whole 90 days: about 40 to 120 KB a day, or roughly 4 to 11
MB per child over 90 days uncompressed. This is a projection from those
assumptions, not observed household usage. That is
under a quarter of one percent of a single 6 GB model. Compressing before
encryption would cut it by about 2.5 to 3 times (encrypted bytes do not
compress, so it would have to happen first), but the saving is a few
megabytes per child and it would add a second format to read and a schema
change with no `ALTER TABLE` path. **Not recommended now**: the bytes are too
few to matter.

## Where tokens go

### The prompt on every turn

`python3 scripts/local_model_comparison.py --prompt-size` prints the size of
each part, with no model server. For a grade 4 student on 2026-12-05:

| Part | Characters | Changes |
| --- | --- | --- |
| Static block (persona, constitution, rules) | 30,895 | Once per session |
| Tool list (19 tools) | 35,803 | Never within a session |
| Subject block | about 8,400 to 10,100 | Per subject, and with the day's catalog rotation |
| History | up to 20 messages | Every turn |

That is about 76,000 characters before the conversation, roughly 19,000
tokens at four characters a token (an estimate; each model's tokenizer gives
its own count).

Static prompt measurements indicate a likely context-capacity mismatch under the documented default configuration. Actual truncation, its location, and its effects on Bede have not yet been verified on an installed system.

The runtime change (`docs/DECISIONS.md` entry 52) now checks every local lesson
request with truncation off and stops a lesson that does not fit, and the
native installers size a newly pulled model by measurement into Bede's own
copy. Neither has been run on an installed system yet.

The tool list is the largest single part, and most of it cannot be used in a
given lesson. Seven `record_*_evidence` tools are about 20,100 characters
together, and each is accepted only in its own subjects: a Mathematics lesson
can use `record_skill_evidence` and none of the other six, so about 17,500
characters (around 4,400 tokens, nearly a quarter of the fixed prompt) are sent
on every Mathematics turn for tools the server would refuse anyway.

### Memory: the context cache

A model server holds a cache for every token of context it loads, on top of
the model file, and that cache grows with the context length. Raising the
context to fit Bede's prompt therefore costs memory. Ollama can store that
cache at 8 bits instead of 16 (`OLLAMA_FLASH_ATTENTION=1` with
`OLLAMA_KV_CACHE_TYPE=q8_0`). That roughly halves the context cache, from f16
to q8_0; it does not halve the model or the total memory, and the model file is
unchanged. The setting is global to the Ollama server, so it applies to every
model that server loads, not only Bede's. Ollama's documentation describes the
precision loss as small, but the effect on quality depends on the model and
the task and has not been measured on Bede's checks. On a model whose
architecture does not support it, Ollama falls back to the 16-bit cache
without saying so. Treat it as an experiment until the comparison's
moderation, tutor and tool cases pass with it on.

### Reuse between turns

A model server that keeps the model loaded can reuse the work for a prompt
prefix it has already seen. Bede's static block and tool list are the same on
every turn of a session, so they are the part that can be reused; the subject
block repeats within a subject. History is the part that cannot be relied on:
once a subject passes 20 messages, `_HISTORY_WINDOW` drops the oldest message
each turn, so the history prefix changes every turn. Ollama keeps a model
loaded five minutes after its last request by default (`OLLAMA_KEEP_ALIVE`),
which a lesson's pace usually stays within. None of this has been measured on
Bede's prompt; the comparison run's time to first text, on a first and a later
turn, is how it would be.

## Proposals, in the order to take them

Each step waits for the one before it. Conversation storage is left as it is.

| Order | Proposal | What it saves | Cost and risk | Status |
| --- | --- | --- | --- | --- |
| 1 | Size the context for new installs and check every request fits | Stops a lesson running on a cut-off prompt; a lesson that cannot fit stops with an adult-facing reason | More memory for the context cache; one extra count per local call, cost unmeasured | Built in the runtime change (entry 52), not merged or deployed; existing installs are checked at run time, never reconfigured |
| 2 | Offer each lesson only the tools it can use | About 4,400 tokens a Mathematics turn; similar elsewhere | Must keep every safeguarding, accessibility and active-workflow tool, must not shorten any safety instruction; needs tests that omitted tools are unreachable in that lesson and required ones stay reachable | Next; not built |
| 3 | Measure how much of the prompt the server reuses between turns | Tells whether trimming the history window in blocks is worth anything | A measurement only | After step 2; not run |
| 4 | Try the 8-bit context cache (`OLLAMA_KV_CACHE_TYPE=q8_0`) | About half the context cache, not the model or total memory | Global to the server; quality depends on model and task; silent fallback on unsupported models | Experiment only, after the comparison passes without it |
| | Compress saved conversations before encryption | A few megabytes per child over 90 days (projected) | New stored format and a schema change | Not recommended |
| | Remove unused models after an installer changes tier | Several gigabytes per unused model | Must never remove the model a family is using | Not proposed; a re-run keeps the family's model by design |

## How the numbers were measured

Prompt sizes come from `--prompt-size`, which builds the real static block,
tool list and subject blocks. Conversation sizes come from realistic lesson
transcripts serialized as Bede stores them, compressed with Python's `zlib`
(level 6) and `lzma`, with AES-256-GCM's 12-byte nonce and 16-byte tag as the
encryption overhead. Model sizes are Ollama's listed download sizes. Token
counts are estimated at four characters a token; the comparison run reports
each model's own count.
