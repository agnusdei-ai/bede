-- The signed first-30-days cancellation (decision 72): one per license and
-- per subscription, so a second press can never start a second refund.
-- Apply before deploying the code that reads it; /v1/health reports it.
create table if not exists contract_cancellations (
  id text primary key,
  license_id text unique not null references licenses(id),
  subscription text unique not null,
  charge text unique not null,
  amount integer not null check (amount > 0),
  currency text not null,
  -- What the adult signed, word for word, and what they were told.
  signed_name text not null,
  statement text not null,
  signed_at text not null,
  deadline_at text not null,
  actor_kind text not null,
  feedback text,
  -- signed: recorded, refund not started. review: needs the owner.
  state text not null default 'signed'
    check (state in ('signed','refund_started','refunded','refund_failed','review')),
  renewal_stopped_at text,
  refund_id text unique,
  refund_started_at text,
  refunded_at text,
  email_sent_at text,
  email_attempts integer not null default 0,
  -- The last state the owner was alerted about.
  alerted_state text
);
create index if not exists contract_cancellations_state on contract_cancellations(state);
