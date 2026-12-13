# K-2 practice: Watch, Together, Your turn

**Status: steps 1, 2 and 3 built; the rest is specification.** Step 1 of §9 (the
shared `invite_practice` invitation, the per-child setting, and phonics), step 2
(handwriting, Letter Time, in all three styles a family can pick: pre-cursive,
ball-and-stick and continuous stroke) and the first part of step 3 (practical
math's counters, ten-frame and number bonds) are built. Number Time, Sound Time
and Map Practice are also available as direct, temporary activities in the
public demo; their limits are described in §5.3. Letter Time is not in the demo
yet (decision 40(g): each area joins it as its own reviewed change). Step 3 was
built before step 2, because handwriting waited on decision 40(c), the
handwriting style, ruled on 2026-11-29. The rest of the first wave is not
built. Map reading, from the second wave, shipped in
#830 (`docs/MAP_PRACTICE.md`) and set the pattern this spec follows. The
decisions this spec cannot make for itself are `docs/DECISIONS.md` entry 40;
(a) and (b) were ruled by the owner on 2026-11-16 and (c) on 2026-11-29 (the family picks the handwriting style, default pre-cursive); (d) to (f) and (h) are open.

## 1. What this is for

Short, hands-on practice in the fundamentals a child needs before the rest of
schooling can stand on them, for kindergarten through grade 2. Bede shows the
child how, does it with them, then lets them try alone. It is imitation, the way
these skills have always been taught, with an animated demonstration and every
word spoken aloud.

Two waves:

| Wave | Areas | State |
| --- | --- | --- |
| First | Phonics and blending, handwriting, practical math, spelling, copying a sentence | This spec |
| Second | Map reading | Shipped in #830 |
| Second | Memory work and recitation | This spec, §8, with firm limits |

Phonics and handwriting come first because spelling and composition stand on
them: spelling at this age is phonics run in reverse, and copying a sentence
needs letters a child can form.

It is practice inside lessons Bede already teaches, not a new subject. A round
takes about five minutes.

## 2. What already exists, and is reused

Nothing here starts from scratch. Each area below plugs into pieces already in
the code.

| Piece | Where | Used for |
| --- | --- | --- |
| The routine screen | `homeschool-tutor/src/components/routine/RoutineShell.tsx` | The Watch, Together, Your turn frame for every area. It holds no lesson logic. |
| Lessons built by code and rebuilt from a signed id | `homeschool-api/services/map_practice.py`, `routers/map_practice.py` | The model for every area's builder and routes. Nothing about a lesson is stored. |
| Spoken answers matched only to offered choices | `map_practice.match_spoken` | Voice answers in every area. |
| Practice pictures, drawn as SVG from numbers and short labels | `services/practice/diagrams.py`, `components/Diagram.tsx` | Existing clock, money, ruler, number line, base-ten, array and picture-group pictures. Practical math's counters and ten-frames use the separate `PieceDiagram` vocabulary and `MathPieces.tsx`. |
| Exact arithmetic | the math practice pack (`services/practice/packs/math/`) | Working out every math answer. |
| The work ledger | `services/diagnostic/activity.py`, `SkillActivityLog` | Recording what the child did. |
| K-2 phonics record | `services/diagnostic/phonics.py` (six domains, below) | Phonics evidence. |
| K-2 math skills | `services/diagnostic/skill_map.py` (24 K-2 skills, below) | Practical math evidence. |
| Spelling practice | `services/practice/packs/spelling/` (look-say-cover-write-check, `item_bank/patterns.json`) | The spelling routine and its words, after the K-2 additions in §5.4. |
| Writing canvas | `components/HandwritingCanvas.tsx` | Handwriting and copying a sentence: composition ruling, finger and stylus. |
| Speech | Bede's own voice (`useTextToSpeech`, the server's `/tutor/speak`), the same as the chat | Every instruction is spoken in the voice the child already knows (owner direction 2026-11-18). |
| The invitation pattern | `invite_map_practice` in `services/ai_service.py` and `services/tool_registry.py` | How Bede offers a round (§4). |

## 3. The routine

Every area runs the same three steps, so a five-year-old learns the routine once.

| Step | What happens | Records |
| --- | --- | --- |
| **Watch** | Bede demonstrates one example: an animation, with every word read aloud. The child only watches. | Nothing. |
| **Together** | Two items with the model still visible and hints on screen. A miss shows the answer straight away. | Nothing. |
| **Your turn** | Three new items with no hints. Two tries; then the answer is shown and the child moves on. Bede never says "wrong": it shows the move again. | See below. |

These counts match map practice (`TOGETHER_TASKS = 2`, `YOUR_TURN_TASKS = 3`),
which is deliberate: the same rhythm everywhere.

**What a round records.** Watching and Together record nothing. A Your turn item
answered correctly writes one work-ledger row: unaided on the first try, "after a
nudge" on the second. An item that ended with the answer shown writes nothing,
the same rule the ledger already keeps for a miss. Whether a Your turn item also
feeds a mastery estimate is set per area in §5. A question claims its row once,
so a retried submission cannot record twice. This is the same idea as the turn
id in `docs/RELIABILITY.md`.

**Checked by code.** Every item and every answer comes from a server builder,
the same way map practice works. No model writes an item, decides whether an
answer is right, or sees anything the child does in a round. So practice keeps
working when the AI provider is down, and nothing from a round leaves the
household. This follows the owner's v1.0 ruling that child-level learning
content stays local (`docs/DECISIONS.md`, v1.0 reconciliation, entries 20 and
39).

## 4. How a round starts

**Bede offers it.** This is the main way in. A fixed rule on the server decides
whether an offer is allowed; the model only chooses the moment. Allowed when:

| Trigger | Example |
| --- | --- |
| A parent-approved practice set is due | A spelling re-check three days after a quiz |
| The child needed help on the same skill several times in the ledger | Counters for number bonds instead of asking again in words |
| A skill has not been practised for a while | A telling-time round after a long gap |
| The lesson reaches a natural moment | The child has just told a story back, so Bede offers to copy a sentence from it |

**Limits, checked when the prompt is built and again when the tool is
dispatched**, the way `_map_practice_allowed` does it:

- K-2 only (`GradeStage.foundations`). The lesson invitation remains unavailable
  in the public demo; Number Time, Sound Time and Map Practice have their own
  direct demo actions (§5.3).
- Only in the subjects that area belongs to (§5), and only if the parent scheduled that subject today. A parent's own lesson focus comes first.
- At most one offer per area per session. Never when too little time is left on the block to finish a round (`time_remaining_seconds`, the same budget `services/action_governance.py` uses).
- It is an invitation ("Shall I show you with the counters?"). The child can say not now, the lesson carries on, and declining records nothing.
- A per-child parent setting with three choices: off; only practice sets I approved; or Bede may also choose from today's subjects. The default is the third (decision 40(a), owner ruling 2026-11-16), with three limits: Bede picks only from subjects already in that child's routine today and only from authored content, never inventing a word or an item; the parent sees each offer, as the server-written card in the conversation, and can switch it off with one tap per child; and practice sets made from uploaded quizzes still need the parent's approval. "Only practice sets I approved" never lets Bede choose on its own; step 1 has no approved phonics sets, so it offers no phonics.
- A parent's own lesson focus comes first. This is prompt guidance, not a server gate: the invitation note tells Bede not to offer practice when today's lesson focus or the subject's "where we left off" note points elsewhere.

**The tool.** One `invite_practice` tool with a closed `area` field (`phonics`,
`handwriting`, `math`, `spelling`, `copy_sentence`). The card and its wording
are written by the server per locale, never by the model, the same as
`invite_map_practice`'s card. `invite_map_practice` stays as it is; it is not
renamed or folded in, so nothing that already works changes.

**Other ways in.** A parent can tap "5-minute practice" on the dashboard, and an
approved practice set can be delivered as a round instead of today's text box.

## 5. The first-wave areas

Each area lists its grade levels, what each step does, how the child answers,
and what it records. Grades stay distinct, as map practice keeps them: a child
gets the level for the grade saved in Parent Setup, never one chosen in the
request.

### 5.1 Phonics and blending

**Subjects:** Language Arts and Living Books.

**Skills:** the existing phonics domains, in their existing order:
`phonological_awareness`, `letter_sound`, `cvc_blending`, `blends_digraphs`,
`long_vowel_patterns`, `sight_words`. K starts at the first, grade 1 at
`cvc_blending`, grade 2 at `blends_digraphs`. The next domain follows the
same developmental order `phonics.py`'s summary already walks.

- **Watch:** a word's letters appear one at a time, each lighting up as Bede says its sound, then slide together while Bede blends them.
- **Together:** the same with a new word. The child taps each letter to hear it, then taps the picture that matches the blended word.
- **Your turn:** new words, no sound on tap. The child picks the matching picture, or the letter for a first sound.

**Answers:** a tap on one of the offered pictures or letters. A spoken answer
counts only when it matches one of those choices, exactly as `match_spoken` does
for maps. Speech recognition is not accurate enough to judge a young child's
sounds, so Bede never judges pronunciation.

**Words and pictures:** a fixed, authored list of decodable words per domain,
each with a picture from the existing practice icon set (`models/practice.py`'s
`ICONS`) or a small addition to it. Nothing is generated.

**Records:** a work-ledger row as in §3, and a phonics observation through
`services/diagnostic/phonics.py`'s `process_evidence`, which now takes the same
`weight` argument `literacy.process_evidence` has (a caller that passes none
behaves as before). The weights are decision 40(b), ruled by the owner on
2026-11-16. They are product defaults the owner chose, not research-backed
values:

| Your turn answer | Ledger row | Phonics observation weight |
| --- | --- | --- |
| Right on the first try | one, unaided | 0.5 (`QUIZ_EVIDENCE_WEIGHT`) |
| Right on the second try | one, with a hint | 0.25 |
| Answer shown, or the round left | none | none |

A missed try is never an observation of its own, so the estimate moves only on
a right answer. Practice answers move the estimate by their weight alone, without the early-evidence boost Bede's in-lesson check-ins get, by owner ruling 2026-11-16: from a fresh start one right first try takes a domain from 0.5 to 0.75, a second to 0.875 (secure), and one right second try to 0.625. Only right answers count, so guessing can still raise the estimate, but from a fresh record, no single practice answer can make a skill secure; two right first tries can. With `RETAIN_MASTERY_PROFILES` off, only the ledger row is
written. This is the phonics record Bede already keeps; it gains a practice
source, not a new skill.

**Two more owner rulings (2026-11-16, product defaults).** Practice answers do not count
toward the early-evidence window: they move the estimate by their weight but do not advance
`evidence_count`, so Bede's own in-lesson check-ins keep the full early boost and the
parent's summary stays "calibrating" until enough check-ins exist. And one round is recorded
per area per sign-in, with at most three recorded answers; "Another one" still works and
records nothing. A round counts once its first answer is recorded, not when it is served:
opening a round and leaving, a lost response followed by "Try again", or a round that needs
sound on a device that cannot give it leaves the sign-in's round unused, and if two rounds
are answered at once only one is recorded. The server keys this on the learner, the area and
a digest of the sign-in's token, so a reload or a new lesson id does not reset it and a new
sign-in does; it is held in memory, so a server restart forgets it. Progress tells the parent
of a K-2 child whose practice is not off that the extra rounds were practice only, and while
the reading picture is still calibrating it names the practice answers apart from Bede's own
lesson check-ins ("0 lesson check-ins so far, plus 3 practice answers"), so the line never
reads as though nothing had been recorded.

**Limitations of the record (product defaults, no research behind any number here).** A child tapping at random still ends up "correct" within two tries this often:

| Choices | Repeats possible | No repeats |
| --- | --- | --- |
| 3 | 56% | 67% |
| 4 | 44% | 50% |

In Bede as built, a wrongly tapped choice stays tappable on the second try (the screen re-enables every choice and the server accepts the same choice again as the second miss), so the "repeats possible" column is what the code does; the owner treats "no repeats" as the realistic case either way. Kindergarten and grade 1 get three choices, grade 2 four. The one-recorded-round cap bounds this to three recorded answers per area per sign-in, and the record only picks the next practice domain, never a placement or a label.

Negative evidence for an item that ended with the answer shown is decision 40(h), open.

**Built (step 1).** `services/k2_practice/phonics.py` builds a lesson from
(level, domain, seed) with an authored word list per domain; the level comes
from the saved grade and the domain from the saved phonics record, never from
the request. `routers/k2_practice.py` serves it under a signed lesson id. The
screen is `components/K2PhonicsPractice.tsx` inside `RoutineShell`. In "Your
turn", where reading the word is the skill, neither the word nor the letters'
sounds are sent, so narration cannot give the answer away. The words are
English phonics; in a Spanish session the instructions are Spanish and the
words stay English. Answering by voice inside the screen is not built; the
server accepts a spoken answer and counts it only when it matches one offered
choice.

### 5.2 Handwriting (letter formation)

**Subjects:** Language Arts.

**Levels:** K, lowercase and uppercase letter forms and numerals 0-9; grade 1,
all letters, with spacing between letters; grade 2, words with even size and
spacing.

- **Watch:** an animated pen draws the letter stroke by stroke on handwriting lines, while Bede describes each stroke ("start at the top, pull down").
- **Together:** the child traces over a faint copy with the start point and direction shown.
- **Your turn:** the copy hides and the child writes the letter alone, then reveals the model and compares.

**Checking:** none by Bede. The child compares their letter with the model. This
is how copywork has always been corrected, and it keeps a child's handwriting
from being sent anywhere (§3). Handwriting is never scored, marked or judged.

**Stroke data:** authored for this repository as plain stroke paths per letter.
The style is decision 40(c), because families use different handwriting programs
and Bede should not teach a different form from the one at home.

**Records:** a ledger row that the round was done (unaided), and nothing else. No
mastery estimate, no quality score.

**Built (step 2), with all three styles.** The round is called **Letter Time**
("Hora de las Letras" in Spanish); Bede's card and the screen share the name.
It opens from `invite_practice` with `area` `handwriting`, under the same gate
as the other areas (`_practice_allowed`: K-2, Language Arts only and only when
it is in today's plan, the per-child setting on "today's subjects", not in the
demo, enough time left, once a session). The `<practice>` note tells Bede that
nothing the child writes is checked, scored or seen, and never to say anything
about how the writing looks.

- **The style.** `SessionConfig.handwriting_script`, one of `pre_cursive` (the
  default), `ball_and_stick` and `continuous_stroke`. An unknown value is
  cleaned to the default, never rejected. The parent picks it per child in
  Parent Setup (shown for K-2 only). The routes read the SAVED value, never a
  tablet's copy, and the style is signed into the lesson id. It never reaches
  a prompt.
- **The stroke data.** `services/k2_practice/handwriting_strokes.json`: every
  lowercase letter, capital and numeral in each style, drawn for this
  repository from plain lines, ellipse arcs and a few hand-placed curves, and
  written by `homeschool-api/scripts/author_handwriting_strokes.py` (a test
  fails if the JSON is not exactly what the script writes). A stroke is a start
  point and an ordered list of moves; each move names what the pen does
  (down, up, across, slide back, the three slants, curve back around, curve
  forward and around, curve under, the pre-cursive flick, a dot) and carries
  its own piece of path. A test reads each move's geometry and fails when it
  disagrees with its word. Nothing is copied from a commercial program.
  Pre-cursive has oval bowls, a slight forward lean and an exit flick on
  a, d, h, i, k, l, m, n, t and u, and writes branching letters (b, h, m, n,
  p, r, u) and a, d, g, q without lifting the pencil. Ball-and-stick lifts the
  pencil between the ball and the stick. Continuous stroke has the round shapes
  written without lifting the pencil where a letter allows (down, back up, and
  around). Capitals and numerals follow the same rules per style.
- **The levels.** Kindergarten writes one letter or numeral at a time, from one
  family of letters made the same way (curves like c, straight pulls down,
  branches, slants, three families of capitals, numerals). Grade 1 writes three
  letters side by side with one fixed small gap between them. Grade 2 writes an
  authored short word or two-word phrase, with one fixed letter gap and a wider
  word gap; the Watch word is always three letters, so its description stays
  short. The words follow the session's language (the sign-in's locale): a
  Spanish session writes Spanish words (`WORDS_ES`), chosen without ñ or
  accented vowels because the stroke data has the 26 plain letters only.
- **Watch, Together, Your turn.** Watch: an animated pen draws each stroke on
  the handwriting lines (each SVG path revealed along its own length, frame by
  frame, with a small pen dot at its tip; with `prefers-reduced-motion` the
  letter is shown whole) while Bede says how each stroke goes, built from
  fixed per-locale phrases for where the stroke starts and each move ("Start
  at the top line, pull straight down, then flick up at the end. Lift your
  pencil. Start at the middle line, slide across."). Together: the child traces
  a faint copy, with a numbered dot where each stroke starts and an arrow for
  its direction. Your turn: the copy hides; the child writes alone, then taps
  **I wrote it** to show the model over their own letters and compare.
- **Taps alone.** Every step can be finished without fine motor control: **I
  traced it**, **I wrote it**, **Show me again** (plays the pen again and says
  the strokes again), **Write it again** and **Clear**. Targets are the
  practice sizes (56 and 64 px at default text), and the writing space is sized
  in rem with `min(100%, …rem)` and an aspect ratio, never a viewport
  breakpoint, so it grows with the text-size control and never scrolls
  sideways.
- **Ink.** The child writes on a canvas in the screen's memory, through
  `HandwritingCanvas`'s `canvasPoint`, so ink lands exactly under a finger or a
  stylus. It is never sent, stored or kept after the round closes.
- **Checking:** none, as above. No stroke check of any kind is built, and
  nothing in the area calls a model.
- **Records.** The only request after the lesson is `POST
  /k2-practice/{student}/handwriting/lessons/{id}/done` with `{"written": 3}`
  (any other field is refused). It writes one work-ledger row
  (`subject_area` `handwriting`, `letter_formation`, "Letter formation",
  unaided, `source` `practice_round`), once: one recorded round per sign-in, the
  same rule as the other areas, so a retry or a second round writes nothing.
  `letter_formation` is a ledger label like map practice's, not a skill id: no
  skill map gains an entry and no mastery estimate is kept. Progress tells the
  parent so.

Not built: Letter Time in the public demo (it joins as its own reviewed
change, decision 40(g)), lowercase letters joined in cursive, and a printed
tracing sheet.

### 5.3 Practical math

**Subjects:** Mathematics.

**Skills:** the existing K-2 skills in `skill_map.py`. No new skill ids. The ones
practice uses first:

| Piece | Skills |
| --- | --- |
| Counters and ten-frame | `cc.count_objects_20`, `cc.compare_quantities`, `oa.add_within_20`, `oa.subtract_within_20` |
| Number bonds | `cc.number_bonds`, `oa.fact_fluency_20` |
| Base-ten blocks | `nbt.place_value_tens`, `nbt.add_within_100`, `nbt.subtract_within_100` |
| Number-line hops | `cc.skip_count_2_5_10`, `oa.add_within_20` |
| Clock hands | `md.tell_time` |
| Coins and bills | `md.money` |
| Ruler | `md.measure_length` |
| Equal groups | `oa.arrays_equal_groups`, `oa.even_odd` |
| Everyday stories | `oa.one_step_word_problems`: setting the table, sharing snacks, a small shop, what time lunch is |

- **Watch:** Bede moves the pieces to show one problem, saying each step.
- **Together:** the child drags the pieces, such as counters into a ten-frame or a clock's hands, with the target faintly shown.
- **Your turn:** a new problem with no target shown.

**Grade 2's plates of counters (owner direction 2026-11-22).** Three grade 2
topics, appended to `practical_math.TOPICS` so issued lesson ids still read:
`skip` (plates of 2, 5 or 10 counted by 2s, 5s or 10s, `cc.skip_count_2_5_10`,
choices only numbers the count lands on), `groups` (equal plates, how many in
all, `oa.arrays_equal_groups`) and `share` (counters shared fairly onto empty
plates, how many on each). Sharing has no K-2 skill of its own and records
`oa.arrays_equal_groups` (owner ruling 2026-11-22), so no skill id is added. The
picture is a fourth piece kind, `equal_groups` (`groups`, `each`, `loose`),
answered by `diagrams.answer` independently of the repeated-addition or
fair-share working. The guide shows each plate's running total (the skip
count) or the fair share faintly; Your turn shows neither and its accessible
name states no number. No times or divide sign appears: they are named in
grade 3 (`data/catalog/year2.json`, `year3.json`). These are the only Number
Time numbers past 20 (counting by tens reaches 50). Pick-only, like compare.
`tests/test_k2_math.py`, `MathPieces.test.tsx`.

**Pictures:** clock, money, ruler, number line, base-ten, array and picture
groups already exist as diagram kinds. Counters, a ten-frame and a number bond
are new kinds, added to `diagrams.py`'s closed vocabulary in the same way. Every
piece is draggable with a large touch target, and has a tap-only alternative.

**Answers:** computed with the math pack's exact evaluator. A word problem's
numbers come from the builder, never from a model.

**Records:** a ledger row as in §3, and an observation for the skill through the
existing math evidence path (`process_evidence`'s `confidence`, in
`services/diagnostic/__init__.py`) at a reduced weight, the same approach `QUIZ_EVIDENCE_WEIGHT`
(`services/practice/evidence.py`) takes for a marked quiz (decision 40(b)).

**Built (step 3, first part).** `services/k2_practice/practical_math.py` builds a
lesson from (level, topic, seed). Five topics, each one existing K-2 skill:

| Topic | Skill | Pieces |
| --- | --- | --- |
| count | `cc.count_objects_20` | counters to count; a ten-frame to fill to a number |
| compare | `cc.compare_quantities` | two rows of counters: more red, more yellow, or the same |
| add | `oa.add_within_20` | a ten-frame (two past ten) with red and yellow counters |
| subtract | `oa.subtract_within_20` | a ten-frame with some counters crossed out or taken away |
| bond | `cc.number_bonds` | a number bond with one part missing |

Kindergarten walks count, compare, bond, add, subtract; grade 1 add, subtract,
bond, compare; grade 2 add, subtract, bond, with numbers past ten on two
ten-frames. The level is the saved grade and the topic the first whose skill the
saved math record does not show as secure, in that order, never anything in the
request. Every topic but compare has a building question in Watch, Together and
Your turn: the frame starts with some counters and the answer is how many are on
it when the child taps **Check**. Counters move three ways, so dragging is never
the only one: drag a counter from the tray onto the frame or off it; tap a box;
or tap the large **Put in a counter** and **Take one out** buttons. The other
questions are a tap on a number or on which row has more.

Every answer is worked out twice, by the math pack's exact evaluator on the
question's arithmetic and by counting the picture (`diagrams.answer`), and a
question where the two disagree is never built. The child's answer is a tap, a
count on the frame (itself one of the offered choices), or speech matched to
exactly one offered choice; nothing typed is accepted or kept, and the answer
model refuses any extra field. `match_spoken` has its own English and Spanish
table for numbers, quantities ("the same", "iguales") and clock times ("ten
thirty", "diez y media"), where a longer phrase wins over a shorter one inside
it, so "ten thirty" names 10:30 and not 10:00. A question whose spoken
instruction says its own answer ("Put 7 counters in the ten-frame") takes no
spoken answer. Answering by voice inside the screen is not built, as for
phonics; the server accepts a spoken answer.

Speech is exactly as for phonics (§7): every line is shown and spoken in
Bede's own voice, and Bede's chat voice does not read the turn over a round it
opened. No math question works only by ear, so with Bede's voice off the child
gets the same lesson, shown without speech.

The three new pictures are `counters`, `ten_frame` and `number_bond`
(`models/practice.py`'s `PieceDiagram`, drawn by `components/MathPieces.tsx`):
numbers and two counter colors only, a red counter solid and a yellow one a
ring. They are a sibling vocabulary rather than members of `Diagram`:
`Diagram` is what a quiz reader or drafter may emit, and every kind in it must
be drawn by `Diagram.tsx`, whose app/demo copies stay mirrored. Number Time
uses `MathPieces.tsx` in both the app and public demo, so this practice activity
does not add kinds to that separate contract.

**Public demo.** A demo visitor can open Number Time from its own action and
select any implemented topic, without a learner profile or a claim about saved
mastery. The server resolves the level from the live demo session's validated
K-2 grade (or its configured K-2 default); the visitor cannot override it.
The demo uses the same authored builders, pictures, and deterministic answer
checks as the family activity. Every answer response says `demo=true` and
`recorded=false`: answers and attempts are temporary, with no writes to
household `StudentConfig`, learner keys, work-ledger, mastery, or demo
progress/activity stores, and no AI/model calls. Demo lesson ids are separate
from family practice ids, bound to the live sign-in and no longer than its
expiry. If the in-memory attempt state disappears on restart, that lesson is
refused and the visitor can start another round; attempts are never reset by
rebuilding the lesson from an old id. This support does not enable
`invite_practice` in demo tutoring turns.

Sound Time and Map Practice joined the demo on 2026-11-19 at the owner's
request, under the same boundary (`services/k2_practice/demo_rounds.py`): the
household builders and checks, level from the live demo session's K-2 grade,
attempts held in a bounded in-memory store for no longer than the sign-in (at
most 15 minutes), `demo=true` and `recorded=false` on every answer, and no
model calls. Every round speaks only in Bede's own voice, the chat's
text-to-speech path, never the browser's or an on-device voice.

The demo's screens and wire types are mirrored under `demo/src/` so the demo
builds with its own dependency tree; `demo/src/k2MathParity.test.ts` checks those
copies against the household implementation. Decision 40(g) records the
approval and boundary. Its 2026-11-19 amendment records the owner's direction
that every area in this specification joins the demo, in Bede's voice, as it
is completed; none is added before it is built and reviewed.

Which skill an answer counts for (owner ruling 2026-11-16, a product
default): **a building question records counting only.** Putting the right
number of counters on a ten-frame, whether the question was framed as adding,
taking away, a number bond or a plain count, is evidence for
`cc.count_objects_20` and nothing else, because the frame does the arithmetic
for anyone who counts the boxes. It never moves the addition, subtraction,
comparison or number-bond estimate. A question where the child picks the
answer from the choices (how many in all, how many are left, the missing part,
which row has more) records the topic's own skill. The ledger row names the
skill recorded (`practical_math.recorded_skill`).

What a Your turn answer records follows phonics exactly (decision 40(b) and
the two later rulings): right first try, a ledger row (unaided) and an
observation for the recorded skill at `confidence` 0.5; right second try, a
ledger row (with a hint) at 0.25; answer shown, nothing. The observation goes
through `process_evidence` with `skip_calibration_boost=True` and
`count_toward_calibration=False`, two keyword arguments only this route passes,
so it never gets the early-evidence boost and never advances `evidence_count`;
Bede's own `record_skill_evidence` check-ins and marked quizzes behave exactly
as before. With `RETAIN_MASTERY_PROFILES` off only the ledger row is written.
One round is recorded per area per sign-in, so a child's Number Time round and
Sound Time round are counted apart, each at most three answers. The math
summary's `practice_answers` counts the practice rows apart from check-ins, as
phonics does.

Sizes are in rem, as for phonics. A ten-frame is five boxes across, and on a
phone with larger text five boxes no longer fit: squeezed into five columns
they overlapped, so a tap could land on the wrong box. When five boxes do not
fit, the frame turns on its side instead, two boxes across and five down,
filled down the first column and then the second, so it is still two fives.
The switch is a CSS container query in rem on the frame's own wrapper
(`MathPieces.tsx`'s `FRAME_CONTAINER`, `BUILD_FRAME_GRID`,
`PICTURE_FRAME_GRID`), so it follows the app's own text-size control, which a
viewport breakpoint would not. Measured in real Chromium (Playwright, a
harness rendering the frames inside the real `RoutineShell`): at 375 px wide
and 100%, 125%, 150%, 175% and 200% text, and at 820 px wide at the same
sizes, with one and with two frames, no box overlaps another, none is off
screen, the round never scrolls sideways, every box of the frame the child
fills is at least 3.5rem square and 8 px from its neighbours, and a tap at the
centre of each box reaches that box. At 375 px the frame the child fills turns
on its side from 125% and the picture of a frame from 150%; at 820 px both
stay five across up to 200%. With the query removed the same check found
overlapping boxes from 125% and boxes off screen at 175% and 200%.

In Your turn, a picture's accessible name never states the quantity being
asked for (the echo rule applied to screen readers): a row is "a row of red
counters" and a frame "a ten-frame with counters", where Watch and Together
name the counts. On a Together take-away question the counters to take away
are outlined, since the boxes below the target start full and an outline of
empty boxes would show nothing.

Not built yet, and next: clock hands, coins and bills, number-line hops, the
ruler, base-ten blocks, equal groups and everyday stories. These activities
are not part of the public demo. `oa.fact_fluency_20`
is deliberately not recorded: fluency means recalling a fact quickly, and a
round has no timer and must not have one (§6), so a right answer here says
nothing about speed. The spoken-forms table already covers clock times, so the
clock can use it as it stands.

### 5.4 Spelling

**Subjects:** Language Arts.

**Levels:** K, short CVC words drawn from the phonics domains the child has
practised; grade 1, blends, digraphs and silent e; grade 2, vowel teams and
common endings. These are the K-2 end of the pattern bank. The current bank
(`item_bank/patterns.json`) is pitched at grade 3 and up, so K-2 patterns are
added to it, authored for this repository.

The existing look-say-cover-write-check, turned into something the child does:

1. **Look:** the word appears and Bede says it, lighting up each sound (the same animation as phonics).
2. **Build:** the child drags letter tiles to make the word, with the word visible. This is Together.
3. **Cover and build:** the word hides and the child builds it from memory, with tiles or on the canvas. This is Your turn.
4. **Check:** the child uncovers the word and compares it themselves.

**Words come from:** a list the parent approves, words missed on a quiz the
parent uploaded (Practice Coach), or the pattern bank. Approval is decision
40(d).

**Records:** a ledger row as in §3, and (built 2026-12-08, decision 40(e)) an
observation in the reading-and-spelling record's K-2 spelling domain,
`literacy`/`k2_spelling`, for kindergarten to grade 2, at the weights in 40(b).

**Kindergarten (built 2026-12-10, owner requirement: "an early spelling
foundation is key there as well for 5 yr olds").** Sound-to-letter encoding,
never conventional spelling. A lesson asks one of four kinds, chosen from its
seed so Watch shows exactly what the child will do: the letter for a sound
heard (`letter_for_sound`); the letter a pictured word starts with
(`beginning_letter`, three letters) or ends with (`ending_letter`, two
letters); or **sound boxes** (`sound_boxes`: three boxes for a three-sound
word, tap a box to hear its sound, then choose its letter from the word's
letters and one more). Every letter and sound is one the phonics domains
already teach (`phonics.K_LETTER_SOUNDS` is read from the consonant sounds of
letter sounds and the simple-word list, never retyped), no choice shares a
sound with the right one ("c" and "k" are never offered against each other),
and every step is finishable by tapping alone. It is the same route, the same
lesson id, the same weights and the same one-round-per-sign-in as grades 1 and
2, writing to the same `k2_spelling` record (decision 40(e)'s 2026-12-10
amendment). Not in the public demo.

**What is built (2026-12-08), and what is not yet.** Sound Time's last step for
grades 1 and 2, **Spell some words** (`services/k2_practice/phonics.py`'s
`build_spelling_*`, `routers/k2_practice.py`'s `/spelling/` routes,
`components/K2SpellingPractice.tsx`): Bede says a word from the authored
decodable lists (grade 1 simple words, grade 2 blends, digraphs and the
common long-vowel patterns; plural and -ed endings stay in lessons and marked
quizzes, since a picture cannot show them) and shows
its picture; the child taps letter tiles (the word's own graphemes plus
distractor letters that share none of its letters) into order. Watch shows it
spelled, Together speaks each tile's sound, Your turn has two tries; the answer
is tile positions checked in code. It is offered only when Bede's voice can
speak, since a picture alone can name two words. Not built yet: the
look-say-cover-write-check order with the word visible first, the canvas
option, parent-approved word lists (40(d)), Practice Coach misses as rounds,
the K-2 pattern bank, and the public demo.

### 5.5 Copying a sentence (early composition)

**Subjects:** Language Arts, Living Books, History and Nature Study, wherever the
child has just told something back.

At this age composition is telling, then writing one sentence.

1. **Watch:** right after a narration, Bede shows one sentence of the child's own words on ruled lines and reads it aloud. The sentence comes from what the child just said in the chat, so nothing new is collected.
2. **Together:** the child traces the sentence, then copies it underneath with the model visible.
3. **Your turn**, by grade:
   - K: draw what happened and copy one word from the sentence.
   - Grade 1: copy the sentence, then add one sentence of their own.
   - Grade 2: add two or three sentences of their own.

**Checking:** the child compares their copy with the model, the same as
handwriting. Bede may name one thing to look for before the child starts ("a
capital at the start, a full stop at the end"), from a fixed list per grade. It
never marks the result.

**Records:** a ledger row that the round was done, and nothing else. The child's
own added sentences stay on the canvas page, which `utils/canvasPersistence.ts`
already keeps for the tab only.

## 6. Rules every area keeps

- **No pressure.** No timer, speed, score, streak or leaderboard is shown to the child. The standing rule never to hurry a child applies (`_WORK_SCORING_NOTE`).
- **Honest record.** Only what is in §3 and each area's "Records". A blank is never shown as a low mark.
- **The parent decides.** Parents approve word lists and practice sets before a child sees them, choose the setting in §4, and see every ledger row on Progress. A child never sees a record of their own practice.
- **What helps this child applies.** A child's `learning_support` and reading settings carry into the round. For example, tiles instead of writing for a child who answers better that way, and the letter and line spacing the parent set.
- **Accessible.** 56 px touch targets, 64 px for the main action, 8 px apart; usable at 200% text; every instruction spoken and shown, motion that respects `prefers-reduced-motion`, and English and Spanish from the start, with the same keys in both locale files.
- **Private.** No real places, as map practice already rules. No free text is kept from a round. Nothing the child gives in a round goes to any AI provider. A round's own fixed lines are spoken in Bede's voice, which sends that text to the configured speech provider (§7).
- **Reliable.** A lesson rebuilds from its signed id, a reload resumes it, a retried answer counts once, and every check runs without an AI call.
- **Never faith.** No area records anything about prayer, Scripture or devotional text. See §8.

## 7. Animation and voice

**Animation:** there is no animation library in the app, and none is added. Every
animation is SVG moved with CSS transitions, the Web Animations API, or (Letter
Time's pen) `requestAnimationFrame` revealing each stroke along its own length,
driven by the same data the builder returns, so the demonstration and the answer can never
disagree. With `prefers-reduced-motion`, each step appears in place with no
movement.

**Watch, step by step (owner direction 2026-11-21).** The example is played,
not just shown, so the child can copy what they saw. Number Time waits
`WATCH_PAUSE_MS` (1.2 s) so Bede's line is heard first, then adds or takes away
one counter every `WATCH_STEP_MS` (0.8 s) with a large running count beside the
frame. Map Practice settles the picture flat, then lights the way one square at
a time (`MAP_WATCH_STEP_MS`, 0.6 s) and shows the answer only after the last
square. Sound Time lights the letters one at a time and shows the answer only
once they are all lit. Each has a **Watch again** button. With
`prefers-reduced-motion` the end state is shown at once and there is no replay
button.

**Variety (owner direction 2026-11-21).** Sound Time's word lists were small
enough that a lesson reused nearly the whole list (six blend words, five per
lesson). They now hold 22 rhyming pairs, 53 first-sound pictures over 18
letters (each letter keeps one plain sound; the picture for a letter changes
from lesson to lesson and no letter repeats inside a lesson), 24 short-vowel
words, 15 blend and digraph words, 19 long-vowel words and 25 sight words.
Rhyming and first sounds each have two kinds of question, chosen per lesson so
Watch always demonstrates the kind the child then does: "which rhymes with
___" or "which one does not rhyme" (always three choices, since a fourth would
be a second odd one), and "which letter starts ___" or "which picture starts
with this letter". Number Time's counting and comparing ranges now grow with
the grade (counting 3-10, 6-15, 11-20; comparing up to 8, 12, 20).
`test_k2_phonics.py` pins a minimum pool per area and that both kinds appear.

**Pictures (owner direction 2026-11-21).** Sound Time, Number Time, ordinary
quiz pictures and printed sheets use original illustrations made for Bede:
coloured, sketched drawings in a classical style, drawn as SVG in the app.
All 160 picture names (`models/practice.py`'s `ICONS`) have one, held as path
data in `components/drawings.ts` (mirrored byte for byte in the demo) and
drawn by `Diagram.tsx`'s `DrawingArt`: a watercolour wash under a sepia ink
line, with hatching for shade. The same style serves every grade, K-12. At
34px (a pictures diagram's groups) the filters, fine lines and hatching are
dropped and the ink is thickened so the outline still reads. No drawing holds
a letter, number or word, and `drawings.test.tsx` fails if a name lacks a
drawing or a drawing holds anything but path data and palette colours. No
emoji and no online lookup. The acceptance
test is recognisability at the size actually shown and printed; fine detail
must never obscure the object or add a clue that changes the exercise. These
drawings are Bede's own work: Mater Amabilis informs which works and composers
picture and composer study choose and how they are taught, and did not supply,
license or endorse the illustrations. Outside pictures (Wikipedia and
Wikimedia Commons) remain only for picture study in History & Geography and Art
& Music, each with its own source, creator, licence or public-domain basis and
credit (`docs/VENDOR_DATA_FLOW.md`).

**Printing (owner direction 2026-11-22).** Each round's finish screen offers
**Print or save as PDF** (`components/k2PrintSheet.tsx`, mirrored in the
demo). It reuses Practice Coach's printer, `utils/printDocument.ts`, so the
device's own print dialog prints the sheet or saves it as a PDF on every
platform, with no PDF library of our own. The sheet is the lesson's Together
and Your turn questions as "Your turn" shows them, with no answers (the server
keeps them); questions asked only by ear (`listen` displays, sight words, first
sounds) are left off. Picture choices are lettered, never named, since the
name can be the answer. Number Time's pieces are redrawn for paper with plain
colours and no guide numbers (`MathPrintPicture`), because the screen versions
are styled by the app's classes, which a printed sheet does not carry; a map
keeps its own drawing, with `K2_PRINT_CSS` placing its compass and key.
`printDocument.ts` gained `css` (a constant from our code) and `answerSpace`
for this. Printing records nothing. `k2PrintSheet.test.tsx` pins the sheet's
content and that each round's finish screen really prints.

**Voice:** every line Bede speaks in a round is written by the server per locale,
like the map practice card.

**Every round speaks in Bede's own voice (owner direction 2026-11-18).** Rounds
used to speak through a voice installed on the device, so that nothing from a
round reached a provider. That voice sounded unlike Bede, so a child heard one
voice in the chat and a different one in the round. Sound Time, Number Time
and Map Practice now speak through the same `useTextToSpeech` path as a chat
reply, in the app and in the demo, and stop speaking when the child closes
them, with the chat's rules: silence rather than another voice when no voice
is configured or a line fails, and never the browser's own voice. In installed
Bede that voice is local only (owner ruling 2026-11-30, `docs/DECISIONS.md` entry 46): Bede's local voice (Kokoro, `bm_fable`), on by default, and otherwise none, never a cloud voice (the public demo speaks in the same local voice since 2026-11-30); when `GET /tutor/voice` says it is not
available, the chat gives the round no voice at all, so it is served without
the ear-only items and continues on screen. They default
to no other voice: no shipped file in either app may speak through the
browser's voice, or request `/tutor/speak` except through `useTextToSpeech`
(`bedesVoiceOnly.test.ts`). The rule holds for
every feature, including ones added later (Practice Coach speaks nothing
today; if it ever does, it speaks in Bede's voice): in the chat, every
practice screen that speaks is handed the one Bede-voice callback, and the
same test fails if a screen is wired to anything else.

What this sends to the speech provider is the round's fixed, server-written
lines: the instruction, the worked example, a letter's sound when it is tapped,
and "That's it" or "Let's look again". It never sends the child's taps or
spoken answers, but the feedback line spoken does show whether an answer was
right. With Bede's voice turned off, the round is shown without speech, and the
items that only work by ear (sight words) are not served or recorded; a child
whose practice is sight words is told it needs sound. Bede's chat voice does
not read the turn over a round it opened. A spoken answer is transcribed by the
existing voice pipeline and counts only when it matches one of the item's own
choices, and never when the spoken instruction already said the answer (a sight
word), since repeating it is an echo rather than a reading.
`SocraticChat.k2Practice.test.tsx` and the demo's `k2MathParity.test.ts` pin the
wiring.

## 8. Second wave

**Map reading** is built (#830). What remains is listed in `docs/MAP_PRACTICE.md`
under "Not built": answering by voice inside the screen, and the public demo.

**Memory work and recitation** (poems, math facts, short passages): Bede says a
line, the child echoes it, then says it from memory. Two firm limits:

1. **Never marked.** Speech recognition cannot judge a young child's recitation, so Bede recites alongside and never decides whether it was right.
2. **Nothing recorded for anything devotional.** Prayers, Scripture and hymns record nothing at all, not even a ledger row, because the constitution forbids measuring a child's spiritual life. Bede only recites alongside. Math-fact chants may write a ledger row; poems are decision 40(f).

## 9. Build order

Each step is its own PR, with tests that fail when the behavior is broken, and
the docs updated in the same PR.

1. **The shared invitation and phonics.** `invite_practice` with its server-side limits and the parent setting (§4), and the phonics area (§5.1) in `RoutineShell`. *Built.* Its 200% layout is pinned in this step by a class contract (rem sizes, no fixed widths); the real 200% browser check is step 6.
2. **Handwriting** (§5.2): stroke data for the chosen style, the animated pen, and tracing guides on the canvas. *Built*, with all three styles (pre-cursive, ball-and-stick, continuous stroke).
3. **Practical math** (§5.3): counters, ten-frame and number bonds first, then clock, coins, number line and ruler. *Counters, ten-frame and number bonds built*, before step 2, which waited on decision 40(c); clock, coins, number line and ruler are next.
4. **Spelling** (§5.4): the K-2 patterns, letter tiles, and delivery of approved word lists and Practice Coach misses as rounds.
5. **Copying a sentence** (§5.5): the sentence from the narration, tracing and copying on the canvas.
6. **The parent "5-minute practice" button**, and browser-journey checks for touch dragging and 200% text on every area.
7. **Memory work** (§8), once decision 40(f) is settled.

Each step needs no new database table: household rounds rebuild from signed
ids, and records go to the existing work ledger and evidence paths. Demo
Number Time, Sound Time and Map Practice use separate bounded in-memory
attempt stores and record nothing.

## 10. Not in scope

- The `invite_practice` offer in the public demo. Demo Number Time, Sound
  Time and Map Practice open from their own actions (decision 40(g)); other
  areas join the demo as each is built.
- Grade 3 and up, which have their own reading and spelling record (`services/diagnostic/literacy.py`).
- Any score of handwriting quality, recitation, or a child's response to art, music or faith.
- Any model-written practice item, or a model judging a child's answer.

## 11. Decisions

The UX baseline every area is held to is [`K2_UX_CHECKLIST.md`](K2_UX_CHECKLIST.md),
with the owner's rulings on where it met Bede as built in `docs/DECISIONS.md`
entry 42.

The choices this spec leaves open are recorded as `docs/DECISIONS.md` entry 40,
with a recommendation for each:

- **(a)** the default of the per-child setting in §4 (ruled 2026-11-16: Bede may also choose from today's subjects, with the limits in §4);
- **(b)** the weight of practice evidence in the phonics and math estimates (ruled 2026-11-16: 0.5, 0.25, and nothing for an answer shown; applied to phonics in step 1, §5.1, and to math in step 3, §5.3);
- **(c)** the handwriting style (decided 2026-11-29: the family picks per child, default pre-cursive; see decision 40; built in step 2 with all three styles);
- **(d)** how parents approve word lists;
- **(e)** whether K-2 spelling gets a measured skill;
- **(f)** whether poems in memory work record anything;
- **(g)** whether the demo gets practice (decided 2026-11-17; see entry 40).
- **(h)** whether an item that ends with the answer shown records weak negative evidence (recommended; a small separate PR).
