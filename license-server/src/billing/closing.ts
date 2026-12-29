/**
 * Ending a subscription for good: canceled at Stripe, with no bill left that
 * could still be paid for nothing. Asked for first, then done, so the
 * 15-minute cron can finish what Stripe being down interrupted.
 */
import type Stripe from "stripe";
import { newOperationId, record, type ActorKind } from "../audit/billing_events";
import { expectedStripeLivemode, stripeClient } from "../stripe_client";
import type { Env } from "../types";
import { renewalBill, renewalStopped } from "./subscription";

const CLOSED: ReadonlySet<string> = new Set(["canceled", "incomplete_expired"]);
const OVERDUE: ReadonlySet<string> = new Set(["past_due", "unpaid"]);

export const isClosed = (sub: Stripe.Subscription) => CLOSED.has(sub.status);
/** Live, but the year it is in has not been paid for. */
export const isUnpaid = (sub: Stripe.Subscription) => !isClosed(sub) && (OVERDUE.has(sub.status) || renewalBill(sub) === "unpaid");

/** Why a subscription is to be closed (membership_endings.reason). */
export type EndingReason = "asked" | "renewal_off" | "ended";

/** Remember that this subscription is to be closed. `actor` is null when
 * Stripe already ended it. A family's own request outlasts a change to its
 * renewal, so it replaces "renewal_off". */
export async function askToClose(env: Env, licenseId: string, subscription: string, actor: ActorKind | null, reason: EndingReason): Promise<void> {
  const made = await env.DB.prepare(`insert into membership_endings(subscription,license_id,reason,requested_at) values (?,?,?,?)
    on conflict(subscription) do update set reason='asked' where excluded.reason='asked' and reason='renewal_off'`)
    .bind(subscription, licenseId, reason, new Date().toISOString()).run();
  if (made.meta.changes === 1 && actor) {
    await record(env.DB, { action: "membership_ended", actorKind: actor, licenseId, subscriptionId: subscription,
      outcome: "pending", operationId: newOperationId() });
  }
}

/** Do it. False: the year was paid for meanwhile, or renewal was turned back
 * on, so nothing is taken away. */
export async function closeSubscription(env: Env, subscription: string): Promise<boolean> {
  const stripe = stripeClient(env);
  let sub = await stripe.subscriptions.retrieve(subscription, { expand: ["latest_invoice"] });
  if (sub.id !== subscription || sub.livemode !== expectedStripeLivemode(env)) throw Error("Wrong subscription");
  if (!isClosed(sub)) {
    const row = await env.DB.prepare("select reason from membership_endings where subscription=?").bind(subscription).first<{ reason: EndingReason }>();
    if (!isUnpaid(sub) || (row?.reason === "renewal_off" && !renewalStopped(sub))) {
      await env.DB.prepare("delete from membership_endings where subscription=?").bind(subscription).run();
      return false;
    }
    sub = await stripe.subscriptions.cancel(subscription, { invoice_now: false, prorate: false });
    if (sub.id !== subscription || !isClosed(sub)) throw Error("End not confirmed");
  }
  for (const status of ["draft", "open", "uncollectible"] as const) {
    const bills = await stripe.invoices.list({ subscription, status, limit: 10 });
    for (const bill of bills.data) {
      // Stripe deletes no draft that belongs to a subscription: it has to be
      // finalized, without collecting it, and then voided.
      const final = status === "draft" ? await stripe.invoices.finalizeInvoice(bill.id, { auto_advance: false }) : bill;
      if (final.status !== "paid") await stripe.invoices.voidInvoice(bill.id);
    }
  }
  await env.DB.prepare("update membership_endings set finished_at=? where subscription=?")
    .bind(new Date().toISOString(), subscription).run();
  return true;
}
