-- Apply only to an isolated test database. The main migration path never
-- installs this table. Provision only random, expiring test grants.
create table if not exists sandbox_access (
  digest text primary key,
  kind text not null check (kind in ('invite','session','host')),
  household text not null,
  install_id text,
  expires integer not null,
  check ((kind = 'host') = (install_id is not null))
);

-- One explicit operator-approved adult/household association for this isolated
-- test. Provision only after verifying the sender and owner independently.
-- The application never inserts or reassigns this mapping. Revoke by deletion.
create table if not exists sandbox_pairing (
  inbox_hash text primary key not null,
  household text not null unique,
  approved_until integer not null,
  challenge text unique, installation text, granted_device text, proof text,
  sent integer not null default 0,
  attempts integer not null default 0,
  grant_hash text unique, grant_until integer
);
