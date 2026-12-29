import { failedRenewal, recover, recoveryEnd, renewalCredit, verifyOrder, type Renewal } from "./billing/membership";
/**
 * One step decides what a paid licence is: read the subscription from Stripe
 * as it is now, and make the licence match it.
 *
 * Webhooks, the hourly reconciliation and the operator's resync all call
 * `syncSubscription`, so the order in which events arrive, a duplicate, or an
 * event that never arrives changes nothing about the result. Status maps to
 * licence state like this:
 *
 *   active after settlement -> active through the paid period.
 *                              The first such sync issues the licence and
 *                              emails the key.
 *   failed annual renewal   -> seven days of recovery from the due time.
 *   canceled,
 *   incomplete_expired      -> revoked by the provider, for good: both are
 *                              terminal in Stripe, so the subscription is
 *                              remembered as ended and a later stale read
 *                              never issues or reactivates.
 *   unpaid                  -> revoked for the failed payment; paying it
 *                              reactivates the licence.
 *   incomplete, paused, ... -> nothing issued, nothing changed.
 *
 * A subscription without Bede's plan tag (`metadata.bede_plan`), and with no
 * licence here, belongs to another product on the same Stripe account:
 * nothing is stored. A licence Bede already holds is acted on whatever the tag
 * says. valid_until only ever moves forward. The
 * entitlement comes from that tag, never from the price, so a family who
 * bought on an older price is still issued.
 *
 * Two syncs of one new subscription cannot make two licences: the insert
 * relies on the unique index on (payment_provider, external_subscription_id)
 * and only the sync whose insert lands sends the email. Only a revocation for
 * a failed payment is ever lifted by a sync.
 */

import type Stripe from "stripe";
import type { Env } from "./types";
import { PLAN_METADATA_KEY } from "./pricing";
import { entitlementForPlanId } from "./license/entitlements";
import { mintPaidLicenseKey, upsertCustomer, type Logger } from "./license/issue";
import { deliverUnsentKey, deliverWithLedger, getDelivery, templateFor, type DeliveryOutcome } from "./delivery";
import { ensureTermKey } from "./license/renew";
import { askToClose, closeSubscription } from "./billing/closing";
import { refundRenewal } from "./billing/payment_refund";
import { queueNotice } from "./notices";
import { renewalBill, renewalStopped } from "./billing/subscription";
import { holdIfCustomerFlagged } from "./billing/holds";
import { maskEmail, newOperationId, record as recordBillingEvent, type ActorKind } from "./audit/billing_events";
import { sendOperatorAlert } from "./alerts";
import { isStripeNotFound, stripeClient } from "./stripe_client";

/** The fields of a Stripe subscription a sync reads. */
export interface SubscriptionState {
  readonly id: string;
  readonly status: string;
  /** metadata.bede_plan; null when absent. */
  readonly plan: string | null;
  readonly customerId: string;
  readonly customerEmail: string | null;
  /** Unix seconds; null when Stripe did not say. */
  readonly currentPeriodEnd: number | null;
  readonly renewal?: Renewal;
  /** A positive invoice is paid in full. Null when Stripe did
   * not say (the invoice was not expanded). Only true issues or reactivates. */
  readonly latestInvoicePaid: boolean | null;
  /** The next renewal is off. */
  readonly renewalStopped?: boolean;
  /** Stripe ended it because the renewal was never paid. */
  readonly endedForNonpayment?: boolean;
  /** Paid, but the payment does not match the order it was sold under. */
  readonly orderMismatch?: boolean;
  /** The bill for the period that has just begun (renewalBill). */
  readonly renewalBill?: "paid" | "unpaid" | null;
  readonly invoiceId?: string;
}

export type SyncOutcome =
  /** Stripe has no such subscription. */
  | "not_found"
  /** No Bede plan tag: another product's subscription. Nothing stored. */
  | "not_bede"
  /** A plan tag pricing.json does not issue a licence for. Nothing stored. */
  | "unknown_plan"
  | "issued"
  /** valid_until moved to Stripe's period end. */
  | "updated"
  /** A provider revocation lifted: the subscription is active again. */
  | "reactivated"
  | "revoked"
  /** Paid, but the licence stays revoked (operator, refund or dispute). */
  | "kept_revoked"
  | "unchanged"
  /** Live, but nothing to issue to: no customer email, or no period end. */
  | "incomplete_data"
  /** Reads live, but Stripe reported it cancelled earlier: a stale read. */
  | "ended"
  /** Live, but its latest invoice is not paid yet (a bank debit still
   * processing): nothing issued until the money has arrived. */
  | "awaiting_payment";

export interface SyncResult {
  readonly outcome: SyncOutcome;
  readonly operationId: string;
  readonly licenseId?: string;
  readonly delivery?: DeliveryOutcome["status"] | "withheld";
}

export interface SyncOptions {
  readonly actor: ActorKind;
  /** Test seam and reconciliation shortcut: the subscription, already read. */
  readonly state?: SubscriptionState | null;
  readonly logger?: Logger;
}

export const LIVE_STATUSES: ReadonlySet<string> = new Set(["active"]);
export const ENDED_STATUSES: ReadonlySet<string> = new Set(["canceled", "unpaid", "incomplete_expired"]);

/** Statuses Stripe never leaves. A licence revoked for one is never lifted
 * by a sync, and a subscription seen in one is never issued. */
export const TERMINAL_STATUSES: ReadonlySet<string> = new Set(["canceled", "incomplete_expired"]);

/** The one revocation a sync may lift: a failed payment, when Stripe says the
 * subscription is active again. Everything else (operator, refund, dispute,
 * cancellation) stays until an operator decides. */
const REACTIVATABLE: ReadonlySet<string> = new Set(["provider_dunning"]);

export { newOperationId };

function quietLogger(): Logger {
  return {
    info: (message) => console.log(`[license-server] ${message}`),
    error: (message) => console.error(`[license-server] ${message}`),
  };
}

/** Translate Stripe's object. The period end has lived on the subscription
 * items since API version 2025-03-31; the latest item end is taken. */
export function stateFromStripe(sub: Stripe.Subscription): SubscriptionState {
  const customer = sub.customer as string | Stripe.Customer | Stripe.DeletedCustomer;
  const customerId = typeof customer === "string" ? customer : customer.id;
  const customerEmail =
    typeof customer === "object" && !("deleted" in customer && customer.deleted)
      ? ((customer as Stripe.Customer).email ?? null)
      : null;
  const itemEnds = (sub.items?.data ?? [])
    .map((item) => (item as { current_period_end?: number }).current_period_end)
    .filter((end): end is number => typeof end === "number" && end > 0);
  const legacyEnd = (sub as unknown as { current_period_end?: number }).current_period_end;
  const end = itemEnds.length > 0 ? Math.max(...itemEnds) : typeof legacyEnd === "number" ? legacyEnd : null;
  const plan = sub.metadata?.[PLAN_METADATA_KEY];
  return {
    id: sub.id,
    status: sub.status,
    plan: typeof plan === "string" && plan.length > 0 ? plan : null,
    customerId,
    customerEmail: customerEmail && customerEmail.length > 0 ? customerEmail : null,
    currentPeriodEnd: end,
    renewal: failedRenewal(sub),
    latestInvoicePaid: invoicePaid(sub.latest_invoice),
    renewalStopped: renewalStopped(sub),
    endedForNonpayment: sub.cancellation_details?.reason === "payment_failed",
    renewalBill: renewalBill(sub),
    invoiceId: typeof sub.latest_invoice === "object" ? sub.latest_invoice?.id : undefined,
  };
}

/** Money that has arrived: a positive amount paid in full, or a renewal paid
 * from the credit on the family's account.
 * An unexpanded (string) or absent invoice is not evidence of payment. */
function invoicePaid(invoice: string | Stripe.Invoice | null | undefined): boolean | null {
  if (!invoice || typeof invoice === "string") return null;
  return invoice.status === "paid" && invoice.amount_paid === invoice.amount_due &&
    (invoice.amount_due > 0 || (invoice.total > 0 && renewalCredit(invoice) === invoice.total));
}

async function retrieve(env: Env, subscriptionId: string): Promise<SubscriptionState | null> {
  try {
    const sub = await stripeClient(env).subscriptions.retrieve(subscriptionId, { expand: ["customer", "latest_invoice"] });
    const state = stateFromStripe(sub);
    const invoice = sub.latest_invoice;
    if (state.status === "active" && invoice && typeof invoice !== "string" &&
        (state.latestInvoicePaid ? !(await verifyOrder(env, sub, invoice)) : state.renewalBill === "paid")) {
      return { ...state, latestInvoicePaid: false, orderMismatch: true };
    }
    return state;
  } catch (err) {
    if (isStripeNotFound(err)) return null;
    throw err;
  }
}

interface LicenceRow {
  id: string;
  status: string;
  revoked_by: string | null;
  valid_until: string | null;
}

export async function syncSubscription(env: Env, subscriptionId: string, options: SyncOptions): Promise<SyncResult> {
  const operationId = newOperationId();
  const logger = options.logger ?? quietLogger();
  const state = options.state !== undefined ? options.state : await retrieve(env, subscriptionId);
  if (state === null) return { outcome: "not_found", operationId };

  // A licence Bede already holds is acted on whatever the subscription's tag
  // says now: a tag removed or changed in the dashboard must not leave a
  // cancelled subscription's licence active.
  const licence = await env.DB
    .prepare(
      "select id, status, revoked_by, valid_until from licenses where payment_provider = 'stripe' and external_subscription_id = ?",
    )
    .bind(state.id)
    .first<LicenceRow>();
  const entitlement = entitlementForPlanId(state.plan);
  if (licence === null) {
    if (state.plan === null) return { outcome: "not_bede", operationId };
    if (entitlement === null) {
      logger.error(`subscription ${state.id}: plan ${state.plan} issues no licence; nothing stored`);
      return { outcome: "unknown_plan", operationId };
    }
  }
  const subject = { subscriptionId: state.id, operationId };

  if (licence && state.renewalStopped !== undefined) {
    await env.DB.prepare(`insert into membership_renewal(subscription,stopped,checked_at) values (?,?,?)
      on conflict(subscription) do update set stopped=excluded.stopped,checked_at=excluded.checked_at`)
      .bind(state.id, Number(state.renewalStopped || TERMINAL_STATUSES.has(state.status)), new Date().toISOString()).run();
  }

  // Nothing is left to end once the year is paid for, or once renewal is back
  // on when its being off was the only reason.
  if (licence && !TERMINAL_STATUSES.has(state.status)) {
    await env.DB.prepare("delete from membership_endings where subscription=? and finished_at is null and (? or (reason='renewal_off' and ?))")
      .bind(state.id, Number(state.renewalBill === "paid"), Number(state.renewalStopped === false)).run();
  }

  // Renewal turned off after its period had begun, in Stripe's own portal for
  // one: that would charge a year nobody wants. End at the time paid for.
  if (licence && state.renewalStopped && state.renewalBill === "unpaid" && !TERMINAL_STATUSES.has(state.status)) {
    await askToClose(env, licence.id, state.id, options.actor, "renewal_off");
    if (await closeSubscription(env, state.id)) return syncSubscription(env, state.id, { actor: options.actor, logger });
  }
  // Before the bill is voided below: this records when the recovery days began.
  const recovering = licence !== null && await inRecovery(env, licence, state);
  if (licence && TERMINAL_STATUSES.has(state.status)) await settleEnded(env, licence, state);

  // Overdue, or ended by Stripe for non-payment inside the recovery days:
  // lessons run to the end of those days either way (entry 70).
  if (licence && recovering) {
    if (state.status === "canceled") await rememberEnded(env.DB, state);
    // The unpaid year began when the paid one ended (recoveryEnd).
    await queueNotice(env.DB, licence.id, "payment_failed", licence.valid_until!);
    return { outcome: "unchanged", operationId, licenseId: licence.id };
  }

  if (ENDED_STATUSES.has(state.status)) {
    if (TERMINAL_STATUSES.has(state.status)) {
      await rememberEnded(env.DB, state);
    }
    const revokedBy = TERMINAL_STATUSES.has(state.status) ? "provider_cancelled" : "provider_dunning";
    // Revoked by subscription id, after the ended row is recorded and not
    // through the licence read above, so a licence another sync inserted in
    // between is revoked too. A dunning revocation whose subscription has now
    // ended for good is relabelled, so it can never be reactivated.
    const changed = await env.DB
      .prepare(
        `update licenses set status = 'revoked', revoked_by = ?
         where payment_provider = 'stripe' and external_subscription_id = ?
           and (status = 'active' or (? = 'provider_cancelled' and revoked_by = 'provider_dunning'))
         returning id`,
      )
      .bind(revokedBy, state.id, revokedBy)
      .first<{ id: string }>();
    if (!changed) return { outcome: "unchanged", operationId, licenseId: licence?.id };
    const wasActive = licence === null || licence.status === "active";
    await recordBillingEvent(env.DB, {
      action: "license_revoked",
      actorKind: options.actor,
      licenseId: changed.id,
      outcome: "confirmed",
      providerDetail: wasActive ? `subscription ${state.status}` : `subscription ${state.status}; reason replaced`,
      ...subject,
    });
    return { outcome: wasActive ? "revoked" : "unchanged", operationId, licenseId: changed.id };
  }

  if (!LIVE_STATUSES.has(state.status)) {
    // An unconfirmed renewal cannot extend access.
    return { outcome: "unchanged", operationId, licenseId: licence?.id };
  }

  if (licence && state.latestInvoicePaid !== true) {
    if (state.orderMismatch && givesNewYear(licence, state)) await alertMismatch(env, state.id, operationId, state.invoiceId);
    return { outcome: "unchanged", operationId, licenseId: licence.id };
  }
  if (state.currentPeriodEnd === null) {
    logger.error(`subscription ${state.id}: live with no period end; nothing changed`);
    return { outcome: "incomplete_data", operationId, licenseId: licence?.id };
  }
  const validUntil = new Date(state.currentPeriodEnd * 1000).toISOString();

  if (licence === null) {
    const ended = await env.DB
      .prepare("select status from ended_subscriptions where payment_provider = 'stripe' and external_subscription_id = ?")
      .bind(state.id)
      .first<{ status: string }>();
    if (ended) {
      logger.error(`subscription ${state.id}: reads live but was ${ended.status}; a stale read, nothing issued`);
      return { outcome: "ended", operationId };
    }
    if (state.latestInvoicePaid !== true) {
      if (state.orderMismatch) await alertMismatch(env, state.id, operationId);
      logger.info(`subscription ${state.id}: latest invoice not paid yet; nothing issued`);
      return { outcome: "awaiting_payment", operationId };
    }
    return await issue(env, state, entitlement!, validUntil, options.actor, operationId, logger);
  }

  const recovery = await env.DB.prepare("select due,released from membership_recovery where subscription=?")
    .bind(state.id).first<{ due: number; released: number }>();
  if (recovery && (recovery.released || state.currentPeriodEnd <= recovery.due)) {
    return { outcome: "unchanged", operationId, licenseId: licence.id };
  }

  if (licence.status === "active") {
    // A licence inserted by a sync that stopped before its email began is
    // finished now: the hold that sync may not have reached, then the email,
    // once. The delivery ledger is what the cron retries.
    if ((await getDelivery(env.DB, licence.id)) === null) {
      await holdIfCustomerFlagged(
        env,
        licence.id,
        state.customerId,
        options.actor === "provider_webhook" ? "provider_webhook" : "system_cron",
      );
      await deliverUnsentKey(env, licence.id, operationId);
    }
    // valid_until only moves forward: a stale read never shortens access.
    const moved = await env.DB
      .prepare(`update licenses set valid_until = ? where id = ? and (valid_until is null or valid_until < ?)
        and not exists (select 1 from unmatched_refunds where subscription = ?)`)
      .bind(validUntil, licence.id, validUntil, state.id)
      .run();
    if (recovery) await env.DB.prepare("delete from membership_recovery where subscription=? and due=? and released=0")
      .bind(state.id, recovery.due).run();
    // Checked on every sync, so a renewal interrupted here is finished later.
    await ensureTermKey(env, licence.id);
    if (Number(moved.meta?.changes ?? 0) === 0) return { outcome: "unchanged", operationId, licenseId: licence.id };
    await recordBillingEvent(env.DB, {
      action: "license_renewed",
      actorKind: options.actor,
      licenseId: licence.id,
      outcome: "confirmed",
      providerDetail: "valid until the current period end",
      ...subject,
    });
    return { outcome: "updated", operationId, licenseId: licence.id };
  }

  if (licence.revoked_by !== null && REACTIVATABLE.has(licence.revoked_by) && state.latestInvoicePaid === true) {
    const changed = await env.DB
      .prepare(
        `update licenses set status = 'active', revoked_by = null,
           valid_until = case when valid_until is null or valid_until < ? then ? else valid_until end
         where id = ? and status = 'revoked' and revoked_by = ?
           and not exists (select 1 from unmatched_refunds where subscription = ?)`,
      )
      .bind(validUntil, validUntil, licence.id, licence.revoked_by, state.id)
      .run();
    if (Number(changed.meta?.changes ?? 0) === 0) return { outcome: "unchanged", operationId, licenseId: licence.id };
    await ensureTermKey(env, licence.id);
    await recordBillingEvent(env.DB, {
      action: "license_renewed",
      actorKind: options.actor,
      licenseId: licence.id,
      outcome: "confirmed",
      providerDetail: "subscription active again after a failed payment; reactivated",
      ...subject,
    });
    return { outcome: "reactivated", operationId, licenseId: licence.id };
  }

  // Revoked by the operator, for a refund or dispute, or because the
  // subscription was cancelled: it stays revoked. A newer paid term on a
  // non-cancelled licence is recorded, and the operator is told once.
  if (licence.revoked_by === "provider_cancelled") return { outcome: "kept_revoked", operationId, licenseId: licence.id };
  const moved = await env.DB
    .prepare("update licenses set valid_until = ? where id = ? and (valid_until is null or valid_until < ?)")
    .bind(validUntil, licence.id, validUntil)
    .run();
  if (Number(moved.meta?.changes ?? 0) === 0) return { outcome: "kept_revoked", operationId, licenseId: licence.id };
  await recordBillingEvent(env.DB, {
    action: "license_renewed",
    actorKind: options.actor,
    licenseId: licence.id,
    outcome: "refused",
    providerDetail: `paid while revoked by ${licence.revoked_by ?? "unknown"}; status kept`,
    ...subject,
  });
  await sendOperatorAlert(env, {
    subject: "Bede licence server: a subscription is paid for a revoked licence",
    lines: [
      "A subscription is active for 1 licence that is revoked. The licence stays revoked and its paid term was recorded.",
      `Operation ${operationId}. Find the licence with GET /operator/operations/${operationId}, then refund or cancel the subscription in Stripe, or reinstate the licence with POST /operator/licenses/<id>/reinstate.`,
    ],
  });
  return { outcome: "kept_revoked", operationId, licenseId: licence.id };
}

/** Whether the family is in the days of lessons after a failed renewal. Once
 * Stripe has given up, the recorded due date decides and not the bill, which
 * is void by then. */
async function inRecovery(env: Env, licence: LicenceRow, state: SubscriptionState): Promise<boolean> {
  if (licence.status !== "active") return false;
  const overdue = state.status === "past_due" || state.status === "unpaid";
  const givenUp = state.status === "canceled" && state.endedForNonpayment === true && state.renewalBill !== "paid";
  if (!overdue && !givenUp) return false;
  const recorded = state.renewal !== undefined && await recover(env, state.id, state.renewal);
  if (overdue) return recorded;
  const row = await env.DB.prepare("select due from membership_recovery where subscription=?").bind(state.id).first<{ due: number }>();
  return (recoveryEnd({ ...licence, due: row?.due ?? null }) ?? 0) > Date.now();
}

/** Terminal in Stripe: remembered, so a later stale read cannot issue. */
async function rememberEnded(db: D1Database, state: SubscriptionState): Promise<void> {
  await db
    .prepare(
      `insert into ended_subscriptions (payment_provider, external_subscription_id, status, ended_at)
       values ('stripe', ?, ?, ?) on conflict do nothing`,
    )
    .bind(state.id, state.status, new Date().toISOString())
    .run();
}

/** Whether the period Stripe reports is one this license does not have yet. */
function givesNewYear(licence: LicenceRow, state: SubscriptionState): boolean {
  return state.currentPeriodEnd !== null && licence.valid_until !== null && state.currentPeriodEnd * 1000 > Date.parse(licence.valid_until);
}

/** The subscription is over, so nothing may still be paid for it: void what is
 * open, and return a renewal that was paid and gave no year. Whatever fails
 * here is tried again, by the cron or the next hourly sync. */
async function settleEnded(env: Env, licence: LicenceRow, state: SubscriptionState): Promise<void> {
  try {
    await askToClose(env, licence.id, state.id, null, "ended");
    if (await env.DB.prepare("select 1 from membership_endings where subscription=? and finished_at is null").bind(state.id).first()) {
      await closeSubscription(env, state.id);
    }
    if (state.renewalBill === "paid" && givesNewYear(licence, state)) {
      await refundRenewal(env, { id: licence.id, subscription: state.id, customer: state.customerId, valid_until: licence.valid_until }, "system_cron");
    }
  } catch (err) {
    console.error(`[license-server] ended subscription ${state.id} not settled yet: ${err instanceof Error ? err.name : "error"}`);
  }
}

/** Told once for each payment, and again until the alert goes out. The family
 * can take a refund themselves on their membership page, so this is for
 * finding the fault. `invoice` is set for a renewal. */
async function alertMismatch(env: Env, subscription: string, operationId: string, invoice?: string): Promise<void> {
  const about = invoice ?? subscription;
  const first = await env.DB.prepare("insert or ignore into membership_reviews(charge,reason,subscription,invoice) values (?,'order mismatch',?,?)")
    .bind(about, subscription, invoice ?? null).run();
  if (first.meta.changes !== 1) return;
  await recordBillingEvent(env.DB, { action: "subscription_check_failed", actorKind: "system_cron", subscriptionId: subscription,
    outcome: "failed", providerDetail: "paid, but not matched to its order", operationId });
  const sent = await sendOperatorAlert(env, { subject: "Bede: a payment does not match its order", lines: [
    `Stripe took a payment that does not match what checkout sold, so ${invoice ? "the membership was not renewed" : "no license was issued"}. Operation ${operationId}: find it with GET /operator/operations/${operationId}.`,
    "The family can refund it themselves on their membership page.",
  ] });
  if (sent === "failed") await env.DB.prepare("delete from membership_reviews where charge=? and reason='order mismatch'").bind(about).run();
}

async function issue(
  env: Env,
  state: SubscriptionState,
  entitlement: NonNullable<ReturnType<typeof entitlementForPlanId>>,
  validUntil: string,
  actor: ActorKind,
  operationId: string,
  logger: Logger,
): Promise<SyncResult> {
  if (state.customerEmail === null) {
    logger.error(`subscription ${state.id}: live, but Stripe has no email for its customer; nothing issued`);
    return { outcome: "incomplete_data", operationId };
  }
  const email = state.customerEmail.trim().toLowerCase();
  const licenseId = crypto.randomUUID();
  const nowIso = new Date().toISOString();
  const licenseKey = await mintPaidLicenseKey({
    privateKeyPem: env.ED25519_PRIVATE_KEY,
    licenseId,
    customerEmail: email,
    entitlement,
    validUntil,
    environment: env.BEDE_ENVIRONMENT,
  });
  const customerId = await upsertCustomer(env.DB, email, nowIso);
  // The unique index on (payment_provider, external_subscription_id) is what
  // makes a concurrent second sync a no-op rather than a second licence.
  const inserted = await env.DB
    .prepare(
      `insert into licenses (id, customer_id, tier, seats, max_activations, status,
         valid_until, payment_provider, external_customer_id, external_subscription_id,
         license_key, created_at)
       select ?, ?, ?, ?, ?, 'active', ?, 'stripe', ?, ?, ?, ?
       where not exists (
         select 1 from ended_subscriptions
         where payment_provider = 'stripe' and external_subscription_id = ?
       )
       on conflict do nothing`,
    )
    .bind(
      licenseId,
      customerId,
      entitlement.tier,
      entitlement.seats,
      entitlement.maxActivations,
      validUntil,
      state.customerId,
      state.id,
      licenseKey,
      nowIso,
      state.id,
    )
    .run();
  if (Number(inserted.meta?.changes ?? 0) === 0) {
    const winner = await env.DB
      .prepare("select id from licenses where payment_provider = 'stripe' and external_subscription_id = ?")
      .bind(state.id)
      .first<{ id: string }>();
    return { outcome: winner ? "unchanged" : "ended", operationId, licenseId: winner?.id };
  }
  logger.info(`subscription ${state.id}: issued licence ${licenseId} (${entitlement.planId})`);
  await recordBillingEvent(env.DB, {
    action: "license_issued",
    actorKind: actor,
    actorDetail: maskEmail(email),
    licenseId,
    subscriptionId: state.id,
    outcome: "confirmed",
    providerDetail: `issued for plan ${entitlement.planId}`,
    operationId,
  });
  // A refund or dispute recorded for this customer before the licence existed
  // holds it now. A hold is not a revocation unless the policy says so.
  const hold = await holdIfCustomerFlagged(
    env,
    licenseId,
    state.customerId,
    actor === "provider_webhook" ? "provider_webhook" : "system_cron",
  );
  if (hold.revoked) return { outcome: "issued", operationId, licenseId, delivery: "withheld" };
  // A cancellation synced while this licence was being inserted: if Stripe
  // has reported the subscription ended by now, revoke it here and send
  // nothing. (One that lands after this check revokes it itself, by
  // subscription id.)
  const endedSince = await env.DB
    .prepare("select status from ended_subscriptions where payment_provider = 'stripe' and external_subscription_id = ?")
    .bind(state.id)
    .first<{ status: string }>();
  const stillActive = await env.DB.prepare("select status from licenses where id = ?").bind(licenseId).first<{ status: string }>();
  if (endedSince || stillActive?.status !== "active") {
    const revoked = await env.DB
      .prepare("update licenses set status = 'revoked', revoked_by = 'provider_cancelled' where id = ? and status = 'active'")
      .bind(licenseId)
      .run();
    if (Number(revoked.meta?.changes ?? 0) > 0) {
      await recordBillingEvent(env.DB, {
        action: "license_revoked",
        actorKind: actor,
        licenseId,
        subscriptionId: state.id,
        outcome: "confirmed",
        providerDetail: "subscription ended while its licence was being issued; not delivered",
        operationId,
      });
    }
    return { outcome: "ended", operationId, licenseId };
  }
  const message = templateFor(env, { tier: "core", plan_name: entitlement.planName, license_key: licenseKey, license_id: licenseId });
  const delivery = await deliverWithLedger(env, {
    licenseId,
    planName: entitlement.planName,
    to: email,
    subject: message.subject,
    html: message.html,
    operationId,
  });
  return { outcome: "issued", operationId, licenseId, delivery: delivery.status };
}
