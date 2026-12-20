-- Licence state now follows each Stripe subscription's current state
-- (src/sync.ts) rather than a per-event fulfilment record, so the
-- fulfilments table is no longer written or read. reconciliation_runs,
-- webhook_events, license_deliveries and billing_events stay.
drop index if exists fulfilments_issue_once;
drop index if exists fulfilments_renew_once;
drop index if exists fulfilments_state;
drop table if exists fulfilments;
