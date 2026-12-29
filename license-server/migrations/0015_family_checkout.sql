-- Self-service family checkout and membership (decision 74). Additive only.

-- Buyer sign-in by a one-time emailed code. Proves an email address and
-- nothing else: it never says who is eligible for a trial. Only digests of a
-- code, its cookie and a session are stored.
create table if not exists buyer_accounts (
  email text primary key not null,
  household text not null unique,
  created_at integer not null
);
create table if not exists buyer_codes (
  challenge text primary key not null,
  email text not null,
  -- A digest of the network that asked, so one stranger cannot use up a
  -- member's codes. Kept a day, like the row.
  network text not null,
  -- The same without the address, so one stranger cannot write to many.
  source text not null,
  code text not null,
  created_at integer not null,
  expires integer not null,
  tries integer not null default 0,
  used integer not null default 0
);
create index if not exists buyer_codes_email on buyer_codes(email, created_at);
create index if not exists buyer_codes_source on buyer_codes(source, created_at);
create table if not exists buyer_sessions (
  digest text primary key not null,
  household text not null,
  email text not null,
  expires integer not null
);
-- What the buyer confirmed for each order, in the words they saw.
create table if not exists buyer_confirmations (
  operation text primary key not null,
  household text not null,
  statement text not null,
  terms text not null,
  confirmed_at text not null
);

-- A renewed license gets a key signed for the new year. The earlier key keeps
-- naming the same license.
create table if not exists license_keys (
  license_key text primary key not null,
  license_id text not null references licenses(id),
  replaced_at text not null
);
create index if not exists license_keys_license on license_keys(license_id);

-- Whether the next renewal is off, as Stripe last said.
create table if not exists membership_renewal (
  subscription text primary key not null,
  stopped integer not null,
  checked_at text not null
);

-- One email per license, kind and term, retried until it goes out.
create table if not exists membership_notices (
  license_id text not null references licenses(id),
  kind text not null,
  term text not null,
  created_at text not null,
  attempts integer not null default 0,
  claimed_at text,
  sent_at text,
  -- When the operator was told that it is not going out.
  alerted_at text,
  primary key (license_id, kind, term)
);

-- A membership that is ending or has ended with a bill still open. Finished,
-- bill voided, by the cron if Stripe is down.
create table if not exists membership_endings (
  subscription text primary key not null,
  license_id text not null references licenses(id),
  -- asked: the family pressed End my membership. renewal_off: renewal was off
  -- when its bill was made; dropped if it is turned back on. ended: Stripe
  -- already ended it, and only its bills are left.
  reason text not null check (reason in ('asked','renewal_off','ended')),
  requested_at text not null,
  finished_at text
);

-- A payment that bought nothing, and its full refund: a checkout Bede could
-- not match to its order, or a renewal that gave no new year. One per charge.
create table if not exists unmatched_refunds (
  charge text primary key not null,
  operation text unique references membership_orders(operation),
  license_id text references licenses(id),
  subscription text not null,
  amount integer not null,
  currency text not null,
  requested_at text not null,
  refund text,
  -- disputed: the family's bank decides, so there is nothing to refund here.
  state text not null default 'requested'
    check (state in ('requested','started','complete','failed','disputed')),
  check (operation is not null or license_id is not null)
);
create index if not exists unmatched_refunds_subscription on unmatched_refunds(subscription);
