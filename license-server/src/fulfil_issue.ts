/**
 * Turn one fulfilment row into a licence and an email. Shared by the webhook
 * (src/routes/webhooks.ts) and the scheduled reconciliation
 * (src/reconcile.ts), so a retry takes exactly the path the first attempt
 * took.
 *
 * It never issues a second licence for one subscription: issuance goes
 * through issueLicenseForEvent, whose existence check and the partial unique
 * index on (payment_provider, external_subscription_id) both hold. A row whose
 * licence already exists is marked issued against that licence, and its email
 * is sent only if no delivery was ever started (the hole where a licence insert
 * succeeded and the process died before the email).
 *
 * A thrown error propagates: the caller releases its claim (webhook) or
 * records the failure (reconciliation).
 */

import type { Env } from "./types";
import type { PaymentEvent } from "./adapters/base";
import { configuredEntitlements } from "./config";
import { entitlementForPriceId } from "./license/entitlements";
import { issueLicenseForEvent, type IssuedLicense, type Logger } from "./license/issue";
import { licenseDeliveryEmail } from "./email/resend";
import { deliverWithLedger, getDelivery, type DeliveryOutcome } from "./delivery";
import { getFulfilment, isTerminalErrorCode, markFailed, markIssued, type FulfilmentErrorCode } from "./fulfilment";
import { holdIfCustomerFlagged } from "./billing/holds";
import { record as recordBillingEvent, maskEmail } from "./audit/billing_events";

/** Deliver an issued key through the delivery ledger (src/delivery.ts). A
 * provider failure is recorded and retried by the scheduled handler, never
 * thrown. */
export async function deliverLicenseEmail(
  env: Env,
  customerEmail: string,
  issued: Pick<IssuedLicense, "id" | "licenseKey">,
  planName: string,
  operationId: string | null = null,
): Promise<DeliveryOutcome> {
  const email = licenseDeliveryEmail({
    // The matched row's own name. Hardcoding "Annual Family Membership" here
    // would tell a monthly subscriber they had bought an annual plan.
    planName,
    licenseKey: issued.licenseKey,
  });
  return await deliverWithLedger(env, {
    licenseId: issued.id,
    planName,
    to: customerEmail,
    subject: email.subject,
    html: email.html,
    operationId,
  });
}

export type FulfilOutcome =
  | { state: "issued"; licenseId: string; created: boolean; delivery: DeliveryOutcome["status"] | "already_started" | "withheld" }
  | { state: "failed"; code: FulfilmentErrorCode };

export async function fulfilIssue(env: Env, operationId: string, logger: Logger): Promise<FulfilOutcome> {
  const row = await getFulfilment(env.DB, operationId);
  if (row === null) throw new Error(`fulfilment ${operationId} not found`);
  const nowIso = () => new Date().toISOString();

  // The subscription ended before this purchase was issued (a cancellation,
  // or a tombstone it left): never issue it.
  if (row.state === "failed" && isTerminalErrorCode(row.error_code)) {
    return { state: "failed", code: "subscription_not_live" };
  }

  const entitlement = entitlementForPriceId(configuredEntitlements(env), row.price_id);
  if (entitlement === null) {
    // Retrying cannot help until the price is configured; the reconciliation
    // retries it every 15 minutes, so setting STRIPE_PRICE_ID_ANNUAL in
    // wrangler.jsonc and deploying recovers the purchase.
    logger.error(
      `fulfilment ${operationId}: price ${row.price_id ?? "(missing)"} is not a configured price — no license issued`,
    );
    await markFailed(env.DB, operationId, "unmapped_price", nowIso());
    return { state: "failed", code: "unmapped_price" };
  }
  if (!row.customer_email) {
    await markFailed(env.DB, operationId, "unexpected", nowIso());
    return { state: "failed", code: "unexpected" };
  }

  const event: PaymentEvent = {
    external_event_id: row.external_event_id ?? `reconcile:${operationId}`,
    type: "subscription_created",
    customer_email: row.customer_email,
    external_customer_id: row.external_customer_id ?? "",
    external_subscription_id: row.external_subscription_id,
    tier: "core",
    seats: entitlement.seats,
    provider: "stripe",
    price_id: row.price_id,
    term_end: row.term_end,
  };

  const result = await issueLicenseForEvent({
    db: env.DB,
    event,
    entitlement,
    privateKeyPem: env.ED25519_PRIVATE_KEY,
    logger,
    environment: env.BEDE_ENVIRONMENT,
  });

  if (result.issued) {
    if (!(await markIssued(env.DB, operationId, result.issued.id, nowIso()))) {
      const ended = await endedWhileIssuing(env, operationId, result.issued.id, row.external_subscription_id, row.source);
      if (ended) return ended;
    }
    await recordBillingEvent(env.DB, {
      action: "license_issued",
      actorKind: row.source === "reconciliation" ? "system_cron" : "provider_webhook",
      actorDetail: maskEmail(row.customer_email),
      licenseId: result.issued.id,
      subscriptionId: row.external_subscription_id,
      outcome: "confirmed",
      providerDetail: row.source === "reconciliation" ? "issued by reconciliation" : "issued from webhook",
      operationId,
    });
    // A refund or dispute recorded for this customer before the licence
    // existed holds it now (src/billing/holds.ts). A hold is not a revocation.
    const hold = await holdIfCustomerFlagged(
      env,
      result.issued.id,
      row.external_customer_id,
      row.source === "reconciliation" ? "system_cron" : "provider_webhook",
    );
    if (hold.revoked) {
      return { state: "issued", licenseId: result.issued.id, created: true, delivery: "withheld" };
    }
    const delivery = await deliverLicenseEmail(
      env,
      row.customer_email,
      result.issued,
      entitlement.planName,
      operationId,
    );
    return { state: "issued", licenseId: result.issued.id, created: true, delivery: delivery.status };
  }

  if (result.reason === "already_issued" && result.existingId) {
    if (!(await markIssued(env.DB, operationId, result.existingId, nowIso()))) {
      const ended = await endedWhileIssuing(env, operationId, result.existingId, row.external_subscription_id, row.source);
      if (ended) return ended;
    }
    if ((await getDelivery(env.DB, result.existingId)) === null) {
      // The licence exists but its email was never even attempted.
      const stored = await env.DB
        .prepare("select license_key from licenses where id = ?")
        .bind(result.existingId)
        .first<{ license_key: string }>();
      if (stored) {
        const delivery = await deliverLicenseEmail(
          env,
          row.customer_email,
          { id: result.existingId, licenseKey: stored.license_key },
          entitlement.planName,
          operationId,
        );
        return { state: "issued", licenseId: result.existingId, created: false, delivery: delivery.status };
      }
    }
    return { state: "issued", licenseId: result.existingId, created: false, delivery: "already_started" };
  }

  const code: FulfilmentErrorCode =
    result.reason === "missing_subscription_id" ? "missing_subscription_id" : "unexpected";
  await markFailed(env.DB, operationId, code, nowIso());
  return { state: "failed", code };
}

/**
 * markIssued refused the row. If a cancellation made it terminal while this
 * licence was being issued, the subscription is over: revoke the licence
 * (only if it is still active; never over a stronger revocation) and send
 * nothing. Returns the outcome, or null when the row is not terminal (another
 * attempt marked it issued first, and the normal path continues).
 */
async function endedWhileIssuing(
  env: Env,
  operationId: string,
  licenseId: string,
  subscriptionId: string,
  source: "webhook" | "reconciliation",
): Promise<FulfilOutcome | null> {
  const now = await getFulfilment(env.DB, operationId);
  if (now === null || !(now.state === "failed" && isTerminalErrorCode(now.error_code))) return null;
  const revoked = await env.DB
    .prepare("update licenses set status = 'revoked', revoked_by = 'provider_cancelled' where id = ? and status = 'active'")
    .bind(licenseId)
    .run();
  const actorKind = source === "reconciliation" ? "system_cron" : "provider_webhook";
  await recordBillingEvent(env.DB, {
    action: "license_issued",
    actorKind,
    licenseId,
    subscriptionId,
    outcome: "refused",
    providerDetail: "subscription ended while its licence was being issued; not delivered",
    operationId,
  });
  if (Number(revoked.meta?.changes ?? 0) > 0) {
    await recordBillingEvent(env.DB, {
      action: "license_revoked",
      actorKind,
      licenseId,
      subscriptionId,
      outcome: "confirmed",
      providerDetail: "subscription ended while its licence was being issued",
      operationId,
    });
  }
  return { state: "failed", code: "subscription_not_live" };
}
