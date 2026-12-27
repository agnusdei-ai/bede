import type Stripe from "stripe";
import { foundingPlan } from "../pricing";
import { isJurisdiction, type BillingAddress, type TaxStatus } from "../tax";

/**
 * Evidence contract for a future founding-deposit provider adapter. No route
 * calls this module. The caller must load the immutable, adult-authorized
 * order, authenticate the Stripe event using the correct account's webhook
 * secret, and get fresh, complete provider reads from that same account.
 * Neither browser data nor a claim of signature verification is enough.
 *
 * This checks payment evidence, not household eligibility, tax obligations,
 * refund eligibility, or membership access. It makes no provider request or
 * database change and never creates a reservation or a license.
 */

const DEADLINE_MS = Date.parse("2027-01-15T06:00:00.000Z"); // Midnight Central.
const plan = foundingPlan();

export interface AuthorizedDeposit {
  operation: string;
  household: string;
  account: string;
  livemode: boolean;
  customer: string;
  session: string;
  price: string;
  product: string;
  taxCode: string;
  currency: string;
  subtotalCents: number;
  taxCents: number;
  totalCents: number;
  /** An approved result from the tax decision, never an assumed zero. */
  taxStatus: Exclude<TaxStatus, "blocked">;
  taxDestination: string;
  /** Server time at order authorization, not a browser timestamp. */
  authorizedAtMs: number;
  /** The billing address used for the approved tax quote. Compare in memory;
   * do not include it in audit output or save a new copy with the proof. */
  billingAddress: BillingAddress;
}

type Intent = Pick<Stripe.PaymentIntent, "id" | "object" | "status" | "livemode" |
  "customer" | "currency" | "amount" | "amount_received" | "latest_charge" |
  "metadata" | "created">;
type Charge = Pick<Stripe.Charge, "id" | "object" | "status" | "livemode" |
  "customer" | "currency" | "amount" | "amount_captured" | "amount_refunded" |
  "captured" | "paid" | "disputed" | "refunded" | "payment_intent" | "created">;
type Session = Pick<Stripe.Checkout.Session, "id" | "object" | "status" | "mode" |
  "payment_status" | "livemode" | "customer" | "metadata" | "currency" |
  "amount_subtotal" | "amount_total" | "payment_intent" | "subscription" | "created" |
  "shipping_address_collection" | "shipping_cost"> & {
  collected_information: Pick<NonNullable<Stripe.Checkout.Session["collected_information"]>, "shipping_details"> | null;
  customer_details: Pick<NonNullable<Stripe.Checkout.Session["customer_details"]>, "address"> | null;
  automatic_tax: Pick<Stripe.Checkout.Session["automatic_tax"], "enabled" | "status">;
  total_details: Pick<NonNullable<Stripe.Checkout.Session["total_details"]>,
    "amount_discount" | "amount_shipping" | "amount_tax"> | null;
};
type Price = Pick<Stripe.Price, "id" | "object" | "livemode" | "currency" |
  "unit_amount" | "type" | "tax_behavior"> & {
  product: string | Pick<Stripe.Product, "id" | "object" | "livemode" | "tax_code">;
};
type Line = Pick<Stripe.LineItem, "id" | "object" | "quantity" | "currency" |
  "amount_subtotal" | "amount_discount" | "amount_tax" | "amount_total"> & { price: Price | null };
type SuccessEvent = Pick<Stripe.Event, "id" | "object" | "account" | "type" |
  "created" | "livemode"> & { data: { object: Intent } };

export interface DepositProviderSnapshot {
  /** Trusted account context from authenticated provider reads and the
   * verified webhook destination, not client-supplied account IDs. */
  readAccount: string;
  eventAccount: string;
  readAtMs: number;
  session: Session;
  lineItems: { has_more: boolean; data: readonly Line[] };
  intent: Intent;
  charge: Charge;
  /** Get a complete refund list for this exact charge. Any refund history
   * is reviewed rather than interpreted as still eligible for a place. */
  refunds: { chargeId: string; has_more: boolean; data: readonly unknown[] };
  successEvent: SuccessEvent;
}

type ReviewReason = "order_invalid" | "account_mismatch" | "checkout_mismatch" |
  "tax_mismatch" | "price_mismatch" | "payment_unconfirmed" |
  "charge_mismatch" | "reversal_review" | "success_event_unconfirmed" |
  "deadline_unconfirmed";

export type DepositEvidence =
  { status: "review"; reason: ReviewReason } |
  {
    status: "verified";
    operation: string;
    household: string;
    paymentId: string;
    eventId: string;
    subtotalCents: number;
    currency: string;
    /** Stripe success event creation time, not an exact settlement timestamp.
     * It proves success was already recorded before the deadline. */
    successObservedAtMs: number;
  };

function review(reason: ReviewReason): DepositEvidence {
  return { status: "review", reason };
}
function validId(value: unknown): value is string {
  return typeof value === "string" && value.length > 0 && value.trim() === value;
}
function validTime(value: number): boolean {
  return Number.isSafeInteger(value) && value > 0;
}
function nonnegative(value: number): boolean {
  return Number.isSafeInteger(value) && value >= 0;
}
function ref(value: string | { id: string } | null | undefined) {
  return typeof value === "string" ? value : value?.id;
}
function orderBinding(metadata: Stripe.Metadata | null, operation: string) {
  // A future payment-mode Checkout must write the same operation and purpose
  // on the Session and on payment_intent_data.metadata.
  return metadata?.bede_operation === operation && metadata?.bede_purpose === "founding_deposit";
}
function normalized(value: string | null | undefined) {
  return typeof value === "string" ? value.trim().toUpperCase() : "";
}
function sameAddress(expected: BillingAddress, observed: Stripe.Address | null | undefined) {
  if (!observed) return false;
  const fields = ["line1", "line2", "city", "state", "postal_code", "country"] as const;
  return fields.every(key => normalized(expected[key]) === normalized(observed[key]));
}

/**
 * Return a repeatable proof for one exact deposit, or a review reason. A
 * webhook event is only sufficient together with fresh paid readbacks.
 * Before the cutoff, the signed success event is conservative evidence that
 * Stripe had already recorded success. At or after the cutoff it cannot
 * distinguish late settlement from delayed event creation; keep the case
 * for review. Never use Session, Charge, or PaymentIntent creation time as
 * payment success time. The caller must enforce one-use payment/operation
 * recording atomically; a repeatable proof alone does not prevent replay.
 */
export function validateFoundingDeposit(
  order: AuthorizedDeposit, snapshot: DepositProviderSnapshot,
): DepositEvidence {
  if (!order || !snapshot) return review("order_invalid");
  const address = order.billingAddress;
  if (![order.operation, order.household, order.account, order.customer,
        order.session, order.price, order.product].every(validId) ||
      typeof order.livemode !== "boolean" || !/^txcd_\d{8}$/.test(order.taxCode) ||
      order.currency !== plan.currency || order.subtotalCents !== plan.deposit!.amount_cents ||
      !nonnegative(order.taxCents) || !Number.isSafeInteger(order.totalCents) ||
      order.totalCents !== order.subtotalCents + order.taxCents ||
      (order.taxCents === 0 ? order.taxStatus !== "established_zero" : order.taxStatus !== "taxed") ||
      !validTime(order.authorizedAtMs) || order.authorizedAtMs >= DEADLINE_MS ||
      !address || address.country !== "US" || !isJurisdiction(address.state) ||
      order.taxDestination !== `US-${address.state}` ||
      ![address.line1, address.city, address.postal_code].every(v => normalized(v).length > 0))
    return review("order_invalid");

  const { session, lineItems, intent, charge, refunds, successEvent: event } = snapshot;
  if (snapshot.readAccount !== order.account || snapshot.eventAccount !== order.account ||
      (event?.account !== undefined && event.account !== order.account) ||
      !validTime(snapshot.readAtMs) || snapshot.readAtMs < order.authorizedAtMs)
    return review("account_mismatch");

  if (!session || session.object !== "checkout.session" || session.id !== order.session ||
      session.livemode !== order.livemode || session.mode !== "payment" ||
      session.subscription !== null || ref(session.customer) !== order.customer ||
      !orderBinding(session.metadata, order.operation) ||
      session.currency !== order.currency || session.amount_subtotal !== order.subtotalCents ||
      session.amount_total !== order.totalCents ||
      !validTime(session.created) || session.created < Math.floor(order.authorizedAtMs / 1000))
    return review("checkout_mismatch");

  if (session.automatic_tax?.enabled !== true || session.automatic_tax.status !== "complete" ||
      session.total_details?.amount_tax !== order.taxCents ||
      session.total_details.amount_discount !== 0 ||
      (session.total_details.amount_shipping !== 0 && session.total_details.amount_shipping !== null) ||
      session.shipping_address_collection !== null || session.shipping_cost !== null ||
      (session.collected_information !== null && session.collected_information?.shipping_details !== null) ||
      !sameAddress(address, session.customer_details?.address))
    return review("tax_mismatch");

  const line = lineItems?.data?.[0];
  const price = line?.price;
  const product = price?.product;
  if (lineItems?.has_more !== false || !Array.isArray(lineItems.data) || lineItems.data.length !== 1 || !line ||
      line.object !== "item" || !validId(line.id) || line.quantity !== 1 ||
      line.currency !== order.currency || line.amount_subtotal !== order.subtotalCents ||
      line.amount_discount !== 0 || line.amount_tax !== order.taxCents ||
      line.amount_total !== order.totalCents || !price || price.object !== "price" ||
      price.id !== order.price || price.livemode !== order.livemode ||
      price.currency !== order.currency || price.unit_amount !== order.subtotalCents ||
      price.type !== "one_time" || price.tax_behavior !== "exclusive" || !product ||
      typeof product === "string" || product.object !== "product" || product.id !== order.product ||
      product.livemode !== order.livemode || ref(product.tax_code) !== order.taxCode)
    return review("price_mismatch");

  if (session.status !== "complete" || session.payment_status !== "paid" ||
      !intent || intent.object !== "payment_intent" || !validId(intent.id) ||
      ref(session.payment_intent) !== intent.id || intent.status !== "succeeded" ||
      intent.livemode !== order.livemode || ref(intent.customer) !== order.customer ||
      !orderBinding(intent.metadata, order.operation) || intent.currency !== order.currency ||
      intent.amount !== order.totalCents || intent.amount_received !== order.totalCents ||
      !validTime(intent.created) || intent.created < session.created)
    return review("payment_unconfirmed");

  if (!charge || charge.object !== "charge" || !validId(charge.id) ||
      ref(intent.latest_charge) !== charge.id || ref(charge.payment_intent) !== intent.id ||
      charge.livemode !== order.livemode || ref(charge.customer) !== order.customer ||
      charge.currency !== order.currency || charge.amount !== order.totalCents ||
      charge.amount_captured !== order.totalCents || charge.status !== "succeeded" ||
      charge.paid !== true || charge.captured !== true || !validTime(charge.created) ||
      charge.created < intent.created)
    return review("charge_mismatch");

  if (charge.disputed !== false || charge.refunded !== false || charge.amount_refunded !== 0 ||
      refunds?.chargeId !== charge.id || refunds.has_more !== false ||
      !Array.isArray(refunds.data) || refunds.data.length !== 0)
    return review("reversal_review");

  const eventIntent = event?.data?.object;
  if (!event || event.object !== "event" || !validId(event.id) || event.type !== "payment_intent.succeeded" ||
      event.livemode !== order.livemode || !validTime(event.created) || event.created < charge.created ||
      event.created * 1000 > snapshot.readAtMs || !eventIntent ||
      eventIntent.object !== "payment_intent" || eventIntent.id !== intent.id ||
      eventIntent.status !== "succeeded" || eventIntent.livemode !== order.livemode ||
      ref(eventIntent.customer) !== order.customer || !orderBinding(eventIntent.metadata, order.operation) ||
      eventIntent.currency !== order.currency || eventIntent.created !== intent.created ||
      eventIntent.amount !== order.totalCents || eventIntent.amount_received !== order.totalCents ||
      ref(eventIntent.latest_charge) !== charge.id)
    return review("success_event_unconfirmed");

  const successObservedAtMs = event.created * 1000;
  if (successObservedAtMs >= DEADLINE_MS) return review("deadline_unconfirmed");
  return {
    status: "verified", operation: order.operation, household: order.household,
    paymentId: intent.id, eventId: event.id, subtotalCents: order.subtotalCents,
    currency: order.currency, successObservedAtMs,
  };
}
