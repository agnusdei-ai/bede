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
