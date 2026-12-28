-- Inert reservation ledger. No route or Stripe handler uses it yet.
-- Household and evidence IDs are opaque. Do not store contact or card data.
create table if not exists founding_reservations (
  operation text primary key not null,
  household text not null,
  slot integer not null check (slot between 1 and 100),
  state text not null check (state in ('held', 'settled', 'released')),
  held_at_ms integer not null,
  payment_id text unique,
  settled_at_ms integer,
  release_kind text check (release_kind in ('terminal_unpaid', 'full_refund')),
  release_evidence text unique,
  released_at_ms integer,
  check ((payment_id is null) = (settled_at_ms is null)),
  check (state != 'held' or payment_id is null),
  check (state != 'settled' or payment_id is not null),
  check (
    (state = 'released' and release_kind is not null and release_evidence is not null and released_at_ms is not null)
    or
    (state != 'released' and release_kind is null and release_evidence is null and released_at_ms is null)
  ),
  check (release_kind is null or
    (release_kind = 'terminal_unpaid' and payment_id is null) or
    (release_kind = 'full_refund' and payment_id is not null))
);

-- A checkout in flight uses capacity but does not reserve a founding place.
-- Keep released rows for replay protection without blocking the slot forever.
create unique index if not exists founding_active_slot
  on founding_reservations(slot) where state in ('held', 'settled');

create unique index if not exists founding_active_household
  on founding_reservations(household) where state in ('held', 'settled');
