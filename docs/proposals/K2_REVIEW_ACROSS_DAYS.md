# Proposal: review across later days (after 1.0)

**Status:** deferred until after 1.0 (owner ruling, 2026-12-31). Deferred is not
rejected. Nothing here is built.

## Problem

Once a skill area is marked secure, practice rounds don't return to it. Two
right first tries can be enough to mark it secure.

## Proposal

Bring a learned item back on later days: the next day, then after about three
days, a week and three weeks, mixed into current practice. Treat an area as
secure only after success on separate days.

## Supporting research

See [the research](../K2_CLASSICAL_RESEARCH.md). Spacing and quizzing are well
supported in general
([study guide](https://ies.ed.gov/ncee/wwc/PracticeGuide/1)). At ages 5 to 6,
quizzing helped only after the child had first learned the item well enough to
succeed ([Child Development, 2025](https://academic.oup.com/chidev/article/96/6/1934/8383970)).

**Limits:** evidence at ages 5 to 8 is thin, and no study gives the best gaps.
The gaps above are a design choice.

## Expected benefit

Skills that last longer, and a parent record that means more than one good
afternoon. Both need testing.

## Implementation scope

- A new table of what each child practiced and when. It joins student deletion,
  the parent's export and the data retention documents.
- Item choice mixes due items with current ones (`services/k2_practice/`).
- "Secure" from separate days changes how skills are marked as learned
  (`services/diagnostic/`), so it needs the owner's ruling.
- Whether a missed answer brings an item back sooner means keeping a note of the
  miss. Misses aren't recorded today (decision 40(h), still open).

## Tests

- With test dates, an item returns on the planned day and not before.
- Success twice on one day doesn't make an area secure; success on separate days
  can.
- Records made before the change keep their meaning.
- Deleting a student removes the review history, and the export includes it.
- Nothing the child sees says an item is late or was missed.
- Prayer and Scripture are never put in a review queue.
- Each guard is checked by breaking it.
