/**
 * A refund that arrives while the deployment has no price configured.
 *
 * An empty STRIPE_PRICE_ID_ANNUAL does not mean nothing was sold: a purchase
 * made while the price was set, whose webhook was lost, is recovered by the
 * Stripe pass once the price is set again. A refund for that purchase must be
 * recorded, alerted and hold the licence the recovery later issues. Stripe is
 * still asked (the storefront's bede_checkout marker on the checkout session),
 * and when it cannot be asked the refund is recorded conservatively.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Env } from "../../src/types";
import type { PaymentEvent } from "../../src/adapters/base";
import { createTestD1 } from "../helpers/d1sqlite";
import { VECTOR } from "../vectors/cross-language";
import { applyHold, stripeHoldDeps } from "../../src/billing/holds";
import { REFUND_AND_DISPUTE_POLICY } from "../../src/billing/refund_policy";
import { reconcileStripe, type ReconcileDeps } from "../../src/reconcile";

const { sendSpy, stripeFake } = vi.hoisted(() => ({
  sendSpy: vi.fn<(input: { to: string; subject: string; html: string }) => Promise<void>>(),
  stripeFake: {
    subscriptions: { list: vi.fn() },
    checkout: { sessions: { list: vi.fn() } },
    charges: { retrieve: vi.fn() },
  },
}));
vi.mock("../../src/email/resend", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../src/email/resend")>();
  return { ...actual, createResendClient: vi.fn(() => ({ send: sendSpy })) };
});
vi.mock("../../src/billing/subscription", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../src/billing/subscription")>();
  return { ...actual, stripeClient: vi.fn(() => stripeFake) };
});

const PRICE = "price_family";
const QUIET = { info: () => {}, error: () => {} };

function makeEnv(overrides: Partial<Env> = {}): Env {
  return {
    DB: createTestD1(),
    ED25519_PRIVATE_KEY: VECTOR.private_key_pem,
    RESEND_API_KEY: "re_test",
    RESEND_FROM_ADDRESS: "Bede <licenses@bede.example>",
    STRIPE_SECRET_KEY: "sk_test_holds",
    STRIPE_WEBHOOK_SECRET: "whsec_x",
    OPERATOR_ALERT_EMAIL: "operator@example.invalid",
    ...overrides,
  } as Env;
}

const refund: PaymentEvent = {
  external_event_id: "evt_r",
  type: "charge_refunded",
  customer_email: "",
  external_customer_id: "cus_1",
  external_subscription_id: "",
  tier: "core",
  seats: 6,
  provider: "stripe",
  external_charge_id: "ch_1",
  refund_full: true,
};

async function flags(env: Env): Promise<number> {
  return (await env.DB.prepare("select count(*) as n from customer_billing_flags").bind().first<{ n: number }>())!.n;
}

beforeEach(() => {
  sendSpy.mockReset();
  sendSpy.mockResolvedValue(undefined);
  stripeFake.subscriptions.list.mockReset();
  stripeFake.checkout.sessions.list.mockReset();
});

describe("a refund while no price is configured", () => {
  it("is recorded for a Bede checkout customer, and the licence recovered later is held", async () => {
    const shared = createTestD1();
    const noPrice = makeEnv({ DB: shared, STRIPE_PRICE_ID_ANNUAL: "" });
    stripeFake.checkout.sessions.list.mockResolvedValue({
      data: [{ id: "cs_1", metadata: { price_id: PRICE, bede_checkout: "family" } }],
      has_more: false,
    });
    const result = await applyHold(noPrice, refund);
    expect(result.notBede).toBeUndefined();
    expect(stripeFake.subscriptions.list).not.toHaveBeenCalled();
    expect(stripeFake.checkout.sessions.list).toHaveBeenCalledWith({ customer: "cus_1", limit: 100 });
    expect(await flags(noPrice)).toBe(1);
    expect(sendSpy).toHaveBeenCalledTimes(1);

    // The price is set again; the Stripe pass recovers the stranded purchase.
    const withPrice = makeEnv({ DB: shared, STRIPE_PRICE_ID_ANNUAL: PRICE });
    const deps: ReconcileDeps = {
      async listPaidInvoices() {
        return {
          invoices: [{
            id: "in_first",
            subscriptionId: "sub_1",
            billingReason: "subscription_create",
            paidAt: Math.floor(Date.now() / 1000) - 3600,
            customerId: "cus_1",
            customerEmail: "family@example.com",
            priceId: PRICE,
            periodEnd: null,
          }],
          truncated: false,
        };
      },
      async retrieveSubscriptionStatus() {
        return "active"; // a refund does not cancel the subscription
      },
      async retrieveCustomerEmail() {
        return "family@example.com";
      },
    };
    const run = await reconcileStripe(withPrice, new Date().toISOString(), deps, QUIET);
    expect(run.retried).toBe(1);
    const licences = await shared.prepare("select status, hold_reason from licenses").bind().all();
    expect(licences.results).toEqual([{ status: "active", hold_reason: "refund" }]);
  });

  it("is not recorded for a customer with no Bede checkout (another product on the account)", async () => {
    const env = makeEnv({ STRIPE_PRICE_ID_ANNUAL: "" });
    stripeFake.checkout.sessions.list.mockResolvedValue({
      data: [{ id: "cs_bakery", metadata: { order: "bread" } }],
      has_more: false,
    });
    const result = await applyHold(env, { ...refund, external_customer_id: "cus_bakery" });
    expect(result.notBede).toBe(true);
    expect(await flags(env)).toBe(0);
    expect(sendSpy).not.toHaveBeenCalled();
  });

  it("is recorded conservatively when Stripe cannot be asked (no key, or a provider error)", async () => {
    const noKey = makeEnv({ STRIPE_PRICE_ID_ANNUAL: "", STRIPE_SECRET_KEY: "" });
    expect((await applyHold(noKey, refund)).notBede).toBeUndefined();
    expect(await flags(noKey)).toBe(1);

    const down = makeEnv({ STRIPE_PRICE_ID_ANNUAL: "" });
    stripeFake.checkout.sessions.list.mockRejectedValue(new Error("stripe down"));
    expect((await applyHold(down, refund)).notBede).toBeUndefined();
    expect(await flags(down)).toBe(1);
  });

  it("an unread page of checkouts is not taken as 'not Bede'", async () => {
    stripeFake.checkout.sessions.list.mockResolvedValue({ data: [{ id: "cs_x", metadata: {} }], has_more: true });
    const deps = stripeHoldDeps({ STRIPE_SECRET_KEY: "sk_test_holds" });
    await expect(deps.customerHasBedeSubscription("cus_1", [])).rejects.toThrow("too_many_checkouts");
  });
});

describe("with a price configured, the checkout marker still counts", () => {
  it("a Bede checkout on a price no longer configured is Bede's", async () => {
    stripeFake.subscriptions.list.mockResolvedValue({
      data: [{ items: { data: [{ price: { id: "price_old" } }] } }],
      has_more: false,
    });
    stripeFake.checkout.sessions.list.mockResolvedValue({
      data: [{ id: "cs_1", metadata: { bede_checkout: "family" } }],
      has_more: false,
    });
    const deps = stripeHoldDeps({ STRIPE_SECRET_KEY: "sk_test_holds" });
    expect(await deps.customerHasBedeSubscription("cus_1", [PRICE])).toBe(true);
  });

  it("a matching subscription answers without reading checkouts", async () => {
    stripeFake.subscriptions.list.mockResolvedValue({
      data: [{ items: { data: [{ price: { id: PRICE } }] } }],
      has_more: false,
    });
    const deps = stripeHoldDeps({ STRIPE_SECRET_KEY: "sk_test_holds" });
    expect(await deps.customerHasBedeSubscription("cus_1", [PRICE])).toBe(true);
    expect(stripeFake.checkout.sessions.list).not.toHaveBeenCalled();
  });
});
