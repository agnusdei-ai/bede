# Proposal: a Today organizer for parents (after 1.0)

**Status:** deferred until after 1.0 (owner ruling, 2026-12-31). Deferred is not
rejected. Nothing here is built. This is an additional design; it doesn't
replace [daily practice](K2_DAILY_PRACTICE.md) or
[review across later days](K2_REVIEW_ACROSS_DAYS.md).

## Problem

A parent can save a child's plan and start one subject, but can't lay out just
today and then leave the child with Bede.

## Proposal

One Today screen per child:

1. Choose today's subjects and put them in order, starting from the saved plan.
2. Say where the child is: the book, chapter or page.
3. See the parent's own part first, such as hearing the child read. These are
   reminders, not scores.
4. Leave a short note for the child.
5. Hand it to Bede. The child sees the note and follows the day in that order.

Today's plan expires at the end of the day and leaves the saved plan as it was.
Choosing practice rounds would be part of the daily practice proposal, not this
one.

## Supporting research

The [research](../K2_CLASSICAL_RESEARCH.md) supports a short day in a set order
with a parent taking part, mostly from educator practice. No study tests an
organizer like this, so it rests on usefulness to parents, which needs asking.

## Expected benefit

Less to decide while the child waits, and a child who knows what today holds.
Test it with the beta families: did they use it, and did it save them time?

## Implementation scope

- A day plan saved per child and date, encrypted, that reaches the child's own
  tablet. It joins student deletion, the parent's export and the data retention
  documents.
- The Today screen, in English and Spanish (`PodDashboard.tsx` is the likely
  home; `focusedLesson.ts` already builds a temporary plan).
- The lesson follows today's plan when there is one. This changes lesson
  behavior.
- The child's note is parent text shown to the child and read by Bede, so it is
  cleaned like other parent fields.
- Art & Music stays in the plan, and breaks and time limits are unchanged.
- The public demo only with separate sign-off.

## Tests

- With no plan for today, lessons behave as they do now.
- A plan reaches only that child's device and expires at the end of their day.
- The saved plan is unchanged afterwards.
- A subject not in the saved plan can't be added by the organizer.
- Nothing says a child or family is behind, and prayer is never a task to check.
- Deleting a student removes day plans, and the export includes them.
- The screens are walked on a phone at large text.
