/**
 * Operator routes: reinstate (the only way out of an administrative
 * revocation), resync a subscription from Stripe, look up an operation, the
 * complimentary licence's refusal for a paying family, and the staging-only
 * test-clock checkout.
 */

import { describe, expect, it, vi } from "vitest";
import { handleOperator, stripeOperatorDeps, type OperatorStripeDeps } from "../../src/routes/operator";
import { createSlidingWindowLimiter } from "../../src/ratelimit";
import type { Env } from "../../src/types";
import { createTestD1 } from "../helpers/d1sqlite";
import { familyPlan } from "../../src/pricing";
import { StripeFake, fakeSubscription } from "../helpers/stripe_fake";
import { VECTOR } from "../vectors/cross-language";

const { sendSpy } = vi.hoisted(() => ({ sendSpy: vi.fn(async (_input: { to: string }) => ({ id: "m" })) }));
vi.mock("../../src/email/resend", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../src/email/resend")>();
  return { ...actual, createResendClient: vi.fn(() => ({ send: sendSpy })) };
});

function makeEnv(overrides: Partial<Env> = {}): Env {
  return {
    DB: createTestD1(),
    OPERATOR_TOKEN: "tok",
    RESEND_API_KEY: "re_test",
    RESEND_FROM_ADDRESS: "Bede <licenses@bede.example>",
    ...overrides,
  } as Env;
}

function req(path: string, method = "GET", body?: unknown, token: string | null = "tok"): Request {
  return new Request(`https://staging.example.workers.dev${path}`, {
    method,
    headers: {
      "content-type": "application/json",
      "cf-connecting-ip": "203.0.113.7",
      ...(token ? { authorization: `Bearer ${token}` } : {}),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

async function seed(env: Env, status = "active", revokedBy: string | null = null): Promise<void> {
  await env.DB.prepare("insert into customers (id, email, created_at) values ('c1', 'family@example.com', '2026-10-01')").bind().run();
  await env.DB.prepare(
    `insert into licenses (id, customer_id, tier, seats, max_activations, status, valid_until,
       payment_provider, external_customer_id, external_subscription_id, license_key, created_at, revoked_by)
     values ('lic_1', 'c1', 'core', 6, 2, ?, '2027-01-01T00:00:00.000Z', 'stripe', 'cus_1', 'sub_1', 'k', '2026-10-01', ?)`,
  ).bind(status, revokedBy).run();
}

describe("revoke and reinstate", () => {
  it("an operator revoke is administrative, and reinstate flips it back and is recorded", async () => {
    const env = makeEnv();
    await seed(env);
    const limiter = createSlidingWindowLimiter();
    await handleOperator(req("/operator/licenses/lic_1/revoke", "POST"), env, limiter);
    expect(await env.DB.prepare("select status, revoked_by from licenses").bind().first()).toEqual({ status: "revoked", revoked_by: "operator" });
    const res = await handleOperator(req("/operator/licenses/lic_1/reinstate", "POST"), env, limiter);
    expect(res.status).toBe(200);
    expect(await env.DB.prepare("select status, revoked_by from licenses").bind().first()).toEqual({ status: "active", revoked_by: null });
    const ledger = await env.DB.prepare("select actor_kind from billing_events where action = 'license_reinstated'").bind().first();
    expect(ledger).toEqual({ actor_kind: "operator" });
  });

  it("reinstating an active licence answers 409", async () => {
    const env = makeEnv();
    await seed(env);
    expect((await handleOperator(req("/operator/licenses/lic_1/reinstate", "POST"), env, createSlidingWindowLimiter())).status).toBe(409);
  });
});

describe("POST /operator/subscriptions/:id/sync", () => {
  it("issues a licence from the subscription's state, and repeating it changes nothing", async () => {
    const env = makeEnv({ STRIPE_SECRET_KEY: "sk_test_x", ED25519_PRIVATE_KEY: VECTOR.private_key_pem });
    new StripeFake().install().put(fakeSubscription({ id: "sub_42" }));
    const first = await handleOperator(req("/operator/subscriptions/sub_42/sync", "POST"), env, createSlidingWindowLimiter());
    expect(await first.json()).toMatchObject({ subscription_id: "sub_42", outcome: "issued" });
    const again = await handleOperator(req("/operator/subscriptions/sub_42/sync", "POST"), env, createSlidingWindowLimiter());
    expect(await again.json()).toMatchObject({ outcome: "unchanged" });
    expect(await env.DB.prepare("select count(*) as n from licenses").first()).toEqual({ n: 1 });
    // The sync recorded the operator as the authority.
    const ledger = await env.DB.prepare("select actor_kind from billing_events where action = 'license_issued'").first();
    expect(ledger).toEqual({ actor_kind: "operator" });
  });

  it("answers 404 for a subscription Stripe does not have, 400 for a malformed id, 401 without the token", async () => {
    const env = makeEnv({ STRIPE_SECRET_KEY: "sk_test_x" });
    new StripeFake().install();
    expect((await handleOperator(req("/operator/subscriptions/sub_nope/sync", "POST"), env, createSlidingWindowLimiter())).status).toBe(404);
    expect((await handleOperator(req("/operator/subscriptions/x;drop/sync", "POST"), env, createSlidingWindowLimiter())).status).toBe(400);
    expect((await handleOperator(req("/operator/subscriptions/sub_1/sync", "POST", undefined, null), env, createSlidingWindowLimiter())).status).toBe(401);
  });

  it("refuses with a key in the other mode, without calling Stripe", async () => {
    const env = makeEnv({ STRIPE_SECRET_KEY: "sk_test_x", BEDE_ENVIRONMENT: "production" });
    const stripe = new StripeFake().install();
    const res = await handleOperator(req("/operator/subscriptions/sub_1/sync", "POST"), env, createSlidingWindowLimiter());
    expect(res.status).toBe(503);
    expect(await res.json()).toEqual({ error: "stripe_mode_mismatch" });
    expect(stripe.keysSeen).toEqual([]);
  });
});

describe("GET /operator/operations/:id", () => {
  it("returns the ledger rows of one operation", async () => {
    const env = makeEnv({ STRIPE_SECRET_KEY: "sk_test_x", ED25519_PRIVATE_KEY: VECTOR.private_key_pem });
    new StripeFake().install().put(fakeSubscription({ id: "sub_42" }));
    const synced = (await (await handleOperator(req("/operator/subscriptions/sub_42/sync", "POST"), env, createSlidingWindowLimiter())).json()) as { operation_id: string };
    const res = await handleOperator(req(`/operator/operations/${synced.operation_id}`), env, createSlidingWindowLimiter());
    const body = (await res.json()) as { events: { action: string; subscription_id: string }[] };
    expect(body.events.map((e) => [e.action, e.subscription_id])).toContainEqual(["license_issued", "sub_42"]);
  });
});

describe("POST /operator/comp", () => {
  it("issues a complimentary annual licence to a family with no paid subscription", async () => {
    const env = makeEnv({ ED25519_PRIVATE_KEY: VECTOR.private_key_pem });
    const res = await handleOperator(req("/operator/comp", "POST", { email: "new@example.com" }), env, createSlidingWindowLimiter());
    expect(res.status).toBe(200);
    expect(await env.DB.prepare("select payment_provider, seats from licenses").first()).toEqual({ payment_provider: "none", seats: 6 });
  });

  it("refuses an email that has an active paid Bede subscription, and issues nothing", async () => {
    const env = makeEnv({ ED25519_PRIVATE_KEY: VECTOR.private_key_pem });
    await seed(env);
    const res = await handleOperator(req("/operator/comp", "POST", { email: " Family@Example.com " }), env, createSlidingWindowLimiter());
    expect(res.status).toBe(409);
    expect(await res.json()).toEqual({ error: "has_paid_subscription" });
    expect(await env.DB.prepare("select count(*) as n from licenses").first()).toEqual({ n: 1 });
  });

  it("issues to a family whose paid subscription has ended", async () => {
    const env = makeEnv({ ED25519_PRIVATE_KEY: VECTOR.private_key_pem });
    await seed(env, "revoked", "provider_cancelled");
    const res = await handleOperator(req("/operator/comp", "POST", { email: "family@example.com" }), env, createSlidingWindowLimiter());
    expect(res.status).toBe(200);
  });
});

function stripeStub(customer: Awaited<ReturnType<OperatorStripeDeps["retrieveCustomer"]>>): OperatorStripeDeps & {
  create: ReturnType<typeof vi.fn>;
  retrieve: ReturnType<typeof vi.fn>;
} {
  const create = vi.fn(async () => ({ url: "https://checkout.stripe.com/c/pay/cs_test_x" }));
  const retrieve = vi.fn(async () => customer);
  return { retrieveCustomer: retrieve, createCheckoutSession: create, create, retrieve };
}

const TEST_CLOCK = {
  BEDE_ENVIRONMENT: "staging",
  STRIPE_TEST_CLOCK_CHECKOUT: "enabled",
  STRIPE_SECRET_KEY: "sk_test_clock",
  STRIPE_CHECKOUT_LOOKUP_KEYS: "bede_family_annual",
};
const ON_CLOCK = { livemode: false, testClock: "clock_1", email: "owner@example.invalid", deleted: false };

describe("POST /operator/test-clock-checkout", () => {
  it("is absent (404) without the flag, even with the token", async () => {
    const env = makeEnv({ ...TEST_CLOCK, STRIPE_TEST_CLOCK_CHECKOUT: undefined });
    const stub = stripeStub(ON_CLOCK);
    const res = await handleOperator(req("/operator/test-clock-checkout", "POST", { customer_id: "cus_1" }), env, createSlidingWindowLimiter(), stub);
    expect(res.status).toBe(404);
    expect(stub.retrieve).not.toHaveBeenCalled();
  });

  it("is absent (404) outside staging, even with the flag and a test key", async () => {
    for (const environment of [undefined, "production"]) {
      const env = makeEnv({ ...TEST_CLOCK, BEDE_ENVIRONMENT: environment });
      const stub = stripeStub(ON_CLOCK);
      const res = await handleOperator(req("/operator/test-clock-checkout", "POST", { customer_id: "cus_1" }), env, createSlidingWindowLimiter(), stub);
      expect(res.status).toBe(404);
      expect(stub.retrieve).not.toHaveBeenCalled();
      expect(stub.create).not.toHaveBeenCalled();
    }
  });

  it("refuses a live key before any Stripe call", async () => {
    const env = makeEnv({ ...TEST_CLOCK, STRIPE_SECRET_KEY: "sk_live_real" });
    const stub = stripeStub(ON_CLOCK);
    const res = await handleOperator(req("/operator/test-clock-checkout", "POST", { customer_id: "cus_1" }), env, createSlidingWindowLimiter(), stub);
    expect(res.status).toBe(403);
    expect(stub.retrieve).not.toHaveBeenCalled();
    expect(stub.create).not.toHaveBeenCalled();
  });

  it("needs the operator token", async () => {
    const env = makeEnv(TEST_CLOCK);
    const res = await handleOperator(req("/operator/test-clock-checkout", "POST", { customer_id: "cus_1" }, null), env, createSlidingWindowLimiter(), stripeStub(ON_CLOCK));
    expect(res.status).toBe(401);
  });

  it("refuses a customer not on a test clock", async () => {
    const env = makeEnv(TEST_CLOCK);
    const res = await handleOperator(
      req("/operator/test-clock-checkout", "POST", { customer_id: "cus_1" }),
      env,
      createSlidingWindowLimiter(),
      stripeStub({ ...ON_CLOCK, testClock: null }),
    );
    expect(res.status).toBe(422);
  });

  it("creates a session for the open family plan on that customer", async () => {
    const env = makeEnv(TEST_CLOCK);
    const stub = stripeStub(ON_CLOCK);
    const res = await handleOperator(req("/operator/test-clock-checkout", "POST", { customer_id: "cus_ABC123" }), env, createSlidingWindowLimiter(), stub);
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ url: "https://checkout.stripe.com/c/pay/cs_test_x" });
    expect(stub.create).toHaveBeenCalledWith({
      customer: "cus_ABC123",
      plan: expect.objectContaining({ id: "family_annual", lookup_key: "bede_family_annual" }),
      successUrl: "https://staging.example.workers.dev/?welcome=1",
      cancelUrl: "https://staging.example.workers.dev/",
    });
  });

  it("the real session builder refuses without a product tax code or a matching coupon, and makes no session", async () => {
    for (const [overrides, coupons] of [
      [{}, undefined],
      [{ STRIPE_PRODUCT_TAX_CODE: "txcd_10000000" }, []],
    ] as const) {
      const env = makeEnv({ ...TEST_CLOCK, ...overrides });
      const stripe = new StripeFake().install();
      stripe.prices = [{ id: "price_t", lookup_key: "bede_family_annual", unit_amount: 259_900, currency: "usd", recurring: { interval: "year", interval_count: 1 }, tax_code: "txcd_10000000" }];
      if (coupons) stripe.coupons = [];
      const { url } = await stripeOperatorDeps(env).createCheckoutSession({ customer: "cus_ABC123", plan: familyPlan("annual"), successUrl: "https://x/", cancelUrl: "https://x/" });
      expect(url).toBeNull();
      expect(stripe.sessions).toEqual([]);
    }
  });

  it("the real session builder finds the price by lookup key, applies tax and the first-year coupon, and tags the subscription with the plan", async () => {
    const env = makeEnv({ ...TEST_CLOCK, STRIPE_PRODUCT_TAX_CODE: "txcd_10000000" });
    const stripe = new StripeFake().install();
    stripe.prices = [{ id: "price_t", lookup_key: "bede_family_annual", unit_amount: 259_900, currency: "usd", recurring: { interval: "year", interval_count: 1 }, tax_code: "txcd_10000000" }];
    const deps = { ...stripeStub(ON_CLOCK) };
    const { createCheckoutSession: _drop, ...rest } = deps;
    const res = await handleOperator(req("/operator/test-clock-checkout", "POST", { customer_id: "cus_ABC123" }), env, createSlidingWindowLimiter(), {
      ...rest,
      createCheckoutSession: stripeOperatorDeps(env).createCheckoutSession,
    });
    expect(res.status).toBe(200);
    expect(stripe.sessions[0]).toMatchObject({
      customer: "cus_ABC123",
      automatic_tax: { enabled: true },
      discounts: [{ coupon: "bede_family_first_year" }],
      line_items: [{ price: "price_t", quantity: 1 }],
      subscription_data: { metadata: { bede_plan: "family_annual" } },
    });
  });
});
