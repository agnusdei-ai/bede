# Proposal: daily K-2 practice (after 1.0)

**Status:** deferred until after 1.0 (owner ruling, 2026-12-31). Deferred is not
rejected. Nothing here is built.

## Problem

A K-2 practice round opens only if the model chooses to offer it. A parent can't
start or plan one, so a week can pass with none.

## Proposal

Each school day names one or two five-minute rounds for the child, from the
subjects in that day's plan. The parent can also start one. The child can always
skip. No countdown, streak, "overdue" message or comparison.

## Supporting research

See [the research](../K2_CLASSICAL_RESEARCH.md). Tutoring programs with three or
more sessions a week did better
([Nickow and others](https://journals.sagepub.com/doi/full/10.3102/00028312231208687)),
and the What Works Clearinghouse rates letter sounds and decoding in K-3 as
strong evidence ([reading guide](https://ies.ed.gov/ncee/wwc/PracticeGuide/21)).

**Limits:** the tutoring studies are mostly of human tutors. No study gives the
right number of daily minutes for this age, or shows that scheduling these
rounds would help.

## Expected benefit

More children practicing sounds and numbers on most days, and a parent who knows
what was planned. A rise in learning is a hope to test, not a promise.

## Implementation scope

- A day's planned rounds, chosen in code (`services/k2_practice/`), from the
  saved plan and grade.
- A start button for the parent and the child (`TutorSession.tsx`,
  `SocraticChat.tsx`, `routers/k2_practice.py`); Bede's own offer must not repeat
  a planned round (`ai_service.py`).
- A parent setting to turn it off (`ParentSetup.tsx`, English and Spanish).
- What counts as evidence stays as it is: one recorded round per area per sign-in.
- The public demo only with separate sign-off.

## Tests

- A planned round appears with no model call, and only for K-2 and only for a
  subject in today's plan.
- "Off" removes it. Skipping it records nothing and shows nothing afterwards.
- Bede doesn't offer the same round again the same day.
- No screen text counts down, keeps a streak or says anything is late.
- Prayer and Scripture never appear.
- Each guard is checked by breaking it, and the screens are walked on a phone at
  large text.
