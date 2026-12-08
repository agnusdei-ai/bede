# How Bede measures learning

This page lists every way Bede records evidence about a child's learning
today: what each one measures, the numbers it uses, where those numbers came
from, and what an adult checks. It is written for parents, teachers and
anyone reviewing Bede's work.

**Read every number on this page as a starting point, not a standard.** No
cut point here comes from published norms, and no educator has reviewed them
yet. Each section says so.

Two kinds of record come up again and again:

- **An estimate** is Bede's current guess, between 0 and 1, of how securely a
  child has a skill. It moves with each piece of evidence and can move back.
- **The work record** (the "work ledger") lists what a child actually did:
  which skill, on what day, and how much help it took. It never holds a
  level, a score or a percentage, and a missed attempt writes nothing.

`homeschool-api/tests/test_assessment_methods_doc.py` reads every number on
this page from the code and fails when they disagree, or when an engine has
no section here. `homeschool-api/scripts/evidence_coverage.py` prints how
much of the curriculum these routes cover.

## How a single check-in is scored

Most lesson check-ins use the same four outcomes. Bede records one after it
watches the child answer during a lesson.

- **Correct:** 1.0
- **Partly right:** 0.65
- **Right only after a lot of help:** 0.35
- **Wrong:** 0
- **Secure from:** 0.80
- **Developing from:** 0.40
- **Early-answer boost at a child's first check-in:** 2.0 times a normal step
- **What it measures:** How a single answer counts toward an estimate.
- **Scale:** 0 to 1. At 0.80 or above a skill reads as secure, from 0.40
  as developing, and below that as a gap.
- **Where these rules come from:** Product defaults written into
  `services/diagnostic/mastery.py` and `qmatrix.py`. "Partly right" and
  "after a lot of help" sit either side of 0.5 on purpose, because 0.5
  would carry no evidence at all in the math model.
- **Partial credit:** "Partly right" and "right only after a lot of help"
  are the partial credit.
- **Help and hints:** The work record turns the same outcomes into words: a
  correct answer is `unaided`, partly right is `with_a_hint`, right after a
  lot of help is `with_help`. A wrong answer writes no row.
- **What makes a result not count:** An outcome Bede doesn't recognize
  counts for nothing.
- **What an adult reviews:** Nothing before it counts. A parent sees the
  result on the Progress page.
- **Early answers count double, and that is visible:** Until an area has
  enough check-ins (its calibration threshold, below), each answer moves the
  estimate further, starting at twice a normal step. So in most areas one
  correct answer on a fresh skill can already read as secure. The Progress
  page says the area is "still getting to know your learner" until the
  threshold is reached.
- **Status:** Provisional, not an established standard; not reviewed by an educator.

## Mathematics

- **Route key:** `mathematics`
- **Recorded as:** `mathematics`
- **What it measures:** Each skill on Bede's math skill map, K through 12:
  counting and number sense up through Algebra II, geometry, precalculus and
  high-school statistics.
- **Skills tracked:** 148
- **Scale:** An estimate per skill from 0 to 1, read as secure, developing or
  gap with the shared cut points above.
- **Calibration threshold:** 5 check-ins
- **Slip (a child who knows it gets it wrong):** 0.10
- **Guess (a child who doesn't know it gets it right):** 0.25
- **Lowest an estimate can go:** 0.02
- **Highest an estimate can go:** 0.98
- **Starting value for skills from earlier grades:** 0.70
- **Next steps are chosen from skills between:** 0.2
- **…and:** 0.8
- **Earlier skills count as solid ground from:** 0.65
- **Next steps shown to a parent:** 5
- **Where these rules come from:** `services/diagnostic/mastery.py`. Slip
  and guess were tuned against simulated students whose true knowledge was
  known (`tests/diagnostic/test_convergence.py`). That checks the arithmetic,
  not real children. The highest and lowest values keep every estimate
  open to change.
- **Partial credit:** The shared outcomes above.
- **Help and hints:** "Right only after a lot of help" moves the estimate
  down rather than up. A practice round answer counts at half weight (see
  K-2 practice rounds).
- **What makes a result not count:** A question Bede can't match to the
  skill map, or a confidence outside 0 to 1, records nothing. With
  `RETAIN_MASTERY_PROFILES` off, the estimate lasts only for the sitting.
- **What an adult reviews:** Nothing before it counts. A parent sees each
  skill on Progress, and a session summary reports what moved.
- **Status:** Provisional, not an established standard; not reviewed by an educator.

## Reading foundations (K-2)

- **Route key:** `phonics`
- **Recorded as:** `phonics`
- **What it measures:** Six early-reading skills in the order children learn
  them: rhyming and sound play, letter sounds, blending short words, blends
  and digraphs, long vowel patterns, and sight words.
- **Domains tracked:** 6
- **Scale:** An estimate per domain from 0 to 1, with the shared cut points.
- **Calibration threshold:** 3 check-ins
- **One correct answer on a fresh domain reads as:** 1.0
- **Where these rules come from:** `services/diagnostic/phonics.py`.
  Product defaults.
- **Partial credit:** The shared outcomes.
- **Help and hints:** The shared outcomes.
- **What makes a result not count:** Only Kindergarten to grade 2 Language
  Arts records it. A domain outside the six counts for nothing.
- **What an adult reviews:** Nothing before it counts. A parent sees it on
  Progress.
- **Status:** Provisional, not an established standard; not reviewed by an educator.

## Reading and spelling (grades 3-12)

- **Route key:** `literacy`
- **Recorded as:** `literacy`
- **What it measures:** Grades 3-8: decoding longer words, spelling
  patterns, word parts, homophones, fluency, vocabulary, understanding what
  was said, inference, how a text is built, and the author's craft. Grades
  9-12: close reading, academic vocabulary, literary analysis, devices,
  analysing an argument in the reading, purpose and context, comparing
  texts, and research. Only the domains that grade's courses teach are
  recorded.
- **Grades 3-8 domains:** 10
- **Grades 9-12 domains:** 8
- **Scale:** An estimate per domain from 0 to 1, with the shared cut points.
- **Calibration threshold:** 3 check-ins
- **One correct answer on a fresh domain reads as:** 1.0
- **Where these rules come from:** `services/diagnostic/literacy.py`, and
  for grades 9-12 the course weeks cited in
  `data/curriculum/upper-observational-scope.json`. Product defaults.
- **Partial credit:** The shared outcomes.
- **Help and hints:** The shared outcomes.
- **What makes a result not count:** A domain the child's grade doesn't
  teach is refused before anything is written. The public demo records
  nothing for grades 9-12. It measures how well a text was read, never
  whether the student agrees with it.
- **What an adult reviews:** Nothing before it counts. A parent sees it on
  Progress.
- **Status:** Provisional, not an established standard; not reviewed by an educator.

## Writing and narration

- **Route key:** `composition`
- **Recorded as:** `composition`
- **What it measures:** A child's narration (telling back) or written piece,
  on five things: covers the main ideas, logical order, detail, own words,
  and connecting to earlier learning.
- **Domains tracked:** 5
- **Lowest rubric score:** 1
- **Highest rubric score:** 5
- **Scale:** Bede scores each of the five from 1 to 5. Each score becomes a
  number from 0 to 1 (1 is 0, 5 is 1) and moves that domain's estimate.
- **Calibration threshold:** 2 narrations
- **One top score on a fresh domain reads as:** 1.0
- **Where these rules come from:** `services/diagnostic/composition.py`.
  Product defaults.
- **Partial credit:** Every score between 1 and 5 counts in proportion.
- **Help and hints:** Not part of the rubric. A narration route offered as
  help (book open, one part only) is judged against what was asked.
- **What makes a result not count:** A missing score leaves that domain
  alone. The code doesn't limit narration scoring to particular subjects, so
  it can be recorded in any lesson.
- **What an adult reviews:** Nothing before it counts for a lesson
  narration. In Essay Studio a parent accepts each reading first (next
  section).
- **Status:** Provisional, not an established standard; not reviewed by an educator.

## Essay Studio argument (grades 6-12)

- **Route key:** `argument`
- **Recorded as:** `argument`
- **What it measures:** In a refutation or thesis essay: stating a position,
  answering the other side fairly, and (from the rhetoric stage) writing for
  an audience.
- **Domains tracked:** 3
- **Not yet counts as:** 2
- **Developing counts as:** 3
- **Secure counts as:** 4.5
- **Calibration threshold:** 2 essays
- **Days a rung must be approved secure before moving up:** 2
- **Rungs on the writing ladder:** 7
- **Scale:** Bede proposes a word for each domain: not yet, developing or
  secure. The words become the 1-5 numbers above only on the way into the
  estimate, so Secure reads as secure (4.5 becomes 0.875).
- **Where these rules come from:** `services/essay_studio.py`, owner
  decisions recorded in `docs/ESSAY_STUDIO.md`. The argument row and the
  scores are product defaults; the owner's ruling on them is still pending.
- **Partial credit:** "Developing" is the partial credit.
- **Help and hints:** The support level (modeled, guided, independent) is
  part of what the parent approves. Placement only uses approved readings.
- **What makes a result not count:** Only readings a parent accepted or
  edited count, at most one essay per student per day, and nothing with
  `RETAIN_MASTERY_PROFILES` off. A reading that quotes words the student
  didn't write is refused.
- **What an adult reviews:** Every reading. It stays pending until a parent
  accepts, edits or rejects it.
- **Status:** Provisional, not an established standard; not reviewed by an educator.

## Science

- **Route key:** `science`
- **Recorded as:** `science`
- **What it measures:** Grades K-8: four practices (observing and asking,
  measuring, fair tests, explaining with evidence) and three content areas
  (living things, earth and space, physical science), limited to what each
  year teaches. Grades 9-12: the practices and course units of Biology,
  Chemistry, Physics and Earth science.
- **Grades K-8 domains:** 7
- **Grades 9-12 domains:** 22
- **Scale:** An estimate per domain from 0 to 1, with the shared cut points.
- **Calibration threshold:** 3 check-ins
- **One correct answer on a fresh domain reads as:** 1.0
- **Where these rules come from:** `services/diagnostic/science.py`, each
  year's `science_scope` in `data/catalog/`, and
  `data/curriculum/upper-observational-scope.json`. Product defaults.
- **Partial credit:** The shared outcomes.
- **Help and hints:** The shared outcomes.
- **What makes a result not count:** A domain the year doesn't teach is
  refused. Wonder, curiosity and delight are never recorded.
- **What an adult reviews:** Nothing before it counts. A parent sees it on
  Progress.
- **Status:** Provisional, not an established standard; not reviewed by an educator.

## Nature Study

- **Route key:** `nature_study`
- **Recorded as:** `nature_study`
- **What it measures:** Grades K-8: observing closely, naming living things,
  keeping a record, comparing, seasons and cycles, habitats. Grades 9-12:
  field observation, identification, change over time, the ecology of a
  place, and stewardship, as each grade's courses teach them.
- **Grades K-8 domains:** 6
- **Grades 9-12 domains:** 5
- **Scale:** An estimate per domain from 0 to 1, with the shared cut points.
- **Calibration threshold:** 3 check-ins
- **One correct answer on a fresh domain reads as:** 1.0
- **Where these rules come from:** `services/diagnostic/nature_study.py`
  and `data/curriculum/upper-observational-scope.json`. Product defaults.
- **Partial credit:** The shared outcomes.
- **Help and hints:** The shared outcomes.
- **What makes a result not count:** A domain the grade doesn't teach is
  refused. Drawing quality and a child's wonder are never recorded.
- **What an adult reviews:** Nothing before it counts. A parent sees it on
  Progress.
- **Status:** Provisional, not an established standard; not reviewed by an educator.

## Music knowledge

- **Route key:** `music_knowledge`
- **Recorded as:** `music_knowledge`
- **What it measures:** What a child knows about the music they listen to in
  Art & Music: musical elements, instruments, the composer, form, period,
  and historical connection. Never whether they liked it.
- **Domains tracked:** 6
- **Scale:** An estimate per domain from 0 to 1, with the shared cut points.
- **Calibration threshold:** 3 check-ins
- **One correct answer on a fresh domain reads as:** 1.0
- **Where these rules come from:** `services/diagnostic/music.py`. Product
  defaults.
- **Partial credit:** The shared outcomes.
- **Help and hints:** The shared outcomes.
- **What makes a result not count:** Grades 9-12 record nothing.
- **What an adult reviews:** Nothing before it counts. A parent sees it on
  Progress.
- **Status:** Provisional, not an established standard; not reviewed by an educator.

## Language exposure

- **Route key:** `language_exposure`
- **Recorded as:** `language_exposure`
- **What it measures:** Whether a child remembers a word or phrase Bede
  taught earlier in the lesson, in Latin, Greek, French, Italian, German or
  Spanish. It is not a measure of speaking a language.
- **Languages tracked:** 6
- **Scale:** An estimate per language from 0 to 1, with the shared cut points.
- **Calibration threshold:** 3 check-ins
- **One correct answer on a fresh domain reads as:** 1.0
- **Where these rules come from:** `services/diagnostic/language_exposure.py`.
  Product defaults.
- **Partial credit:** The shared outcomes.
- **Help and hints:** The shared outcomes.
- **What makes a result not count:** Grades 9-12 record nothing. A Latin or
  Greek lesson records only its own language.
- **What an adult reviews:** Nothing before it counts. A parent sees it on
  Progress.
- **Status:** Provisional, not an established standard; not reviewed by an educator.

## K-2 practice rounds (Sound Time, Number Time, Letter Time)

- **Route key:** `k2_rounds`
- **What it measures:** Sound Time feeds the reading-foundations estimate,
  Number Time the math estimate. Letter Time writes only to the work record:
  Bede never checks, scores or judges handwriting.
- **Right on the first try counts as:** 0.5 of a lesson check-in
- **Right on the second try counts as:** 0.25 of a lesson check-in
- **Tries before the answer is shown:** 2
- **Recorded answers per area per sign-in:** 3
- **Right first tries needed to reach secure from a fresh domain:** 2
- **Scale:** The same estimates as Reading foundations and Mathematics.
  A practice answer moves an estimate by its weight alone, with no
  early-answer boost.
- **Where these rules come from:** `routers/k2_practice.py`, owner rulings
  of 2026-11-16 (decision 40(b)). Product defaults, not research values.
- **Partial credit:** Right on the second try is the partial credit.
- **Help and hints:** A second-try answer is recorded as `with_a_hint`. A
  building question in Number Time records counting, whatever topic it was
  framed in.
- **What makes a result not count:** An answer that was shown, a spoken
  answer that only repeats the question, anything after the first recorded
  round in a sign-in, and anything in Watch or Together. Practice answers
  don't count toward the calibration threshold.
- **What an adult reviews:** Nothing before it counts. A parent sees practice
  answers counted apart on Progress, and can turn offers off in Parent Setup.
- **Status:** Provisional, not an established standard; not reviewed by an educator.

## Map Practice (K-2)

- **Route key:** `map_practice`
- **What it measures:** Early map reading: position words, a map as a view
  from above, paths, symbols and keys, directions, grid squares, land and
  water. Work record only; no estimate.
- **Questions in Your turn:** 3
- **Questions in Together:** 2
- **Tries before the answer is shown:** 2
- **Scale:** None. Each question answered right is one work-record row.
- **Where these rules come from:** `services/map_practice.py` and
  `routers/map_practice.py`. Product defaults.
- **Partial credit:** Right on the second try is recorded `with_a_hint`.
- **Help and hints:** Together shows hints and records nothing.
- **What makes a result not count:** A shown answer, or a question already
  recorded in that lesson.
- **What an adult reviews:** Nothing before it counts. A parent sees it in
  the work record.
- **Status:** Provisional, not an established standard; not reviewed by an educator.

## Marked quizzes (Practice Coach)

- **Route key:** `marked_quiz`
- **What it measures:** A teacher's own marks on a quiz the parent uploads.
  Math questions feed the math estimate when Bede can tell the skill.
  Reading and spelling questions feed the reading-and-spelling estimate for
  grades 3-8 only.
- **Each marked question counts as:** 0.5 of a lesson check-in
- **Scale:** The same estimates as Mathematics and Reading and spelling.
- **Where these rules come from:** `services/practice/evidence.py`, owner
  ruling of 2026-11-11. Paper counts for less because Bede didn't see how
  the answer was reached.
- **Partial credit:** A question the teacher marked partly right counts as
  partly right.
- **Help and hints:** Unknown on paper, which is why it counts for half.
- **What makes a result not count:** An unmarked question, a question the
  parent left out, a word problem or anything whose skill is unclear, a
  K-2 or grade 9-12 reading or spelling quiz, and a quiz already counted
  once.
- **What an adult reviews:** The parent confirms Bede's reading of the quiz
  before any of it counts, and settles every question Bede flagged.
- **Status:** Provisional, not an established standard; not reviewed by an educator.

## Shakespeare recitation

- **Route key:** `recitation`
- **What it measures:** How many words of a passage a child said back from
  memory, as a fact about one attempt ("38 of 44 words"). Never a score, a
  percentage or a level.
- **Recorded attempts per passage per sign-in:** 5
- **Longest attempt checked:** 4000 characters
- **Words count as the same from this many letters:** 5
- **…when they differ by at most this many letters:** 2
- **Scale:** Words recalled out of words in the passage, matched in order.
- **Where these rules come from:** `services/recitation.py` and
  `routers/recitation.py`. The spelling tolerance allows different editions'
  spellings ("honourable", "honorable").
- **Partial credit:** Every word recalled counts; a missed word costs
  nothing more than not counting.
- **Help and hints:** Together records nothing.
- **What makes a result not count:** An attempt with no words recalled, a
  Together attempt, or more than the per-sign-in limit. The typed text is
  never kept.
- **What an adult reviews:** Nothing before it counts. A parent sees each
  attempt on Progress.
- **Status:** Provisional, not an established standard; not reviewed by an educator.

## Orator's Studio rehearsals (grades 3-12)

- **Route key:** `orators_studio`
- **What it measures:** That a student finished rehearsing a passage. Work
  record only: no count, score or estimate.
- **Recorded rehearsals per passage per sign-in:** 5
- **Most words compared in one turn:** 400
- **Scale:** None. The comparison marks words said, missed, swapped or added
  so the student can see them, and keeps no number.
- **Where these rules come from:** `services/orators_studio.py` and
  `routers/orators_studio.py`. Product defaults.
- **Partial credit:** None; a finished rehearsal is one row.
- **Help and hints:** The memory aids are the student's choice and change
  nothing recorded.
- **What makes a result not count:** Prayer and Scripture are never compared
  or recorded. A retried rehearsal records once.
- **What an adult reviews:** Nothing before it counts. A parent sees the
  passage and date on Progress.
- **Status:** Provisional, not an established standard; not reviewed by an educator.

## DIBELS 8 results entered by an adult

- **Route key:** `dibels`
- **What it measures:** Results from an official DIBELS 8 report that a
  parent or teacher types in. Bede administers no test.
- **Grades accepted:** 9 (Kindergarten through grade 8)
- **Measures accepted:** 9
- **Scale:** The measure's own unit, as printed (correct per minute, percent
  or points).
- **Where these rules come from:** `services/assessment_interop.py`, which
  follows the University of Oregon's published DIBELS 8 measure list and
  band names.
- **Partial credit:** Not applicable.
- **Help and hints:** Not applicable.
- **What makes a result not count:** A submission without the report's
  grade and window, a unit that doesn't match the measure, or a band label
  that isn't one of the official ones is refused. The results never feed
  Bede's estimates.
- **What an adult reviews:** All of it: an adult enters it.
- **Status:** Bede computes no score, norm, benchmark or band here; every
  label is copied exactly as the report printed it.
