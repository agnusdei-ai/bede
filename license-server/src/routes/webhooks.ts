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
 *      A verified event in a payload older than API version 2025-03-31.basil
 *      answers 400 before the claim, naming the version.
 *   3. FULFILMENT ROW (src/fulfilment.ts) — a paid purchase or renewal opens
 *      its row, with an opaque operation id.
 *   4. DISPATCH (issue / extend / revoke / hold). A failure RELEASES the
 *      claim (so Stripe's retry is processed, not deduplicated) and marks the
 *      fulfilment failed with a closed error code (so the scheduled
 *      reconciliation retries and alerts even if Stripe gives up), and
 *      answers 500. Before this, a failure after the claim left a paid family
 *      with nothing and no record of it.
 *
 * Verified-but-uninteresting event types return null from the adapter and
 * are acknowledged (200) without a claim or dispatch — they never failed,
 * so Stripe must not retry them.
 */

import type { Env } from "../types";
import { AdapterVerificationError, StripeApiVersionError, StripeModeMismatchError, stripeAdapter } from "../adapters/stripe";
import type { PaymentEvent } from "../adapters/base";
import { configuredEntitlements } from "../config";
import { entitlementForPriceId, shortestConfiguredTermDays } from "../license/entitlements";
import {
  extendLicenseForRenewal,
  revokeLicenseForEvent,
  type Logger,
  type RenewalResult,
} from "../license/issue";
import { deliverLicenseEmail, fulfilIssue } from "../fulfil_issue";
import {
  beginFulfilment,
  classifyIssueError,
  markFailed,
  markIssued,
  markSubscriptionEnded,
  markTombstonePaid,
  newOperationId,
} from "../fulfilment";
import { record as recordBillingEvent } from "../audit/billing_events";
import { sendOperatorAlert } from "../alerts";
import { applyHold, type HoldDeps } from "../billing/holds";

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

/** Release a claim whose dispatch failed, so Stripe's retry is processed
 * rather than deduplicated. webhook_events is a work table, not the
 * append-only ledger, so deleting from it is allowed. If the release itself
 * fails (the database is down), the fulfilment row, or failing that Stripe's
 * own list of paid invoices, is what the reconciliation uses to find the
 * purchase. */
export async function releaseClaim(db: D1Database, event: PaymentEvent): Promise<void> {
  await db
    .prepare("delete from webhook_events where payment_provider = ? and external_event_id = ?")
    .bind(event.provider, event.external_event_id)
    .run();
}

export { deliverLicenseEmail };

/** Test seams only. Production passes nothing and Stripe is asked directly. */
export interface WebhookDeps {
  readonly hold?: HoldDeps;
}

export async function handleStripeWebhook(req: Request, env: Env, deps: WebhookDeps = {}): Promise<Response> {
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
    if (err instanceof StripeApiVersionError) {
      // Signed by Stripe, but in a payload shape this Worker cannot read.
      // 400 so Stripe keeps retrying and its dashboard shows the failure.
      logger.error(`webhook rejected: ${err.message}`);
      return Response.json(
        { error: "unsupported_api_version", api_version: err.apiVersion },
        { status: 400 },
      );
    }
    if (err instanceof StripeModeMismatchError) {
      // Signed by Stripe, but in the other mode from this deployment (a
      // test-mode endpoint pointed at production, or the reverse). Never
      // acted on: a test card must not mint a production licence. 400 so the
      // failure shows in Stripe's dashboard.
      logger.error(`webhook rejected: ${err.message}`);
      return Response.json({ error: "stripe_mode_mismatch" }, { status: 400 });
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

  // 3. DISPATCH. Any failure releases the claim (so Stripe retries) and is
  // recorded on the fulfilment row (so the reconciliation can retry and alert
  // even if Stripe gives up). Before this, a throw here left the claim
  // standing: Stripe's retry was deduplicated and a paid family got nothing.
  let operationId: string | null = null;
  try {
    return await dispatch(env, event, logger, (id) => {
      operationId = id;
    }, deps);
  } catch (err) {
    const code = classifyIssueError(err);
    try {
      await releaseClaim(env.DB, event);
    } catch {
      logger.error(`event ${event.external_event_id}: could not release the claim; reconciliation will find it`);
    }
    if (operationId !== null) {
      try {
        await markFailed(env.DB, operationId, code, new Date().toISOString());
      } catch {
        // The database is down; the reconciliation's Stripe check covers it.
      }
    }
    logger.error(
      `event ${event.external_event_id} (${event.type}) failed: ${code}; claim released, Stripe will retry`,
    );
    return Response.json({ error: "processing_failed" }, { status: 500 });
  }
}

async function dispatch(
  env: Env,
  event: PaymentEvent,
  logger: Logger,
  setOperation: (id: string) => void,
  deps: WebhookDeps = {},
): Promise<Response> {
  const nowIso = new Date().toISOString();
  switch (event.type) {
    case "subscription_created": {
      // Not a subscription at all (a one-off payment on the same account):
      // nothing to issue, and never a row keyed on an empty subscription id,
      // which every such checkout would otherwise share.
      if (event.external_subscription_id.length === 0) {
        logger.info(`event ${event.external_event_id}: checkout with no subscription — not a Bede purchase`);
        return Response.json({ received: true, handled: true, issued: false });
      }
      // Money not yet arrived (a bank debit still clearing): issue nothing.
      // checkout.session.async_payment_succeeded, or the first paid invoice
      // through the reconciliation, issues it once the payment clears; a
      // failed debit never produces a licence at all.
      if (event.payment_pending === true) {
        logger.info(`event ${event.external_event_id}: checkout payment not yet received — nothing issued`);
        return Response.json({ received: true, handled: true, issued: false, awaiting_payment: true });
      }
      // Whose checkout is this? A price we sell, a subscription we already
      // hold a licence for, or a session our own storefront marked. Anything
      // else is another product on the same Stripe account: store nothing
      // (no row, no email), as the Stripe reconciliation does.
      const mapped = entitlementForPriceId(configuredEntitlements(env), event.price_id) !== null;
      const held = mapped
        ? null
        : await env.DB
            .prepare("select id from licenses where payment_provider = ? and external_subscription_id = ?")
            .bind(event.provider, event.external_subscription_id)
            .first<{ id: string }>();
      if (!mapped && !held && event.bede_checkout !== true) {
        logger.info(`event ${event.external_event_id}: checkout on a price that is not ours — ignored`);
        return Response.json({ received: true, handled: true, issued: false });
      }
      const begun = await beginFulfilment(env.DB, {
        kind: "issue",
        source: "webhook",
        provider: event.provider,
        externalEventId: event.external_event_id,
        externalSubscriptionId: event.external_subscription_id,
        externalCustomerId: event.external_customer_id,
        priceId: event.price_id ?? null,
        termEnd: event.term_end ?? null,
        // An unmapped Bede checkout (the price was wiped by a deploy) keeps
        // no address until the price maps again; the reconciliation reads it
        // back from Stripe then.
        customerEmail: mapped || held ? event.customer_email : null,
        nowIso,
      });
      setOperation(begun.operationId);
      if (begun.state === "failed") {
        // A terminal row (the subscription ended before its licence was
        // issued): a late redelivery of the checkout must not issue it.
        if (begun.errorCode === "ended_before_checkout" && (await markTombstonePaid(env.DB, begun.operationId, nowIso))) {
          // The cancellation arrived first. This checkout was paid for a
          // subscription that is over: refuse it on the ledger, and the
          // reconciliation's alert names the row.
          await recordBillingEvent(env.DB, {
            action: "license_issued",
            actorKind: "provider_webhook",
            subscriptionId: event.external_subscription_id,
            outcome: "refused",
            providerDetail: "checkout arrived after its subscription ended; not issued",
            operationId: begun.operationId,
          });
        }
        return Response.json({ received: true, handled: true, issued: false, not_live: true });
      }
      if (begun.state === "delivered") {
        return Response.json({ received: true, handled: true, issued: false, already_fulfilled: true });
      }
      // An `issued` row still goes through fulfilIssue: it finds the licence
      // and sends the email if delivery never started (a licence inserted
      // just before a failure).
      const outcome = await fulfilIssue(env, begun.operationId, logger);
      if (outcome.state === "failed") {
        // Retrying the event cannot help (an unmapped price, a session with no
        // subscription): 200 to Stripe. The row stays failed, is counted and
        // alerted by the reconciliation, and is retried there once fixed.
        return Response.json({ received: true, handled: true, issued: false });
      }
      if (outcome.created) {
        if (outcome.delivery === "sent") logger.info(`license ${outcome.licenseId} delivered`);
        else logger.error(`license ${outcome.licenseId} issued but its email did not go out (${outcome.delivery})`);
        return Response.json({
          received: true,
          handled: true,
          issued: { id: outcome.licenseId, delivered_to: event.customer_email },
        });
      }
      return Response.json({ received: true, handled: true, issued: false, already_fulfilled: true });
    }
    case "subscription_renewed": {
      // The term a renewal buys comes from the price it was paid against, not
      // from a constant: a hardcoded year would hand a monthly subscriber
      // twelve months off one month's payment. When the price cannot be
      // resolved, the SHORTEST configured term is the safe direction — the
      // next renewal corrects an under-grant, nothing corrects an over-grant.
      const rows = configuredEntitlements(env);
      const paidAgainst = entitlementForPriceId(rows, event.price_id);
      // Whose renewal is this? A price we sell, or a subscription we hold a
      // licence (or an issue row) for. Anything else is another product on
      // the same Stripe account: store nothing and raise no alarm, as the
      // checkout branch and the Stripe reconciliation do.
      if (paidAgainst === null) {
        const ours = await env.DB
          .prepare(
            `select 1 as n from licenses where payment_provider = ? and external_subscription_id = ?
             union all
             select 1 as n from fulfilments where payment_provider = ? and kind = 'issue' and external_subscription_id = ?
               -- A tombstone is written for ANY ended subscription on the
               -- account, another product's included: not a sign it is ours.
               and coalesce(error_code, '') != 'ended_before_checkout'
             limit 1`,
          )
          .bind(event.provider, event.external_subscription_id, event.provider, event.external_subscription_id)
          .first<{ n: number }>();
        if (!ours) {
          logger.info(`renewal event ${event.external_event_id}: invoice on a price that is not ours — ignored`);
          return Response.json({ received: true, handled: true, renewed: false });
        }
      }
      if (paidAgainst === null) {
        logger.error(
          `renewal event ${event.external_event_id}: price_id ${
            event.price_id ?? "(missing)"
          } is not a configured price — falling back to the shortest configured term`,
        );
      }
      // The first invoice's term is the one the issue already granted
      // (firstValidUntil). With a period end in the invoice, extending to it
      // is harmless (valid_until only moves forward); without one, the
      // fallback would add a SECOND term on top of the first, so skip it.
      if (event.billing_reason === "subscription_create" && !event.term_end) {
        logger.info(`renewal event ${event.external_event_id}: first invoice with no period end — covered by the issue`);
        return Response.json({ received: true, handled: true, covered_by_issue: true });
      }
      // The first invoice of a new subscription is covered by the issue row
      // (and usually arrives before the checkout event, so it would read as an
      // unknown subscription); only a later invoice gets a renew row.
      let renewOp: string | null = null;
      if (event.billing_reason !== "subscription_create" && event.external_invoice_id) {
        const begun = await beginFulfilment(env.DB, {
          kind: "renew",
          source: "webhook",
          provider: event.provider,
          externalEventId: event.external_event_id,
          externalSubscriptionId: event.external_subscription_id,
          externalInvoiceId: event.external_invoice_id,
          externalCustomerId: event.external_customer_id,
          priceId: event.price_id ?? null,
          termEnd: event.term_end ?? null,
          nowIso,
        });
        renewOp = begun.operationId;
        setOperation(renewOp);
        if (begun.state === "issued" || begun.state === "delivered") {
          // This invoice's renewal was already applied (a redelivery after a
          // released claim). Applying it again could add a second term.
          return Response.json({ received: true, handled: true, already_renewed: true });
        }
      }
      const renewed = await extendLicenseForRenewal({
        db: env.DB,
        event,
        logger,
        fallbackTermDays: paidAgainst?.termDays ?? shortestConfiguredTermDays(rows),
        operationId: renewOp,
      });
      await recordRenewal(env, event, renewed, renewOp);
      return Response.json({ received: true, handled: true });
    }
    case "subscription_cancelled":
    case "payment_failed": {
      // A cancellation first makes every not-yet-issued purchase for this
      // subscription terminal, or leaves a tombstone when none exists yet
      // (Stripe can deliver the deletion before the checkout). Only then the
      // revoke: a licence being inserted concurrently is either revoked by it
      // or refused by markIssued on the terminal row (src/fulfil_issue.ts).
      let ended: "made_terminal" | "tombstoned" | "none" = "none";
      if (event.type === "subscription_cancelled") {
        ended = await markSubscriptionEnded(env.DB, {
          provider: event.provider,
          externalSubscriptionId: event.external_subscription_id,
          externalEventId: event.external_event_id,
          externalCustomerId: event.external_customer_id || null,
          nowIso,
        });
      }
      const revoked = await revokeLicenseForEvent({ db: env.DB, event, logger });
      if (revoked.reason === "invoice_already_paid") {
        await recordBillingEvent(env.DB, {
          action: "license_revoked",
          actorKind: "provider_webhook",
          licenseId: revoked.licenseId ?? null,
          subscriptionId: event.external_subscription_id,
          outcome: "refused",
          providerDetail: "final payment failure for an invoice already paid; not revoked",
        });
      }
      if (ended === "made_terminal") {
        // The subscription ended before its licence was issued (a failed
        // first attempt still waiting for a retry, or one in flight).
        await recordBillingEvent(env.DB, {
          action: "license_issued",
          actorKind: "provider_webhook",
          subscriptionId: event.external_subscription_id,
          outcome: "refused",
          providerDetail: "subscription ended before its licence was issued; not issued",
        });
      }
      if (revoked.revoked) {
        await recordBillingEvent(env.DB, {
          action: "license_revoked",
          actorKind: "provider_webhook",
          licenseId: revoked.licenseId ?? null,
          subscriptionId: event.external_subscription_id,
          outcome: "confirmed",
          providerDetail:
            event.type === "payment_failed"
              ? "payment failed past dunning"
              : revoked.reason === "relabelled"
                ? "subscription ended after a failed payment; reason replaced"
                : "subscription ended",
        });
      }
      return Response.json({ received: true, handled: true });
    }
    case "charge_refunded":
    case "charge_disputed": {
      const held = await applyHold(env, event, undefined, deps.hold);
      return Response.json({
        received: true,
        handled: true,
        held: held.held,
        ...(held.notBede ? { not_bede: true } : {}),
      });
    }
  }
}

/** Ledger and fulfilment bookkeeping for a renewal, including the case this
 * change exists for: a paid renewal against an administratively revoked
 * licence. The licence stays revoked, the money is real, so the operator is
 * told and decides whether to refund or reinstate. */
export async function recordRenewal(
  env: Env,
  event: PaymentEvent,
  renewed: RenewalResult,
  renewOp: string | null,
  actorKind: "provider_webhook" | "system_cron" = "provider_webhook",
): Promise<void> {
  const nowIso = new Date().toISOString();
  if (!renewed.updated || !renewed.licenseId) {
    if (renewOp !== null) await markFailed(env.DB, renewOp, "unknown_subscription", nowIso);
    return;
  }
  if (renewOp !== null) await markIssued(env.DB, renewOp, renewed.licenseId, nowIso);
  await recordBillingEvent(env.DB, {
    action: "license_renewed",
    actorKind,
    licenseId: renewed.licenseId,
    subscriptionId: event.external_subscription_id,
    outcome: renewed.stillRevoked ? "refused" : "confirmed",
    providerDetail: renewed.stillRevoked
      ? "paid while revoked; status kept"
      : renewed.reactivated
        ? "paid after a failed payment; reactivated"
        : "term extended",
    operationId: renewOp,
  });
  if (renewed.stillRevoked) {
    const op = renewOp ?? newOperationId();
    await sendOperatorAlert(env, {
      subject: "Bede licence server: a renewal was paid for a revoked licence",
      lines: [
        "A renewal was paid for 1 licence that is revoked. The licence stays revoked and its paid term was recorded.",
        `Operation ${op}. Refund the payment in Stripe, or reinstate the licence with POST /operator/licenses/<id>/reinstate.`,
      ],
    });
  }
}
