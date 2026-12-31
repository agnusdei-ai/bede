# Data Retention & Deletion

This documents what Bede actually keeps, for how long, and how to delete
it — the technical retention policy referenced throughout `CLAUDE.md` and
`docs/PARENT_SETUP.md`. It is **not legal advice or a compliance
certification** (see the COPPA note at the bottom); it's a factual
description of the code's behavior so a parent, and anyone reviewing this
deployment for a family or organization, can see exactly what's retained
and how to remove it.

**Its counterpart is `docs/RETENTION_POLICY.md`**, the written policy the
amended FTC COPPA Rule requires of us as operator of the public demo:
purpose and deletion timeframe per category, stated as a commitment. That
document is what we have promised; this one is the evidence, and the code
it cites is how either can be checked. Where the two could drift,
`homeschool-api/tests/test_coppa_compliance.py` fails rather than leaving
it to be noticed.

Two genuinely different situations are covered here — don't conflate them:

- **Your family's own self-hosted instance** (`docs/PRODUCTION_SETUP.md`)
  — you run the database yourself. There's no third party holding your
  child's data; retention here is about giving *you* a practical way to
  review and delete it, not about an operator's obligations to you.
- **The public demo** (`docs/DEMO_HOSTING.md`) — a cloud-hosted, shared
  instance visited by pseudonymous strangers. Retention here is genuinely
  about limiting how long the operator holds anyone's data.

## Your family's data (self-hosted instance)

Every table below is scoped to one student by `student_name` and is
**retained indefinitely until you delete that student** — there is no
automatic expiry, because a family may use the same student profile for
years and nothing here assumes otherwise.

| Table | What it holds |
|---|---|
| `student_configs` | The day's subject/grade/context plan, and today's plan if a parent set one (its date, order, minutes, focus lines, parent activities and the note to the child; see "Today's plan" below) |
| `voice_profiles` | The encrypted voice-biometric embedding |
| `narration_assessments` | Rubric scores from narration/discussion, with a sentence or two in Bede's words (scores only when a safety check matched earlier in that subject's conversation) |
| `learner_profiles` | Bede's synthesized learner-type read (trivium stage, processing style, etc.) |
| `learner_behavior_checks` | The minimal kinesthetic/reading-writing/visual adaptation counter (see `CLAUDE.md`'s "processing_style adaptation" note for what this is and isn't) |
| `lesson_bookmarks` | One short, internal, Bede-authored resume-point note per subject (the last lesson question Bede asked there, kept when the learner moves on, logs out or is signed out for idleness, whether or not lesson saving is on; or the parent summary's sentence, which is not written when a safety check matched in that conversation. The app's own note is not saved for faith subjects, prayer or safety exchanges, a visit where the learner said nothing, while consent is missing or collection is paused, or when the page is closed, the connection drops or the sign-in has expired) — where that subject left off, for continuity into the next session (see `CLAUDE.md`'s "Lesson continuity (bookmarks)" note). Never shown in the app; not a tracked metric |
| `mastery_profiles` | The math skill-mastery vector (IRT/CDM/KST — see `docs/diagnostic/`) |
| `diagnostic_evidence_log` | Derived probe deltas (skill_id, prior→posterior, probe_id, model_used, timestamp — never a transcript or probe text) feeding both the vector above and the end-of-session Math Skill Growth report; on by default (`DIAGNOSTIC_EVIDENCE_LOG_ENABLED`) |
| `skill_activity_log` | Encrypted events describing completed academic work, including the support needed; never child answers |
| `adaptive_instruction_traces` | Encrypted, deduplicated teaching-method recommendations and references to source work events, for parent review; not proof that the model delivered the method or caused learning |
| `educator_assessment_evidence` | Educator-entered external assessment scores and classical work observations, with provenance; scores do not feed Bede's diagnostic mastery model |
| `session_transcripts` | Saved lesson conversations (the child's words and Bede's replies), for the parent's own review. **Written only for a child whose parent turned on "Keep this child's lesson conversations"** (off by default), and **deleted 90 days after each was saved**, the one exception to "retained until you delete the student". See "Saved lesson conversations" below |
| `api_usage_events` | Per-call token counts (student-scoped rows only — see below) |
| `child_pins` | Only for a child you gave their own PIN: a one-way PBKDF2 hash and salt of that PIN (never the PIN itself), a session nonce, and the failed-attempt count and lock time. Also removed the moment you tap **Remove PIN**; withheld from the parent export as a sign-in credential (see `core/child_pin.py`) |
| `open_sessions` | One row while a child is signed in: the child's name, the tablet's own Bede id, a plain device word such as "iPad", and when the sign-in began and ends. No address, no browser details and nothing the child said. **Deleted at sign-out**, or within a day of the sign-in expiring; the sign-in's own id is withheld from the parent export (see `core/open_sessions.py`). A signed-in adult has the same row without a child's name |

**Deleting a student:** Pod Dashboard → each student's card → **Delete all
data…** → type the student's name to confirm. This calls
`DELETE /pod/configs/{student_name}`
(`homeschool-api/services/student_deletion.py`), which removes the
student's rows from **every table above in one action** — before this,
that endpoint only removed the day's config, and no page in the app ever
called it or the separate voice-deletion endpoint, so there was no
practical, in-app way to actually delete a child's data at all. This is
irreversible.

**Not touched by that deletion, on purpose:**
- `audit_logs` — a security record kept independent of any single student
  (login attempts, rate limiting, safeguarding alerts). Deleting a student
  doesn't rewrite the history of what happened on this deployment.
- `report_settings` — which parts the weekly parent report shows. No learner
  data and no student column; kept until the parent changes it. The report
  itself is put together on request and never stored.
- `parent_profile` — the adult's own optional greeting first name. It has no
  student column, so it is outside every child's export and deletion. The adult
  sets, changes or removes it from Parent Setup (or `PUT`/`DELETE
  /household/profile`); an empty value clears it.
- `parent_security_keys` / `parent_totp_config` — the *parent's* own MFA
  enrollment, unrelated to any child; manage these from the Parent Setup
  page's security section (or `DELETE /mfa/webauthn/{id}` / `DELETE
  /mfa/totp`) instead.
- `child_device_pairings` (hosted deployments only, `HOSTED_PROFILE=true`) —
  one row per tablet that has tried to sign a child in: its device id, its
  user agent, its pairing state and a SHA-256 digest of its token. It holds
  no student name and no child text, and it is device-level rather than
  student-level, so deleting a student does not remove it. A parent removes a
  tablet with `POST /auth/child-devices/{device_id}/revoke`. See
  `docs/COPPA_OPERATOR_PROFILE.md` §3.

**Backups: deleting a student does not remove them from backups taken
before the deletion.** The student's encryption key is destroyed in the live
database, but a database dump or one-click backup made earlier holds both the
rows and that key (wrapped under this installation's own secrets, which a
one-click backup also carries). Restoring it brings the child back. To finish
an erasure, destroy the older backup files, or delete the child again after any
restore (`docs/COPPA_OPERATOR_PROFILE.md`, "The property this depends on").

What destroying the key does cover: copies of that child's rows left behind
without it, such as dead rows in the live database.

Two caveats, stated plainly because they are the difference between a
promise and a guarantee:

- **Data written before 2026-08-03 is not covered.** Rows created before
  per-student keys existed are encrypted under the deployment-wide key and
  stay readable in backups taken before then. They are upgraded
  individually the next time each one is written. If you have backups older
  than that date and this matters to you, prune them.
- **The audit log is deliberately excluded** (see below), so a deletion
  does not erase the security record of what happened on this deployment.

### One thing that is never in the database at all: the writing pad

Since the drawing canvas started keeping a child's page across a switch
back to the chat, there has been a piece of a child's work that outlives
the moment it was made, so it is worth saying exactly where it lives.

The page (the strokes, the paper style, the paper color) is held in the
browser's own `sessionStorage`, on the child's own tablet, under a key
scoped to that student. Nothing is sent to the API, nothing is written to
any table above, and there is nothing here for `DELETE
/pod/configs/{student}` to remove. The browser discards it when the tab
closes or the session ends; the child can discard it sooner with **New
page**, and the app itself discards it the moment a page grows past its
2 MB ceiling (telling the child first, so they can save it to the device
if they want to keep it). It is capped at one page per session on a
device, so a family tablet used by several children never accumulates
pages behind anyone's back.

A drawing the child deliberately **sends** to Bede is a different thing
and unchanged by any of this: it travels with that message and is retained
exactly as the rest of that conversation is.

### The same is true of unsent chat text

What a child has typed or dictated into the chat box but not yet sent is kept
the same way, so a reload or a crash does not take it: in the browser's own
`sessionStorage`, in that browser tab only, under a key for that sign-in and
that learner (the sign-in is a short hash of the session, never the session
token itself). Nothing is sent to the API until the child presses send, and
nothing is written to any table. It is removed the moment the message is sent,
at sign-out (including one forced by an expired session), and when the tab
closes. A draft more than six hours old, or stamped with an impossible time, is
discarded rather than restored. Only one draft is kept in a tab at a time, and
another tab or device never sees it.

## Today's plan

A parent may set a plan for one day (docs/PARENT_SETUP.md, "Plan today"). On
the server it lives only inside that child's encrypted plan
(`student_configs`). The next one replaces it, **Use the usual plan today**
removes it, a Setup save drops it once it is older than yesterday, deleting
the child deletes it, and the parent's export includes it. One that is never
rewritten stays stored, but it is never applied after its date. Ticks and
lesson progress are not sent to the server or recorded.

On the child's device:

| What | Where | Cleared |
|---|---|---|
| The plan, including today's plan | the browser's `sessionStorage`, with the rest of the sign-in | sign-out, or closing the tab |
| The place in a today lesson (a short fingerprint of the name, subject ids and times; no chat) | same | pressing Log out, Done on the parent's summary, or closing the tab. Kept through automatic sign-outs, and ignored on another date or for another child |
| The focus clock (`bede-today-clock`) | `sessionStorage` | same as the place; ignored for another lesson |
| Ticked activities (`bede-today-ticks`: the date, fingerprints and random ids; no names or titles) | `localStorage` | ignored and overwritten on another date; clearing the browser's data |

## Saved lesson conversations (`session_transcripts`)

Off by default for every child. Nothing is written to this table unless a
parent ticks **Keep this child's lesson conversations for me to read** in
that child's Setup card (`SessionConfig.save_lesson_conversations`). Until
then the conversation exists only in the tablet's memory and in the request
to the AI provider for each turn, as before. A turn that holds an answer goes
to that same provider twice: once for a verdict on the answer
(`services/answer_judge.py`, never stored), then for the reply. The verdict
call is never retried with a backup provider.

- **What is kept:** what the child and Bede said in each lesson, one row per
  subject (saved when the child moves to the next subject, and when they
  sign out or end the session). Not the opener sentinel, system notes, or
  half-streamed replies. Credential-shaped text is redacted before saving.
- **Enforced on the server, from the saved plan.** `POST /transcripts/{student}`
  reads the parent's SAVED setting on every save, never the tablet's copy,
  and refuses with `403 lesson_saving_off` otherwise; no saved plan, or one
  that cannot be read, counts as off. The consent check runs first and is
  unchanged (`routers/transcripts.py`).
- **Encryption:** under the child's own key (`core/student_keys.py`), so
  deleting the child crypto-shreds every saved conversation in the live
  database (not in backups taken earlier, see "Backups" above). New rows are also bound to their own row (student plus the
  row's saved-at time to the microsecond), so two of one child's saved
  conversations cannot be swapped undetected. Rows saved before this change
  used the student-only binding and stay readable.
- **Who can read it:** the parent only (`require_parent` to list and read).
  A child's session may only save, and only when the saved setting is on.
- **Retention:** each saved conversation is deleted **90 days** after it
  was saved (`routers/transcripts.py`'s `RETENTION_DAYS`) by the same
  periodic purge in `main.py` that runs the demo's retention sweep.
- **Turning it off** stops new saves and deletes nothing. The parent
  deletes one conversation, or all of a child's, on the Progress page
  (`DELETE /transcripts/{student}/{id}`, `DELETE /transcripts/{student}`,
  both needing a current elevation like every other permanent deletion, and
  audited as `transcript.deleted` with a count, never the content).
  Deleting the student removes them too, and the parent export includes
  them (`services/student_export.py`).
- **The demo saves nothing.** It has no copy of the saving code.

These 90 days, the off default, and "turning it off keeps what was saved"
are defaults the owner can change.

## The public demo's data

The demo (`docs/DEMO_HOSTING.md`) is deliberately built to hold as little
as possible, and what little it holds expires automatically:

| Table | Retention | Mechanism |
|---|---|---|
| `demo_code_sessions` | ~6 hours | Cleanup on every new code generation, and by the 6-hourly background purge (`core/demo_code_session.py`'s `purge_expired_codes`), which covers every table keyed by a demo code. Once the public demo has closed, that purge removes all of them, whatever their age |
| `demo_code_unit_notes` | ~6 hours (same window as `demo_code_sessions`) | Opportunistic cleanup on every new code generation; also deleted immediately on explicit logout, same as its `demo_code_sessions` row. Holds only the optional "what are we already covering at home" note shown in the demo's More menu (see `CLAUDE.md`'s "Continuing Mastery (demo)" section) — never the conversation itself. |
| `demo_code_activity_logs` | ~6 hours (same window as `demo_code_sessions`) | Opportunistic cleanup on every new code generation; also deleted immediately on explicit logout, same as its `demo_code_sessions` row. One encrypted blob per demo code holding that session's work ledger — which skill was worked, how much help it took, and what Bede noticed about the work. Derived and structural, in the same class as `demo_code_sessions.mastery_vector_enc`: never the child's words, never a transcript. Deliberately NOT `skill_activity_logs`, which is a real family's permanent per-student record — see `CLAUDE.md`'s "The work ledger in the public demo" section. |
| `diagnostic_preview_uses` | Rolling window, per (hashed) IP | Opportunistic cleanup on each quota check (`core/diagnostic_preview_quota.py`) |
| `demo_interaction_signals` | 30 days | **Automatic** background purge, every 6 hours, for the life of the process (`main.py`'s `_periodic_data_purge`, calling `services/interaction_signals.purge_old_signals()`) |

The interaction-signals purge used to run only when a human manually
executed `scripts/export_interaction_signals.py` — it's now scheduled
automatically so the 30-day retention promise in that module's own
docstring and the demo's consent copy (`demo/src/App.tsx`) actually holds
without anyone remembering to run a script.

The demo never persists a transcript, a narration, or a learner profile at
all (`db=None` for demo-role sessions throughout the backend) — there's
nothing beyond the three tables above to delete.

## Spoken lines kept in the browser (session only)

Lines Bede has spoken are kept in the browser's memory for the session so a
repeated line plays at once (`speechCache.ts`). Nothing is written to the
device (no localStorage, sessionStorage, IndexedDB, Cache API or service
worker) and nothing is sent anywhere. They are gone when the session ends, at
sign-out or idle sleep, or when the tab closes. The server, including the
voice, keeps no audio.

## Play It Back recordings (nothing is kept)

The child's recording of a melody is sent to the family's own Bede server,
checked as audio (and virus-scanned where a scanner is set up), read in memory
to find the notes, and dropped. It is not stored, logged or sent anywhere, and
no record of the attempt is made.

## The license server's data (operator-run)

The License Server (`license-server/`, deployed per
[`LICENSE_SERVER_SETUP.md`](LICENSE_SERVER_SETUP.md)) keeps its own D1
database — the seller's commerce records. This is data the **operator**
holds, not any family: a family's instance database is untouched by it.
No card data exists in any of these tables — Stripe holds card data, by
design (see `DATA_CLASSIFICATION.md`'s license-server section).

| Table | What it holds | Retention |
|---|---|---|
| `customers` | Purchaser email | Retained while any of the customer's licenses is active; purged 30 days after the last one leaves `active` |
| `licenses` | The purchase record and the signed key string, stored for re-delivery | Retained while the license is active; purged 30 days after it leaves `active` — by revocation, or by a trial's signed expiry passing |
| `activations` | `install_id` + first-seen/heartbeat timestamps | Retained while the license is active; purged with the license |
| `webhook_events` | Payment-provider event IDs and types | The idempotency ledger that keeps a retried webhook from double-issuing; purged on the same clock as the license it belongs to |

**The rule: retain while active, purge 30 days after revocation — a
proposed default (2026-10-09), owned by Kristian to confirm or amend on
review** (flagged for that confirmation in the PR that added this
section). The number is a genuine trade, which is why it is a named
decision and not a constant that drifted into place: the 30 days is
support headroom — a customer whose license was revoked can still ask
for their key or a correction within the window, and a comp is a row
edit rather than a fresh sale — set against data minimization, since
every day of retention is a day the operator holds a past customer's
email and purchase record for no active purpose. Once purged, the row is
gone for good: the license key is unrecoverable, and a re-subscribing
customer is issued a fresh license rather than having their old one
resurrected.

An expired trial never extends by any server path — its row simply runs
out the same 30-day clock from expiry. How the purge executes is the
Worker's own housekeeping (`license-server/`); what this section rules is
how long each category is kept.

## Application logs and the audit log (operator settings)

The retention rules for logs and the audit trail are in
[RETENTION_POLICY.md](RETENTION_POLICY.md), "Application logs and the audit
log". The technical behaviour an operator needs is:

- **Audit rows** (`audit_log`) are purged by `core/audit.py`'s
  `purge_audit_log()`, run from the periodic purge task in `main.py` every six
  hours. Rows older than `AUDIT_RETENTION_DAYS` (default 365, a placeholder
  pending an owner decision) are deleted. Rows older than
  `AUDIT_IP_TRUNCATE_DAYS` (default 30) keep their event, but their stored IP
  becomes a keyed pseudonym and their user-agent is cleared. The IP sits inside
  the encrypted payload, so the change decrypts, minimises and re-encrypts the
  row. Re-running it is harmless. Protected safety entries are neither deleted
  nor rewritten, and have no end date yet; see "Protected safety entries" there.
- **Application logs** are not written to the database. They go to standard
  output, and retention is whatever the container runtime keeps. Set
  `max-size` and `max-file` on the Docker log driver; see the policy for the
  recommended default.
- A learner in a log line is a keyed reference (`learner:…`), not a name, and
  child-facing paths log exception types and locations, not messages. See
  `core/log_redaction.py` and `tests/test_log_redaction.py`.

## Free recording links (nothing is kept)

Art & Music's "Listen to a free recording" link (`GET /tutor/composer-recording`)
stores nothing: the route takes a grade and term, reads no learner record,
writes no row, no ledger entry and no log line about a click, and the link is
opened by the browser in a new tab. What the host of a recording sees when a
family follows it is the host's own matter, as with any link; Bede sends nothing.
An installation that keeps everything on this computer shows no link.

## Not a compliance certification

This describes what the code does. Whether that satisfies COPPA, GDPR, or
any other regulation for your specific use of this deployment is a legal
question, not a code question — this document (and the tools it
describes) are meant to make an honest, informed legal review *possible*,
not to substitute for one. If you operate this for other families (a
co-op/parish `coop`-tier license, say), get your own legal review before
relying on anything here as a compliance statement.


## Adaptive teaching recommendations (`adaptive_instruction_traces`)

When the mathematical tutoring controller selects a recommendation from the
existing work ledger, Bede can store one encrypted, student-scoped record
describing the policy version, skill, teaching method, source work event IDs,
and whether a parent directed the lesson. Identical recommendations from the
same work evidence are deduplicated. No child words, model prompt text, or
student grading claims are stored.

The parent-only `GET /diagnostic/{student_name}/adaptive-learning` endpoint
displays recommendations and any subsequently recorded completed work in the
same skill. It must never state that a recommendation was definitely used by
the model or that it caused later improvement. Later work may be absent
from the bounded view; this is not a failed learning event.

The records are retained in the family's self-hosted database until the
student is deleted, like the work ledger. `delete_all_student_data()`
removes them with the same transaction and per-student cryptographic
key destruction; the public demo never creates this table's records.

## Essay Studio drafts (`essay_drafts`)

One row per essay a student writes in Essay Studio (docs/ESSAY_STUDIO.md): the
task, their model note, position, opposing view, plan, draft, reflection, typed
and pasted character counts, and Bede's latest coaching note and question, all
in `detail_enc` under the student's own key, bound to the row's id. Status,
version and timestamps are plain columns. Kept until a parent deletes the essay
on the Progress page or the student is deleted (which crypto-shreds it), and
included in the parent's export. With `ESSAY_STUDIO_SAVE_DRAFTS=false` nothing is
written here: a draft lives only in the server's memory for the sign-in that
wrote it, at most 6 hours. When the student asks for coaching, the draft is sent
to the lesson's own AI provider, with credential-shaped text redacted.

## Essay Studio readings and settings (`essay_proposals`, `essay_support_settings`)

When a student finishes an Essay Studio piece, Bede proposes a reading for the
parent: the piece's parts, each with a short phrase of the student's own words
and an observation, a rating in words (not yet, developing, secure) per writing domain, whether it looks secure,
and a support level. It is stored pending in `essay_proposals` under the
student's own key, bound to the row, with the parent's later decision (who,
when, each edit, whether mastery was updated). Nothing reaches the student's
mastery record until the parent accepts or edits it; accepted domain ratings
go to the composition row and argument ratings to a separate `argument` row of
`mastery_profiles`, never any writing. `essay_support_settings` holds a
parent's override of the support level and ladder rung. Both are deleted with
the essay (readings) or the student, are in the parent's export, and are not
written at all with `ESSAY_STUDIO_SAVE_DRAFTS=false`. Archived essays stay in
`essay_drafts` under the same rules as any other draft.

## The formation record (`formation_records`)

One row per student, per local day, per formation subject held that day
(Morning Time, Scripture & Bible Study, Saints & Catechism, Latin, Greek),
plus a row for any other subject whose lesson carried the day's opening or
closing prayer. `items_enc` holds only the kind and title of the fixed
catalog items that were in that lesson's prompt (the day's prayer, the week's
prayer and poem, the week's Latin or Greek term, St. Thomas Aquinas in his
feast week), encrypted under the student's own key and bound to the row. It
is written from the prompt the server built, never from the model's reply,
and holds nothing about the child: no taking part, no response, no time, no
count of turns. The public demo writes none. Shown to the parent on Progress
(`GET /diagnostic/{student}/formation`), included in the export, deleted with
the student. See `services/formation_record.py`.

## The work ledger (`skill_activity_log`)

One row per completed learning activity — what a student actually finished,
in which skill, on which date, and how much help it took. Holds no
transcript, no child's words, and no task prose: `detail_enc` is
`encrypt_json({skill_id, label, assistance, subject_area})`, the same
derived-not-raw privacy class as narration assessments and the diagnostic
evidence log.

K-2 map practice (`docs/MAP_PRACTICE.md`) writes here too, under subject
area `map_skills`, and stores nothing else: no new table, no map, no answer
text, and no place.

Shakespeare recitation in Art & Music (`routers/recitation.py`) writes one row
per "from memory" attempt, under subject area `shakespeare_recitation`, holding
which passage and how many of its words were said back (`words_recalled`,
`words_total`). The text the child typed is checked in memory and never stored
or logged. The "say it together" step records nothing, at most five attempts a
passage are recorded per sign-in, and an attempt with no words recalled records
nothing.

Orator's Studio (`routers/orators_studio.py`) writes one row per finished
rehearsal of a passage, under subject area `orators_studio` with
`source="recitation_rehearsal"`, holding which passage and that it was
rehearsed. No count, no score, no time, and no recording: the words a child
says or types for "Check my words" are compared in memory and never stored or
logged. Prayers, Scripture, devotional poems and a parent's passage marked as
a prayer or Scripture write nothing at all. At most five rehearsals a passage
are recorded per sign-in. The passages a parent pastes for this studio are part
of the student's saved plan (`StudentConfig`, encrypted with the student's own
key) and go with it on deletion.

Deliberately *not* a psychometric record. The mastery tables hold an
inference about the child; this holds an observation of an event. It is
parent-facing only, is never shown to a child, and is removed in full by
the cascading student deletion (`services/student_deletion.py`) like every
other per-student table.

## What a child prays about

Conversations in Morning Time, Scripture & Bible Study and Saints & Catechism
are not saved, not included in the parent summary or its email, and not kept as
resume notes or observations. The summary only says the subject was covered.

In other subjects there is no private mode. An exchange that names prayer is
left out, but one that does not name it is kept like the rest of the lesson.

Two limits. The audit log still records that a safety concern came up, whatever
the subject, without the child's words.
Records saved before this change are still there: a parent can delete saved
conversations on the Progress screen.

