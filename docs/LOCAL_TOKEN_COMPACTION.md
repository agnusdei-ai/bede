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

At six subjects a day and 20 to 60 messages a subject, one child is about 40
to 120 KB a day, or roughly 4 to 11 MB over 90 days uncompressed. That is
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

That is about 76,000 characters, roughly 19,000 tokens, before the
conversation. Ollama loads 4,096 tokens of context below 24 GiB of video memory
unless `OLLAMA_CONTEXT_LENGTH` is set, and neither installer sets it. The
comparison document records this as a finding to rule on, and its context
check measures it on a real model.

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
`OLLAMA_KV_CACHE_TYPE=q8_0`), which roughly halves it; its documentation
describes the precision loss as very small. On a model whose architecture does
not support it, Ollama falls back to the 16-bit cache without saying so.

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

## Proposals, all waiting for the owner

| Proposal | What it saves | Cost and risk | Status |
| --- | --- | --- | --- |
| Set `OLLAMA_CONTEXT_LENGTH` (for example 32768) in the installers for new installs | Stops a prompt longer than the loaded context from being cut | More memory for the context cache; needs the memory tiers rechecked | Proposed; affects new installs only, never one already in use |
| Offer each lesson only the tools its subject can use | About 4,400 tokens a Mathematics turn; similar elsewhere | A change to what the tutor is sent; the tool registry and dispatch gates already know which tool belongs where | Proposed; needs its own tests that no reachable tool is dropped |
| Recommend `OLLAMA_FLASH_ATTENTION=1` and `OLLAMA_KV_CACHE_TYPE=q8_0` | About half the context cache memory | Silent fallback on unsupported models; small precision loss | Proposed for the installer docs; measure on the comparison machine first |
| Keep the history window but drop it in blocks rather than one message a turn | More reuse of the history prefix | Bede sees a little less history at times | Not proposed until reuse is measured |
| Compress saved conversations before encryption | A few megabytes per child over 90 days | New stored format and a schema change | Not recommended |
| Remove unused models after an installer changes tier | Several gigabytes per unused model | Must never remove the model a family is using | Not proposed; a re-run keeps the family's model by design |

## How the numbers were measured

Prompt sizes come from `--prompt-size`, which builds the real static block,
tool list and subject blocks. Conversation sizes come from realistic lesson
transcripts serialized as Bede stores them, compressed with Python's `zlib`
(level 6) and `lzma`, with AES-256-GCM's 12-byte nonce and 16-byte tag as the
encryption overhead. Model sizes are Ollama's listed download sizes. Token
counts are estimated at four characters a token; the comparison run reports
each model's own count.
