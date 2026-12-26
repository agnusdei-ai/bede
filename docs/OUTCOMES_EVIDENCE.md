# Outcomes evidence: does a child learn with Bede?

This is a report you run by hand, on your own computer, about one child. It
reads the file you download from Bede's "review and export" screen and prints
counts. **Nothing is sent anywhere.** Bede never reports home, and this report
does not either: if you choose to share it with the Bede team, you send it
yourself.

It is the sibling of the [Socratic audit](SOCRATIC_AUDIT.md), and one of its
six sections reuses that audit.

## What it never includes

- **No name and no text.** The report prints no child's name and nothing a
  child, a parent or Bede wrote: no message, essay, answer, label or passage
  title. Only counts, dates, the names of mastery areas (like `mathematics`
  or `literacy`), and the short fixed codes of the adaptive trail.
- **Nothing about a child's spiritual life.** It reads only the tables it
  needs, and never the formation record, consent records, sign-in PINs or
  voice data. It refuses to produce a report that contains any faith-related
  word, so a later change cannot slip one in.
- **No averages of ratings or levels.** Estimates are counted only as above or
  below each area's own "secure" cutoff.

## How to run it

1. Save the child's review and export as a file, for example `export.json`.
   It is the data returned by `GET /pod/students/{student}/review` with a
   parent sign-in (see [PARENTAL_CONSENT.md](PARENTAL_CONSENT.md), "Reviewing
   and exporting everything held about your child"). There is no button for it
   in the app yet, so today it is a request made with a parent sign-in. A
   sign-in is tied to the device and program that made it, so sign in and
   request the export from the same tool, then save the response as a file.
2. From the `homeschool-api/` folder, in the backend's own environment (its
   `.env`, since it uses the diagnostic engines' own thresholds):

```bash
python3 scripts/outcomes_evidence.py export.json                        # report to the screen
python3 scripts/outcomes_evidence.py export.json --since 2026-11-01 --until 2026-11-30
python3 scripts/outcomes_evidence.py export.json --json                 # machine-readable
python3 scripts/outcomes_evidence.py export.json --md-out report.md --json-out report.json
```

`--since` and `--until` are inclusive calendar dates. `--as-of` sets the day
"too early to tell" is judged against; it defaults to `--until`, or today.

The file must hold exactly one child's export. The script reads that file and
nothing else: no network and no database.

## The six sections

Every section ends with what it can show and what it cannot. Read the second
part as carefully as the first.

**1. Progress over the window.** For each mastery area with recorded
evidence or work: how many skills had evidence in the window, how many moved
from not secure to secure inside it, how many evidence updates and completed
pieces of work there were, how many skills read secure now, the all-time
evidence count, and whether the area is past its engine's own calibration
threshold (below it, the estimate is an early signal). *Cannot show:* only
mathematics keeps a dated history of each update, so for other areas the
window covers completed work only. For mathematics, a skill counts as secure
now only if it has its own logged evidence. "Secure" is Bede's estimate, not a
test, and there is no comparison group, so nothing here shows that Bede caused
the change.

**2. The thirty-day mastery guarantee.** The site's promise is that a family
can cancel at the end of a full month if learning outcomes have not been
achieved, and Parent Setup describes the learner's guarantee as written in
thirty days. This report reads that as: at least one skill in Mathematics,
Language Arts, Living Books, Science or Nature Study reached secure within
thirty calendar days of the first recorded work. It answers **MET**, **NOT
MET**, **TOO EARLY TO TELL** (fewer than thirty days of history), or **CANNOT
TELL FROM THIS EXPORT** (an area is secure now, but its estimate last changed
after day thirty, so the day it became secure is not recorded). It uses the
full history; the date window does not apply. *Cannot show:* outside
mathematics, a skill that became secure and later slipped back is invisible.
This is a reading for evidence, not a ruling on the promise.

**3. Bede's estimate against an adult's marks.** When you upload a quiz the
teacher (or you) marked, and confirm Bede's reading of it, those marks are an
adult's judgment, not Bede's. For each marked math question whose skill is
clear, the report compares the mark (correct or incorrect) with Bede's
estimate for that skill just before the quiz was counted (secure or not
secure), as a two-by-two table. *Cannot show:* one question is a noisy test of
a skill, so some disagreement is expected even from a perfect estimate.
Partly-right marks and unconfirmed quizzes are left out. If the evidence log
is turned off, the comparison uses today's estimate, which already includes
the quiz's own marks; the report then says the result is **optimistic**.

**4. How Bede asked.** If you have turned on **saving lesson conversations**
for this child (`save_lesson_conversations`, off by default), the report runs
the [Socratic audit](SOCRATIC_AUDIT.md) over the saved conversations: how often
Bede's replies ended on a question, and how often it told the answer after
silence. If saving is off, the section says so and how to turn it on.

**5. Essay Studio: Bede's reading and your decision.** For each essay Bede
proposed a reading of, whether you accepted it, edited it, rejected it, or have
not decided yet, and for edits, how many ratings you raised or lowered. This is
the one place Bede's judgment of written work is checked against a person's.
*Cannot show:* one adult's reading is not an expert score, and a quick "accept"
is not a careful check.

**6. Adaptive teaching trail.** How many teaching moves Bede's math lessons
recorded (for example "two unaided completions, so offer a new application"),
by reason, and how many were followed later by completed work on the same
skill. *Cannot show:* a recorded move was put in Bede's instructions, which is
not proof Bede used it, and later work is something that happened afterwards,
never proof the move caused it.

## Code and tests

`homeschool-api/services/outcomes_evidence.py` (the counting, no I/O),
`homeschool-api/scripts/outcomes_evidence.py` (reading the file, writing the
report), and `homeschool-api/tests/test_outcomes_evidence.py`, which builds a
child's records through the product's own code paths, runs the real exporter,
and feeds its output to the report.
