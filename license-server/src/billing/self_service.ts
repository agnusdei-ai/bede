/**
 * Two ways out that need nobody at Bede (decision 74):
 *
 * - An overdue membership ends when the family says so: the subscription is
 *   canceled, and its unpaid bill is voided so it can never be charged.
 * - A payment Bede could not match to its order is refunded in full when the
 *   family asks. Nothing was issued for it.
 *
 * Both are recorded first and finished by the 15-minute cron if Stripe is
 * down. Repeating either changes nothing.
 */
import type Stripe from "stripe";
import { newOperationId, record } from "../audit/billing_events";
import { expectedStripeLivemode, stripeClient } from "../stripe_client";
import { syncSubscription } from "../sync";
import type { Env } from "../types";
import { ref } from "./membership";

const OVERDUE: ReadonlySet<string> = new Set(["past_due", "unpaid"]);
const CLOSED: ReadonlySet<string> = new Set(["canceled", "incomplete_expired"]);

/** End an overdue membership now. False: it is not overdue, so it is stopped
 * the ordinary way at the end of the paid year. */
export async function endOverdueMembership(env: Env, licenseId: string, subscription: string): Promise<boolean> {
  const sub = await stripeClient(env).subscriptions.retrieve(subscription);
  if (sub.id !== subscription || sub.livemode !== expectedStripeLivemode(env) || !OVERDUE.has(sub.status)) return false;
  const made = await env.DB.prepare("insert into membership_endings(subscription,license_id,requested_at) values (?,?,?) on conflict do nothing")
    .bind(subscription, licenseId, new Date().toISOString()).run();
  if (made.meta.changes === 1) {
    await record(env.DB, { action: "membership_ended", actorKind: "customer_signed_in", licenseId,
      subscriptionId: subscription, outcome: "pending", operationId: newOperationId() });
  }
  await finishEnding(env, subscription);
  return true;
}

async function finishEnding(env: Env, subscription: string): Promise<void> {
  const stripe = stripeClient(env);
  let sub = await stripe.subscriptions.retrieve(subscription);
  if (!CLOSED.has(sub.status)) {
    // Paid while the request waited: a year they paid for is not taken away.
    if (!OVERDUE.has(sub.status)) {
      await env.DB.prepare("delete from membership_endings where subscription=?").bind(subscription).run();
      return;
    }
    sub = await stripe.subscriptions.cancel(subscription, { invoice_now: false, prorate: false });
    if (sub.id !== subscription || !CLOSED.has(sub.status)) throw Error("End not confirmed");
  }
  const open = await stripe.invoices.list({ subscription, status: "open", limit: 10 });
  for (const invoice of open.data) await stripe.invoices.voidInvoice(invoice.id);
  await syncSubscription(env, subscription, { actor: "customer_signed_in" });
  await env.DB.prepare("update membership_endings set finished_at=? where subscription=?")
    .bind(new Date().toISOString(), subscription).run();
}

/** How long a payment is given to settle before its refund is offered. */
export const UNMATCHED_WAIT_SECONDS = 600;

export interface UnmatchedPayment {
  operation: string;
  subscription: string;
  charge: string;
  amount: number;
  currency: string;
  paidAt: number;
}

/** The household's finished checkout that Stripe took money for and Bede has
 * issued nothing for. Everything is read back from Stripe; anything that does
 * not belong to this order and customer answers null. */
export async function unmatchedPayment(env: Env, household: string): Promise<UnmatchedPayment | null> {
  const order = await env.DB.prepare(`select operation,customer,session from reserved_membership_orders
    where household=? and subscription is null limit 1`).bind(household).first<{ operation: string; customer: string; session: string }>();
  if (!order) return null;
  const stripe = stripeClient(env);
  const live = expectedStripeLivemode(env);
  const session = await stripe.checkout.sessions.retrieve(order.session);
  const subscription = ref(session.subscription);
  if (session.id !== order.session || session.status !== "complete" || session.livemode !== live ||
      ref(session.customer) !== order.customer || session.metadata?.bede_operation !== order.operation || !subscription) return null;
  const sub = await stripe.subscriptions.retrieve(subscription, { expand: ["latest_invoice"] });
  const invoice = sub.latest_invoice as Stripe.Invoice | null;
  if (sub.id !== subscription || ref(sub.customer) !== order.customer || !invoice || invoice.status !== "paid" ||
      invoice.billing_reason !== "subscription_create" || ref(invoice.customer) !== order.customer) return null;
  const payments = await stripe.invoicePayments.list({ invoice: invoice.id, status: "paid", limit: 2 });
  const intentId = ref(payments.data[0]?.payment.payment_intent);
  if (payments.data.length !== 1 || !intentId) return null;
  const charge = (await stripe.paymentIntents.retrieve(intentId, { expand: ["latest_charge"] })).latest_charge;
  if (!charge || typeof charge === "string" || !charge.paid || charge.disputed || charge.amount_refunded !== 0 ||
      charge.livemode !== live || ref(charge.customer) !== order.customer || charge.amount_captured <= 0) return null;
  return { operation: order.operation, subscription, charge: charge.id, amount: charge.amount_captured,
    currency: charge.currency, paidAt: charge.created };
}

/** Refund it. Recording the request and issuing the membership exclude each
 * other in the database: verifyOrder() cannot bind a released order, and this
 * cannot release a bound one. */
export async function refundUnmatched(env: Env, household: string): Promise<boolean> {
  const payment = await unmatchedPayment(env, household);
  if (!payment || Date.now() / 1000 - payment.paidAt < UNMATCHED_WAIT_SECONDS) return false;
  const now = new Date().toISOString();
  const freed = await env.DB.prepare(`insert into unpaid_checkout_releases(operation,verified_at)
    select operation,unixepoch() from reserved_membership_orders where operation=? and household=? and subscription is null
    on conflict do nothing`).bind(payment.operation, household).run();
  if (freed.meta.changes !== 1) return false;
  await env.DB.prepare("insert into unmatched_refunds(operation,subscription,charge,amount,requested_at) values (?,?,?,?,?)")
    .bind(payment.operation, payment.subscription, payment.charge, payment.amount, now).run();
  await record(env.DB, { action: "refund_requested", actorKind: "customer_signed_in", subscriptionId: payment.subscription,
    outcome: "pending", providerDetail: "payment not matched to its order", operationId: payment.operation });
  await finishRefund(env, { operation: payment.operation, subscription: payment.subscription, charge: payment.charge, amount: payment.amount })
    .catch(() => console.error("[license-server] unmatched refund not finished; the cron tries again"));
  return true;
}

async function finishRefund(env: Env, row: { operation: string; subscription: string; charge: string; amount: number }): Promise<void> {
  const stripe = stripeClient(env);
  const sub = await stripe.subscriptions.retrieve(row.subscription);
  if (!CLOSED.has(sub.status)) await stripe.subscriptions.cancel(row.subscription, { invoice_now: false, prorate: false });
  const earlier = await stripe.refunds.list({ charge: row.charge, limit: 100 });
  const refund = earlier.data.find((r) => r.status !== "failed" && r.status !== "canceled") ??
    await stripe.refunds.create({ charge: row.charge, amount: row.amount, reason: "requested_by_customer" },
      { idempotencyKey: `bede-unmatched-refund-${row.operation}` });
  await env.DB.prepare("update unmatched_refunds set refund=? where operation=?").bind(refund.id, row.operation).run();
}

/** Every 15 minutes: finish what a request could not. */
export async function finishSelfService(env: Env): Promise<void> {
  const endings = await env.DB.prepare("select subscription from membership_endings where finished_at is null limit 25")
    .all<{ subscription: string }>();
  const refunds = await env.DB.prepare("select operation,subscription,charge,amount from unmatched_refunds where refund is null limit 25")
    .all<{ operation: string; subscription: string; charge: string; amount: number }>();
  const jobs = [...endings.results.map((r) => () => finishEnding(env, r.subscription)),
    ...refunds.results.map((r) => () => finishRefund(env, r))];
  for (const job of jobs) {
    await job().catch((err) => console.error(`[license-server] self-service step not finished: ${err instanceof Error ? err.name : "error"}`));
  }
}
