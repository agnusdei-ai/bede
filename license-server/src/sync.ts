/**
 * One step decides what a paid licence is: read the subscription from Stripe
 * as it is now, and make the licence match it.
 *
 * Webhooks, the hourly reconciliation and the operator's resync all call
 * `syncSubscription`, so the order in which events arrive, a duplicate, or an
 * event that never arrives changes nothing about the result. Status maps to
 * licence state like this:
 *
 *   active, trialing        -> active, valid_until = the current period end.
 *                              The first such sync issues the licence and
 *                              emails the key.
 *   past_due                -> unchanged while Stripe retries the payment.
 *   canceled, unpaid,
 *   incomplete_expired      -> revoked by the provider; never issued.
 *   incomplete, paused, ... -> nothing issued, nothing changed.
 *
 * A subscription without Bede's plan tag (`metadata.bede_plan`) belongs to
 * another product on the same Stripe account: nothing is stored. The
 * entitlement comes from that tag, never from the price, so a family who
 * bought on an older price is still issued.
 *
 * Two syncs of one new subscription cannot make two licences: the insert
 * relies on the unique index on (payment_provider, external_subscription_id)
 * and only the sync whose insert lands sends the email. A revocation by the
 * operator, or for a refund or dispute, is never lifted by a sync.
 */

import type Stripe from "stripe";
import type { Env } from "./types";
import { PLAN_METADATA_KEY } from "./pricing";
import { entitlementForPlanId } from "./license/entitlements";
import { mintPaidLicenseKey, upsertCustomer, type Logger } from "./license/issue";
import { deliverWithLedger, type DeliveryOutcome } from "./delivery";
import { licenseDeliveryEmail } from "./email/resend";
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
  | "incomplete_data";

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

export const LIVE_STATUSES: ReadonlySet<string> = new Set(["active", "trialing"]);
export const ENDED_STATUSES: ReadonlySet<string> = new Set(["canceled", "unpaid", "incomplete_expired"]);

/** Revocations a sync may lift. Everything else (operator, refund, dispute)
 * stays until an operator decides. */
const PROVIDER_REVOCATIONS: ReadonlySet<string> = new Set(["provider_cancelled", "provider_dunning"]);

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
  };
}

async function retrieve(env: Env, subscriptionId: string): Promise<SubscriptionState | null> {
  try {
    const sub = await stripeClient(env).subscriptions.retrieve(subscriptionId, { expand: ["customer"] });
    return stateFromStripe(sub);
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
  if (state.plan === null) return { outcome: "not_bede", operationId };
  const entitlement = entitlementForPlanId(state.plan);
  if (entitlement === null) {
    logger.error(`subscription ${state.id}: plan ${state.plan} issues no licence; nothing stored`);
    return { outcome: "unknown_plan", operationId };
  }

  const licence = await env.DB
    .prepare(
      "select id, status, revoked_by, valid_until from licenses where payment_provider = 'stripe' and external_subscription_id = ?",
    )
    .bind(state.id)
    .first<LicenceRow>();
  const subject = { subscriptionId: state.id, operationId };

  if (ENDED_STATUSES.has(state.status)) {
    if (licence === null || licence.status !== "active") return { outcome: "unchanged", operationId, licenseId: licence?.id };
    const revokedBy = state.status === "unpaid" ? "provider_dunning" : "provider_cancelled";
    const changed = await env.DB
      .prepare("update licenses set status = 'revoked', revoked_by = ? where id = ? and status = 'active'")
      .bind(revokedBy, licence.id)
      .run();
    if (Number(changed.meta?.changes ?? 0) === 0) return { outcome: "unchanged", operationId, licenseId: licence.id };
    await recordBillingEvent(env.DB, {
      action: "license_revoked",
      actorKind: options.actor,
      licenseId: licence.id,
      outcome: "confirmed",
      providerDetail: `subscription ${state.status}`,
      ...subject,
    });
    return { outcome: "revoked", operationId, licenseId: licence.id };
  }

  if (!LIVE_STATUSES.has(state.status)) {
    // past_due keeps the licence while Stripe retries; incomplete and
    // paused issue nothing and change nothing.
    return { outcome: "unchanged", operationId, licenseId: licence?.id };
  }

  if (state.currentPeriodEnd === null) {
    logger.error(`subscription ${state.id}: live with no period end; nothing changed`);
    return { outcome: "incomplete_data", operationId, licenseId: licence?.id };
  }
  const validUntil = new Date(state.currentPeriodEnd * 1000).toISOString();

  if (licence === null) {
    return await issue(env, state, entitlement, validUntil, options.actor, operationId, logger);
  }

  if (licence.status === "active") {
    if (licence.valid_until === validUntil) return { outcome: "unchanged", operationId, licenseId: licence.id };
    await env.DB.prepare("update licenses set valid_until = ? where id = ?").bind(validUntil, licence.id).run();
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

  if (licence.revoked_by !== null && PROVIDER_REVOCATIONS.has(licence.revoked_by)) {
    const changed = await env.DB
      .prepare(
        "update licenses set status = 'active', revoked_by = null, valid_until = ? where id = ? and status = 'revoked' and revoked_by = ?",
      )
      .bind(validUntil, licence.id, licence.revoked_by)
      .run();
    if (Number(changed.meta?.changes ?? 0) === 0) return { outcome: "unchanged", operationId, licenseId: licence.id };
    await recordBillingEvent(env.DB, {
      action: "license_renewed",
      actorKind: options.actor,
      licenseId: licence.id,
      outcome: "confirmed",
      providerDetail: "subscription active again; reactivated",
      ...subject,
    });
    return { outcome: "reactivated", operationId, licenseId: licence.id };
  }

  // Revoked by the operator, or for a refund or dispute: it stays revoked.
  // The paid term is recorded, and the operator is told once per new term.
  if (licence.valid_until === validUntil) return { outcome: "kept_revoked", operationId, licenseId: licence.id };
  await env.DB.prepare("update licenses set valid_until = ? where id = ?").bind(validUntil, licence.id).run();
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
       values (?, ?, ?, ?, ?, 'active', ?, 'stripe', ?, ?, ?, ?)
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
    )
    .run();
  if (Number(inserted.meta?.changes ?? 0) === 0) {
    const winner = await env.DB
      .prepare("select id from licenses where payment_provider = 'stripe' and external_subscription_id = ?")
      .bind(state.id)
      .first<{ id: string }>();
    return { outcome: "unchanged", operationId, licenseId: winner?.id };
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
  const message = licenseDeliveryEmail({ planName: entitlement.planName, licenseKey });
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
