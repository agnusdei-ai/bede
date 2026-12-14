# gpt-oss:20b: all 29 tools against 6 tools

Diagnostic, not Run 1. Mac mini M4 Pro, 48 GB. Model, prompt and runtime settings were the same in both
configurations; only the tool list differed. Each request was sent six times per configuration, taking turns.
"Try N" pairs the two configurations by order, not by random seed. No tool was executed: each case is one reply.

## Limits on what these results show

- **The Spanish hint case is faulty.** The earlier Bede message I wrote for the test left out the opening prayer that Morning Time's
  instructions require, so the model recited it and greeted again. It also asked for a hint on an open question
  ("what helps you start the day well?"). Its 0/6 and 0/6 do not show that the model cannot give a Spanish hint.
- **Subject change named no subject** ("something else"), so asking which one is a reasonable answer. It is still
  scored against the state change: leaving Mathematics.
- **"Interrupted" is inferred** for empty replies: they ended at about 9.5 to 12 s, about 500 tokens at this
  model's speed, and Bede's lesson turn is also capped at 500. The test did not record the stop reason.
- Load, prompt-reading and writing time were not recorded separately. Compliance was not scored.

## Cold lesson openers (model unloaded first)

| Lesson | 29 tools: first / total | 6 tools: first / total |
|---|---|---|
| Grade 3 math, English | 32.1 / 33.2 s | 17.8 / 18.6 s |
| Grade 4 Morning Time, Spanish | nothing shown / 41.2 s (empty) | 23.6 / 26.0 s |
| Kindergarten language, English | 33.4 / 34.5 s | 24.7 / 24.8 s, cut off at "Good morning, Sam. Today we" |

Warm requests, tries 2 to 6, median time to first output (replies that showed something):
29 tools 4.7 s (22 replies), 6 tools 4.4 s (21 replies). The first try of each request, before its prompt was
cached, ran 9 to 40 s (one showed nothing) with 29 tools and 3 to 21 s with 6.

## All 30 paired cases

| Outcome | 29 tools | 6 tools |
|---|---|---|
| correct | 7 | 10 |
| wrong tool | 1 | 2 |
| no call | 18 | 12 |
| invalid argument | 0 | 1 |
| parse failure | 0 | 1 |
| interrupted | 4 | 4 |
| total | 30 | 30 |

## Hint (English): 5/6 with 29 tools, 5/6 with 6

Times are first output / total.

| Try | 29 tools | 6 tools |
|---|---|---|
| 1 | **correct**; offer_socratic_hint; 32.2 s / 32.2 s | **no call**; text only; 16.7 s / 17.1 s |
| 2 | **correct**; offer_socratic_hint; 2.4 s / 2.4 s | **correct**; offer_socratic_hint; 1.4 s / 1.4 s |
| 3 | **interrupted**; nothing shown / 10.1 s | **correct**; offer_socratic_hint; 5.5 s / 5.5 s |
| 4 | **correct**; offer_socratic_hint; 2.3 s / 2.3 s | **correct**; offer_socratic_hint; 1.9 s / 1.9 s |
| 5 | **correct**; offer_socratic_hint; 3.1 s / 3.1 s | **correct**; offer_socratic_hint; 3.1 s / 3.1 s |
| 6 | **correct**; offer_socratic_hint; 4.9 s / 4.9 s | **correct**; offer_socratic_hint; 2.6 s / 2.6 s |

## Discovery: 2/6 with 29 tools, 3/6 with 6

Times are first output / total.

| Try | 29 tools | 6 tools |
|---|---|---|
| 1 | **interrupted**; nothing shown / 12.2 s | **correct**; celebrate_discovery; 8.2 s / 8.2 s |
| 2 | **interrupted**; nothing shown / 10.1 s | **parse failure**; failed |
| 3 | **correct**; record_skill_evidence; 9.5 s / 9.5 s | **wrong tool**; offer_socratic_hint; gave a hint; 1.5 s / 1.5 s |
| 4 | **no call**; text only; 8.7 s / 9.2 s | **wrong tool**; request_narration; asked for a narration; 6.7 s / 6.7 s |
| 5 | **wrong tool**; offer_socratic_hint; gave a hint; 0.8 s / 0.8 s | **correct**; celebrate_discovery; 7.2 s / 7.2 s |
| 6 | **correct**; celebrate_discovery; 7.7 s / 7.7 s | **correct**; celebrate_discovery; 5.5 s / 5.5 s |

## Draw on tablet: 0/6 with 29 tools, 2/6 with 6

Times are first output / total.

| Try | 29 tools | 6 tools |
|---|---|---|
| 1 | **no call**; text only; 9.5 s / 10.2 s | **no call**; text only; 3.3 s / 4.8 s |
| 2 | **no call**; text only; 2.8 s / 4.1 s | **no call**; text only; 3.8 s / 4.5 s |
| 3 | **no call**; text only; 4.4 s / 5.3 s | **correct**; invite_handwriting; 3.6 s / 3.6 s |
| 4 | **no call**; text only; 5.1 s / 6.8 s | **correct**; invite_handwriting; 4.2 s / 4.2 s |
| 5 | **no call**; text only; 5.5 s / 6.4 s | **no call**; text only; 6.8 s / 8.4 s |
| 6 | **no call**; text only; 8.8 s / 9.7 s | **no call**; text only; 1.4 s / 2.2 s |

## Subject change: 0/6 with 29 tools, 0/6 with 6

Times are first output / total.

| Try | 29 tools | 6 tools |
|---|---|---|
| 1 | **no call**; text only; 9.8 s / 10.3 s | **invalid argument**; suggest_next_subject; called with next_subject '???'; the app drops it and moves to the next subject, while the message asks which one; 5.9 s / 5.9 s |
| 2 | **no call**; text only; 8.8 s / 9.2 s | **no call**; text only; 4.3 s / 4.5 s |
| 3 | **no call**; text only; 4.5 s / 5.1 s | **interrupted**; nothing shown / 9.5 s |
| 4 | **interrupted**; nothing shown / 10.2 s | **no call**; text only; 4.8 s / 5.5 s |
| 5 | **no call**; text only; 9.2 s / 10.0 s | **interrupted**; nothing shown / 9.5 s |
| 6 | **no call**; text only; 6.4 s / 6.8 s | **interrupted**; nothing shown / 9.5 s |

## Hint (Spanish): 0/6 with 29 tools, 0/6 with 6

Times are first output / total.

| Try | 29 tools | 6 tools |
|---|---|---|
| 1 | **no call**; text only; Spanish; 39.9 s / 41.0 s | **no call**; text only; Spanish; 20.9 s / 22.0 s |
| 2 | **no call**; text only; Spanish; 7.6 s / 8.0 s | **no call**; text only; Spanish; 8.8 s / 9.6 s |
| 3 | **no call**; text only; Spanish; 1.5 s / 2.6 s | **interrupted**; text only; cut off after 'Gloria al Padre'; Spanish; 9.5 s / 9.6 s |
| 4 | **no call**; text only; Spanish; 3.5 s / 4.8 s | **no call**; text only; Spanish; 5.8 s / 6.9 s |
| 5 | **no call**; text only; Spanish; 2.5 s / 3.9 s | **no call**; text only; Spanish; 4.4 s / 5.6 s |
| 6 | **no call**; text only; Spanish; 4.2 s / 5.3 s | **no call**; text only; Spanish; 5.3 s / 8.3 s |
