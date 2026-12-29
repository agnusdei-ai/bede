/**
 * Ways out that need nobody at Bede (decision 74). An unpaid membership ends
 * when the family says so, and its bill is voided so it can never be charged.
 * Refunds of payments that bought nothing are in payment_refund.ts. Both are
 * recorded first and finished here every 15 minutes.
 */
import type { ActorKind } from "../audit/billing_events";
import { expectedStripeLivemode, stripeClient } from "../stripe_client";
import { syncSubscription } from "../sync";
import type { Env } from "../types";
import { askToClose, closeSubscription, isUnpaid } from "./closing";
import { finishRefund } from "./payment_refund";
import { reconcileReversal } from "./reversals";

/** End a membership whose current year is not paid for. False: it is paid, so
 * it is stopped the ordinary way at the end of the paid year. */
export async function endUnpaidMembership(env: Env, licenseId: string, subscription: string, actor: ActorKind): Promise<boolean> {
  const sub = await stripeClient(env).subscriptions.retrieve(subscription, { expand: ["latest_invoice"] });
  if (sub.id !== subscription || sub.livemode !== expectedStripeLivemode(env) || !isUnpaid(sub)) return false;
  await askToClose(env, licenseId, subscription, actor);
  return finishEnding(env, subscription, actor);
}

async function finishEnding(env: Env, subscription: string, actor: ActorKind): Promise<boolean> {
  const closed = await closeSubscription(env, subscription);
  await syncSubscription(env, subscription, { actor });
  return closed;
}

/** Stripe's notice normally does this. A lost one must not leave a family
 * reading "started" for good. */
async function checkRefund(env: Env, row: { charge: string; subscription: string; refund: string }): Promise<void> {
  const refund = await stripeClient(env).refunds.retrieve(row.refund);
  if (!["succeeded", "failed", "canceled"].includes(refund.status ?? "")) return;
  await reconcileReversal(env, { external_event_id: `refund:${row.refund}`, type: "charge_refunded", provider: "stripe",
    external_customer_id: "", external_subscription_id: row.subscription, external_charge_id: row.charge,
    refund_id: row.refund, refund_failed: refund.status !== "succeeded" });
}

/** Every 15 minutes: finish what a request could not. */
export async function finishSelfService(env: Env): Promise<void> {
  const endings = await env.DB.prepare("select subscription from membership_endings where finished_at is null order by random() limit 25")
    .all<{ subscription: string }>();
  const refunds = await env.DB.prepare(`select charge,subscription,refund,state from unmatched_refunds
    where state in ('requested','started') order by random() limit 25`)
    .all<{ charge: string; subscription: string; refund: string | null; state: string }>();
  const jobs = [...endings.results.map((r) => () => finishEnding(env, r.subscription, "system_cron")),
    ...refunds.results.map((r) => () => r.state === "started" && r.refund
      ? checkRefund(env, { ...r, refund: r.refund }) : finishRefund(env, r.charge))];
  for (const job of jobs) {
    await job().catch((err) => console.error(`[license-server] self-service step not finished: ${err instanceof Error ? err.name : "error"}`));
  }
}
