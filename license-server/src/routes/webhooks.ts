/**
 * POST /v1/webhooks/stripe — the purchase path's front door.
 *
 * Order of operations, and why each step is where it is:
 *
 *   1. VERIFY (adapter) — signature first, always; a bad or missing
 *      signature answers 400 with ZERO D1 writes (design §8's
 *      highest-severity risk; tested by deliberately tampered deliveries).
 *   2. CLAIM (webhook_events) — record the event id BEFORE acting. The
 *      unique(payment_provider, external_event_id) constraint makes the
 *      claim the idempotency lock: Stripe delivers at-least-once, and the
 *      second delivery of the same event must find the claim already taken
 *      and answer 200 WITHOUT issuing, extending, or revoking twice.
 *   3. DISPATCH (issue / extend / revoke) — canonical decisions on the
 *      verified event; D1 failures after the claim propagate (Stripe
 *      retries; the claim makes the retry a safe no-op).
 *
 * Verified-but-uninteresting event types return null from the adapter and
 * are acknowledged (200) without a claim or dispatch — they never failed,
 * so Stripe must not retry them.
 */

import type { Env } from "../types";
import { AdapterVerificationError, stripeAdapter } from "../adapters/stripe";
import type { PaymentEvent } from "../adapters/base";
import { configuredEntitlements } from "../config";
import {
  entitlementForEvent,
  entitlementForPriceId,
  shortestConfiguredTermDays,
} from "../license/entitlements";
import {
  issueLicenseForEvent,
  extendLicenseForRenewal,
  revokeLicenseForEvent,
  type IssuedLicense,
  type Logger,
} from "../license/issue";
import { licenseDeliveryEmail } from "../email/resend";
import { deliverWithLedger, type DeliveryOutcome } from "../delivery";

function consoleLogger(): Logger {
  return {
    info: (message) => console.log(`[license-server] ${message}`),
    error: (message) => console.error(`[license-server] ${message}`),
  };
}

/** Attempt to CLAIM the event: insert the webhook_events row and report
 * whether THIS invocation won (true) or the event was already handled
 * (false). `on conflict do nothing` makes the check-and-insert one atomic
 * statement — D1 has no cross-statement transaction to race around. */
export async function claimEvent(
  db: D1Database,
  event: PaymentEvent,
  receivedAtIso: string,
): Promise<boolean> {
  const result = await db
    .prepare(
      `insert into webhook_events (id, payment_provider, external_event_id, type, received_at)
       values (?, ?, ?, ?, ?)
       on conflict(payment_provider, external_event_id) do nothing`,
    )
    .bind(crypto.randomUUID(), event.provider, event.external_event_id, event.type, receivedAtIso)
    .run();
  return result.meta.changes === 1;
}

/** Deliver the issued key through the delivery ledger (src/delivery.ts).
 * Separated from issuance so tests can observe the seam. A provider failure
 * is recorded and retried by the scheduled handler — it is NOT thrown: the
 * event is already claimed, so a thrown error would only make Stripe retry a
 * delivery that is now a no-op, and the customer would hold nothing. */
export async function deliverLicenseEmail(
  env: Env,
  customerEmail: string,
  issued: IssuedLicense,
  planName: string,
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
  });
}

export async function handleStripeWebhook(req: Request, env: Env): Promise<Response> {
  const logger = consoleLogger();

  // 1. VERIFY — the only door in. 400 + zero writes on any failure.
  let event: PaymentEvent | null;
  try {
    event = await stripeAdapter.verifyAndParse(req, env);
  } catch (err) {
    if (err instanceof AdapterVerificationError) {
      logger.error(`webhook rejected: ${err.message}`);
      return Response.json({ error: "signature verification failed" }, { status: 400 });
    }
    throw err; // not a verification failure — a real bug; let it surface
  }
  if (event === null) {
    // Verified, no decision for this event type: acknowledge, don't retry.
    return Response.json({ received: true, handled: false });
  }

  // 2. CLAIM — idempotency lock. Lose the race → the first delivery is
  // already doing (or did) the work.
  const won = await claimEvent(env.DB, event, new Date().toISOString());
  if (!won) {
    logger.info(
      `event ${event.external_event_id} (${event.type}): already handled — idempotent no-op`,
    );
    return Response.json({ received: true, handled: true, deduplicated: true });
  }

  // 3. DISPATCH — exactly one decision per canonical event type.
  let issued: IssuedLicense | null = null;
  switch (event.type) {
    case "subscription_created": {
      // Mapping first: an unmapped/unconfigured price issues NOTHING (a
      // misconfigured price costs a sale, never mints a wrong entitlement).
      const entitlement = configuredEntitlements(env)
        .map((config) => entitlementForEvent(event, config))
        .find((resolved) => resolved !== null);
      if (!entitlement) {
        logger.error(
          `event ${event.external_event_id}: price_id ${
            event.price_id ?? "(missing)"
          } is not a configured price — no license issued`,
        );
        return Response.json({ received: true, handled: true, issued: false });
      }
      const result = await issueLicenseForEvent({
        db: env.DB,
        event,
        entitlement,
        privateKeyPem: env.ED25519_PRIVATE_KEY,
        logger,
      });
      if (result.issued) {
        issued = result.issued;
        const outcome = await deliverLicenseEmail(env, event.customer_email, issued, entitlement.planName);
        if (outcome.status === "sent") {
          // The license id only: the customer's address stays out of the logs.
          logger.info(`license ${issued.id} delivered`);
        } else {
          logger.error(
            `license ${issued.id} issued but its email did not go out; the delivery ledger retries it`,
          );
        }
      }
      break;
    }
    case "subscription_renewed": {
      // The term a renewal buys comes from the price it was paid against, not
      // from a constant: a hardcoded year would hand a monthly subscriber
      // twelve months off one month's payment. When the price cannot be
      // resolved, the SHORTEST configured term is the safe direction — the
      // next renewal corrects an under-grant, nothing corrects an over-grant.
      const rows = configuredEntitlements(env);
      const paidAgainst = entitlementForPriceId(rows, event.price_id);
      if (paidAgainst === null) {
        logger.error(
          `renewal event ${event.external_event_id}: price_id ${
            event.price_id ?? "(missing)"
          } is not a configured price — falling back to the shortest configured term`,
        );
      }
      await extendLicenseForRenewal({
        db: env.DB,
        event,
        logger,
        fallbackTermDays: paidAgainst?.termDays ?? shortestConfiguredTermDays(rows),
      });
      break;
    }
    case "subscription_cancelled":
    case "payment_failed":
      await revokeLicenseForEvent({ db: env.DB, event, logger });
      break;
  }

  return Response.json({
    received: true,
    handled: true,
    issued: issued !== null ? { id: issued.id, delivered_to: event.customer_email } : undefined,
  });
}
