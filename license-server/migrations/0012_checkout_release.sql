-- An elapsed expires timestamp alone is not evidence that payment failed.
-- Keep the order for reconciliation. Existing unresolved orders stay reserved.
create table if not exists unpaid_checkout_releases (
  operation text primary key not null references membership_orders(operation),
  verified_at integer not null
);
create view if not exists reserved_membership_orders as
  select * from membership_orders o where not exists (
    select 1 from unpaid_checkout_releases r where r.operation=o.operation
  );
