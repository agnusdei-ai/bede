/**
 * Stripe adapter — the Phase-1 payment provider (docs/DECISIONS.md entry 11),
 * and at launch the ONLY one: checkout is one path, never a picker.
 *
 * This module owns the entire trust boundary of the webhook endpoint: it
 * verifies Stripe's signature BEFORE anything is parsed for dispatch (design
 * §8's highest-severity risk — a handler that trusted payload fields first
 * would be an unauthenticated "issue me a free license" endpoint). The
 * verification uses the Workers-native async path:
 *
 *   - `webhooks.constructEventAsync` — the sync `constructEvent` throws in
 *     this runtime (workers have no synchronous crypto);
 *   - `createSubtleCryptoProvider()` — HMAC verification via WebCrypto, not
 *     Node buffers;
 *   - `createFetchHttpClient()` — any Stripe HTTP call (none in this module
 *     today) must ride Workers' `fetch`.
 *
 * Translation is near-passthrough because Stripe IS the canonical shape; the
 * small mapping that remains lives in `normalizeEvent`, below, and is
 * table-tested in test/webhook_stripe.test.ts.
 */

import Stripe from "stripe";
import type { Env } from "../types";
import type { PaymentEvent, PaymentAdapter } from "./base";

/** The subset of Stripe events this worker has a decision for. Every other
 * verified event type yields `null` from verifyAndParse (acknowledged,
 * never dispatched) — Stripe sends many we never asked for (e.g.
 * `invoice.created`, `charge.succeeded`). */
const HANDLED_EVENT_TYPES = new Set<string>([
  // A completed subscription-mode Checkout Session — the storefront's ONE
  // creation path (a later staged task renders its button).
  "checkout.session.completed",
  // A checkout paid by a delayed method (bank debit) whose money has now
  // cleared. checkout.session.completed arrived earlier with payment_status
  // 'unpaid' and issued nothing; this is where that purchase is issued.
  "checkout.session.async_payment_succeeded",
  // A renewal invoice was paid — the term extends.
  "invoice.paid",
  // The subscription reached its scheduled end — access stops.
  "customer.subscription.deleted",
  // A payment attempt failed — revoke only once dunning is exhausted.
  "invoice.payment_failed",
  // Money went back to the customer, or the customer disputed a charge. Both
  // place a HOLD (recorded, alerted, visible to the operator), never an
  // automatic revocation: the owner has not decided on that yet.
  "charge.refunded",
  "charge.dispute.created",
]);

/** The oldest Stripe API version whose webhook payloads this adapter reads
 * correctly. From 2025-03-31.basil an invoice names its subscription under
 * `parent.subscription_details`; older payloads put it at the top level, and
 * reading one of those here would issue nothing and say nothing. The webhook
 * endpoint must be pinned to this version or later. */
export const MIN_STRIPE_API_VERSION = "2025-03-31";

/** A verified event in a payload shape older than MIN_STRIPE_API_VERSION. */
export class StripeApiVersionError extends Error {
  constructor(readonly apiVersion: string) {
    super(
      `Stripe event API version ${apiVersion} is older than ${MIN_STRIPE_API_VERSION}; pin the webhook endpoint to 2025-03-31.basil or later`,
    );
    this.name = "StripeApiVersionError";
  }
}

/**
 * Refuse a payload this adapter cannot read. Runs only AFTER the signature
 * is verified, so the version it names is Stripe's, not an attacker's.
 *
 * With a version string, its date prefix decides. Without one, the shape
 * decides, and only for the one combination that is unambiguous: an invoice
 * carrying the legacy top-level `subscription` field and no `parent`.
 */
export function assertSupportedApiVersion(event: Stripe.Event): void {
  const version = (event as { api_version?: unknown }).api_version;
  if (typeof version === "string" && version.length > 0) {
    const date = version.slice(0, 10);
    if (/^\d{4}-\d{2}-\d{2}$/.test(date) && date < MIN_STRIPE_API_VERSION) {
      throw new StripeApiVersionError(version);
    }
    return;
  }
  if (event.type.startsWith("invoice.")) {
    const obj = event.data.object as unknown as Record<string, unknown>;
    if ("subscription" in obj && !("parent" in obj)) throw new StripeApiVersionError("unknown");
  }
}

/** Read from the prefix only. Anything that is neither a test nor a live
 * prefix (a mistyped or pasted-wrong value) is 'unknown', never 'live'. */
export function stripeKeyMode(key: string | undefined): "test" | "live" | "unknown" | "unset" {
  const value = (key ?? "").trim();
  if (value.length === 0) return "unset";
  if (value.startsWith("sk_test_") || value.startsWith("rk_test_")) return "test";
  if (value.startsWith("sk_live_") || value.startsWith("rk_live_")) return "live";
  return "unknown";
}

/**
 * Which Stripe mode this deployment must be in: production takes only live
 * events and keys, staging only test ones. With no BEDE_ENVIRONMENT (local
 * development, tests) the secret key's own mode decides, and with no
 * recognisable key nothing is enforced. Without this, a production Worker
 * given a test key and a test webhook secret minted real production licences
 * for 4242 test-card checkouts, and a staging Worker could act on live money.
 */
export function expectedStripeLivemode(env: Pick<Env, "BEDE_ENVIRONMENT" | "STRIPE_SECRET_KEY">): boolean | null {
  if (env.BEDE_ENVIRONMENT === "production") return true;
  if (env.BEDE_ENVIRONMENT === "staging") return false;
  const mode = stripeKeyMode(env.STRIPE_SECRET_KEY);
  return mode === "live" ? true : mode === "test" ? false : null;
}

/**
 * Whether the Stripe key is in this deployment's mode. The webhook refuses an
 * event in the wrong mode (verifyAndParse, below), but reconciliation and the
 * checkout use the key alone: a production Worker given a test key would list
 * the test account's paid invoices and issue production licences for
 * test-card checkouts, and a staging Worker given a live key would pull real
 * customers' invoices and store their addresses. With a mismatch neither
 * reconciliation pass calls Stripe and the checkout is not offered. With no
 * BEDE_ENVIRONMENT the key decides its own mode, so this is always true
 * (local development, tests).
 */
export function stripeModeMatches(env: Pick<Env, "BEDE_ENVIRONMENT" | "STRIPE_SECRET_KEY">): boolean {
  const expectedLive = expectedStripeLivemode(env);
  if (expectedLive === null) return true;
  const mode = stripeKeyMode(env.STRIPE_SECRET_KEY);
  if (mode === "unset") return true;
  return mode === (expectedLive ? "live" : "test");
}

/** A verified event in the other Stripe mode from this deployment's. */
export class StripeModeMismatchError extends Error {
  constructor(readonly expectedLive: boolean, readonly eventLive: boolean | null) {
    super(
      `Stripe event is ${eventLive === null ? "in no stated" : eventLive ? "live" : "test"} mode; this deployment takes only ${expectedLive ? "live" : "test"}-mode events`,
    );
    this.name = "StripeModeMismatchError";
  }
}

export function isHandledStripeEventType(type: string): boolean {
  return HANDLED_EVENT_TYPES.has(type);
}

function isoFromUnix(unix: number | null | undefined): string | null {
  if (typeof unix !== "number" || unix <= 0) return null;
  return new Date(unix * 1000).toISOString();
}

/** Subscription id from whichever object shape carries one. `string |
 * Subscription` unions are how Stripe's types model expanded fields — the
 * string form is what webhook snapshots deliver. */
function subscriptionIdOf(
  sub: string | Stripe.Subscription | null | undefined,
): string | null {
  if (!sub) return null;
  if (typeof sub === "string") return sub;
  return sub.id;
}

/** The configured price id from `metadata.price_id` — the key the checkout
 * integration (later staged task) MUST set when creating the session from
 * the configured Family price. Missing or empty ⇒ the entitlement mapping
 * cannot run ⇒ no license (never a guess). */
function priceIdFromMetadata(
  metadata: Stripe.Metadata | null | undefined,
): string | null {
  const priceId = metadata?.["price_id"];
  return typeof priceId === "string" && priceId.length > 0 ? priceId : null;
}

/** The price a renewal was paid against. Renewal invoices carry no checkout
 * metadata, but their line items still identify the price — take the first
 * line's price id. */
function priceIdFromInvoice(invoice: Stripe.Invoice): string | null {
  for (const line of invoice.lines?.data ?? []) {
    const priceId = line.pricing?.price_details?.price;
    if (typeof priceId === "string" && priceId.length > 0) return priceId;
  }
  return null;
}

/** The metadata our own storefront puts on every checkout session, so a
 * checkout whose price stopped mapping (a deploy wiped the price id) is still
 * recognised as a Bede purchase and recovered, while another product's
 * checkout on the same Stripe account is ignored. */
export const BEDE_CHECKOUT_METADATA = { key: "bede_checkout", value: "family" } as const;

function isBedeCheckout(metadata: Stripe.Metadata | null | undefined): boolean {
  return metadata?.[BEDE_CHECKOUT_METADATA.key] === BEDE_CHECKOUT_METADATA.value;
}

/** Checkout payment states a licence may be issued on. */
export const PAID_CHECKOUT_STATUSES: ReadonlySet<string> = new Set(["paid", "no_payment_required"]);

function normalizeEvent(event: Stripe.Event): PaymentEvent {
  switch (event.type) {
    case "checkout.session.completed":
    case "checkout.session.async_payment_succeeded": {
      const session = event.data.object as Stripe.Checkout.Session;
      const email = session.customer_details?.email ?? "";
      if (!email) {
        // Verified, but a session without a collected email cannot receive
        // its key — surface it loudly rather than issue to nobody.
        throw new Error(
          `verified checkout.session.completed ${session.id} carries no customer email`,
        );
      }
      return {
        external_event_id: event.id,
        type: "subscription_created",
        customer_email: email,
        external_customer_id:
          typeof session.customer === "string" ? session.customer : session.customer?.id ?? "",
        external_subscription_id: subscriptionIdOf(session.subscription) ?? "",
        tier: "core",
        seats: 6,
        provider: "stripe",
        price_id: priceIdFromMetadata(session.metadata),
        term_end: null,
        bede_checkout: isBedeCheckout(session.metadata),
        // Only money that has arrived issues a licence. 'paid' is a card (or
        // cleared) payment; 'no_payment_required' means nothing was owed (a
        // 100%-off price or coupon the operator set up in Stripe, since the
        // storefront offers no promotion codes). Anything else, 'unpaid' from
        // a delayed method in particular, waits for async_payment_succeeded
        // or the first paid invoice, which the reconciliation also reads.
        payment_pending: !PAID_CHECKOUT_STATUSES.has(session.payment_status),
      };
    }
    case "charge.refunded": {
      const charge = event.data.object as Stripe.Charge;
      return {
        external_event_id: event.id,
        type: "charge_refunded",
        customer_email: "",
        external_customer_id:
          typeof charge.customer === "string" ? charge.customer : charge.customer?.id ?? "",
        external_subscription_id: "",
        tier: "core",
        seats: 6,
        provider: "stripe",
        external_charge_id: charge.id,
        refund_full: charge.refunded === true,
      };
    }
    case "charge.dispute.created": {
      const dispute = event.data.object as Stripe.Dispute;
      return {
        external_event_id: event.id,
        type: "charge_disputed",
        customer_email: "",
        // A dispute carries no customer; the hold looks it up from the charge.
        external_customer_id: "",
        external_subscription_id: "",
        tier: "core",
        seats: 6,
        provider: "stripe",
        external_charge_id: typeof dispute.charge === "string" ? dispute.charge : dispute.charge?.id ?? "",
        external_dispute_id: dispute.id,
      };
    }
    case "invoice.paid": {
      const invoice = event.data.object as Stripe.Invoice;
      // Subscription invoices carry the term this payment covers in their
      // line periods — take the LATEST end across lines (the subscription's
      // new period end) without a second API round-trip.
      const periodEnds = (invoice.lines?.data ?? [])
        .map((line) => isoFromUnix(line.period?.end))
        .filter((iso): iso is string => iso !== null)
        .sort();
      return {
        external_event_id: event.id,
        type: "subscription_renewed",
        customer_email: invoice.customer_email ?? "",
        external_customer_id:
          typeof invoice.customer === "string" ? invoice.customer : invoice.customer?.id ?? "",
        external_subscription_id:
          invoice.parent?.type === "subscription_details" &&
          invoice.parent.subscription_details !== null
            ? subscriptionIdOf(invoice.parent.subscription_details.subscription) ?? ""
            : "",
        tier: "core",
        seats: 6,
        provider: "stripe",
        price_id: priceIdFromInvoice(invoice),
        term_end: periodEnds.length > 0 ? periodEnds[periodEnds.length - 1] : null,
        external_invoice_id: typeof invoice.id === "string" ? invoice.id : null,
        billing_reason: invoice.billing_reason ?? null,
      };
    }
    case "customer.subscription.deleted": {
      const sub = event.data.object as Stripe.Subscription;
      return {
        external_event_id: event.id,
        type: "subscription_cancelled",
        customer_email: sub.metadata?.["customer_email"] ?? "",
        external_customer_id:
          typeof sub.customer === "string" ? sub.customer : sub.customer?.id ?? "",
        external_subscription_id: sub.id,
        tier: "core",
        seats: 6,
        provider: "stripe",
        price_id: priceIdFromMetadata(sub.metadata),
        term_end: null,
      };
    }
    case "invoice.payment_failed": {
      const invoice = event.data.object as Stripe.Invoice;
      // Dunning-exhausted is the event-local revocation signal: while Stripe
      // will still retry (`next_payment_attempt` set), the family has time —
      // revoking on the first blip would gate a household for a typo'd card.
      // Once Stripe gives up, access stops.
      const pastDunning = invoice.next_payment_attempt === null;
      return {
        external_event_id: event.id,
        type: "payment_failed",
        customer_email: invoice.customer_email ?? "",
        external_customer_id:
          typeof invoice.customer === "string" ? invoice.customer : invoice.customer?.id ?? "",
        external_subscription_id:
          invoice.parent?.type === "subscription_details" &&
          invoice.parent.subscription_details !== null
            ? subscriptionIdOf(invoice.parent.subscription_details.subscription) ?? ""
            : "",
        tier: "core",
        seats: 6,
        provider: "stripe",
        price_id: null,
        // The period this invoice would pay for. A licence already valid
        // through it means the invoice was paid after all (src/license/issue.ts).
        term_end: (() => {
          const ends = (invoice.lines?.data ?? [])
            .map((line) => isoFromUnix(line.period?.end))
            .filter((iso): iso is string => iso !== null)
            .sort();
          return ends.length > 0 ? ends[ends.length - 1]! : null;
        })(),
        past_dunning: pastDunning,
        external_invoice_id: typeof invoice.id === "string" ? invoice.id : null,
      };
    }
    default:
      // Guarded by isHandledStripeEventType before dispatch; an unknown type
      // landing here is a programming error, not a runtime case.
      throw new Error(`unhandled Stripe event type: ${event.type}`);
  }
}

export const stripeAdapter: PaymentAdapter = {
  provider: "stripe",

  async verifyAndParse(req: Request, env: Env): Promise<PaymentEvent | null> {
    const signature = req.headers.get("stripe-signature");
    if (!signature) {
      // A delivery without the header never even reaches signature
      // verification — it IS a failed verification (400, zero writes).
      throw new AdapterVerificationError("missing stripe-signature header");
    }
    // Read the RAW body — the signature covers these exact bytes, not a
    // re-serialization of parsed JSON.
    const payload = await req.text();

    let event: Stripe.Event;
    try {
      event = await Stripe.webhooks.constructEventAsync(
        payload,
        signature,
        env.STRIPE_WEBHOOK_SECRET,
        undefined,
        Stripe.createSubtleCryptoProvider(),
        // the sync constructEvent() throws in this runtime — this async form
        // verifies over Workers' WebCrypto
      );
    } catch (err) {
      throw new AdapterVerificationError(
        `Stripe signature verification failed: ${err instanceof Error ? err.message : String(err)}`,
      );
    }

    if (!isHandledStripeEventType(event.type)) {
      return null; // verified, but no decision for this event type — ack only
    }
    // Verified, so the version is Stripe's own. An older payload shape fails
    // loudly (the webhook answers 400 and Stripe keeps retrying, visible in
    // its dashboard) instead of parsing into an empty subscription id.
    assertSupportedApiVersion(event);
    // Verified, so the mode is Stripe's own. Checked before any write.
    const expectedLive = expectedStripeLivemode(env);
    if (expectedLive !== null) {
      const livemode = (event as { livemode?: unknown }).livemode;
      const eventLive = typeof livemode === "boolean" ? livemode : null;
      if (eventLive !== expectedLive) throw new StripeModeMismatchError(expectedLive, eventLive);
    }
    return normalizeEvent(event);
  },
};

/** Thrown on ANY failure to verify a delivery. The webhook handler maps this
 * to 400 with zero D1 writes. */
export class AdapterVerificationError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "AdapterVerificationError";
  }
}

export { normalizeEvent, subscriptionIdOf, priceIdFromMetadata, isoFromUnix };
