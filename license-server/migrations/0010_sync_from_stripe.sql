-- Licence state now follows each Stripe subscription's current state
-- (src/sync.ts) rather than a per-event fulfilment record, so the
-- fulfilments table is no longer written or read. reconciliation_runs,
-- webhook_events, license_deliveries and billing_events stay.
drop index if exists fulfilments_issue_once;
drop index if exists fulfilments_renew_once;
drop index if exists fulfilments_state;
drop table if exists fulfilments;

-- A Bede subscription Stripe reported canceled or incomplete_expired. Both
-- are terminal in Stripe, so a later read that says otherwise is stale and no
-- licence is issued for it (src/sync.ts). The staging purge records the
-- subscriptions of the licences it deletes here too, so a purged test
-- subscription is not issued again.
create table if not exists ended_subscriptions (
  payment_provider text not null,
  external_subscription_id text not null,
  status text not null,
  ended_at text not null,
  primary key (payment_provider, external_subscription_id)
);

-- The last time a family's own "send my key again" request emailed this
-- licence's key (src/routes/billing.ts), for the per-licence cooldown.
create table if not exists key_resends (
  license_id text primary key references licenses(id),
  last_sent_at text not null
);
