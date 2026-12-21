/**
 * Stripe adapter tests — the signature gate and the event normalization.
 * Signatures here are computed the way Stripe computes them
 * (HMAC-SHA256 over `t=timestamp.payload`), so constructEventAsync —
 * running with the SAME createSubtleCryptoProvider the Worker uses —
 * verifies against a genuinely valid signature, and rejects genuinely
 * tampered ones.
 */

import { createHmac } from "node:crypto";
import { describe, expect, it } from "vitest";
import { AdapterVerificationError, StripeApiVersionError, stripeAdapter } from "../../src/adapters/stripe";

const SECRET = "whsec_test_secret_abcdef0123456789";

function stripeSignatureHeader(payload: string, secret: string, timestampSeconds?: number): string {
  const t = timestampSeconds ?? Math.floor(Date.now() / 1000);
  const v1 = createHmac("sha256", secret).update(`${t}.${payload}`).digest("hex");
  return `t=${t},v1=${v1}`;
}

function stripeEvent(id: string, type: string, dataObject: Record<string, unknown>): string {
  return JSON.stringify({
    id,
    object: "event",
    api_version: "2025-09-30.clover",
    created: Math.floor(Date.now() / 1000),
    data: { object: dataObject },
    type,
  });
}

function signedRequest(payload: string, secret = SECRET, timestamp?: number): Request {
  return new Request("https://license.example.com/v1/webhooks/stripe", {
    method: "POST",
    headers: {
      "content-type": "application/json",
      "stripe-signature": stripeSignatureHeader(payload, secret, timestamp),
    },
    body: payload,
  });
}

const ENV = { STRIPE_WEBHOOK_SECRET: SECRET } as Parameters<typeof stripeAdapter.verifyAndParse>[1];

const SESSION_DATA = {
  object: "checkout.session",
  id: "cs_test_123",
  customer: "cus_test_123",
  // The adapter reads the collected email from customer_details — where
  // Stripe puts it on real sessions.
  customer_details: { email: "family@example.com" },
  payment_status: "paid",
  customer_email: "family@example.com",
  subscription: "sub_test_123",
  metadata: { price_id: "price_test_family" },
};

const INVOICE_DATA = {
  object: "invoice",
  customer: "cus_test_123",
  customer_email: "family@example.com",
  parent: { type: "subscription_details", subscription_details: { subscription: "sub_test_123" } },
  lines: {
    data: [
      {
        period: { start: 1795000000, end: 1798761600 },
        pricing: { price_details: { price: "price_test_family" } },
      },
    ],
  },
  next_payment_attempt: null,
};

describe("signature verification", () => {
  it("verifies a genuinely signed delivery", async () => {
    const event = await stripeAdapter.verifyAndParse(
      signedRequest(stripeEvent("evt_1", "checkout.session.completed", SESSION_DATA)),
      ENV,
    );
    expect(event).not.toBeNull();
    expect(event!.external_event_id).toBe("evt_1");
  });

  it("rejects a tampered payload (400-class failure, zero tolerance)", async () => {
    const payload = stripeEvent("evt_1", "checkout.session.completed", SESSION_DATA);
    const tampered = payload.replace("family@example.com", "attacker@evil.com");
    const request = new Request("https://license.example.com/v1/webhooks/stripe", {
      method: "POST",
      headers: { "stripe-signature": stripeSignatureHeader(payload, SECRET) },
      body: tampered, // signed body ≠ delivered body
    });
    await expect(stripeAdapter.verifyAndParse(request, ENV)).rejects.toBeInstanceOf(
      AdapterVerificationError,
    );
  });

  it("rejects a missing stripe-signature header", async () => {
    const request = new Request("https://license.example.com/v1/webhooks/stripe", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: stripeEvent("evt_1", "checkout.session.completed", SESSION_DATA),
    });
    await expect(stripeAdapter.verifyAndParse(request, ENV)).rejects.toThrow(/missing stripe-signature/);
  });

  it("rejects a signature made with the wrong secret", async () => {
    await expect(
      stripeAdapter.verifyAndParse(
        signedRequest(stripeEvent("evt_1", "checkout.session.completed", SESSION_DATA), "whsec_other_secret"),
        ENV,
      ),
    ).rejects.toBeInstanceOf(AdapterVerificationError);
  });
});

describe("event normalization", () => {
  async function parse(type: string, data: Record<string, unknown>) {
    return stripeAdapter.verifyAndParse(signedRequest(stripeEvent(`evt_${type}`, type, data)), ENV);
  }

  it("a checkout, either kind, names its subscription, and carries only the tax charged beside the tax recorded", async () => {
    for (const type of ["checkout.session.completed", "checkout.session.async_payment_succeeded"]) {
      const parsed = await parse(type, SESSION_DATA);
      const { tax_check, ...rest } = parsed as typeof parsed & { tax_check?: Record<string, unknown> };
      expect(rest).toEqual({
        external_event_id: `evt_${type}`,
        type: "subscription_changed",
        provider: "stripe",
        external_customer_id: "cus_test_123",
        external_subscription_id: "sub_test_123",
      });
      expect(Object.keys(tax_check ?? {}).sort()).toEqual(
        ["chargedCents", "chargedState", "customerId", "recordedCents", "recordedDestination", "source", "subscriptionId"],
      );
      // No email, name or address beyond the state.
      expect(JSON.stringify(tax_check)).not.toMatch(/@/);
    }
  });

  it("a paid or failed invoice names the subscription it belongs to", async () => {
    for (const type of ["invoice.paid", "invoice.payment_failed"]) {
      expect(await parse(type, INVOICE_DATA)).toMatchObject({
        type: "subscription_changed",
        external_subscription_id: "sub_test_123",
        external_customer_id: "cus_test_123",
      });
    }
  });

  it("the subscription's own created, updated and deleted events name it", async () => {
    for (const type of ["customer.subscription.created", "customer.subscription.updated", "customer.subscription.deleted"]) {
      expect(await parse(type, { object: "subscription", id: "sub_9", customer: { id: "cus_9" } })).toMatchObject({
        type: "subscription_changed",
        external_subscription_id: "sub_9",
        external_customer_id: "cus_9",
      });
    }
  });

  it("a checkout with no subscription names none, so nothing is synced", async () => {
    expect(await parse("checkout.session.completed", { ...SESSION_DATA, subscription: null })).toMatchObject({
      external_subscription_id: "",
    });
  });

  it("returns null for verified events that carry no decision", async () => {
    const event = await stripeAdapter.verifyAndParse(
      signedRequest(stripeEvent("evt_other", "charge.succeeded", { object: "charge", id: "ch_1" })),
      ENV,
    );
    expect(event).toBeNull();
  });
});

describe("refunds, disputes and the API version guard", () => {
  async function parse(payload: string) {
    return stripeAdapter.verifyAndParse(
      new Request("https://x/v1/webhooks/stripe", {
        method: "POST",
        headers: { "stripe-signature": stripeSignatureHeader(payload, SECRET) },
        body: payload,
      }),
      { STRIPE_WEBHOOK_SECRET: SECRET } as never,
    );
  }

  it("normalizes charge.refunded with its customer and whether it was in full", async () => {
    const event = await parse(stripeEvent("evt_r", "charge.refunded", { object: "charge", id: "ch_1", customer: "cus_1", refunded: false }));
    expect(event).toMatchObject({ type: "charge_refunded", external_customer_id: "cus_1", external_charge_id: "ch_1", refund_full: false });
  });

  it("normalizes charge.dispute.created with its charge (a dispute names no customer)", async () => {
    const event = await parse(stripeEvent("evt_d", "charge.dispute.created", { object: "dispute", id: "dp_1", charge: "ch_9" }));
    expect(event).toMatchObject({ type: "charge_disputed", external_customer_id: "", external_charge_id: "ch_9", external_dispute_id: "dp_1" });
  });

  it("refuses a verified invoice event in an API version older than 2025-03-31", async () => {
    const payload = JSON.stringify({
      id: "evt_old",
      object: "event",
      api_version: "2024-06-20",
      created: Math.floor(Date.now() / 1000),
      data: { object: { object: "invoice", subscription: "sub_1" } },
      type: "invoice.paid",
    });
    await expect(parse(payload)).rejects.toBeInstanceOf(StripeApiVersionError);
  });

});
