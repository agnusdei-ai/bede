/**
 * Staging data is disposable, and is thrown away.
 *
 * The staging Worker is reachable on its workers.dev address by anyone who
 * finds it, and a stranger can leave an email address in its database by
 * asking for a trial (delivery is refused by the allowlist, but the row is
 * written). Nothing on staging is a real customer, so the daily cron deletes
 * every customer, licence and the rows that hang off them once they are older
 * than STAGING_RETENTION_DAYS.
 *
 * It runs ONLY when BEDE_ENVIRONMENT is exactly "staging" (wrangler.jsonc's
 * env.staging vars). Production says "production" and an unset value is not
 * staging, so a mistyped or missing setting never deletes a real customer.
 *
 * billing_events is left alone: it is the append-only ledger nothing in src/
 * deletes from (test/soc2_evidence.test.ts), and it holds masked addresses
 * only.
 */

import type { Env } from "./types";

export const STAGING_RETENTION_DAYS = 14;

export function isStaging(env: Pick<Env, "BEDE_ENVIRONMENT">): boolean {
  return env.BEDE_ENVIRONMENT === "staging";
}

export interface PurgeResult {
  ran: boolean;
  customers: number;
  licenses: number;
}

export async function purgeStagingData(env: Env, nowIso: string): Promise<PurgeResult> {
  if (!isStaging(env)) return { ran: false, customers: 0, licenses: 0 };
  const cutoff = new Date(Date.parse(nowIso) - STAGING_RETENTION_DAYS * 86_400_000).toISOString();
  const db = env.DB;
  const old = "select id from licenses where created_at < ?";
  // A purged paid licence's test subscription may still be live in Stripe.
  // Recorded as ended, so the next sync does not issue it a new key.
  await db
    .prepare(
      `insert into ended_subscriptions (payment_provider, external_subscription_id, status, ended_at)
       select payment_provider, external_subscription_id, 'staging_purged', ?
       from licenses where created_at < ? and payment_provider = 'stripe' and external_subscription_id is not null
       on conflict do nothing`,
    )
    .bind(nowIso, cutoff)
    .run();
  // Children first, so a foreign key never refuses the licence delete.
  for (const table of ["activations", "trial_reminders", "cancel_tokens", "contract_cancellations", "license_deliveries", "key_resends",
    "license_keys", "membership_notices", "membership_endings", "unmatched_refunds"]) {
    await db.prepare(`delete from ${table} where license_id in (${old})`).bind(cutoff).run();
  }
  await db
    .prepare(`delete from cancellation_requests where received_at < ? or license_id in (${old})`)
    .bind(cutoff, cutoff)
    .run();
  const licenses = await db.prepare("delete from licenses where created_at < ?").bind(cutoff).run();
  const customers = await db
    .prepare("delete from customers where created_at < ? and id not in (select customer_id from licenses)")
    .bind(cutoff)
    .run();
  return {
    ran: true,
    customers: Number(customers.meta?.changes ?? 0),
    licenses: Number(licenses.meta?.changes ?? 0),
  };
}
