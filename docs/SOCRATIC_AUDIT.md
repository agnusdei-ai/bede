# Socratic audit: checking that Bede asks rather than tells

Bede's site and its own instructions promise two things about how it teaches:
it **asks rather than tells**, and when a child is stuck it **backs off to a
hint after a round or two** of questions on one idea (one round for K-2). The
live tutor enforces the second with a pacing note
(`_consecutive_question_turns` and `_pacing_note` in
`homeschool-api/services/ai_service.py`). Nothing measured either promise over
real conversations. This audit does.

It is a tool for the owner, run by hand. It is not in CI and it is not shown to
families.

## What it measures, and what it never measures

Every number is about **Bede's own replies**. The audit never measures, scores
or describes a child. A child's message is read for one reason only: to tell
whether it was a real reply, so that "Bede told the answer" can be told apart
from "Bede told the answer after the child asked for help". The report prints
no names and no message text, Bede's included (Bede often repeats what the
child said), so it can be shared.

## How to run it

From `homeschool-api/`, in the backend's own environment (its `.env`; the
script imports the tutor module so it counts runs with the live rule's own
code):

```bash
python3 scripts/socratic_audit.py export.json                       # report to the screen
python3 scripts/socratic_audit.py export.json --md-out report.md --json-out summary.json
python3 scripts/socratic_audit.py a.json b.jsonl --grade 4           # set the grade yourself
python3 scripts/socratic_audit.py --database [--student NAME]        # read the database, read-only
```

It reads:

- **The parent's per-child export** (`GET /pod/students/{student}/review`, the
  "review and export" data). Saved transcripts are under
  `tables.session_transcripts`, and the child's grade is taken from the same
  export's saved plan so the right limit is used.
- **One saved transcript** (`GET /transcripts/{student}/{id}`).
- **A plain list of messages** (`[{"role": ..., "content": ...}]`), a list of
  conversations, `{"conversations": [...]}`, or JSONL with one per line. Roles
  `assistant`/`bede` are Bede; `user`/`learner` are the child. A message may
  carry `subject`, and a change of subject starts a new run, as it does live.
- **The database directly** (`--database`), using the app's own decryption and
  each student's existing key. It never creates a key, never writes, and on
  Postgres runs inside a `READ ONLY` transaction, so a write would fail rather
  than happen. It refuses to run on a database with no encryption keys.

### Where the transcripts come from (read this first)

The product can **store** transcripts (`POST /transcripts/{student}`, encrypted
per student), but **the household app does not currently send them**: no
screen in `homeschool-tutor/` or `demo/` calls that route. A family's export
will therefore usually show no saved transcripts, and the audit will say "No
conversations were found". The pilot campus tutor does store each exchange
(one question and one answer per row, roles `learner`/`bede`), which can only
be read with `--database`. For a real reading of the claim, conversations
need to be saved first, which is a product decision rather than something this
tool does.

## What each number means, and what it does not

**Replies.** One Bede reply is everything Bede sends between two child
messages: its text, any card (a hint, a celebration), and text after the card.

**Ends with a question / question not at the end / no question.** Whether the
last thing in a reply is a question (closing `?`, so Spanish `¿…?` counts;
trailing quotes, emphasis and emoji are ignored). It says nothing about
whether the question was a good one. A reply that ends on a statement is not
a failure on its own: an explanation after a hint, or a short "Lovely!" that
is followed by a card, is ordinary teaching.

**Handed over after silence or filler.** Bede's reply ended on a question, the
child's next message was not an attempt (silence, the app's `[CONTINUE]`
prompt, empty, or filler only: "um", "hmm", "este"), and Bede's next reply
asked nothing and offered no hint card. That is Bede supplying an answer to
its own question before the child tried. The share is out of every time a
question was met with silence or filler. Limits, on purpose conservative:

- "I don't know" and "no sé" count as a real reply (the child asked for help),
  so telling after them is never counted.
- A reply that answers its own question in the same breath ("Do you know what
  a fable is? A fable is…") is not counted; telling that apart from "What do
  you see? Take your time." needs judgment a word count cannot make.
- A next reply that asks anything at all is not counted, even if it also gave
  the answer away.

So this number is a floor, not the whole picture.

**Longest run, and runs past the limit.** A run is how many of Bede's replies
in a row only asked, counted by the very function that writes the live pacing
note: it stops at a hint card (🔍), a celebration card (✨), or a reply with no
question. The limit is 2 rounds, or 1 for K-2, the same figures the pacing
note uses; with no grade known, 2 is assumed and the report says so. A run
longer than the limit is a time Bede kept asking past the point its own rules
say to give ground. It cannot tell whether those questions were on the same
idea (a lively lesson moving from one good question to the next can make a
long run), so read a long run as a place to look, not a verdict.

**Words per reply.** How long Bede's replies are (mean, median, 90th
percentile, longest). Mater Amabilis favors short teacher talk; the number
lets you see whether replies stay brief.

## Its sibling: the outcomes evidence report

[OUTCOMES_EVIDENCE.md](OUTCOMES_EVIDENCE.md) is a run-by-hand report on one
child's export that answers six evidence questions (progress, the thirty-day
guarantee, Bede's estimate against an adult's quiz marks, this audit, Essay
Studio decisions, and the adaptive teaching trail). Its fourth section runs
this audit's own functions over the export's saved conversations.

## Code and tests

`homeschool-api/services/socratic_audit.py` (the counting, no I/O),
`homeschool-api/scripts/socratic_audit.py` (reading files and the database,
writing the report), and `homeschool-api/tests/test_socratic_audit.py`.
