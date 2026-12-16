-- Whether each issued license key actually reached the mail provider, and what
-- to do when it did not.
--
-- docs/LICENSE_SERVER_SETUP.md §3: a schema change is a NEW numbered
-- migration; 0001-0006 are immutable once applied.
--
-- WHY A TABLE, when a failed send already throws. A failure that only throws
-- is a failure nobody can see later: the license row exists, the purchase or
-- trial request was consumed (a purchase's webhook event is already claimed,
-- so the provider's retry is a no-op; a trial's second request answers
-- "already active"), and the customer holds nothing. This table is the
-- durable answer to "did that key leave the building", and it is what lets a
-- scheduled retry, a customer's second request, and the operator all tell a
-- delivered key from a stuck one.
--
-- Deliberately NOT columns on `licenses`: those rows are the entitlement, and
-- whether an email was accepted is not part of what a customer bought. Same
-- reasoning as `trial_reminders` and `cancellation_requests`.
--
-- 'sent' means the provider ACCEPTED the message and returned its id. It does
-- not claim the mailbox received it; bounces are the provider's to report.
--   pending  an attempt is in flight (or the Worker died mid-attempt: a stale
--            pending is reclaimed after a few minutes)
--   sent     accepted by the provider; never retried automatically again
--   failed   the last attempt failed; retried with backoff until
--            `attempts` reaches the limit, then left for the operator
create table if not exists license_deliveries (
  license_id text primary key references licenses(id),
  status text not null,
  -- The plan's published name, kept so a retry writes the same email the first
  -- attempt would have. Null for trials, whose template names no plan.
  plan_name text,
  attempts integer not null default 0,
  first_attempt_at text not null,
  last_attempt_at text not null,
  next_attempt_at text,
  sent_at text,
  provider_message_id text,
  -- A short, non-secret reason (HTTP status and the provider's message).
  -- Never the license key, never a credential.
  last_error text
);

create index if not exists license_deliveries_due on license_deliveries(status, next_attempt_at);
