/**
 * Stripe adapter: the webhook's trust boundary.
 *
 * It verifies Stripe's signature BEFORE anything is parsed (a handler that
 * trusted payload fields first would be an unauthenticated "issue me a free
 * licence" endpoint), refuses a payload older than the API version it reads,
 * refuses an event in the other mode from this deployment, and then says only
 * WHICH subscription or charge the event concerns. What the licence becomes is
 * read back from Stripe by src/sync.ts, so nothing here decides it.
 *
 * Verification uses the Workers-native path: `constructEventAsync` with
 * `createSubtleCryptoProvider()` (the sync `constructEvent` throws in this
 * runtime). No Stripe client is made here; that is src/stripe_client.ts.
 */

import Stripe from "stripe";
import type { Env } from "../types";
import type { PaymentEvent, PaymentAdapter } from "./base";
import { expectedStripeLivemode } from "../stripe_client";

/** The subset of Stripe events this worker has a decision for. Every other
 * verified event type yields `null` from verifyAndParse (acknowledged,
 * never dispatched) — Stripe sends many we never asked for (e.g.
 * `invoice.created`, `charge.succeeded`). */
const HANDLED_EVENT_TYPES = new Set<string>([
  // A completed subscription-mode Checkout Session, and one paid by a
  // delayed method (bank debit) whose money has now cleared.
  "checkout.session.completed",
  "checkout.session.async_payment_succeeded",
  // Invoices paid or failed, and the subscription's own lifecycle. Each is
  // only a prompt to read the subscription back.
  "invoice.paid",
  "invoice.payment_failed",
  "customer.subscription.created",
  "customer.subscription.updated",
  "customer.subscription.deleted",
  // Money went back to the customer, or the customer disputed a charge. Both
  // require an authoritative charge and invoice read.
  "refund.created",
  "refund.updated",
  "refund.failed",
  "charge.refunded",
  "charge.dispute.created",
  // A renewal invoice drafted: its tax is checked before it is finalized.
  "invoice.created",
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

/** Subscription id from whichever object shape carries one. */
function subscriptionIdOf(sub: string | Stripe.Subscription | null | undefined): string | null {
  if (!sub) return null;
  if (typeof sub === "string") return sub;
  return sub.id;
}

function customerIdOf(customer: string | { id: string } | null | undefined): string {
  if (!customer) return "";
  return typeof customer === "string" ? customer : customer.id;
}

function invoiceSubscriptionId(invoice: Stripe.Invoice): string {
  return invoice.parent?.type === "subscription_details" && invoice.parent.subscription_details !== null
    ? subscriptionIdOf(invoice.parent.subscription_details.subscription) ?? ""
    : "";
}

function changed(event: Stripe.Event, subscriptionId: string, customerId: string): PaymentEvent {
  return {
    external_event_id: event.id,
    type: "subscription_changed",
    provider: "stripe",
    external_customer_id: customerId,
    external_subscription_id: subscriptionId,
  };
}

function invoiceSubscriptionMetadata(invoice: Stripe.Invoice): Record<string, string> {
  return invoice.parent?.type === "subscription_details" ? invoice.parent.subscription_details?.metadata ?? {} : {};
}

function invoiceTaxes(invoice: Stripe.Invoice): Array<{ amount: number; inclusive: boolean; reason: string; state: string | null }> {
  return (invoice.total_taxes ?? []).map((t) => {
    // The pinned SDK types give a line only its tax rate id; a state is read
    // when Stripe reports one, and otherwise the invoice's address is used.
    const details = t.tax_rate_details as unknown as { state?: unknown } | null;
    return {
      amount: t.amount,
      inclusive: t.tax_behavior === "inclusive",
      reason: String(t.taxability_reason ?? ""),
      state: typeof details?.state === "string" && details.state.length > 0 ? details.state : null,
    };
  });
}

function normalizeEvent(event: Stripe.Event): PaymentEvent {
  switch (event.type) {
    case "checkout.session.completed":
    case "checkout.session.async_payment_succeeded": {
      const session = event.data.object as Stripe.Checkout.Session;
      // The tax charged is compared once, on the first paid invoice: with
      // billing_address_collection "auto" the session may carry no state.
      return changed(event, subscriptionIdOf(session.subscription) ?? "", customerIdOf(session.customer));
    }
    case "invoice.paid":
    case "invoice.payment_failed": {
      const invoice = event.data.object as Stripe.Invoice;
      const subscriptionId = invoiceSubscriptionId(invoice);
      const customerId = customerIdOf(invoice.customer);
      const base = changed(event, subscriptionId, customerId);
      if (event.type !== "invoice.paid" || invoice.billing_reason !== "subscription_create") return base;
      const metadata = invoiceSubscriptionMetadata(invoice);
      return {
        ...base,
        tax_check: {
          source: "first_invoice",
          invoiceId: invoice.id ?? "",
          customerId,
          subscriptionId,
          chargedCents: invoice.total_taxes === null || invoice.total_taxes === undefined ? null : invoiceTaxes(invoice).reduce((n, t) => n + t.amount, 0),
          chargedState: invoice.customer_address?.state ?? null,
          recordedCents: metadata["bede_tax_cents"] ?? null,
          recordedDestination: metadata["bede_tax_destination"] ?? null,
        },
      };
    }
    case "invoice.created": {
      const invoice = event.data.object as Stripe.Invoice;
      const subscriptionId = invoiceSubscriptionId(invoice);
      const metadata = invoiceSubscriptionMetadata(invoice);
      // Only a subscription sold with tax at checkout (its bede_tax_* record)
      // is judged; one sold before keeps its own terms.
      const isBedeRenewal =
        invoice.billing_reason === "subscription_cycle" &&
        typeof metadata["bede_plan"] === "string" &&
        typeof metadata["bede_tax_destination"] === "string";
      return {
        external_event_id: event.id,
        type: "renewal_invoice_drafted",
        provider: "stripe",
        external_customer_id: customerIdOf(invoice.customer),
        external_subscription_id: subscriptionId,
        renewal: isBedeRenewal
          ? {
              invoiceId: invoice.id ?? "",
              subscriptionId,
              subtotalCents: invoice.subtotal,
              automaticTaxStatus: invoice.automatic_tax?.status ?? null,
              addressState: invoice.customer_address?.state ?? null,
              addressCountry: invoice.customer_address?.country ?? null,
              taxes: invoiceTaxes(invoice),
            }
          : null,
      };
    }
    case "customer.subscription.created":
    case "customer.subscription.updated":
    case "customer.subscription.deleted": {
      const sub = event.data.object as Stripe.Subscription;
      return changed(event, sub.id, customerIdOf(sub.customer));
    }
    case "refund.created":
    case "refund.updated":
    case "refund.failed": {
      const refund = event.data.object as Stripe.Refund;
      return {
        external_event_id: event.id, type: "charge_refunded", provider: "stripe",
        external_customer_id: "", external_subscription_id: "",
        external_charge_id: typeof refund.charge === "string" ? refund.charge : refund.charge?.id,
        refund_id: refund.id, refund_failed: event.type === "refund.failed",
      };
    }
    case "charge.refunded": {
      const charge = event.data.object as Stripe.Charge;
      return {
        external_event_id: event.id,
        type: "charge_refunded",
        provider: "stripe",
        external_customer_id: customerIdOf(charge.customer),
        external_subscription_id: "",
        external_charge_id: charge.id,
        refund_full: charge.refunded === true,
      };
    }
    case "charge.dispute.created": {
      const dispute = event.data.object as Stripe.Dispute;
      return {
        external_event_id: event.id,
        type: "charge_disputed",
        provider: "stripe",
        // A dispute carries no customer; the hold looks it up from the charge.
        external_customer_id: "",
        external_subscription_id: "",
        external_charge_id: typeof dispute.charge === "string" ? dispute.charge : dispute.charge?.id ?? "",
        external_dispute_id: dispute.id,
      };
    }
    default:
      // Guarded by isHandledStripeEventType before dispatch.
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

export { normalizeEvent, subscriptionIdOf };
