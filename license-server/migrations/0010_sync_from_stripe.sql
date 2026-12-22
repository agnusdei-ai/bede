-- Licence state now follows each Stripe subscription's current state
-- (src/sync.ts). The fulfilments table from 0008 is kept, with its rows, as a
-- record of purchases fulfilled before this change; nothing writes or reads it.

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
