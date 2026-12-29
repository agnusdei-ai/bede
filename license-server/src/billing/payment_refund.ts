/**
 * Money that bought nothing (decision 74), refunded in full:
 *
 * - a checkout payment Bede could not match to its order, when the family asks;
 * - a renewal payment that gave no new year: when the family asks while the
 *   membership is live, and without asking once it has ended.
 *
 * The request is recorded first, in one transaction with whatever it rules
 * out, and the 15-minute cron finishes it. billing/reversals.ts records the
 * result when Stripe confirms it.
 */
import type Stripe from "stripe";
import { record, type ActorKind } from "../audit/billing_events";
import { expectedStripeLivemode, stripeClient } from "../stripe_client";
import type { Env } from "../types";
import { closeSubscription, isClosed } from "./closing";
import { ref } from "./membership";
import { renewalBill } from "./subscription";

/** How long a payment is given to settle before its refund is offered. */
export const UNMATCHED_WAIT_SECONDS = 600;

export interface Payment {
  subscription: string;
  charge: string;
  /** What is left to refund; for one refunded or disputed, what was paid. */
  amount: number;
  currency: string;
}
export type PaymentState =
  | { [K in "refundable" | "refunded" | "disputed"]: { kind: K; payment: Payment; since: number } }["refundable" | "refunded" | "disputed"]
  /** Stripe took no money. */
  | { kind: "uncharged"; subscription: string; since: number }
  /** Not something this code may act on. */
  | { kind: "unknown"; since: number };

/** The one card payment behind a subscription's latest bill, read back. */
async function paymentOf(env: Env, sub: Stripe.Subscription, customer: string): Promise<PaymentState> {
  const stripe = stripeClient(env);
  const live = expectedStripeLivemode(env);
  const invoice = sub.latest_invoice;
  const unknown = { kind: "unknown", since: sub.created } as const;
  if (!invoice || typeof invoice === "string" || sub.livemode !== live || ref(sub.customer) !== customer ||
      ref(invoice.customer) !== customer) return unknown;
  if (invoice.status !== "paid" || invoice.amount_paid === 0) return { kind: "uncharged", subscription: sub.id, since: invoice.created };
  const payments = await stripe.invoicePayments.list({ invoice: invoice.id, status: "paid", limit: 2 });
  const intentId = ref(payments.data[0]?.payment.payment_intent);
  if (payments.data.length !== 1 || !intentId) return { ...unknown, since: invoice.created };
  const charge = (await stripe.paymentIntents.retrieve(intentId, { expand: ["latest_charge"] })).latest_charge;
  if (!charge || typeof charge === "string" || !charge.paid || charge.livemode !== live ||
      ref(charge.customer) !== customer || charge.amount_captured <= 0) return { ...unknown, since: invoice.created };
  const left = charge.amount_captured - charge.amount_refunded;
  const kind = charge.disputed ? "disputed" : left <= 0 ? "refunded" : "refundable";
  return { kind, since: charge.created, payment: { subscription: sub.id, charge: charge.id,
    amount: kind === "refundable" ? left : charge.amount_captured, currency: charge.currency } };
}

export interface UnissuedOrder { operation: string; customer: string; session: string }

/** The household's finished checkout that Bede has issued nothing for, and
 * where its money is. Null when there is none. */
export async function unmatchedPayment(env: Env, household: string): Promise<{ order: UnissuedOrder; state: PaymentState } | null> {
  const order = await env.DB.prepare(`select operation,customer,session from reserved_membership_orders
    where household=? and subscription is null limit 1`).bind(household).first<UnissuedOrder>();
  if (!order) return null;
  const stripe = stripeClient(env);
  const session = await stripe.checkout.sessions.retrieve(order.session);
  const subscription = ref(session.subscription);
  if (session.id !== order.session || session.status !== "complete" || session.livemode !== expectedStripeLivemode(env) ||
      ref(session.customer) !== order.customer || session.metadata?.bede_operation !== order.operation || !subscription) {
    return { order, state: { kind: "unknown", since: session.created ?? 0 } };
  }
  const sub = await stripe.subscriptions.retrieve(subscription, { expand: ["latest_invoice"] });
  return { order, state: await paymentOf(env, sub, order.customer) };
}

/** A renewal Stripe was paid for that gave the license no new year. Null: the
 * license has the year, or it has not been paid. */
export async function ungrantedRenewal(env: Env, license: { subscription: string; customer: string; valid_until: string | null }): Promise<PaymentState | null> {
  const sub = await stripeClient(env).subscriptions.retrieve(license.subscription, { expand: ["latest_invoice"] });
  const end = sub.items.data[0]?.current_period_end;
  if (renewalBill(sub) !== "paid" || !end || !license.valid_until || end * 1000 <= Date.parse(license.valid_until)) return null;
  return paymentOf(env, sub, license.customer);
}

/** Record that an order never issued is to be paid back, and free the
 * household to buy again, together. finishRefund() does the rest, and finds
 * out if the money already went back or a bank is deciding. Issuing and this exclude each other:
 * verifyOrder() cannot bind a released order, and this takes no bound one.
 * Returns whether this call was the one that recorded it. */
export async function settleOrder(env: Env, order: { operation: string; customer: string }, payment: Payment): Promise<boolean> {
  const [made] = await env.DB.batch([
    env.DB.prepare(`insert into unmatched_refunds(charge,operation,subscription,amount,currency,requested_at)
      select ?,operation,?,?,?,? from reserved_membership_orders
      where operation=? and customer=? and subscription is null on conflict do nothing`)
      .bind(payment.charge, payment.subscription, payment.amount, payment.currency, new Date().toISOString(),
        order.operation, order.customer),
    env.DB.prepare(`insert into unpaid_checkout_releases(operation,verified_at)
      select operation,unixepoch() from unmatched_refunds where charge=? and operation is not null on conflict do nothing`)
      .bind(payment.charge),
  ]);
  return made!.meta.changes === 1;
}

/** Nothing was charged for it: close it and free the household. */
export async function dropUnchargedOrder(env: Env, order: UnissuedOrder, subscription: string): Promise<void> {
  const stripe = stripeClient(env);
  if (!await closeSubscription(env, subscription)) await stripe.subscriptions.cancel(subscription, { invoice_now: false, prorate: false });
  await env.DB.prepare(`insert into unpaid_checkout_releases(operation,verified_at)
    select operation,unixepoch() from reserved_membership_orders where operation=? and subscription is null on conflict do nothing`)
    .bind(order.operation).run();
}

export const finishNow = (env: Env, charge: string) => finishRefund(env, charge)
  .catch(() => console.error("[license-server] refund not finished; the cron tries again"));

/** The family asks for an unmatched checkout payment back. */
export async function refundUnmatched(env: Env, household: string): Promise<boolean> {
  const found = await unmatchedPayment(env, household);
  if (found?.state.kind !== "refundable" || Date.now() / 1000 - found.state.since < UNMATCHED_WAIT_SECONDS) return false;
  const { payment } = found.state;
  if (!await settleOrder(env, found.order, payment)) return false;
  await record(env.DB, { action: "refund_requested", actorKind: "customer_signed_in", subscriptionId: payment.subscription,
    outcome: "pending", providerDetail: "payment not matched to its order", operationId: found.order.operation });
  await finishNow(env, payment.charge);
  return true;
}

/** Refund a renewal that gave no new year. The membership ends with it. A
 * disputed one is only ended: the bank decides about the money. */
export async function refundRenewal(
  env: Env, license: { id: string; subscription: string; customer: string; valid_until: string | null }, actor: ActorKind,
): Promise<boolean> {
  const state = await ungrantedRenewal(env, license);
  if (state?.kind !== "refundable" && state?.kind !== "disputed") return false;
  const { payment } = state;
  // syncSubscription() grants no year once this row exists, and this makes no
  // row once the year is granted.
  const made = await env.DB.prepare(`insert into unmatched_refunds(charge,license_id,subscription,amount,currency,requested_at)
    select ?,id,?,?,?,? from licenses where id=? and valid_until=? on conflict do nothing`)
    .bind(payment.charge, payment.subscription, payment.amount, payment.currency, new Date().toISOString(),
      license.id, license.valid_until).run();
  if (made.meta.changes !== 1) return false;
  await record(env.DB, { action: "refund_requested", actorKind: actor, licenseId: license.id, subscriptionId: payment.subscription,
    outcome: "pending", providerDetail: "renewal payment that gave no new year" });
  await finishNow(env, payment.charge);
  return true;
}

/** Ask Stripe again for a refund it could not complete. */
export async function retryRefund(env: Env, charge: string): Promise<boolean> {
  const again = await env.DB.prepare("update unmatched_refunds set state='requested',refund=null where charge=? and state='failed'").bind(charge).run();
  if (again.meta.changes !== 1) return false;
  await finishNow(env, charge);
  return true;
}

/** End the subscription and refund what is left of the charge. Safe to repeat. */
export async function finishRefund(env: Env, id: string): Promise<void> {
  const row = await env.DB.prepare("select subscription from unmatched_refunds where charge=? and state='requested'")
    .bind(id).first<{ subscription: string }>();
  if (!row) return;
  const stripe = stripeClient(env);
  const sub = await stripe.subscriptions.retrieve(row.subscription);
  if (!isClosed(sub)) await stripe.subscriptions.cancel(row.subscription, { invoice_now: false, prorate: false });
  const charge = await stripe.charges.retrieve(id);
  if (charge.disputed) {
    await env.DB.prepare("update unmatched_refunds set state='disputed' where charge=? and state='requested'").bind(id).run();
    return;
  }
  // Read first: Stripe forgets an idempotency key after a while, and a refund
  // made in the dashboard counts too.
  const made = await stripe.refunds.list({ charge: id, limit: 100 });
  if (made.has_more) throw Error("Too many refunds to read");
  const standing = made.data.filter((r) => r.status !== "failed" && r.status !== "canceled");
  const left = charge.amount_captured - standing.reduce((sum, r) => sum + r.amount, 0);
  const refund = left > 0
    ? await stripe.refunds.create({ charge: id, amount: left, reason: "requested_by_customer" },
      { idempotencyKey: `bede-unmatched-refund-${id}-${made.data.length}` })
    : standing[0]!;
  // Stripe's notice can arrive before this line, so a later state stays.
  const complete = left <= 0 && standing.every((r) => r.status === "succeeded");
  await env.DB.prepare("update unmatched_refunds set refund=?,state=? where charge=? and state='requested'")
    .bind(refund.id, complete ? "complete" : "started", id).run();
}
