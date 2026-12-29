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
  code text not null,
  created_at integer not null,
  expires integer not null,
  tries integer not null default 0,
  used integer not null default 0
);
create index if not exists buyer_codes_email on buyer_codes(email, created_at);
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
  primary key (license_id, kind, term)
);

-- A family ended an overdue membership. Finished by the cron if Stripe is down.
create table if not exists membership_endings (
  subscription text primary key not null,
  license_id text not null references licenses(id),
  requested_at text not null,
  finished_at text
);

-- One full refund asked for a payment that could not be matched to its order.
create table if not exists unmatched_refunds (
  operation text primary key not null references membership_orders(operation),
  subscription text not null unique,
  charge text not null,
  amount integer not null,
  requested_at text not null,
  refund text
);
