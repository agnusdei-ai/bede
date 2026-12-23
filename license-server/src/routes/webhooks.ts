/**
 * POST /v1/webhooks/stripe.
 *
 *   1. VERIFY (adapter): the signature first, then the API version, then the
 *      mode. Any failure answers 400 with no database write.
 *   2. CLAIM (webhook_events): the event id is recorded once. A second
 *      delivery of the same event answers 200 and does nothing.
 *   3. SYNC: a subscription event names a subscription, and the licence is
 *      set from that subscription's state in Stripe (src/sync.ts). A refund
 *      or dispute is reconciled against the affected invoice.
 *
 * A failure in step 3 releases the claim and answers 500, so Stripe retries;
 * the hourly reconciliation syncs every Bede subscription regardless, so a
 * retry that never comes still ends in the right licence.
 */

import type { Env } from "../types";
import { AdapterVerificationError, StripeApiVersionError, StripeModeMismatchError, stripeAdapter } from "../adapters/stripe";
import type { PaymentEvent } from "../adapters/base";
import { checkChargedTax, checkRenewalTax } from "../billing/tax_check";
import { syncSubscription, type SyncResult } from "../sync";
import { reconcileReversal } from "../billing/reversals";

/** Record the event id; true when this delivery is the first. */
export async function claimEvent(db: D1Database, event: PaymentEvent, receivedAtIso: string): Promise<boolean> {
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

/** Release a claim whose work failed, so Stripe's retry is processed. */
export async function releaseClaim(db: D1Database, event: PaymentEvent): Promise<void> {
  await db
    .prepare("delete from webhook_events where payment_provider = ? and external_event_id = ?")
    .bind(event.provider, event.external_event_id)
    .run();
}

/** Test seams only. Production passes nothing and Stripe is asked directly. */
export interface WebhookDeps {
  readonly sync?: (env: Env, subscriptionId: string) => Promise<SyncResult>;
}

export async function handleStripeWebhook(req: Request, env: Env, deps: WebhookDeps = {}): Promise<Response> {
  let event: PaymentEvent | null;
  try {
    event = await stripeAdapter.verifyAndParse(req, env);
  } catch (err) {
    if (err instanceof AdapterVerificationError) {
      console.error(`[license-server] webhook rejected: ${err.message}`);
      return Response.json({ error: "signature verification failed" }, { status: 400 });
    }
    if (err instanceof StripeApiVersionError) {
      console.error(`[license-server] webhook rejected: ${err.message}`);
      return Response.json({ error: "unsupported_api_version", api_version: err.apiVersion }, { status: 400 });
    }
    if (err instanceof StripeModeMismatchError) {
      // A test-mode endpoint pointed at production, or the reverse. Never
      // acted on: a test card must not mint a production licence.
      console.error(`[license-server] webhook rejected: ${err.message}`);
      return Response.json({ error: "stripe_mode_mismatch" }, { status: 400 });
    }
    throw err;
  }
  if (event === null) return Response.json({ received: true, handled: false });

  // The isolated membership exercise must ignore the rest of the sandbox.
  // Filter only after signature and mode verification, before any claim or sync.
  if (env.SANDBOX_SESSIONS) {
    if (env.BEDE_ENVIRONMENT !== "staging" || event.type !== "subscription_changed" ||
        !event.external_customer_id || !event.external_subscription_id ||
        !await env.DB.prepare(`select 1 from membership_orders where customer=? and plan='family_annual'
          and ((subscription is null and expires>unixepoch()) or subscription=?)`)
          .bind(event.external_customer_id, event.external_subscription_id).first()) {
      return Response.json({ received: true, handled: false });
    }
  }

  // An invoice drafted that is not a Bede renewal: nothing to check.
  if (event.type === "renewal_invoice_drafted" && !event.renewal) {
    return Response.json({ received: true, handled: false });
  }

  // A checkout with no subscription is a one-off payment, not a Bede purchase.
  if (event.type === "subscription_changed" && event.external_subscription_id.length === 0) {
    return Response.json({ received: true, handled: true, synced: false });
  }

  if (!(await claimEvent(env.DB, event, new Date().toISOString()))) {
    return Response.json({ received: true, handled: true, deduplicated: true });
  }

  try {
    if (event.type === "subscription_changed") {
      const sync = deps.sync ?? ((e: Env, id: string) => syncSubscription(e, id, { actor: "provider_webhook" }));
      const result = await sync(env, event.external_subscription_id);
      // After the sync, so a licence it issued is held on a mismatch.
      const taxCheck = event.tax_check ? await checkChargedTax(env, event.tax_check) : undefined;
      return Response.json({ received: true, handled: true, outcome: result.outcome, ...(taxCheck ? { tax_check: taxCheck } : {}) });
    }
    if (event.type === "renewal_invoice_drafted") {
      const renewal = await checkRenewalTax(env, event.renewal!);
      return Response.json({ received: true, handled: true, renewal_tax: renewal.ok ? "ok" : renewal.reason });
    }
    const result = await reconcileReversal(env, event);
    return Response.json({ received: true, handled: true, ...result });
  } catch (err) {
    try {
      await releaseClaim(env.DB, event);
    } catch {
      console.error(`[license-server] event ${event.external_event_id}: could not release the claim`);
    }
    console.error(
      `[license-server] event ${event.external_event_id} (${event.type}) failed: ${err instanceof Error ? err.name : "error"}; claim released, Stripe will retry`,
    );
    return Response.json({ error: "processing_failed" }, { status: 500 });
  }
}
