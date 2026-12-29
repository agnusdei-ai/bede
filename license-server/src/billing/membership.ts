import { renewalStopped } from "./subscription";
import type Stripe from "stripe";
import { RECOVERY_DAYS } from "../config";
import type { Env } from "../types";
import { expectedStripeLivemode, stripeClient } from "../stripe_client";

export function ref(value: string | { id: string } | null | undefined) {
  return typeof value === "string" ? value : value?.id;
}

interface Order {
  operation: string;
  household: string;
  session: string;
  customer: string;
  subscription: string | null;
  plan: string;
  price: string;
  currency: string;
  total: number;
  subtotal: number;
}

type PendingOrder = Pick<Order, "operation" | "customer" | "session" | "total" | "plan"> & { expires: number };

export type CheckoutState =
  | { kind: "none" }
  /** Unpaid and still payable at Stripe. */
  | { kind: "open"; url: string; order: PendingOrder }
  /** Stripe finished the checkout. `subscription` is what to sync. */
  | { kind: "complete"; subscription: string | null; order: PendingOrder }
  /** Not a state this code may sell over. */
  | { kind: "blocked" };

async function pendingOrders(env: Env, household: string) {
  return (await env.DB.prepare(`select operation,customer,session,expires,total,plan from reserved_membership_orders
    where household=? and subscription is null limit 2`).bind(household).all<PendingOrder>()).results;
}

function isOurs(env: Env, session: Stripe.Checkout.Session, order: PendingOrder): boolean {
  return session.id === order.session && session.mode === "subscription" &&
    session.livemode === expectedStripeLivemode(env) && ref(session.customer) === order.customer &&
    session.metadata?.bede_operation === order.operation;
}

const endedUnpaid = (session: Stripe.Checkout.Session): boolean =>
  session.status === "expired" && session.payment_status === "unpaid" && session.subscription === null;

/** Free the household to buy again. Only for a session Stripe read back as
 * expired and unpaid; the order row stays for the audit. */
async function release(env: Env, household: string, order: PendingOrder): Promise<boolean> {
  const released = await env.DB.prepare(`insert into unpaid_checkout_releases(operation,verified_at)
    select operation,unixepoch() from reserved_membership_orders
    where household=? and operation=? and customer=? and session=? and subscription is null on conflict do nothing`)
    .bind(household, order.operation, order.customer, order.session).run();
  return released.meta.changes === 1;
}

/** Where a household's unfinished checkout is, as Stripe says now. An expired
 * unpaid one is released on the way. */
export async function checkoutState(env: Env, household: string): Promise<CheckoutState> {
  const pending = await pendingOrders(env, household);
  if (!pending.length) return { kind: "none" };
  const order = pending[0]!;
  if (pending.length !== 1) return { kind: "blocked" };
  const session = await stripeClient(env).checkout.sessions.retrieve(order.session);
  if (!isOurs(env, session, order)) return { kind: "blocked" };
  if (session.status === "open" && session.url) return { kind: "open", url: session.url, order };
  if (session.status === "complete") return { kind: "complete", subscription: ref(session.subscription) ?? null, order };
  if (endedUnpaid(session)) {
    await release(env, household, order);
    return { kind: "none" };
  }
  return { kind: "blocked" };
}

/** Close an open, unpaid checkout so the family can start again. False when
 * Stripe did not confirm it, for example because it was paid meanwhile. */
export async function abandonCheckout(env: Env, household: string): Promise<boolean> {
  const state = await checkoutState(env, household);
  if (state.kind !== "open") return state.kind === "none";
  const sessions = stripeClient(env).checkout.sessions;
  await sessions.expire(state.order.session).catch(() => null);
  const after = await sessions.retrieve(state.order.session);
  return isOurs(env, after, state.order) && endedUnpaid(after) && release(env, household, state.order);
}

/** Expiry is a prompt to check Stripe, never permission to sell again.
 * Checkout may have completed before expiry with payment still processing.
 * Only release the exact terminal unpaid session, retaining its audit row. */
export async function pendingCheckout(env: Env, household: string): Promise<boolean> {
  const pending = await pendingOrders(env, household);
  if (!pending.length) return false;
  const order = pending[0]!;
  if (pending.length !== 1 || order.expires > Math.floor(Date.now() / 1000)) return true;
  const session = await stripeClient(env).checkout.sessions.retrieve(order.session);
  if (!isOurs(env, session, order) || !endedUnpaid(session)) return true;
  return !await release(env, household, order);
}

/** The household's paid subscription that has not ended, if it has one. */
export async function currentSubscription(env: Env, household: string): Promise<string | null> {
  const row = await env.DB.prepare(`select o.subscription from reserved_membership_orders o where o.household=?
    and o.subscription is not null and not exists (select 1 from ended_subscriptions e
      where e.payment_provider='stripe' and e.external_subscription_id=o.subscription) limit 1`)
    .bind(household).first<{ subscription: string }>();
  return row?.subscription ?? null;
}

/** Account credit Stripe used on a renewal: what lowers amount_due below the
 * total. A first purchase has none. */
export function renewalCredit(invoice: Stripe.Invoice): number {
  if (invoice.billing_reason !== "subscription_cycle") return 0;
  return Math.max(0, (invoice.ending_balance ?? 0) - (invoice.starting_balance ?? 0));
}

/** Do not interpret a dashboard tag, redirect or paid-by-credit invoice as
 * proof of purchase. Historical subscriptions retain their original terms. */
export async function verifyOrder(env: Env, sub: Stripe.Subscription, invoice: Stripe.Invoice) {
  const operation = sub.metadata.bede_operation;
  const cutover = await env.DB.prepare("select starts from membership_cutover").first<{ starts: number }>();
  if (!env.SANDBOX_SESSIONS && cutover && sub.created > 0 && sub.created < cutover.starts) return true;
  if (!operation || sub.status !== "active") return false;
  const order = await env.DB.prepare("select * from reserved_membership_orders where operation=?")
    .bind(operation).first<Order>();
  const live = expectedStripeLivemode(env);
  const item = sub.items.data[0];
  const line = invoice.lines?.data[0];
  if (!order || !item || !line || sub.items.has_more || sub.items.data.length !== 1 ||
      invoice.lines.has_more || invoice.lines.data.length !== 1 ||
      sub.livemode !== live || invoice.livemode !== live ||
      ref(sub.customer) !== order.customer || ref(invoice.customer) !== order.customer ||
      ref(invoice.parent?.subscription_details?.subscription) !== sub.id ||
      (order.subscription && order.subscription !== sub.id) ||
      sub.metadata.bede_plan !== order.plan || item.price.id !== order.price ||
      ref(line.pricing?.price_details?.price) !== order.price || item.quantity !== 1 ||
      line.quantity !== 1 || line.period.end !== item.current_period_end ||
      line.period.start !== item.current_period_start || item.price.unit_amount !== order.subtotal ||
      invoice.currency !== order.currency || invoice.subtotal !== order.subtotal ||
      invoice.total !== invoice.amount_due + renewalCredit(invoice) || invoice.total < order.subtotal ||
      invoice.status !== "paid" || invoice.amount_paid !== invoice.amount_due || invoice.total <= 0) return false;

  const stripe = stripeClient(env);
  if (invoice.billing_reason === "subscription_create") {
    const session = await stripe.checkout.sessions.retrieve(order.session);
    if (session.status !== "complete" || session.payment_status !== "paid" ||
        session.mode !== "subscription" || session.livemode !== live ||
        ref(session.subscription) !== sub.id || ref(session.customer) !== order.customer ||
        session.currency !== order.currency || session.amount_total !== order.total ||
        invoice.total !== order.total) return false;
  } else if (invoice.billing_reason !== "subscription_cycle" || order.subscription !== sub.id) return false;
  // A renewal paid in full from account credit has no card payment to check.
  else if (invoice.amount_due === 0) return true;

  const payments = await stripe.invoicePayments.list({ invoice: invoice.id, status: "paid", limit: 2 });
  const payment = payments.data[0];
  const intentId = ref(payment?.payment.payment_intent);
  if (!payment || !intentId || payments.has_more || payments.data.length !== 1 ||
      payment.amount_paid !== invoice.amount_due || ref(payment.invoice) !== invoice.id) return false;
  const intent = await stripe.paymentIntents.retrieve(intentId, { expand: ["latest_charge"] });
  const charge = intent.latest_charge;
  if (!charge || typeof charge === "string" || !charge.paid || charge.disputed ||
      charge.refunded || charge.livemode !== live || ref(charge.customer) !== order.customer ||
      charge.amount_captured !== invoice.amount_due || charge.currency !== order.currency ||
      ref(charge.payment_intent) !== intentId || intent.status !== "succeeded" ||
      intent.livemode !== live || intent.currency !== order.currency ||
      intent.amount_received !== invoice.amount_due || ref(intent.customer) !== order.customer) return false;
  const bound = await env.DB.prepare(
    `update membership_orders set subscription=? where operation=?
       and not exists (select 1 from unpaid_checkout_releases r where r.operation=membership_orders.operation)
       and (subscription=? or (subscription is null and not exists (
         select 1 from reserved_membership_orders other where other.household=membership_orders.household
           and other.operation<>membership_orders.operation
           and not exists (select 1 from ended_subscriptions e where e.payment_provider='stripe'
             and e.external_subscription_id=other.subscription)
       ))) returning household`
  ).bind(sub.id, operation, sub.id).first();
  return !!bound;
}

const DAY = 86400;
/** Only a recorded failed renewal matching the prior paid term extends access. */
export function recoveryEnd(row: { status: string; valid_until: string | null; due: number | null }) {
  if (!row.due || row.status !== "active" || Date.parse(row.valid_until ?? "") !== row.due * 1000)
    return null;
  return (row.due + RECOVERY_DAYS * DAY) * 1000;
}

/** What an active license's paid-through date may be told as. While renewal is
 * on, access runs RECOVERY_DAYS past it, so the hour or so Stripe takes to
 * charge a renewal never stops lessons. Once renewal is off it is exact. */
export function accessEnd(row: { status: string; valid_until: string | null; due: number | null; stopped: number | null }): string | null {
  const recovery = recoveryEnd(row);
  if (recovery !== null) return new Date(recovery).toISOString();
  if (row.status !== "active" || row.valid_until === null || row.stopped !== 0) return row.valid_until;
  return new Date(Date.parse(row.valid_until) + RECOVERY_DAYS * DAY * 1000).toISOString();
}

export interface Renewal {
  invoice: string;
  due: number;
  founding: boolean;
}

/** Use the unpaid service period start for automatic annual renewals.
 * Never infer a first payment failure or a canceled renewal as grace. */
export function failedRenewal(sub: Stripe.Subscription): Renewal | undefined {
  const i = sub.latest_invoice;
  if (!i || typeof i === "string" || i.billing_reason !== "subscription_cycle" ||
      i.collection_method !== "charge_automatically" || i.amount_due <= 0 || !i.attempted ||
      !["open", "uncollectible"].includes(i.status ?? "") || renewalStopped(sub) ||
      ref(i.customer) !== ref(sub.customer) || ref(i.parent?.subscription_details?.subscription) !== sub.id)
    return;
  const due = i.lines?.data[0]?.period.start;
  if (!due || !Number.isSafeInteger(due) || due <= 0 || i.lines.data.length !== 1 ||
      i.lines.has_more || due !== sub.items.data[0]?.current_period_start) return;
  return { invoice: i.id, due, founding: sub.metadata.bede_plan === "family_founding_annual" };
}

export async function recover(env: Env, subscription: string, renewal: Renewal) {
  const now = Math.floor(Date.now() / 1000);
  if (now < renewal.due) return false;
  // Previous paid-through must meet this invoice exactly. A retry cannot
  // reset the timer or grant grace on an unpaid first purchase.
  await env.DB.prepare(`insert into membership_recovery(subscription, invoice, due, founding)
    select ?,?,?,? from licenses where external_subscription_id=? and payment_provider='stripe'
    and status='active' and valid_until=? on conflict do nothing`)
    .bind(subscription, renewal.invoice, renewal.due, Number(renewal.founding), subscription,
      new Date(renewal.due * 1000).toISOString()).run();
  const row = await env.DB.prepare("select due from membership_recovery where subscription=? and invoice=?")
    .bind(subscription, renewal.invoice).first<{ due: number }>();
  if (!row) return false;
  // Unknown fault or unconfirmed final notice always protects the rate.
  await env.DB.prepare(`update membership_recovery set released=1 where subscription=? and invoice=?
    and founding=1 and fault_clear=1 and notice_sent between due and ? and due<=?`)
    .bind(subscription, renewal.invoice, now, now - 30 * DAY).run();
  return true;
}
