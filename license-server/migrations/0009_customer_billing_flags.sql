-- Refunds and disputes recorded against a Stripe customer, kept so a licence
-- issued LATER for that customer is held too.
--
-- docs/LICENSE_SERVER_SETUP.md §3: a schema change is a NEW numbered
-- migration; 0001-0008 are immutable once applied. Apply this one BEFORE
-- deploying the code that reads it; /v1/health reports 503 until it is here.
--
-- WHY. A hold used to be placed only on the licences a customer already held
-- when charge.refunded or charge.dispute.created arrived. A purchase stranded
-- by a lost webhook has no licence yet, so a refund for it held nothing, and
-- the hourly reconciliation then issued and emailed a licence with no hold:
-- the refunded family had a working licence and the operator's hold list did
-- not show it. Each resolved refund or dispute now leaves one row here, and
-- every licence issued afterwards for that customer is held and alerted
-- (src/billing/holds.ts holdIfCustomerFlagged). A hold is still not a
-- revocation: the owner has not decided on automatic revocation.
--
-- Only the provider's opaque customer id and charge id are stored, never an
-- address.
create table if not exists customer_billing_flags (
  id text primary key,
  payment_provider text not null,
  external_customer_id text not null,
  -- 'refund' | 'dispute'
  reason text not null,
  external_charge_id text,
  -- The operation id of the refund or dispute that recorded it, so the hold
  -- placed later traces back to it.
  operation_id text not null,
  created_at text not null
);
create index if not exists customer_billing_flags_customer
  on customer_billing_flags(payment_provider, external_customer_id, created_at);
