-- Fulfilment ledger, reconciliation runs, revocation kinds and holds.
--
-- docs/LICENSE_SERVER_SETUP.md §3: a schema change is a NEW numbered
-- migration; 0001-0007 are immutable once applied. Apply this one BEFORE
-- deploying the code that reads it: trial deliveries now write
-- license_deliveries.operation_id and an operator revoke writes
-- licenses.revoked_by, and /v1/health reports 503 until it is here.
--
-- WHY A FULFILMENTS TABLE. A paid Stripe event used to be claimed in
-- webhook_events and then issued. If issuing threw, the claim stood, Stripe's
-- retry was deduplicated, and the family had paid for nothing, with no row
-- anywhere saying so. Every paid purchase and renewal now gets one row here,
-- moving claimed -> issued -> delivered (or failed, with a closed error code),
-- so "paid but no licence" is a query, and the scheduled reconciliation can
-- find and retry it.
--
-- operation_id is opaque ('op_' + a random uuid). It carries no customer data,
-- so it is the one id safe to put in an operator alert. The same id is written
-- onto the billing ledger rows and the delivery row it relates to, so one id
-- traces payment -> licence -> delivery.
create table if not exists fulfilments (
  operation_id text primary key,
  payment_provider text not null,
  -- 'issue' (a new paid subscription) | 'renew' (a later paid invoice)
  kind text not null,
  -- 'webhook' | 'reconciliation': who found the payment
  source text not null,
  external_event_id text,
  external_subscription_id text not null,
  external_invoice_id text,
  external_customer_id text,
  price_id text,
  term_end text,
  -- Needed to retry issuance. Never logged, never put in an alert.
  customer_email text,
  -- 'claimed' | 'issued' | 'delivered' | 'failed'
  state text not null,
  -- Closed vocabulary (src/fulfilment.ts FulfilmentErrorCode), never a raw
  -- provider or database message.
  error_code text,
  license_id text references licenses(id),
  attempts integer not null default 1,
  created_at text not null,
  updated_at text not null,
  issued_at text,
  delivered_at text,
  -- The last operator alert that named this row, so an alert is not repeated
  -- every 15 minutes for the same stuck purchase.
  alerted_at text
);

-- One issue row per subscription: a retry, a duplicate delivery and the
-- reconciliation all converge on the same row.
create unique index if not exists fulfilments_issue_once
  on fulfilments(payment_provider, external_subscription_id) where kind = 'issue';
-- One renew row per paid invoice.
create unique index if not exists fulfilments_renew_once
  on fulfilments(payment_provider, external_invoice_id)
  where kind = 'renew' and external_invoice_id is not null;
create index if not exists fulfilments_state on fulfilments(state, updated_at);

-- Every reconciliation pass, local and against Stripe. 'unavailable' means
-- Stripe refused to answer (for example a restricted key without Invoices
-- read); it is recorded as such, never as a clean run.
create table if not exists reconciliation_runs (
  id text primary key,
  ran_at text not null,
  -- 'local' | 'stripe'
  scope text not null,
  -- 'ok' | 'unavailable' | 'not_configured' | 'error'
  outcome text not null,
  detail_code text,
  checked integer not null default 0,
  stranded integer not null default 0,
  retried integer not null default 0
);
create index if not exists reconciliation_runs_ran on reconciliation_runs(scope, ran_at);

-- Why a licence was revoked. A renewal reactivates only a licence revoked for
-- a failed payment ('provider_dunning'); every other kind, and a legacy row
-- revoked before this column existed (null), needs an operator to reinstate.
--   'provider_cancelled' | 'provider_dunning' | 'operator' | 'refund' | 'dispute'
alter table licenses add column revoked_by text;
-- A refund or dispute places a hold: recorded, alerted, visible to the
-- operator, and NOT a revocation (the owner has not decided on automatic
-- revocation). A renewal never clears it.
alter table licenses add column hold_reason text;
alter table licenses add column hold_since text;
alter table licenses add column hold_operation_id text;

-- Schema changes, not updates: billing_events stays append-only.
alter table billing_events add column operation_id text;
alter table license_deliveries add column operation_id text;
create index if not exists billing_events_operation on billing_events(operation_id);
