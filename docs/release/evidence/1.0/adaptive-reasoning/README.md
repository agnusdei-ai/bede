# Adaptive reasoning, measured on 86b5e555

**Historical.** These are not measurements of the 1.0 release commit `62a205b1`:
the reasoning and slow-reply code (`reasoning_policy.py`, `lesson_pace.py`)
changed between the two.

48 GB Apple silicon Mac mini, `gpt-oss:20b` in Ollama, Kokoro voice, no cloud
model. Sample children and answers only. Not measured on 32 GB, 24 GB or an
Intel processor, and not through the packaged Docker stack.

## Answers (80 code-checkable turns and 50 the model judges)

| Answer | Turns | Acknowledged | Hint card | First words, median | Over 8 s |
|---|---|---|---|---|---|
| Right, checked by code | 40 | 40 | 0 | at once (app line); model 1.8 s | 1 (model) |
| Right, judged by the model | 50 | 49 | 1 | 7.3 s | 19 |
| Wrong | 20 | 0 | 20 | 1.5 s | 0 |
| Asked for help | 20 | 0 | 17 | 4.0 s | 3 |

All at medium; no malformed tool calls, failed turns or empty replies. Before
this change, 28 of 30 short right answers drew a hint and none was celebrated.

## Lesson turns (30, with Kokoro speaking)

29 behaved as expected; one help request got its hint in words with no card.

| Level | Turns | First words, median / p90 / max | First sound, median / p90 |
|---|---|---|---|
| low | 10 | 0.6 / 16.0 / 17.7 s | 2.8 / 18.1 s |
| medium | 20 | 4.3 / 11.6 / 40.9 s | 6.1 / 13.9 s |

4 of the 20 turns after an opening took over 8 s, all four the
Spanish hint case. The 40.9 s turn is **not explained**.

## A hint request after an answer (40 turns)

| | Math check still running | After check and voice finished |
|---|---|---|
| First words, median / p90 | 7.1 / 13.9 s | 5.9 / 9.6 s |
| Spoken, median / p90 | 9.0 / 15.0 s | 7.5 / 10.7 s |
| Over 8 s | 7 of 20 | 3 of 20 |
| Waiting behind the check, median / max | 3.2 / 5.3 s | none |

The earlier low-only build measured 4.0 s (check running) and 1.5 s (after) for
first words. **Medium costs about 3 to 4 s on this turn**, and the background
math check still delays the next turn by about 3 s. Docker Desktop was open and
idle (its engine had failed to start) during this run.

## Reading a prompt the server has not seen

About 16.5 s of reading before generation (`trace.json`, median of 18); 0.04 s
when cached, though some turns after switching subject read it again.

## What this means

Right answers are now acknowledged. The delay is not acceptable yet: two replies
over 8 s move a sitting to low (`services/lesson_pace.py`), and these rates would
do that often.

## Run

`adaptrun.sh`. The scripts also need `perfrun.py` and `optcheck.py` from
`../local-model-tuning/` beside them.
