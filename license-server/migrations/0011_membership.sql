-- Household IDs and keyed residence tokens come only from the identity service.
create table if not exists membership_trials (
  household text primary key, license_id text unique not null, residence_token text
);
create index if not exists trial_location on membership_trials(residence_token);

create table if not exists membership_cutover (id integer primary key, starts integer not null);
insert or ignore into membership_cutover values (1, unixepoch());
create table if not exists membership_orders (
  operation text primary key, household text not null, customer text unique not null,
  plan text not null, price text not null, currency text not null,
  subtotal integer not null, total integer not null, session text unique not null,
  subscription text unique, expires integer not null, residence_token text
);
create index if not exists orders_household on membership_orders(household,plan);
create table if not exists membership_recovery (
  subscription text primary key, invoice text unique not null, due integer not null,
  founding integer not null, notice_sent integer, fault_clear integer default 0,
  released integer default 0
);
create table if not exists membership_reviews (
  charge text not null, reason text not null, subscription text, invoice text,
  created integer not null default (unixepoch()), primary key(charge,reason)
);
