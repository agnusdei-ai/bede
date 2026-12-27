import { describe, expect, it } from "vitest";
import {
  validateFoundingDeposit, type AuthorizedDeposit, type DepositProviderSnapshot,
} from "../../src/billing/founding_evidence";
import { DEPOSIT_PURCHASE_OPEN, foundingPlan, standardPlan, unenforcedRestrictions } from "../../src/pricing";

const cutoff = Date.parse("2027-01-15T06:00:00.000Z");
const cutoffSeconds = cutoff / 1000;

function fixture(livemode = false): { order: AuthorizedDeposit; snapshot: DepositProviderSnapshot } {
  const order: AuthorizedDeposit = {
    operation: "operation-1", household: "household-1", account: "acct_fixture",
    livemode, customer: "cus_fixture", session: "cs_fixture", price: "price_fixture",
    product: "prod_fixture", taxCode: "txcd_10202001", currency: "usd",
    subtotalCents: 99_900, taxCents: 8_242, totalCents: 108_142,
    taxStatus: "taxed", taxDestination: "US-TX",
    authorizedAtMs: cutoff - 20_000,
    // Synthetic address and amount. This test makes no claim about actual tax.
    billingAddress: {
      line1: "100 Example Street", line2: "Unit 1", city: "Example", state: "TX", postal_code: "12345", country: "US",
    },
  };
  const metadata = { bede_operation: order.operation, bede_purpose: "founding_deposit" };
  const intent: DepositProviderSnapshot["intent"] = {
    id: "pi_fixture", object: "payment_intent", status: "succeeded", livemode, customer: order.customer,
    currency: order.currency, amount: order.totalCents, amount_received: order.totalCents,
    latest_charge: "ch_fixture", metadata: { ...metadata }, created: cutoffSeconds - 12,
  };
  const snapshot: DepositProviderSnapshot = {
    readAccount: order.account, eventAccount: order.account, readAtMs: cutoff + 60_000,
    session: {
      id: order.session, object: "checkout.session", status: "complete", mode: "payment",
      payment_status: "paid", livemode, customer: order.customer, metadata: { ...metadata },
      currency: order.currency, amount_subtotal: order.subtotalCents, amount_total: order.totalCents,
      payment_intent: intent.id, subscription: null, created: cutoffSeconds - 15,
      collected_information: null, shipping_address_collection: null, shipping_cost: null,
      automatic_tax: { enabled: true, status: "complete" },
      total_details: { amount_tax: order.taxCents, amount_discount: 0, amount_shipping: 0 },
      customer_details: { address: { ...order.billingAddress } },
    },
    lineItems: {
      has_more: false, data: [{
        id: "li_fixture", object: "item", quantity: 1, currency: order.currency,
        amount_subtotal: order.subtotalCents, amount_tax: order.taxCents,
        amount_discount: 0, amount_total: order.totalCents,
        price: {
          id: order.price, object: "price", livemode, currency: order.currency,
          unit_amount: order.subtotalCents, type: "one_time", tax_behavior: "exclusive",
          product: { id: order.product, object: "product", livemode, tax_code: order.taxCode },
        },
      }],
    },
    intent,
    charge: {
      id: "ch_fixture", object: "charge", status: "succeeded", livemode,
      customer: order.customer, currency: order.currency, amount: order.totalCents,
      amount_captured: order.totalCents, amount_refunded: 0, paid: true, captured: true,
      disputed: false, refunded: false, payment_intent: intent.id, created: cutoffSeconds - 10,
    },
    refunds: { chargeId: "ch_fixture", has_more: false, data: [] },
    successEvent: {
      id: "evt_fixture", object: "event", type: "payment_intent.succeeded",
      created: cutoffSeconds - 1, livemode, data: { object: { ...intent, metadata: { ...intent.metadata } } },
    },
  };
  return { order, snapshot };
}

type Fixture = ReturnType<typeof fixture>;

describe("founding deposit evidence contract", () => {
  it("returns only bound, repeatable proof from complete provider evidence", () => {
    const { order, snapshot } = fixture();
    const expected = {
      status: "verified", operation: order.operation, household: order.household,
      paymentId: snapshot.intent.id, eventId: snapshot.successEvent.id,
      subtotalCents: order.subtotalCents, currency: "usd", successObservedAtMs: cutoff - 1000,
    };
    expect(validateFoundingDeposit(order, snapshot)).toEqual(expected);
    expect(validateFoundingDeposit(order, snapshot)).toEqual(expected);
    expect(JSON.stringify(expected)).not.toContain(order.billingAddress.line1);
  });

  it("accepts a verified success observed before midnight even when webhooks arrive later", () => {
    const { order, snapshot } = fixture();
    expect(snapshot.readAtMs).toBeGreaterThan(cutoff);
    expect(validateFoundingDeposit(order, snapshot).status).toBe("verified");
  });

  it("requires matching mode consistently rather than treating live and sandbox as interchangeable", () => {
    const { order, snapshot } = fixture(true);
    expect(validateFoundingDeposit(order, snapshot).status).toBe("verified");
    expect(validateFoundingDeposit({ ...order, livemode: false }, snapshot).status).toBe("review");
  });

  it("accepts zero tax only as a complete matching quote and Checkout result", () => {
    const { order, snapshot } = fixture();
    order.taxCents = 0;
    order.taxStatus = "established_zero";
    order.totalCents = order.subtotalCents;
    snapshot.session.amount_total = order.totalCents;
    snapshot.session.total_details!.amount_tax = 0;
    snapshot.lineItems.data[0]!.amount_tax = 0;
    snapshot.lineItems.data[0]!.amount_total = order.totalCents;
    for (const intent of [snapshot.intent, snapshot.successEvent.data.object]) {
      intent.amount = order.totalCents;
      intent.amount_received = order.totalCents;
    }
    snapshot.charge.amount = order.totalCents;
    snapshot.charge.amount_captured = order.totalCents;
    expect(validateFoundingDeposit(order, snapshot).status).toBe("verified");
    snapshot.session.automatic_tax.status = "requires_location_inputs";
    expect(validateFoundingDeposit(order, snapshot)).toEqual({ status: "review", reason: "tax_mismatch" });
  });

  it("never infers a successful deposit from an old Charge creation date", () => {
    const { order, snapshot } = fixture();
    for (const timestamp of [cutoffSeconds, cutoffSeconds + 1]) {
      snapshot.successEvent.created = timestamp;
      expect(validateFoundingDeposit(order, snapshot)).toEqual({ status: "review", reason: "deadline_unconfirmed" });
    }
    // A cutoff at the exact second is review-only, not an automatic refund.
    expect(snapshot.charge.created).toBeLessThan(cutoffSeconds);
  });

  it("keeps both family offers and the deposit route closed", () => {
    expect(DEPOSIT_PURCHASE_OPEN).toBe(false);
    for (const plan of [foundingPlan(), standardPlan()])
      expect(unenforcedRestrictions(plan)).toContain("first_qualifying_families");
  });

  const cases: Array<[string, (f: Fixture) => void, string]> = [
    ["invalid subtotal", f => { f.order.subtotalCents--; }, "order_invalid"],
    ["invalid quote total", f => { f.order.totalCents++; }, "order_invalid"],
    ["unestablished zero tax quote", f => { f.order.taxCents = 0; f.order.totalCents = f.order.subtotalCents; }, "order_invalid"],
    ["wrong quoted destination", f => { f.order.taxDestination = "US-CA"; }, "order_invalid"],
    ["unknown tax code", f => { f.order.taxCode = ""; }, "order_invalid"],
    ["authorization at cutoff", f => { f.order.authorizedAtMs = cutoff; }, "order_invalid"],
    ["foreign read account", f => { f.snapshot.readAccount = "acct_other"; }, "account_mismatch"],
    ["foreign webhook destination", f => { f.snapshot.eventAccount = "acct_other"; }, "account_mismatch"],
    ["foreign event account", f => { f.snapshot.successEvent.account = "acct_other"; }, "account_mismatch"],
    ["foreign checkout session", f => { f.snapshot.session.id = "cs_other"; }, "checkout_mismatch"],
    ["wrong mode", f => { f.snapshot.session.mode = "subscription"; }, "checkout_mismatch"],
    ["subscription attached to deposit", f => { f.snapshot.session.subscription = "sub_other"; }, "checkout_mismatch"],
    ["foreign customer", f => { f.snapshot.session.customer = "cus_other"; }, "checkout_mismatch"],
    ["wrong checkout currency", f => { f.snapshot.session.currency = "cad"; }, "checkout_mismatch"],
    ["wrong Checkout total", f => { f.snapshot.session.amount_total = 1; }, "checkout_mismatch"],
    ["wrong checkout operation", f => { f.snapshot.session.metadata!.bede_operation = "op_other"; }, "checkout_mismatch"],
    ["wrong checkout purpose", f => { f.snapshot.session.metadata!.bede_purpose = "membership"; }, "checkout_mismatch"],
    ["tax disabled", f => { f.snapshot.session.automatic_tax.enabled = false; }, "tax_mismatch"],
    ["tax total mismatch", f => { f.snapshot.session.total_details!.amount_tax = 0; }, "tax_mismatch"],
    ["shipping amount", f => { f.snapshot.session.total_details!.amount_shipping = 1; }, "tax_mismatch"],
    ["shipping address override", f => { f.snapshot.session.shipping_address_collection = { allowed_countries: ["US"] }; }, "tax_mismatch"],
    ["discount", f => { f.snapshot.session.total_details!.amount_discount = 1; }, "tax_mismatch"],
    ["unverified tax address", f => { f.snapshot.session.customer_details = null; }, "tax_mismatch"],
    ["address state mismatch", f => { f.snapshot.session.customer_details!.address!.state = "CA"; }, "tax_mismatch"],
    ["same ZIP different street", f => { f.snapshot.session.customer_details!.address!.line1 = "101 Example Street"; }, "tax_mismatch"],
    ["line missing", f => { f.snapshot.lineItems.data = []; }, "price_mismatch"],
    ["duplicate line", f => { f.snapshot.lineItems.data = [f.snapshot.lineItems.data[0]!, f.snapshot.lineItems.data[0]!]; }, "price_mismatch"],
    ["paginated line list", f => { f.snapshot.lineItems.has_more = true; }, "price_mismatch"],
    ["wrong quantity", f => { f.snapshot.lineItems.data[0]!.quantity = 2; }, "price_mismatch"],
    ["wrong Price", f => { f.snapshot.lineItems.data[0]!.price!.id = "price_other"; }, "price_mismatch"],
    ["recurring deposit price", f => { f.snapshot.lineItems.data[0]!.price!.type = "recurring"; }, "price_mismatch"],
    ["inclusive tax", f => { f.snapshot.lineItems.data[0]!.price!.tax_behavior = "inclusive"; }, "price_mismatch"],
    ["unexpanded product", f => { f.snapshot.lineItems.data[0]!.price!.product = "prod_fixture"; }, "price_mismatch"],
    ["wrong product tax classification", f => {
      const p = f.snapshot.lineItems.data[0]!.price!.product;
      if (typeof p !== "string") p.tax_code = "txcd_00000000";
    }, "price_mismatch"],
    ["unpaid despite complete checkout", f => { f.snapshot.session.payment_status = "unpaid"; }, "payment_unconfirmed"],
    ["ACH processing", f => { f.snapshot.intent.status = "processing"; }, "payment_unconfirmed"],
    ["failed bank payment", f => { f.snapshot.intent.status = "requires_payment_method"; }, "payment_unconfirmed"],
    ["wrong payment intent", f => { f.snapshot.intent.id = "pi_other"; }, "payment_unconfirmed"],
    ["wrong intent operation", f => { f.snapshot.intent.metadata.bede_operation = "op_other"; }, "payment_unconfirmed"],
    ["partial received amount", f => { f.snapshot.intent.amount_received--; }, "payment_unconfirmed"],
    ["foreign payment customer", f => { f.snapshot.intent.customer = "cus_other"; }, "payment_unconfirmed"],
    ["wrong charge", f => { f.snapshot.charge.id = "ch_other"; }, "charge_mismatch"],
    ["authorization without capture", f => { f.snapshot.charge.captured = false; }, "charge_mismatch"],
    ["partial capture", f => { f.snapshot.charge.amount_captured--; }, "charge_mismatch"],
    ["disputed charge", f => { f.snapshot.charge.disputed = true; }, "reversal_review"],
    ["partial refund", f => { f.snapshot.charge.amount_refunded = 1; }, "reversal_review"],
    ["full refund", f => { f.snapshot.charge.refunded = true; }, "reversal_review"],
    ["pending refund", f => { f.snapshot.refunds.data = [{ id: "re_fixture", status: "pending" }]; }, "reversal_review"],
    ["incomplete refunds", f => { f.snapshot.refunds.has_more = true; }, "reversal_review"],
    ["wrong refund lookup", f => { f.snapshot.refunds.chargeId = "ch_other"; }, "reversal_review"],
    ["foreign success event mode", f => { f.snapshot.successEvent.livemode = true; }, "success_event_unconfirmed"],
    ["non-success event", f => { f.snapshot.successEvent.type = "payment_intent.processing"; }, "success_event_unconfirmed"],
    ["foreign success event payment", f => { f.snapshot.successEvent.data.object.id = "pi_other"; }, "success_event_unconfirmed"],
    ["wrong event operation", f => { f.snapshot.successEvent.data.object.metadata.bede_operation = "op_other"; }, "success_event_unconfirmed"],
    ["wrong event charge", f => { f.snapshot.successEvent.data.object.latest_charge = "ch_other"; }, "success_event_unconfirmed"],
    ["event from the future", f => { f.snapshot.successEvent.created = f.snapshot.readAtMs / 1000 + 1; }, "success_event_unconfirmed"],
  ];
  it.each(cases)("reviews %s", (_name, mutate, reason) => {
    const f = fixture();
    mutate(f);
    expect(validateFoundingDeposit(f.order, f.snapshot)).toEqual({ status: "review", reason });
  });

  it("cannot replay another order's success evidence after rebinding checkout metadata", () => {
    const { order, snapshot } = fixture();
    const other: AuthorizedDeposit = { ...order, operation: "operation-2", household: "household-2" };
    snapshot.session.metadata!.bede_operation = other.operation;
    snapshot.intent.metadata.bede_operation = other.operation;
    expect(validateFoundingDeposit(other, snapshot)).toEqual({ status: "review", reason: "success_event_unconfirmed" });
  });

  it("returns review when a successful snapshot is followed by a reversal", () => {
    const { order, snapshot } = fixture();
    expect(validateFoundingDeposit(order, snapshot).status).toBe("verified");
    snapshot.charge.amount_refunded = order.totalCents;
    snapshot.charge.refunded = true;
    expect(validateFoundingDeposit(order, snapshot)).toEqual({ status: "review", reason: "reversal_review" });
  });
});
