# Essay Studio

**Your ideas. Your words. Bede helps you make them stronger.**

Essay Studio is a lesson activity for grades 6-12, and for grades 3-5 once a
parent confirms the child is ready to write, where a student writes with Bede
coaching beside the draft. It is built on classical writing
practice: read an excellent model, say what it does, then write your own,
reason about it, and revise. It is not an essay grader and not a general chat.

The student is the author. **Bede never writes the student's text**: no
thesis, outline, paragraph, sentence or model answer, and nothing Bede says is
ever inserted into the draft.

Starting SHA for this build: `4e53b265`.

## Where it lives

- **In the lesson, like Sound Time and Number Time.** Bede offers it with the
  `invite_essay_studio` tool, in Language Arts or Living Books, when that
  subject is in today's plan. The tool puts an "Essay Studio" card in the chat.
  The card shows **Continue writing** when the student has an unfinished draft,
  and **Start an essay** otherwise.
- **An Essay Studio button in the lesson's top bar, on every subject** (owner
  direction 2026-11-29). Bede's card alone was not enough to find it: every
  session opens on Morning Time, and an earlier in-chat entry appeared only once
  the lesson reached Language Arts or Living Books. The button opens a small
  panel with the same **Start an essay** / **Continue writing** choices, and an
  essay started there is filed under Language Arts, or Living Books when that is
  what the plan has, whatever lesson is on screen. Where the studio is not open
  to this child, the panel says why in one sentence: it opens in grade 3, a
  grade 3 to 5 writer waits for a parent's "ready to write" tick, or the plan
  has neither writing subject. On a phone the button has its own row under the
  header; from tablet width it sits beside the subject. There is no Practice hub.
- **Not inside Practice Coach.** Practice Coach reads marked work and plans
  practice with code; Essay Studio is live coaching. Practice Coach, Quiz
  Builder and Teacher Quiz Studio are unchanged.
- **The draft is the workspace.** On a large screen the coaching panel sits
  beside the draft. On a small screen a two-way switch shows the draft or the
  coaching, and switching keeps the text, cursor and scroll position.
- **The handwriting canvas is not used.** `HandwritingCanvas.tsx` is a drawing
  surface (strokes on paper), not a text editor, so Essay Studio has its own
  text editor.

## Exercises

Three exercises from the progymnasmata, the graduated rhetorical exercises, in
order:

| Exercise | What the student does | Opposing view step |
| --- | --- | --- |
| `narrative` | Tells one event clearly, briefly and believably: who, what, where, when, how and why | no |
| `refutation` | Tells fairly what a story, or the claim a story makes, says, then shows why it does not hold up | yes |
| `thesis` | Answers a general question about no particular person ("Should one study history?"), answering the other side | yes |

These follow Aphthonius's order (narrative 2nd, refutation 5th, thesis 13th of
fourteen). Two simplifications are deliberate and stated: narrative leaves
Theon's full list of virtues to Bede's coaching rather than a checklist, and
refutation offers the traditional tests (unclear, unlikely, impossible,
inconsistent, unfitting, of no use) through coaching rather than as set
headings. In refutation, the "other side" step is where the student tells the
story or claim fairly before testing it, as Aphthonius's refutation begins by
setting out what it will refute.

Which exercises a student may start depends on their **stage**, which comes
from the student's saved grade and a per-student setting. The logic and
rhetoric stages come from the modern classical-education model (after Dorothy
Sayers), not from the progymnasmata themselves; they decide only which
exercises are offered.

- `essay_rhetoric_from_grade` (`SessionConfig`, default 9, allowed 6-12) is the
  grade at which the rhetoric stage begins. Grades below it are the logic stage.
  Classical schools draw this line differently, so it is a family setting with a
  conservative default, not a fixed rule.
- Logic stage: `narrative`, `refutation`. Rhetoric stage: all three.

The full fourteen-exercise sequence is deferred.

## The writing flow

The student sees **three plain steps**, one at a time: **1 Get ready**,
**2 Write**, **3 Check it**. They can move between them freely; none is forced,
and a draft reopens at the step it was left on. The question is shown once, at
the top, on every step. The interface uses no technical vocabulary: no stage
names, no word-count dashboard, no tier labels, and each exercise is offered in
plain words with its classical name in brackets ("Show why a claim is wrong
(refutation)").

Underneath, the server still records the finer stages (task, model, position,
plan, draft, examine, revise, reflect), so the API and stored drafts are
unchanged: **Get ready** covers task through plan, **Write** covers draft,
examine and revise, and **Check it** is reflect.

- **Task.** The question or topic (from Bede's invitation, or the student's own).
- **Model.** The student reads a passage from their assigned book that does what
  this exercise does, notes which passage, and says in their own words what it
  does. **No model passages are bundled in this build** (see Limitations), so
  the model is always the student's own book. The model area is labelled as a
  model and kept separate from the draft.
- **Position.** What the student will show or argue.
- **Opposing view** (refutation and thesis only). The student states the other
  side fairly, before replying to it. Bede asks for this; Bede never argues the
  other side for them.
- **Plan.** Up to six points, in the student's words.
- **Draft.** One paragraph at a time. Saving is automatic.
- **Examine and revise.** "Ask Bede" returns one focused note and one question,
  shown beside the draft (or behind a Draft / Bede switch on a small screen).
  The question is shown once; there is no separate "next step" repeating it.
- **Reflect.** A fixed question about honesty and fairness (did I represent the
  source and the other side fairly; did I invent anything). Written by the app,
  not by a model.

**Finish for today** saves and closes. **I'm finished** completes the essay.
Neither grades anything.

## Wording

Everything a student or parent reads is written the way a teacher would say it
across a desk: short, plain sentences that say what happened and what to do
next. The copy avoids dashes, "this, not that" contrasts and lists of three,
which read as machine-written. Criterion names are things a student would say
("The order of your ideas", "Your reader"). Bede's coaching prompt asks for the
same voice in its notes and questions. The one line kept as written is the
promise, "Your ideas. Your words. Bede helps you make them stronger.", which
the owner chose.

## Coaching

Each request returns one criterion, one short note and one question. The
criteria reuse the five composition dimensions where they fit
(`services/diagnostic/composition.py`), plus two for argument and one for
audience. Emphasis follows the task:

| Tier | Criteria | Offered at |
| --- | --- | --- |
| Clarity and form | `sequence`, `language_quality` | every stage |
| Reasoning and evidence | `completeness`, `detail`, `synthesis`, `position`, `opposing_view` | every stage |
| Audience and persuasion | `audience` | examine and revise only |

`position` and `opposing_view` exist only for refutation and thesis. The
order of emphasis (form, then reasoning, then audience) is this build's
teaching choice, not part of the progymnasmata. Coaching is never a grade,
score or level.

**It writes nothing to the mastery record.** Narration's `assess_narration`
remains the only input to the writing estimate, and Essay Studio reuses the
dimension names, not the scoring. No quiz weight or new formula is used, and
completing an essay writes no work-ledger row in this build.

## Rules the code enforces

- **Authorship.** Drafts hold only what the student typed or pasted; the editor
  reports typed and pasted character counts and the parent sees the pasted
  count. A coaching note and question are each at most 240 characters, and the
  question must end in a question mark. A note or question is dropped when it
  quotes words not in the student's own fields (double, single or angle
  quotes; the essay question counts as quotable), or when it offers wording in
  the usual ways: an instruction followed by a colon, "something like", or a
  question proposing what a sentence or part of the essay should say (English
  and Spanish). This is a pattern list, so it catches the common phrasings,
  not every possible one; the coaching prompt forbids the rest. There is no
  "insert" or "apply" action anywhere.
- **Eligibility, on the server.** Grades 6-12, Language Arts or Living Books
  when that subject is in the learner's saved plan, a parent or the signed-in
  child for that learner only. Educators and the public demo are refused.
  Starting a draft is not tied to a card having been offered: a student whose
  plan qualifies can open it from any card the lesson showed, but nothing
  outside these checks.
- **Time.** A new essay is refused with under three minutes left in the block
  (the same floor as narration). Saving, coaching on an existing draft and
  leaving are never blocked.
- **Safety.** Before coaching, the draft goes through the same deterministic
  safeguarding check as a chat message; a match gets the safeguarding response
  and no coaching.
- **Routing.** Coaching uses the same routed client as the lesson
  (`ai_service._client`), so it follows the installation's adapter order and
  any `BEDE_FORCE_ADAPTER` pin. A local-only installation has no cloud adapter
  to fall back to.
- **Privacy.** Drafts are encrypted with the student's own key, bound to the
  draft's id, included in the parent's export, and deleted with the student.
  Credential-shaped text is redacted before a draft reaches the model. No
  draft content is logged.
- **Consent.** Saving and coaching require collection consent.
- **One unfinished draft per student.** Starting a new essay while one is
  unfinished needs an explicit, confirmed replace. The old draft is set aside
  (status `set_aside`), never deleted: the parent still sees it, and only a
  parent deletes drafts.
- **Stale writes.** Every save carries the draft's version and is one guarded
  UPDATE, so a stale version is refused (409) instead of overwriting newer
  text. Coaching is stored in its own encrypted column (`coaching_enc`), so a
  save and a coaching reply never overwrite each other.
- **Limits.** 20,000 characters of draft and 1,200 for each other field.
  12 coaching requests per student per day across all their drafts, and one at
  a time (a second request while Bede is reading gets 409
  `coaching_in_progress`).

## Persistence

`ESSAY_STUDIO_SAVE_DRAFTS` (default `true`). When `false`, drafts are kept only
in the server's memory for that sign-in (up to 6 hours) and are gone after
it; the studio says so before writing begins. In this mode a parent signed in
separately does not see the child's drafts, since they belong to the child's
sign-in. Saved drafts are kept until a
parent deletes them or the student is deleted.

## Who can do what

| Action | Student | Parent |
| --- | --- | --- |
| Start, write, ask Bede, finish for today, mark complete | yes | yes |
| Replace an unfinished draft (after confirming; the old one is set aside) | yes | yes |
| See finished, set-aside and archived essays | no | yes |
| Archive and restore an essay | no | yes |
| Delete an archived essay (after a confirm) | no | yes |
| See, accept, edit or reject Bede's readings, and set the support override | no | yes |

## API

All routes are under `/essay-studio/{student_name}`.

- `GET /status?subject=<Subject>` → `{available, reason, persistence: "saved"|"session",
  stage_band: "logic"|"rhetoric"|null, exercises: [{id, label}], active: DraftSummary|null}`.
  `reason` is null when available, else `grade` or `subject` (not in the essay
  subjects or not in today's plan). An educator or the demo gets 404.
- `POST /drafts` with `{subject, exercise, prompt, replace?: bool, time_remaining_seconds?: int}` → `Draft`.
  409 `{"detail": {"code": "active_draft_exists", "active": DraftSummary}}` without `replace`;
  409 `{"detail": {"code": "not_enough_time"}}`; 422 for an exercise not offered.
- `GET /drafts/active` → `Draft` (404 when none). `GET /drafts/{id}` → `Draft`.
- `PUT /drafts/{id}` with `{version, stage?, model_source?, model_observation?, position?,
  opposing_view?, plan?: [str], text?, reflection?, typed_chars?, pasted_chars?}` →
  `{version, updated_at, persistence}`. Counts are increments. A stale version →
  409 `{"detail": {"code": "version_conflict", "current_version": int}}`.
- `POST /drafts/{id}/coach` with `{version}` → `{coaching: Coaching}` or
  `{safeguarding: true, message}`, with `redirect: true` when it is only the
  "back to the lesson" line. 409 stale or `coaching_in_progress`, 429 past
  the daily limit, 503 when the model cannot be reached or its reply is refused
  (the draft is untouched).
- `POST /drafts/{id}/complete` → `Draft`, plus `{safeguarding: true, message}`
  (coaching's own reply) when the finished essay may hold a disclosure. Only
  this reply carries it; the parent asking for a reading gets the usual 503.
- `GET /drafts` (parent) → `{drafts: [DraftSummary]}`. `DELETE /drafts/{id}` (parent) → 204;
  also removes that draft's readings.
- Phase 2. `GET /status` also returns `suggested` (the ladder's next exercise
  when offered, never a level) and `narration_first` (grades 3-5 not yet
  confirmed ready). `PUT /drafts/{id}` takes `model_read: true` (grades 3-5);
  starting writing before the model is read answers 409 `model_first`, and
  before the other side is stated (refutation, thesis) 409 `opposing_view_first`.
  Writing already saved is never refused. `POST /drafts/{id}/support` with
  `{direction: "more_help"|"try_myself"}` → `{structure_labels, starting_ideas}`.
  Parent only: `POST /drafts/{id}/archive`, `POST /drafts/{id}/restore`,
  `GET /proposals`, `POST /drafts/{id}/proposal` (ask again), `POST
  /proposals/{id}/decision` with `{action: "accept"|"edit"|"reject", ratings?,
  secure?, support?}` (409 `already_decided`), `GET /support`, `PUT /support`
  with `{support?, rung?}` (nulls clear).

```
DraftSummary = {id, title, exercise, stage, status, word_count, updated_at}
Draft = {id, subject, exercise, prompt, title, stage, status: "active"|"finished"|"set_aside",
         model_source, model_observation, position, opposing_view, plan: [str], text,
         reflection, next_step, version, word_count, paragraph_count, typed_chars,
         pasted_chars, coaching: Coaching|null, reflect_questions: [str],
         uses_opposing_view: bool, criteria: [{id, label, tier}], persistence,
         created_at, updated_at}
Coaching = {draft_version, created_at, stage, formative: true, criterion, label,
            tier: "form"|"reasoning"|"audience", note, question,
            analysis: {word_count, paragraph_count, sentence_count}}
stage ∈ task | model | position | plan | draft | examine | revise | reflect
```

## Extension points

- **Oral delivery** (deferred). The reflect stage is where a future spoken
  delivery step would sit. No speech provider is added, and nothing here speaks.
- **Bundled models.** A reviewed, public-domain passage per exercise could be
  added as read-only `model_text` on the status response. It must stay a
  separate, labelled panel and never enter the draft.

## Decisions recorded in this build

Minor and reversible.

- The stage line is a per-student setting (`SessionConfig`), since a household
  has no family-wide settings table.
- Offered at most once per session, only when the subject is in today's plan.
- The model step uses the student's own assigned book only.
- No work-ledger row on completion. (Phase 2: an approved reading may reach
  the composition mastery record; see "Approval" below. Still no work-ledger
  row.)
- The repository bans one of the words the brief used for test data; tests use
  "sample" data.

## Limitations

- **Classical-educator review is pending.** The exercise sequence and the
  coaching prompts have been reviewed by an agent, not a classical educator.
  Until that review, copy says "built on classical writing practice" and never
  calls Essay Studio classical or a classical curriculum.
- **No bundled model passages.** No passage text is approved for this use in
  the installed content (the catalog holds book titles, not text, and the
  Shakespeare supplement in #925 is unmerged). The student reads from their own
  assigned book.
- A Practice Coach hand-off, teacher-authored prompts and models, oral
  delivery and the rest of the fourteen exercises are deferred. Grades 3-5
  arrived in phase 2, below.

# Phase 2: grades 3-5, approval, the ladder, Archive

Base for this phase: PR #930 head `db266c15`, unmerged.

## Grades 3-5: creative composition

Grades 3-5 write their **own** fable, story (`narrative`) or description. Each
starts by reading a model in the child's own book. The fable also starts by
telling the model back in the child's own words, then inventing a fable of
their own. That telling-back step is the only narration-like step here:
**narration itself stays in the ordinary lessons** and is not an Essay Studio
exercise. Creative work is never judged against a source text.

- **Readiness gate.** `SessionConfig.essay_ready_to_write` (Parent Setup, grades
  3-5 only, default off). The parent confirms the child tells a passage back
  fluently, writes comfortably, and spells well enough to be understood. Until
  then Essay Studio is not offered (`status.narration_first` is true) and the
  child keeps telling back in the lessons. Teacher confirmation is not built:
  Essay Studio has no school path (see Limitations).
- **Steps.** Read and plan (the model, then "I've read it"; for a fable, tell
  it back; then plan with fixed prompts), Write it, Read it again (read it
  aloud yourself, then two or three fixed questions). The question shows once,
  at the top. After a story, an optional reflection: "If you like: how will
  doing something different change how you feel?" Nothing is required by it,
  and nothing anywhere asks for names, places or family details.
- **The model comes first, enforced twice.** The editor stays closed until the
  model is marked read, and the server refuses (409 `model_first`) a save that
  would start the writing before that. For a fable the tell-back must be
  written first too (409 `tell_back_first`).
- **Fixed prompts and starting ideas.** `STRUCTURE_LABELS` ("Who is in your
  fable?", "How does it end?") and `STARTING_IDEAS` (kinds of idea, never a
  plot, a character or a setting) are authored in code. A model never writes
  them, and coaching that hands over a sentence starter is refused.
- **More help / Try it myself** at each step move this essay's support one
  step (at most two) and change only which fixed prompts show.
- **No audio.** "Read it again" asks the child to read aloud themselves; Essay
  Studio plays nothing, so the installation's voice and routing policy is never
  in question.
- **Coaching** for grades 3-5 uses words the grade reads easily, short sentences
  with one idea each, and the form-tier criteria only: sequence, completeness,
  detail, language quality.

## Placement: the ladder

One ordered list of rungs, no prerequisite graph:

| Rung | Band | Exercise |
| --- | --- | --- |
| 0 | 3-5 | fable |
| 1 | 3-5 | story (narrative) |
| 2 | 3-5 | description |
| 3 | 6-8 | narrative |
| 4 | 6-8 | refutation |
| 5 | 9-12 | refutation |
| 6 | 9-12 | thesis |

- The grade sets only the **starting** rung (0, 3 or 5; 9-12 follows the
  per-student rhetoric-stage setting).
- A rung is **secure** when the approver accepted a reading marked secure on
  two different days. One piece never makes a rung secure.
- Secure advances one rung. Two accepted not-secure readings in a row step down
  one rung at a time, stopping at the upper rung of two consecutive secure
  rungs.
- A student placed on a lower band's rung keeps the coaching wording of their
  own grade (a grade 7 student on a grades 3-5 rung is not spoken to as a
  younger child); the criteria and rules follow the rung.
- Grades 3-5 may start every rung up to the current one. Grades 6-12 keep every
  exercise of their stage, as in phase 1, plus a lower rung they have been
  placed at; the ladder's next rung is offered as `suggested`. This keeps phase
  1's tested behavior; whether 6-12 should also climb strictly is a proposal
  for the owner.
- The parent can choose the rung; the choice always wins.
- The mastery vector is never used to place anyone. It tracks growth against a
  grade-stage expectation, not absolute skill.

## Support level

`modeled` (work from the model, one part at a time), `guided` (ask about the
part that needs most work), `independent` (one next step, one question). The
default follows the band (3-5 modeled, 6-8 guided, 9-12 independent); after
that it is the level on the most recent accepted reading, which the parent may
have edited. The parent's override always wins: with an override set, the
child's More help / Try it myself change only which fixed prompts show, never
the level Bede coaches at. The student never sees a level,
a rung or a label.

## Approval

When the student marks a piece done, Bede reads it in its natural parts
(beginning, middle, end; claim, test, reply for refutation and thesis), notes
in one sentence what the student did in each with a phrase of their own words,
and proposes one rating per domain **in words** (Not yet, Developing,
Secure, where Secure means what the stage expects), whether the piece looks secure, and a support level. The reading is
stored **pending** (`essay_proposals`, encrypted under the student's key).

- The parent sees the student's own words beside the parts and can **accept**,
  **edit** or **reject**, once. The decision claims the reading in one guarded
  UPDATE (only a row still pending becomes decided) and decisions for one
  student run one at a time, so a double click or a second tab cannot apply it
  twice or count two essays for one day. Each edit is recorded with the proposed and the
  chosen value; who decided and when are recorded; the audit entry
  (`essay.proposal_decided`) carries ids and field names, never writing.
- **A pending reading never approves itself and never expires into approval.**
  A rejection applies nothing. Pending and rejected readings carry no weight in
  placement or support.
- Only accepted or edited **domain ratings** reach mastery, by calling the
  existing `services.diagnostic.composition.process_assessment` with those
  values; part observations stay in the reading. Grades 3-5 rate completeness,
  sequence, detail and language quality only, so synthesis is untouched.
  Nothing is routed through `assess_narration` or its automatic save, and no
  essay text reaches the mastery record or the evidence log.
- **The browser journeys cover it** (`scripts/qualification/browser_journeys/`,
  desktop and mobile profiles, every browser CI runs). Writers alternate a
  grade 7 student and a grade 4 student marked ready, spread so every engine
  writes and the household still fits one Setup save (10 students). They open
  Essay Studio from Bede's card, write, ask for a note, finish, and cannot read
  the reading; the parent edits one rating and double-clicks accept, and the run
  checks one decision, the Decided record, the edited value in the real writing
  summary, no rating number and no sideways scroll. They found that Progress
  showed the Essay Studio card for grades 6-12 only, so a grade 3-5 writer's
  parent had nowhere to approve; Progress now shows it for grades 3-12.
- **One full writing journey, end to end** (`essayEnrichment` in
  `journeys.cjs`, on the first browser or device of each profile). A dedicated
  grade 4 writer (`ENRICHMENT_WRITER` in `run_journeys.py`) is seeded **not**
  ready to write and goes through every stage in order:
  1. Not offered: no card and no entry in Language Arts, and the server reports
     `narration_first`.
  2. The parent ticks "ready to write" in Setup; the server now offers it.
     This waits until every other browser's or device's parent has finished
     its own Setup save. A Setup save sends the whole household from that
     tab's copy, so a parent whose Setup page loaded before the tick and
     saved after it put "not ready" back; on the macOS mobile row that made
     the journey fail intermittently (no card, a card that opened
     nothing, or no **Continue writing** after the reload).
  3. The child opens Bede's card. Starting to write before reading the model is
     refused on screen ("Read your model first") and by the server (409
     `model_first`); after reading, a fable is refused until it is told back
     (409 `tell_back_first`). The child tells it back, writes, waits for
     "Saved", presses **Save and close**, reloads the lesson and comes back
     through the Essay Studio entry with **Continue writing**: the words are
     exactly as left. A note from Bede ends in a question and changes nothing
     in the essay; the child revises, checks, reflects and finishes, and still
     cannot list drafts or read the reading.
  4. The parent opens Progress: the reading quotes the child's revised words.
     **Accept** adds exactly one observation to the writing record
     (`evidence_count` goes up by one) and the Decided record says it counted;
     the support panel shows where the child is working; archiving then
     restoring leaves the one finished essay with its words.

  Neither screen may scroll sideways. Fourteen checks, listed in
  `ENRICHMENT_CHECKS` and required by the run's expected-check list, so a
  journey that stops early fails rather than passing on fewer checks.
- **The composition record is not a record of approvals.** The same
  `subject_area = "composition"` row is also updated automatically by every
  narration assessment in ordinary lessons (`assess_narration`, unchanged by
  Essay Studio), so its values mix approved essays with narration Bede scored
  on its own. What a parent approved is Essay Studio's own history: each
  decided reading keeps its day, the final words per domain, every edit
  (proposed and chosen) and whether it counted, and the parent's card shows it
  as the **Decided** list. Placement and support read only that history
  (approved and edited decisions), never the composition vector
  (`test_pending_and_rejected_readings_never_move_placement_or_support`).
- **Argument domains** (position, opposing view, audience) are not composition
  domains, so they go to a separate `MasteryProfile` row, `subject_area =
  "argument"`, with the same simple blend, written by Essay Studio's own code.
  Owner ruling pending; reversible by deleting those rows.
- **One accepted essay per student per day counts** toward evidence; a second
  is recorded but not applied. Owner ruling pending.
- With `RETAIN_MASTERY_PROFILES` off, decisions are recorded and nothing is
  applied. With `ESSAY_STUDIO_SAVE_DRAFTS` off there are no readings.
- If the reading fails (model unreachable, a quote that is not the student's
  words, a rating out of range), there is no proposal and finishing still
  succeeds; the parent can ask again.
- Readings go through the lesson's own routed client, so an installation
  pinned to its local model stays local on retry and failover.

## Archive and Delete

Starting a new essay over an unfinished one sets the old one aside, as before.
**Archive** is the parent's usual action; archived essays sit in their own list
with **Restore** and a separate **Delete** that asks first. Only a parent can
delete. Archived work follows the same retention and deletion rules; deleting a
draft removes its readings, and deleting the student removes drafts, readings,
the support setting and both mastery rows.

## The classical model map

What each model contributes, and how far the claim goes. **The sources are
mostly publisher and educator descriptions, not peer-reviewed research.** A
classical educator must review this map before any copy calls Essay Studio
classical without qualification; until then copy says "built on classical
writing practice" and names no publisher, program or test.

| Model | What it contributes | Where it appears |
| --- | --- | --- |
| Progymnasmata | An ordered series of writing exercises, fable and narrative first, later refutation, description and thesis; later exercises build on earlier ones | The ladder and "secure, then advance" |
| Trivium (after Sayers) | Grammar, dialectic, rhetoric in that order; the move to dialectic follows readiness, not a fixed age | Band gating, the per-student rhetoric-stage setting, placement by evidence with grade as the default only |
| Charlotte Mason narration | Oral telling back first, written narration when ready (around age ten in her scheme) | The readiness gate and the ordinary narration lessons. Grades 3-5 creative composition is **not** described as Charlotte Mason; it follows the progymnasmata, whose first fable books are commonly used around grades 3-4 |
| Adler's Paideia | Didactic teaching, coaching, seminar | Support levels: modeled is close to didactic teaching, guided to coaching (observe and imitate before critique), independent adds open, seminar-style questions |
| Classic Learning Test | A standardized test whose writing section tests recognizing and fixing errors; its essay is unscored | Context only. Essay Studio makes no alignment or preparation claim and reports nothing in its format |

There is no normed, standardized measure of composition here: no timed task,
score, percentile, benchmark or grade-equivalent is shown to anyone.

**Departures and proposals, for the classical educator.**

- Departure: description appears in grades 3-5, earlier than in the
  traditional sequence.
- Departure: the ladder places refutation in both 6-8 and 9-12, and narrative
  in both 3-5 (as a story) and 6-8.
- Proposal, not built: add confirmation beside refutation in grades 6-8.
- Proposal, not built: consider moving description later.

## Reference set

`homeschool-api/data/essay_reference/reference_set.json` holds eight
**constructed** pieces, two or three per band, each written by the builder to
show one trait (a fable with no ending, a description with thin detail, a
refutation that misstates the claim). They are **not human-scored**. Each
`expect` entry is a relation Bede's readings should respect (the complete fable
rates higher on completeness than the one with no ending), plus a few secure
expectations. `services/essay_reference.check` scores proposals against them;
`scripts/essay_reference_check.py` runs the configured model over the set (run
by hand; it makes real model calls). Human scoring of real samples has not been
done.

A model's judgment of writing is less reliable than checking a math answer,
and a parent can accept a reading without reading closely; the approval step
makes the parent the one who decides, not a guarantee that they checked.

## Phase 2 limitations

- Thresholds (two days, one essay a day, the band defaults) are product
  defaults chosen by the owner, not research values.
- The classical-educator review is pending; the map rests on publisher and
  educator sources.
- **Ratings are words everywhere a person sees them** (decision 21): the
  reading, the decision, the edit record, the export and the screen hold "not
  yet", "developing" or "secure". A word becomes a number (Not yet 2, Developing 3,
  Secure 4.5 on the existing 1-5 scale; owner refinement R2, 2026-11-29) only on
  the way into the existing composition update, and that number is never
  stored or shown. Secure is 4.5 rather than 4 because the update normalises a
  score as (score-1)/4: 4 is 0.75, below the 0.80 "secure" cutoff, so a run of
  approved Secure pieces settled at "developing". At 4.5 (0.875) the second and
  third of three Secure essays on different days read "secure", Developing
  lands as developing and Not yet as a gap
  (`test_three_secure_essays_on_three_days_read_secure_after_the_second_and_third`).
  The argument blend takes the same decimal score.
- **Days follow the household.** "Two different days" and "one essay a day"
  are calendar days in the approver's own time zone, which their browser sends
  with each decision (no household time zone is stored anywhere in Bede; the
  child's device already sends its local date with each lesson turn the same
  way). A missing or unknown zone falls back to UTC, and every decision records
  the zone it used.
- **BLOCKED, owner decision: the server-side Delete token (decision 29,
  Option A).** The server refuses Delete to anyone but a parent; the confirm
  is in the parent's screen (Delete appears only on archived essays, behind a
  confirm). The two-step token flow would have to guard Essay Studio's own
  `DELETE /essay-studio/{student}/drafts/{id}`, and phase 1's existing test
  calls that same route without a token (`routes.delete_draft` in
  `tests/test_essay_studio.py`'s parent-only routes test). A token route added
  beside it would leave the old route deleting without one, so it would not be
  server enforcement. Per decision 29c the task stopped here. What it would
  cost: that one test call gains a token argument (its assertions,
  `count == 0`, stay the same); requiring archive-before-delete instead would
  change what the test does, since it deletes a finished essay.
- **The zone comes from the approver's browser.** Days are compared as dates
  in whatever zone each decision carried, so an approver who switched their
  device between distant zones could count two essays on one real day, or one
  sitting as two days. The approver is the parent, so the effect is limited
  to their own child's record; a stored household zone would close it.
- **An invitation can name an exercise the ladder has not reached.** The
  tutor's prompt knows the student's stage, not their rung (it runs without the
  readings), so Bede may invite a grade 4 child to a description while the
  ladder still offers only the fable. The server refuses to start it, and the
  card then offers the ladder's suggested exercise instead.
- **No teacher approval.** Essay Studio has no school path: an educator token
  gets 404 everywhere in it. Approval and the readiness confirmation are the
  parent's.
- The owner's revised invitation prompt and grade 3-5 coaching opening were
  not in the brief's text; the wording in `services/ai_service.py` and
  `services/essay_studio.py` is the builder's and awaits the owner's.
