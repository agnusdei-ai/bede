# Recovery logging

**Status: this is a design. None of it is implemented.** Where a section says a piece already exists, it names the file. Everything else is proposed. The design builds on Bede's existing ledgers and audit log, and it does not add a second logging system beside them.

## What this is for

When something goes wrong, Bede often tries again on its own. Today it usually doesn't write down that it tried, whether the retry worked, or that it gave up. That makes "nothing went wrong" look exactly like "we can't see".

A recovery record fixes this. It's one small entry with a fixed shape, written when Bede notices a failure, retries, recovers, gives up, or stops to wait for a person. It records how things turned out, not every request. It never holds anything about who a family is or what a child said.

## 1. The recovery record

### Fields

| Field | Type | Meaning |
|---|---|---|
| `schema_version` | integer | Starts at `1`. It goes up whenever a field is added or a field's meaning changes. A reader refuses a version it doesn't know. |
| `event_name` | string, closed list | `<area>.<operation>.<stage>`, for example `licensing.delivery.attempt`. Only names in the registry below are allowed. |
| `occurred_at` | ISO 8601 UTC instant | When this step happened. |
| `environment` | closed list | `production`, `staging` or `development`. |
| `deployment_profile` | closed list, household services only | `product`, `public_demo` or `school_pilot`, from `Settings.deployment_profile`. Null on the license server. |
| `service` | closed list | `license-server`, `api`, `tutor-app`, `demo-app`, `installer-mac`, `installer-windows`, `watchdog`. |
| `release_id` | 7 to 40 hex characters, or the literal `unknown` | The git SHA of the build that wrote the record. It is never left out. No build carries a SHA today (section 7, step 0), so until that lands every record says `unknown`. |
| `operation_id` | opaque string | Ties together every step of one piece of work (section 4). |
| `attempt` | integer ≥ 0 | Which try this is, counted per `event_name` within one `operation_id`. `0` is allowed only for a `detect` record. |
| `outcome` | closed list | `retry_pending`, `recovered`, `exhausted`, `unavailable`, `needs_approval`. |
| `error_code` | closed list for each area, or null | Why it failed (vocabularies below). Null when `outcome` is `recovered`. |
| `duration_ms` | integer or null | How long this attempt took. |
| `next_attempt_at` | ISO 8601 UTC or null | When the next try is due. Set only when `outcome` is `retry_pending`. |
| `ref` | 8 base32 characters | The reference a parent or the operator quotes ("reference R-7K2QMB4D"), worked out from `operation_id` (section 4). Knowing it grants no access. |

What each outcome means:

- `retry_pending`: it failed, and another try is due at `next_attempt_at`.
- `recovered`: an earlier try failed, and this one worked, **and the result was checked**. For example, Resend returned a message id, or the licence row now exists. A call that simply returned is not enough to write `recovered`.
- `exhausted`: it failed and there are no tries left. This raises an alert (section 5).
- `unavailable`: Bede couldn't tell. The check didn't run, or couldn't reach the thing it checks. This is deliberately not "all clear".
- `needs_approval`: the next step is on the approval list in section 3, so Bede stops and waits for a person.

A first try that works writes nothing. A loop that runs fine updates its status row (section 3) and writes no record. `ok` is a status-row value only, never a record outcome. Because of this, a busy loop can't flood either store.

### Stages and which outcomes they allow

The stage part of `event_name` says **what kind of step** this was. It never repeats the outcome. Each stage allows only the outcomes listed for it, and this is checked when a record is written and again by a source scan.

| Stage | Allowed outcomes |
|---|---|
| `detect` | `retry_pending`, `exhausted`, `needs_approval`, `unavailable` |
| `attempt` | `retry_pending`, `recovered`, `exhausted` |
| `run` (a reconcile or sweep pass) | `recovered`, `unavailable`, `needs_approval`, `exhausted` |
| `fallback` (switched to another route) | `retry_pending`, `recovered`, `exhausted` |
| `send` (an alert or notice) | `retry_pending`, `recovered`, `exhausted` |
| `restart`, `reload` | `retry_pending`, `recovered`, `exhausted` |
| `stopped` | `exhausted` |

### Event name registry (first version)

Each runtime keeps this list in one module, and a test checks every name written against it.

```
licensing.delivery.{detect,attempt}
licensing.issuance.{detect,attempt}
licensing.reconcile.run
licensing.reminder.{attempt}
licensing.cancellation.{attempt}
api.tutor_turn.{detect,attempt}
api.provider_failover.{fallback}
api.model_readiness.{detect,attempt}
api.background_job.{stopped}
api.safeguarding_alert.{send}
api.anomaly_alert.{send}
api.transcription.{detect,fallback}
api.license_heartbeat.{attempt}
app.tutor_stream.{attempt}
app.voice_turn.{fallback}
app.stale_build.{reload}
installer.setup.{detect,restart}
watchdog.api.{restart,stopped}
```

### Error codes (closed, one list per area)

- **licensing:** `email_provider_refused`, `email_provider_unreachable`, `email_provider_timeout`, `db_write_failed`, `db_read_failed`, `stripe_read_failed`, `stripe_write_failed`, `price_unmapped`, `issuance_threw`, `claim_conflict`, `reconcile_source_unreachable`, `revoked_row_exists`, `trial_expired_unreminded`.
- **api:** `stream_stall`, `stream_exception`, `moderation_unavailable`, `local_model_not_configured`, `transcription_failed`, `transcription_timeout`, `session_unknown`, `job_stopped`, `email_send_failed`, `no_route`, `not_configured`, `audit_write_failed`, `heartbeat_unreachable`, `heartbeat_grace_reached`, `activation_cap_reached`, plus one `provider_<code>` for every code `services/adapters/provider_errors.py` returns (`no_credit`, `model_not_on_plan`, `rate_limited`, `bad_key`, `needs_workspace`, `unreachable`, `refused`, `unknown`). The provider codes are built from that module's own list rather than typed out again, and a parity test fails if `classify()` returns a code with no matching recovery code.
- **app:** `network`, `stall`, `truncated`, `offline`, `chunk_load`.
- **installer and watchdog:** `docker_not_installed`, `docker_not_started`, `docker_other_engine`, `ca_export_timeout`, `health_timeout`, `api_unhealthy`, `model_not_ready`, `never_answered`, `probe_failed`.

A new kind of failure gets a new code in the list. It never goes into a free-text field.

### What is never in a record

This exclusion list applies to every record field, every alert and the support bundle:

- names (a child's, a parent's or a teacher's), `student_name`, preferred names, display names
- email addresses, masked or not (the masked form belongs in the billing ledger, not here)
- full IP addresses and user agents
- learner messages, prompts, Bede's replies, transcripts, safeguarding excerpts
- audio, images, drawings, documents and file names
- passwords, PINs, MFA codes, recovery codes, tokens, JWTs, licence keys, install ids
- payment details, card data and Stripe customer ids
- request or response bodies, query strings, full URLs and any sensitive URL parameter
- exception messages and tracebacks. Only the `error_code` goes in the record. `core/log_redaction.py`'s `exc_summary` is the most a process log may carry, and it never goes in the record.
- provider error text (`last_error`-style text)
- household, learner, campus, licence, subscription and Stripe event ids
- any value a client sent that the server hasn't checked. A client's `turn_id` is one example (section 4).

The id rule needs a word of explanation. The Worker's ledgers already hold `license_id` and the Stripe event id, so a record links to them through `operation_id` rather than copying them in (section 4). The record is the half that's safe to show, alert on and bundle. The ledger is the half that stays where it is.

If a metric is ever built from these records, its labels come only from `event_name`, `outcome`, `error_code`, `environment`, `deployment_profile`, `service` and `release_id`, never from an id.

A record is kept under 400 bytes. The household writes it into the audit log's `detail` field, which `core/audit.py` cuts at 500 characters, and a record cut short would be invalid JSON. A test checks the largest record each runtime can build.

### Three real cases

The ids below are random base32 written by hand for illustration. A real `operation_id` is never a ULID or any other format that starts with a timestamp.

**A. A licence key email fails twice, then goes through.** (Worker. `license_deliveries` already exists in migration 0007, and `delivery.ts` already retries 6 times over 5m, 15m, 1h, 6h and 1d.)

```json
{"schema_version":1,"event_name":"licensing.delivery.attempt","occurred_at":"2026-12-19T15:00:04Z",
 "environment":"production","deployment_profile":null,"service":"license-server","release_id":"3f9c2ab",
 "operation_id":"op_q7xmd4tr2kwz6hvn3pbe5ajc","attempt":1,"outcome":"retry_pending",
 "error_code":"email_provider_unreachable","duration_ms":2310,
 "next_attempt_at":"2026-12-19T15:05:04Z","ref":"7K2QMB4D"}
{"...":"same ids","attempt":2,"outcome":"retry_pending","error_code":"email_provider_timeout",
 "duration_ms":10000,"next_attempt_at":"2026-12-19T15:20:09Z"}
{"...":"same ids","attempt":3,"outcome":"recovered","error_code":null,"duration_ms":840,"next_attempt_at":null}
```

The third record says `recovered` only once Resend has returned a `provider_message_id` and the delivery row reads `sent`. The message id stays in `license_deliveries`, not in the record. If the sixth try had failed, the last record would have `outcome: exhausted` and no `next_attempt_at`, the delivery row would move to its own `exhausted` status, and the operator would get an alert.

**B. A paid Stripe event whose issuance throws, then reconciliation recovers it.**

```json
{"event_name":"licensing.issuance.detect","attempt":0,"outcome":"retry_pending",
 "error_code":"issuance_threw","operation_id":"op_h3nw8cfk5tqy2mzr6vd4xbsg",
 "next_attempt_at":"2026-12-19T15:15:00Z","...":"..."}
{"event_name":"licensing.reconcile.run","attempt":1,"outcome":"recovered",
 "operation_id":"op_h3nw8cfk5tqy2mzr6vd4xbsg","error_code":null,"duration_ms":1290}
{"event_name":"licensing.delivery.attempt","operation_id":"op_h3nw8cfk5tqy2mzr6vd4xbsg",
 "attempt":1,"outcome":"recovered","error_code":null}
```

Today the webhook claim in `webhook_events` is committed before the work. If something throws after the claim, Stripe's retry becomes a no-op and the event is lost. The licensing PR's fulfilment ledger stores the `operation_id` beside the Stripe event id. Reconciliation finds an event that was claimed but has no licence, issues exactly what was paid for, and writes `recovered` only once the licence row exists. It reuses the same `operation_id`, so payment, licence and delivery read as one story. The `attempt` count starts again for each `event_name`, so the reconcile run is attempt 1 of `licensing.reconcile.run`.

Reconciliation issues **only when no licence row exists** for that payment or customer. If a row exists with status `revoked`, whether revoked by an operator, by the end of dunning or by a cancellation, the run writes `outcome: needs_approval`, `error_code: revoked_row_exists`, and neither issues nor extends anything. Without this rule, reconciliation would quietly undo an admin revocation, which is on the approval list.

If Stripe can't be read, the run writes `licensing.reconcile.run` with `outcome: unavailable` and `error_code: reconcile_source_unreachable`, never "all clear".

**C. A lesson turn whose stream drops and is retried** (`services/turn_replay.py`).

```json
{"event_name":"app.tutor_stream.attempt","service":"tutor-app","operation_id":"t_9b1e44c0d2a7f513",
 "attempt":1,"outcome":"retry_pending","error_code":"network","next_attempt_at":"...","...":"..."}
{"event_name":"app.tutor_stream.attempt","operation_id":"t_9b1e44c0d2a7f513","attempt":2,"outcome":"recovered"}
{"event_name":"api.tutor_turn.attempt","service":"api","operation_id":"t_5fe02c9a7b31d864",
 "attempt":1,"outcome":"recovered","error_code":null}
```

The app already makes a `turn_id` for each turn (`newTurnId()` in `homeschool-tutor/src/services/api.ts`, which produces `turn-` followed by 32 hex characters) and sends it with every retry. The server accepts any string that matches `^[A-Za-z0-9_-]+$` up to 64 characters, so it can't trust the value to be random. A modified client could send a child's name. For that reason:

- **On the server**, the record's `operation_id` is a keyed HMAC of the `turn_id` (key `SECRET_KEY`, with its own domain label), shortened and prefixed `t_`. The client's string is never copied into a record, an audit row, a bundle or an email. If `turn_id` is null (an older client or the demo), the server makes a fresh random id for that request, and that turn can't be joined to its retries.
- **In the app**, the record holds the app's own `turn_id` only in that tab's debugBus. It never leaves the tab except inside a support bundle the parent has reviewed, and the bundle replaces it with the server's derived form.

The server can't count client attempts, because it never sees a connection that dropped before reaching it. So "attempt 2" is the app's number. The server writes `api.tutor_turn.attempt` with `outcome: recovered` when it sees a `turn_id` it has seen before and that request streams to `done`. It records nothing about the child's words. The evidence gate already makes sure the child's work is saved once. If all six of the app's attempts fail, the app writes `outcome: exhausted` in its own debugBus. The server writes only the `AI_BACKEND_FAILURE` row it writes today, now with the derived `operation_id` in its detail.

## 2. Where records live

| Runtime | Where | Leaves the machine? |
|---|---|---|
| Licensing Worker | A new append-only D1 table, `recovery_events`, holding the fields above, plus one `recovery_loop_status` row for each cron. The other ledgers keep their own jobs: `billing_events` records state changes, `license_deliveries` holds the current delivery state, the fulfilment ledger maps provider ids to `operation_id`s, and `recovery_events` holds only the attempt history that `license_deliveries` overwrites. | It stays in the operator's Cloudflare account. |
| Household API | Two places. (1) The durable trail: the existing encrypted audit log (`core/audit.py`), as one new event, `AuditEvent.RECOVERY`, with the record as `detail`, `student` and `role` not passed, and `ip` passed as `"unknown"` (which also keeps it out of the per-IP anomaly rules). (2) A small new table, `recovery_status`, created by the migrator. It holds each loop's status row and every open `exhausted` or `needs_approval` item, with only the record's fields. It is needed because the audit log keeps the event name inside the encrypted blob, has no index, and is read newest-first 200 rows at a time. On a busy household those 200 rows can all be lesson turns, so "recent problems" can't be built from the audit log. | It leaves only as an alert email to the parent's own address, sent through Resend, when the parent has set up email. Nothing else leaves. |
| Apps | debugBus (`hooks/debugBus.ts`), as structured entries that carry a `record` property next to the existing free-text line. | No. It stays in memory until a parent includes it in a support bundle. |
| Installers | The existing Mac support log (`bede-support/setup-*.log`) gains `operation_id`, `attempts` and `outcome` lines. Windows gets the same file for the first time. | No, unless the operator chooses to share it. |
| Watchdog | Stdout, as one JSON line in the same record shape. When the API comes back it writes `watchdog.api.restart` with `outcome: recovered` itself. | No. |

**Self-hosted households send nothing out.** There is no central collection, no ping and no telemetry. No new outbound host is added, so the offline boundary's allowlist (`core/offline_boundary.py`) stays as it is. If email isn't set up, or the install runs under `BEDE_OFFLINE_INSTALLATION`, every household alert appears only in "recent problems". `api.license_heartbeat` records exist only where the parent opted in by setting `LICENSE_SERVER_URL`. The heartbeat's request body stays exactly `{license_key, install_id}` and never carries an `operation_id`. The Worker joins activation to the rest of an operation on its own side, through `license_id`.

A household gets two things instead:

- **"Recent problems"**: a parent-only view in Parent Setup. It reads `recovery_status`, not the audit log. It shows each loop's last-checked time, any open `exhausted` or `needs_approval` items, and the reference to quote, all in plain words, for example: "Bede couldn't send a lesson email on 18 December. Reference R-4M8CQ2ZA. Check the email setting." **Safety alert failures are routed the way the alert itself is** (`services/safeguarding_alerts.py`'s routing). In a family's session they appear in this view. In school mode they never appear in Parent Setup and never go to `PARENT_EMAIL`. They go to the school's safeguarding address, or to nobody if that address is unset. The view never shows which learner was involved.
- **A support bundle**: the parent presses "Prepare a support file", and Bede builds a file. It holds structured records from the last 30 days, the API's `/health` output and the release id. If the parent's browser is the one asking, it also holds that tab's **structured `record` entries only**. It never includes the free-text debugBus lines, which can carry raw error messages. Times on lesson-path records (`app.*`, `api.tutor_turn`, `api.transcription`) are rounded down to the day, so the file is not a timeline of when a child had lessons. The preview says this. The parent sees every line before saving. Nothing is sent: the parent decides whether to email it. Tests run the bundle builder over a planted name, email, key and message, including a name and message planted inside an `Error`'s message, and fail if any of them comes out.

## 3. The lifecycle

1. **Detect.** Bede notices a failure and writes a `detect` record (or the first `attempt` record).
2. **Record the attempt.** Each try writes one record with its `attempt` number, `outcome` and `error_code`.
3. **Retry with backoff, up to a limit.** Each loop declares its limit in code, next to its schedule. These existing limits are kept: delivery, 6 tries over 5m, 15m, 1h, 6h and 1d (`delivery.ts`); tutor stream, 6 tries over about 25 s (`api.ts`); model readiness, 5 to 30 s (`model_readiness.py`); watchdog, 2 restarts in 15 minutes (`api_watchdog.py`). Trial reminders and the licence heartbeat are already bounded by time but have no `exhausted` point. Trial reminders run out when the trial's signed expiry passes (`trial_expired_unreminded`). The heartbeat runs out when `SERVER_GRACE_DAYS` (30) is reached (`heartbeat_grace_reached`).
4. **Recovered.** Write `recovered` only after checking that the result really took effect.
5. **Exhausted.** Write `exhausted`, raise the alert (section 5) and stop. Never loop forever.
6. **Needs approval.** If the next step is on the list below, write `needs_approval` and wait for a person.

**Safeguarding alerts get a short retry, held in memory only.** The alert email contains the child's name and the excerpt that triggered it, and that payload must never be stored. A failed safety email is retried at most twice, within a few minutes, from the same in-memory task, using what `deliver()` already holds. The name and excerpt are never written to any table, record, audit detail or bundle. If the retries fail, Bede writes `api.safeguarding_alert.send` with `outcome: exhausted` and no content, forgets the payload, and shows the open item in the place this design routes it. A restart in the middle loses the retry. That is accepted, and the open item still shows. A test plants a name and an excerpt, forces the send to fail, and scans the database, the records and the logs afterwards.

**Bede may do these on its own:**

- retry a send, a provider call, a stream or a transcription
- fail over to another configured provider
- reconcile a paid event that has **no licence row at all**, by issuing exactly what was paid for
- resend a key that was never delivered
- restart the API within the watchdog's limit
- reload a stale page once
- revoke a paid licence **when the customer cancelled, or when dunning ended under the stated policy**. Both of these are automatic today in `webhooks.ts`, and they stay automatic and recorded.

**These always need explicit approval**, from the owner for the Worker and from the parent for a household:

- a refund outside policy
- changing a customer's contact details
- removing an admin revocation: un-revoking a licence, re-enabling an educator or a device, or reissuing against a revoked row
- any change to safeguarding policy
- resuming after a safeguarding pause
- anything destructive: deleting records, revoking a paid licence on the operator's or a recovery loop's own initiative, destroying keys, restoring over current data

**Telling "no failures" from "no visibility".** Every recovery loop keeps one status row: loop name, `last_checked_at` and `last_outcome`, where `last_outcome` is `ok`, `unavailable`, `exhausted` or `needs_approval`. On the Worker this is in `recovery_loop_status`. On a household it's in `recovery_status`. The loop updates the row every time it runs, failure or not, and writes no record when all is well. "Recent problems" and the operator API show one of five states:

- "Checked 4 minutes ago, nothing wrong": a recent `last_checked_at` and `ok`.
- "Checked, problem open": `exhausted` or `needs_approval`.
- "Not checked since 3 days ago": `last_checked_at` older than twice the loop's interval. This is shown as a problem in its own right.
- "Couldn't check": `unavailable`.
- "Never checked": no row at all. This is never read as fine.

These loops keep a status row: the delivery retry cron, the reconciliation cron, the trial reminder cron, the data purge, the licence refresh, the licence heartbeat, model readiness, and the audit writer itself. The audit writer keeps an in-memory count of failed audit writes and writes it to its row as soon as a write works again.

A loop can't report that it has stopped. If the Worker's cron triggers stop firing, or the household API is down, no code that is still running can notice. Two outside checks close that gap:

- **Worker:** a scheduled GitHub Actions job, in the same pattern as `site-headers-live.yml`, reads the loop status from `/v1/health` and alerts the operator when a row is stale or the Worker doesn't answer.
- **Household:** a down API is the watchdog's to catch (`scripts/api_watchdog.py`). The watchdog can't send email, because the API it would send through is the thing that's down. When the API comes back, "recent problems" shows "not checked since…" for every loop that missed its runs.

## 4. Operation ids

- **Made at random.** An id is 16 random bytes (Workers `crypto.getRandomValues`, Python `secrets.token_bytes`), base32 encoded, with a short prefix for the area: `op_` for licensing, `t_` for a tutor turn, `v_` for a voice turn, `inst_` for an installer run. It is never built from an email, a name, a key, a licence id, a Stripe id or a timestamp, so it can't be reversed or guessed. The one value derived from client input, the server's tutor-turn id, is a keyed HMAC (section 1, case C).
- **Carried across async steps.** On the Worker, each hand-off passes the id along: webhook, then the fulfilment ledger, then `license_deliveries`, then the delivery job. When a third party will call back, Bede stores its `operation_id` next to the provider's id the moment it first sees that id. For example, the fulfilment ledger row maps a Stripe event id to an `operation_id`. When the callback arrives, Bede looks up its own id from the provider's id. It never sends its id to the provider, and never puts it in a URL. Activation is joined on the Worker's side through `license_id`. The household never sends an `operation_id`.
- **Support references.** The `ref` a parent or customer quotes is the first 8 base32 characters of a keyed hash of `operation_id`. The key is `SECRET_KEY` on a household and a separate Worker secret on the license server. Eight characters can still collide over a long period, so a support search may return more than one row, and staff confirm the right one by time.
- **An id grants nothing.** Knowing an `operation_id` or a `ref` never lets anyone see, change, resend or cancel anything. Every route still checks its own authentication, and no route takes an operation id as its only input. A test calls each route that accepts one, without credentials, and expects the usual refusal.

## 5. Alerts

**Rules use absolute counts in a time window, never percentages.** These are starting values:

| Runtime | Rule | Goes to |
|---|---|---|
| Worker | any delivery `exhausted` (1 in 1 hour) | Operator |
| Worker | any issuance or reconcile `exhausted` or `needs_approval` (1) | Operator |
| Worker | reconcile `unavailable` 2 runs in a row | Operator |
| Worker | any loop status row older than twice its interval, or `/v1/health` not answering (the outside check) | Operator |
| Household API | any `api.safeguarding_alert.send` `exhausted` (1) | Never email, since email is what failed. In a family's session, "recent problems" plus a banner in Parent Setup that stays until dismissed. In school mode, only the school's safeguarding route, or nobody if it's unset. |
| Household API | `api.background_job.stopped` (1) | `PARENT_EMAIL` |
| Household API | `AI_BACKEND_FAILURE` 3 in 10 minutes, counted across all devices (the existing pooled rule in `core/audit.py`, now carrying `operation_id`s) | `PARENT_EMAIL` |
| Household API | transcription `exhausted` 3 in 10 minutes, counted across all devices | `PARENT_EMAIL` |
| Household API | licence heartbeat `exhausted`, and a warning at 7 days before the 30-day grace ends (only where `LICENSE_SERVER_URL` is set) | `PARENT_EMAIL` |
| Household API | `api.anomaly_alert.send` `exhausted` (the alert email itself failed) | "Recent problems" only |

There's no rule on the server's own tutor-turn exhaustion, because the server can't see the client give up. The pooled `AI_BACKEND_FAILURE` rule covers a broken backend.

**Who receives an alert.** The operator gets alerts about the Worker only. A household install alerts its own `PARENT_EMAIL`, and **never** the operator. Bede does not report a family's problems to the company that sells it. A household with no email set up gets every alert in "recent problems" only.

**What an alert may contain:** the count, the time window, the `event_name`s, the `error_code`s, the `ref`s, the release id, and one next step in plain words, for example "Check that Bede's email setting is filled in, then press Try again in Parent Setup." Nothing on the exclusion list.

**Cooldowns.** One alert per rule per 30 minutes, as the existing anomaly watch does. **But the cooldown starts only once the alert has actually been sent.** Today `core/audit.py`'s `_check_anomaly` sets the cooldown when the threshold is crossed, before anything is sent. `_fire_anomaly_alert` then writes `ANOMALY_ALERT` with `success=True` before sending, and ignores what `send_email` returns. Under this design:

- `ANOMALY_ALERT` is written after the send, with `success` set to the real result.
- A failed send is retried in memory, at most 3 tries over about 10 minutes, as a tracked task through `run_in_background`, and each try is recorded as `api.anomaly_alert.send`.
- The cooldown starts only after a send that worked. A restart drops a pending retry, and the open item stays visible in "recent problems".
- A cooldown never swallows an `exhausted` or `needs_approval` alert. The first one in a window is always sent.

**Back to normal.** When a condition that raised an alert clears, for example the model is back or deliveries are flowing again, one short message goes to the same person. This closes the alert, so "still broken" and "fixed but nobody said so" are easy to tell apart.

## 6. Retention

This follows the conventions in `docs/DATA_RETENTION.md` and `docs/RETENTION_POLICY.md`. Each record type gets a row in both documents in the same change that builds it.

| Record | Kept for | Why |
|---|---|---|
| Worker `recovery_events` | To be decided (see open decisions). The suggestion is 400 days, removed by a named daily purge cron that the same change builds. | A SOC 2 Type 2 period plus a margin (`docs/SOC2_PAYMENTS.md`). |
| Worker `recovery_loop_status` | Current row only | It is a status, not a history. |
| Household `AuditEvent.RECOVERY` rows | The audit log's existing 365 days (`audit_retention_days`) | One rule for one table. They hold no IP and no name, so the 30-day pseudonymising step has nothing to change. The audit log is kept after a student is deleted, which is acceptable only because these rows carry no student. A test checks that `record_recovery()` never passes `student` or `role`. |
| Household `recovery_status` | Status rows: current only. Open items: until closed, then 30 days. | It feeds the view, not the history. |
| App debugBus records | The tab's lifetime (memory, 100 entries) | Unchanged. |
| Support bundle | Not kept by Bede once the file is saved | The parent owns the file. |
| Installer support log | Newest 20 kept, until the operator deletes them | Today there is no limit. |

`docs/DATA_RETENTION.md`'s license-server table lists only `customers`, `licenses`, `activations` and `webhook_events`. It says nothing about `license_deliveries`, `billing_events`, `cancellation_requests`, `cancel_tokens` or `trial_reminders`, and no purge code exists in `license-server/src` for any table. The only delete there releases a trial-reminder claim. The same work adds the missing rows and a guard that every license-server table has a row in that document.

## 7. Adoption plan

Each step is its own bounded change, and its evidence is stated as PASS, FAIL or NOT RUN.

**Step 0: release ids.** No build carries a SHA today. Pass one at build time: a wrangler `--var` at deploy, a Docker build `ARG`, and a Vite `define`. Until this lands, records say `release_id: "unknown"`, which the field allows. Evidence: a test that each runtime reads the value from its build and falls back to `unknown`.

**Step 1: the licensing PR now being built (migration 0008), left to land as scoped.**

What it already does:

- puts an opaque `operation_id` on the fulfilment ledger, on billing-ledger rows and on delivery rows (section 4)
- has reconciliation record "reconciliation unavailable" rather than "all clear" (`outcome: unavailable`)
- sends operator alerts carrying only counts and opaque ids (section 5)

What it should also do before it merges, because these are small and touch the code it already changes:

- reconciliation refuses to issue against an existing revoked row and records `needs_approval` instead
- the `operation_id` is random and never built from an email, a key or an id

**Step 1b: follow-up migration 0009.**

- `recovery_events` (append-only) and `recovery_loop_status`, with `schema_version`, `environment` and `release_id`
- a delivery `exhausted` status of its own, replacing "attempts ≥ 6 and no next attempt"
- a status row for each cron (delivery, reconcile, reminders), shown on the operator API and `/v1/health`, plus the outside GitHub Actions check
- `last_error` holding an error code, never provider text
- the webhook claim recording its outcome, so "claimed" and "done" can be told apart
- `billing_events` rows for the actions it already declares but nothing writes: `license_issued`, `license_renewed`, `license_revoked`, `trial_issued`. Each carries the `operation_id` in `request_id`. A mapping between `billing_events.outcome` and recovery outcomes is written down and tested: `confirmed` matches `recovered`, `pending` matches `retry_pending` or `needs_approval`, `refused` and `failed` match `exhausted`.
- privacy fixes: no email in `issue.ts:175`'s thrown error, no provider text in `delivery.ts:153`'s console line, and no `delivered_to` email in the webhook response (`webhooks.ts:194`)
- the missing rows in `docs/DATA_RETENTION.md` and the purge cron

Evidence:

- a delivery that fails twice and then works produces case A's three records
- a thrown issuance is recovered by reconciliation with one shared `operation_id` (case B)
- operator revokes, Stripe reports paid, reconciliation runs, and the licence stays revoked with a `needs_approval` record
- reconciliation with Stripe unreachable writes `unavailable`
- no record or alert contains a planted email or key

**Step 2: household API.**

- Add `AuditEvent.RECOVERY`, the `recovery_status` table (created by the migrator, never `ALTER`), and a `record_recovery()` helper that builds records from the closed lists.
- Wire it in, in this order:
  1. the short in-memory safeguarding retry
  2. the anomaly alert's send result and cooldown fix
  3. the derived `operation_id` on `AI_BACKEND_FAILURE` and the server's tutor-turn `recovered`
  4. background-job `stopped` and status rows
  5. model readiness `recovered`
  6. the licence heartbeat countdown
  7. transcription failures
- Replace `exc_info=True` and `%s` exception logging on these paths with `exc_summary`.
- Build the "recent problems" view and the support bundle.

Evidence:

- a real stream test where a turn drops and a retry with the same `turn_id` writes `recovered`
- a `turn_id` of `EmmaSmith` never appears in any record
- the alert email fails and the cooldown doesn't start
- a stopped job reaches `PARENT_EMAIL`
- in school mode, a failed safeguarding alert produces no `PARENT_EMAIL` message and no Parent Setup entry
- a bundle test over planted private data, including data inside an error message
- under the offline flag, no recovery path opens a connection beyond the boundary's existing hosts

**Step 3: apps.** debugBus gains a structured `record` next to each existing line for the tutor stream, the voice fallback and the stale-build reload, including `recovered` and `exhausted`. The demo mirrors it byte for byte. That needs the owner's sign-off, as every `demo/` change does.

**Step 4: installers and watchdog.**

- Mac `start.sh` fixes its two small defects: `phase="docker-preflight"` is set inside a `$(...)` subshell so it never takes effect, and the log name has a `$` where `$$` was meant.
- It records attempt counts, the unhealthy-API restart, and whether that restart worked.
- Windows writes the same support log.
- The watchdog prints `restart` and `stopped` as records.
- `docs/RELIABILITY.md`'s out-of-date line saying a container that stops answering isn't restarted is corrected.

**Guards (tests)**, added with step 1b and extended at each step:

- every `event_name`, stage/outcome pair, `error_code`, `environment` and `service` written anywhere is in its closed list (a source scan plus a check at write time)
- the API's provider codes match `provider_errors.py`
- no record, alert or bundle contains a planted name, email, IP, key, token, message or provider error text
- no record schema has a field from the exclusion list (checked by column and key name, with a synonym check)
- `recovered` is never written without the check that proves it (a test at the call site, checked by breaking it)
- every loop that needs a status row writes one, and a stale row is shown as a problem
- no loop writes a record when it succeeds
- no household code path sends a record or alert to the operator
- the heartbeat's request body keys stay exactly `{license_key, install_id}`
- routes that accept an operation id still refuse callers without credentials
- every license-server table has a row in `docs/DATA_RETENTION.md`

Each guard is checked by breaking the thing it guards, as this repository does.

## Open decisions for the owner

These are listed separately below.
