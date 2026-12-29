/**
 * Cancelling a membership contract in its first 30 days (decision 72).
 *
 * The order is fixed: record the signed form, stop the renewal, then refund.
 * Each step is confirmed by Stripe before the next, and an interrupted one is
 * finished by the 15-minute cron, never by asking the family again. The row's
 * unique keys and Stripe's idempotency key keep it to one refund.
 *
 * Ending access is not done here. billing/reversals.ts does it once Stripe
 * confirms the whole refund, however the refund began.
 */

import type Stripe from "stripe";
import { sendOperatorAlert } from "../alerts";
import { maskEmail, record, type ActorKind } from "../audit/billing_events";
import { contractCancelledEmail, createResendClient, sendFailureReason } from "../email/resend";
import { expectedStripeLivemode, stripeClient } from "../stripe_client";
import type { Env } from "../types";
import { ref } from "./membership";
import { reconcileReversal } from "./reversals";
import { stripeProvider } from "./subscription";

export const CONTRACT_DAYS = 30;
const MAX_EMAIL_ATTEMPTS = 6;
/** What the adult signs. Stored with each form, so a later edit here never
 * changes what an earlier family agreed to. */
export const CONTRACT_STATEMENT =
  "I am canceling my Bede contract within the first 30 days. My family will not be enrolling in Bede.";

export type ContractState = "signed" | "refund_started" | "refunded" | "refund_failed" | "review";

export interface ContractRow {
  id: string;
  license_id: string;
  subscription: string;
  charge: string;
  amount: number;
  currency: string;
  signed_name: string;
  statement: string;
  signed_at: string;
  deadline_at: string;
  actor_kind: ActorKind;
  feedback: string | null;
  state: ContractState;
  renewal_stopped_at: string | null;
  refund_id: string | null;
  email_sent_at: string | null;
  email_attempts: number;
  alerted_state: string | null;
}

export type Eligibility =
  | { kind: "eligible"; charge: string; amount: number; currency: string; deadlineIso: string }
  | { kind: "ended"; deadlineIso: string }
  /** Something here a page must not decide: the owner reviews it. */
  | { kind: "review" };

export async function contractFor(db: D1Database, licenseId: string): Promise<ContractRow | null> {
  return db.prepare("select * from contract_cancellations where license_id=?").bind(licenseId).first<ContractRow>();
}

/** Read from Stripe on every call. A later term, a second or unpaid invoice, a
 * credit, a dispute or an earlier refund is never handled automatically. */
export async function contractEligibility(
  env: Env, licenseId: string, subscriptionId: string, nowMs = Date.now(),
): Promise<Eligibility> {
  const stripe = stripeClient(env);
  const live = expectedStripeLivemode(env);
  const license = await env.DB.prepare(`select l.external_customer_id as customer, l.tier, l.status,
      (select min(first_seen_at) from activations a where a.license_id=l.id) as activated
      from licenses l where l.id=? and l.external_subscription_id=?`)
    .bind(licenseId, subscriptionId).first<{ customer: string | null; tier: string; status: string; activated: string | null }>();
  const sub = await stripe.subscriptions.retrieve(subscriptionId);
  const invoices = await stripe.invoices.list({ subscription: subscriptionId, limit: 10 });
  const billed = invoices.data.filter((i) => i.status !== "void");
  const invoice = billed[0];
  const paidAt = invoice?.status_transitions?.paid_at;
  if (!license?.customer || license.tier !== "core" || sub.id !== subscriptionId || sub.livemode !== live ||
      ref(sub.customer) !== license.customer) return { kind: "review" };

  // Decision 70 counts from the later of payment and activation. An
  // installation that never checks in has no activation here, so its 30 days
  // count from the payment, which is when the key was sent. A renewed
  // membership is always past them. Neither is something for a person.
  const first = invoices.data.filter((i) => i.billing_reason === "subscription_create" && i.status === "paid")[0];
  const started = Math.max((first?.status_transitions?.paid_at ?? 0) * 1000, Date.parse(license.activated ?? "") || 0);
  const renewed = billed.filter((i) => i.billing_reason === "subscription_cycle").map((i) => i.created * 1000);
  const deadlineMs = Math.min(first || !renewed.length ? started + CONTRACT_DAYS * 86_400_000 : Infinity, ...renewed);
  if (renewed.length || (first && nowMs >= deadlineMs)) return { kind: "ended", deadlineIso: new Date(deadlineMs).toISOString() };
  if (license.status !== "active" || sub.status !== "active") return { kind: "review" };
  if (!invoice || !paidAt || invoices.has_more || billed.length !== 1 || invoice.status !== "paid" ||
      invoice.billing_reason !== "subscription_create" || invoice.livemode !== live ||
      ref(invoice.customer) !== license.customer || invoice.amount_paid <= 0 ||
      invoice.total !== invoice.amount_due || invoice.amount_paid !== invoice.total) return { kind: "review" };

  const payments = await stripe.invoicePayments.list({ invoice: invoice.id, status: "paid", limit: 2 });
  const payment = payments.data[0];
  const intentId = ref(payment?.payment.payment_intent);
  if (!payment || !intentId || payments.has_more || payments.data.length !== 1 ||
      payment.amount_paid !== invoice.total) return { kind: "review" };
  const charge = (await stripe.paymentIntents.retrieve(intentId, { expand: ["latest_charge"] })).latest_charge;
  if (!charge || typeof charge === "string" || !charge.paid || charge.disputed || charge.amount_refunded !== 0 ||
      charge.livemode !== live || ref(charge.customer) !== license.customer ||
      charge.amount_captured !== invoice.total || charge.currency !== invoice.currency) return { kind: "review" };
  return { kind: "eligible", charge: charge.id, amount: invoice.total, currency: invoice.currency,
    deadlineIso: new Date(deadlineMs).toISOString() };
}

/** Record the signed form. The first one wins; a repeat returns that row. */
export async function signContract(env: Env, input: {
  licenseId: string; subscriptionId: string; email: string; actorKind: ActorKind; name: string;
  feedback: string | null; eligible: Extract<Eligibility, { kind: "eligible" }>;
}): Promise<ContractRow> {
  const id = crypto.randomUUID();
  const { charge, amount, currency, deadlineIso } = input.eligible;
  const made = await env.DB.prepare(`insert into contract_cancellations
    (id,license_id,subscription,charge,amount,currency,signed_name,statement,signed_at,deadline_at,actor_kind,feedback)
    values (?,?,?,?,?,?,?,?,?,?,?,?) on conflict do nothing`)
    .bind(id, input.licenseId, input.subscriptionId, charge, amount, currency, input.name, CONTRACT_STATEMENT,
      new Date().toISOString(), deadlineIso, input.actorKind, input.feedback).run();
  const row = await contractFor(env.DB, input.licenseId);
  if (!row) throw Error("Signed cancellation was not recorded");
  if (made.meta.changes === 1) {
    await record(env.DB, { action: "contract_cancelled", actorKind: input.actorKind, actorDetail: maskEmail(input.email),
      licenseId: input.licenseId, subscriptionId: input.subscriptionId, outcome: "pending", requestId: id });
  }
  return row;
}

async function refundOnce(stripe: Stripe, row: ContractRow): Promise<Stripe.Refund | null> {
  // Asked first: Stripe forgets an idempotency key after a while, and a refund
  // made by hand must not be followed by ours.
  const made = await stripe.refunds.list({ charge: row.charge, limit: 100 });
  const ours = made.data.find((r) => r.metadata?.bede_contract_cancellation === row.id);
  if (ours) return ours;
  if (made.has_more || made.data.some((r) => r.status !== "failed" && r.status !== "canceled")) return null;
  return stripe.refunds.create(
    { charge: row.charge, amount: row.amount, reason: "requested_by_customer", metadata: { bede_contract_cancellation: row.id } },
    { idempotencyKey: `bede-contract-cancellation-${row.id}` },
  );
}

/** Take the next steps that are not done. Safe to call again at any time.
 * Never throws: what did not happen stays unsaid and is tried again. */
export async function advanceContract(env: Env, start: ContractRow): Promise<ContractRow> {
  const db = env.DB;
  try {
    const stripe = stripeClient(env);
    if (start.state === "signed") {
      const provider = stripeProvider(env);
      const stopped = (sub: { id: string; status: string; cancel_at_period_end: boolean } | null | undefined) =>
        sub?.id === start.subscription && (sub.status === "canceled" || sub.cancel_at_period_end);
      if (!stopped((await provider.read(start.subscription))?.subscription) &&
          !stopped(await provider.cancelAtPeriodEnd(start.subscription))) {
        throw Error("Renewal stop not confirmed");
      }
      await db.prepare("update contract_cancellations set renewal_stopped_at=coalesce(renewal_stopped_at,?) where id=?")
        .bind(new Date().toISOString(), start.id).run();

      const refund = await refundOnce(stripe, start);
      if (!refund || ref(refund.charge) !== start.charge || refund.amount !== start.amount ||
          refund.currency !== start.currency) {
        await db.prepare("update contract_cancellations set state='review' where id=? and state='signed'").bind(start.id).run();
      } else {
        const failed = refund.status === "failed" || refund.status === "canceled";
        // Stripe's notice can arrive before this line, so a later state stays.
        const moved = await db.prepare(`update contract_cancellations set refund_id=?,refund_started_at=?,
          state=case when state='signed' then ? else state end where id=? and refund_id is null`)
          .bind(refund.id, new Date().toISOString(), failed ? "refund_failed" : "refund_started", start.id).run();
        if (moved.meta.changes === 1) {
          await record(db, { action: "refund_requested", actorKind: start.actor_kind, licenseId: start.license_id,
            subscriptionId: start.subscription, outcome: failed ? "failed" : "pending", requestId: start.id });
        }
      }
    } else if (start.state === "refund_started" && start.refund_id) {
      // The webhook normally does this. A lost one must not leave a refunded
      // family with access or an unfinished record.
      const refund = await stripe.refunds.retrieve(start.refund_id);
      if (refund.status === "succeeded" || refund.status === "failed") {
        await reconcileReversal(env, { external_event_id: `contract:${start.id}`, type: "charge_refunded", provider: "stripe",
          external_customer_id: "", external_subscription_id: start.subscription, external_charge_id: start.charge,
          refund_id: start.refund_id, refund_failed: refund.status === "failed" });
      }
    }
  } catch (err) {
    console.error(`[license-server] contract cancellation ${start.id} not finished: ${err instanceof Error ? err.name : "error"}`);
  }
  const row = (await contractFor(db, start.license_id)) ?? start;
  await tell(env, row);
  return (await contractFor(db, start.license_id)) ?? row;
}

/** One email to the family once the refund has started; one alert to the owner
 * for each state that needs a person. */
async function tell(env: Env, row: ContractRow): Promise<void> {
  if (row.refund_id && row.state !== "refund_failed" && row.state !== "review" &&
      !row.email_sent_at && row.email_attempts < MAX_EMAIL_ATTEMPTS) {
    const now = new Date().toISOString();
    const mine = await env.DB.prepare(`update contract_cancellations set email_sent_at=?,email_attempts=email_attempts+1
      where id=? and email_sent_at is null`).bind(now, row.id).run();
    if (mine.meta.changes === 1) {
      try {
        const to = await env.DB.prepare(`select c.email from customers c join licenses l on l.customer_id=c.id where l.id=?`)
          .bind(row.license_id).first<{ email: string }>();
        await createResendClient(env).send({ to: to!.email, ...contractCancelledEmail({
          statement: row.statement, signedName: row.signed_name, signedAtIso: row.signed_at, amount: row.amount,
          currency: row.currency, refunded: row.state === "refunded", reference: row.id }) });
      } catch (err) {
        console.error(`[license-server] contract cancellation ${row.id}: email failed (${sendFailureReason(err)})`);
        await env.DB.prepare("update contract_cancellations set email_sent_at=null where id=? and email_sent_at=?")
          .bind(row.id, now).run();
      }
    }
  }
  const overdue = row.state === "signed" && Date.now() - Date.parse(row.signed_at) > 3_600_000;
  if ((overdue || row.state === "review" || row.state === "refund_failed") && row.alerted_state !== row.state) {
    const sent = await sendOperatorAlert(env, { subject: "Bede: a 30-day cancellation needs you", lines: [
      `Cancellation ${row.id} is "${row.state}". The family signed it in time and has not been refunded by Bede.`,
      "Check the payment in Stripe before refunding by hand, so the family is not refunded twice.",
    ] });
    if (sent === "sent") await env.DB.prepare("update contract_cancellations set alerted_state=? where id=?")
      .bind(row.state, row.id).run();
  }
}

/** Every 15 minutes: finish what a request could not. */
export async function finishContractCancellations(env: Env): Promise<number> {
  const open = await env.DB.prepare(`select * from contract_cancellations
    where state in ('signed','refund_started')
      or (email_sent_at is null and state='refunded' and email_attempts<?)
      or (state in ('review','refund_failed') and alerted_state is not state)
    order by signed_at limit 50`).bind(MAX_EMAIL_ATTEMPTS).all<ContractRow>();
  for (const row of open.results) await advanceContract(env, row);
  return open.results.length;
}
