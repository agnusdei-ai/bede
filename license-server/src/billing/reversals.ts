import type { PaymentEvent } from "../adapters/base";
import { sendOperatorAlert } from "../alerts";
import { newOperationId, record } from "../audit/billing_events";
import { entitlementForPlanId } from "../license/entitlements";
import { expectedStripeLivemode, stripeClient } from "../stripe_client";
import type { Env } from "../types";
import { ref } from "./membership";
import { finishNow, settleOrder } from "./payment_refund";

/** A signed notification is only a pointer. Resolve the actual invoice and
 * current refund balance before acting. Never infer scope from a customer. */
export async function reconcileReversal(env: Env, event: PaymentEvent) {
  const stripe = stripeClient(env);
  const live = expectedStripeLivemode(env);
  const refund = event.refund_id ? await stripe.refunds.retrieve(event.refund_id) : null;
  const id = ref(refund?.charge) ?? event.external_charge_id;
  if (!id || (refund && (refund.id !== event.refund_id))) {
    throw Error("Missing verified charge");
  }
  const charge = await stripe.charges.retrieve(id);
  if (charge.id !== id || charge.livemode !== live) throw Error("Wrong charge");
  const intent = ref(charge.payment_intent);
  const operationId = newOperationId();
  async function review(reason: string, subscription?: string, invoice?: string) {
    const result = await env.DB.prepare(`insert or ignore into membership_reviews
      (charge,reason,subscription,invoice) values (?,?,?,?)`)
      .bind(id!, reason, subscription ?? null, invoice ?? null).run();
    if (result.meta.changes) {
      await record(env.DB, { action: event.type === "charge_disputed" ? "dispute_opened" : "refund_received",
        actorKind: "provider_webhook", operationId, subscriptionId: subscription, outcome: "confirmed", providerDetail: reason });
      await sendOperatorAlert(env, { subject: "Bede payment review", lines: [
        `Review ${reason} on charge ${id}. Operation ${operationId}. Do not retry a payment automatically.`,
      ] });
    }
    return { held: 0, review: reason };
  }
  if (!intent || !charge.paid) return review("unmatched charge");
  const payments = await stripe.invoicePayments.list({
    payment: { type: "payment_intent", payment_intent: intent }, status: "paid", limit: 2,
  });
  const payment = payments.data[0];
  const invoiceId = ref(payment?.invoice);
  if (!payment || !invoiceId || payments.has_more || payments.data.length !== 1 ||
      ref(payment.payment.payment_intent) !== intent) return review("unmatched payment");
  const invoice = await stripe.invoices.retrieve(invoiceId);
  const subId = ref(invoice.parent?.subscription_details?.subscription);
  if (!subId) return { held: 0, notBede: true };
  const sub = await stripe.subscriptions.retrieve(subId);
  const customer = ref(charge.customer);
  if (!customer || sub.id !== subId || invoice.id !== invoiceId ||
      invoice.livemode !== live || sub.livemode !== live ||
      ref(invoice.customer) !== customer || ref(sub.customer) !== customer ||
      charge.currency !== invoice.currency) return review("inconsistent billing identity");
  const license = await env.DB.prepare(`select id from licenses where payment_provider='stripe'
    and external_subscription_id=? and external_customer_id=?`).bind(subId, customer).first<{ id: string }>();
  if (env.SANDBOX_SESSIONS && !license) return { held: 0, notBede: true };
  if (!license && !entitlementForPlanId(sub.metadata.bede_plan)) return { held: 0, notBede: true };
  if (ref(sub.latest_invoice) !== invoiceId) return review("prior term", subId, invoiceId);
  const dispute = event.type === "charge_disputed" || charge.disputed;
  const refunds = await stripe.refunds.list({ charge: id, limit: 100 });
  let total = 0;
  let failed = refund?.status === "failed" || event.refund_failed;
  let pending = refunds.has_more;
  for (const item of refunds.data) {
    if (ref(item.charge) !== id || item.currency !== charge.currency)
      return review("inconsistent refund", subId, invoiceId);
    if (item.status === "succeeded") total += item.amount;
    else if (item.status === "failed") failed = true;
    else if (item.status !== "canceled") pending = true;
  }
  if (failed) {
    await review("failed refund", subId, invoiceId);
    await env.DB.prepare(`update contract_cancellations set state='refund_failed'
      where charge=? and refund_id is ? and state in ('refund_started','refunded')`).bind(id, refund?.id ?? null).run();
  }
  // Ours is the refund on record, not an earlier one that failed before it.
  for (const item of refunds.data) {
    if (item.status === "failed" || item.status === "canceled") await env.DB.prepare(
      "update unmatched_refunds set state='failed' where charge=? and refund=? and state in ('started','complete')").bind(id, item.id).run();
  }
  // An order Bede never issued: its household must be free to buy again
  // whoever refunded or disputed the payment.
  const order = { operation: sub.metadata.bede_operation ?? "", customer };
  const unissued = { subscription: subId, charge: id, amount: charge.amount_captured, currency: charge.currency };
  if (dispute && !license && await settleOrder(env, order, unissued)) await finishNow(env, id);
  if (dispute || pending || !charge.refunded || total <= 0 || total !== charge.amount_refunded ||
      total !== charge.amount_captured || total !== invoice.amount_paid || total !== payment.amount_paid) {
    // Our own refund, still on its way: nothing to review or hold.
    if (pending && !dispute && !refunds.has_more && await env.DB.prepare(
      `select 1 from contract_cancellations where charge=? and state in ('signed','refund_started') and ?=0
       union all select 1 from unmatched_refunds where charge=? and state in ('requested','started')`).bind(id, Number(failed), id).first())
      return { held: 0, pending: true };
    const reason = dispute ? "dispute" : failed ? "failed refund" : pending ? "pending refund" : "partial refund";
    const result = await review(reason, subId, invoiceId);
    if (!license) return result;
    await env.DB.prepare(`update licenses set hold_reason=?,hold_since=?,hold_operation_id=?
      where id=? and hold_reason is null`).bind(dispute ? "dispute" : "refund", new Date().toISOString(),
        operationId, license.id).run();
    return { ...result, held: 1 };
  }
  // Block a stale issuance first. A failure stopping renewal releases the
  // webhook claim and a retry repeats the same idempotent provider request.
  await env.DB.prepare(`insert or ignore into ended_subscriptions values ('stripe',?,'refunded',?)`)
    .bind(subId, new Date().toISOString()).run();
  const revoked = await env.DB.prepare(`update licenses set status='revoked',revoked_by='refund'
    where payment_provider='stripe' and external_subscription_id=? and external_customer_id=?
    and (status='active' or revoked_by='provider_dunning') returning id`)
    .bind(subId, customer).first<{ id: string }>();
  if (revoked) await record(env.DB, { action: "license_revoked", actorKind: "provider_webhook",
    operationId, licenseId: revoked.id, subscriptionId: subId, outcome: "confirmed", providerDetail: "full refund" });
  // Ended at Stripe even when its renewal was already off, so nothing about a
  // refunded membership is left live there.
  if (!["canceled","incomplete_expired"].includes(sub.status)) {
    const stopped = await stripe.subscriptions.cancel(subId, { invoice_now: false, prorate: false });
    if (stopped.id !== subId || stopped.status !== "canceled") throw Error("Renewal stop not confirmed");
  }
  await env.DB.prepare(`update contract_cancellations set state='refunded',refunded_at=?
    where charge=? and state<>'refunded'`).bind(new Date().toISOString(), id).run();
  if (!license) await settleOrder(env, order, unissued);
  await env.DB.prepare("update unmatched_refunds set state='complete',refund=coalesce(refund,?) where charge=?")
    .bind(refund?.id ?? refunds.data.find((item) => item.status === "succeeded")!.id, id).run();
  return { held: 0, refunded: true };
}
