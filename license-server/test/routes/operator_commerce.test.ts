/**
 * Operator routes added for commerce correctness: reinstate (the only way out
 * of an administrative revocation), the fulfilment list, and the staging-only
 * test-clock checkout.
 */

import { describe, expect, it, vi } from "vitest";
import { handleOperator, type OperatorStripeDeps } from "../../src/routes/operator";
import { createSlidingWindowLimiter } from "../../src/ratelimit";
import type { Env } from "../../src/types";
import { createTestD1 } from "../helpers/d1sqlite";
import { beginFulfilment } from "../../src/fulfilment";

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

describe("GET /operator/fulfilments", () => {
  it("lists stuck purchases by operation id, with no customer email", async () => {
    const env = makeEnv();
    await beginFulfilment(env.DB, {
      kind: "issue",
      source: "webhook",
      provider: "stripe",
      externalSubscriptionId: "sub_9",
      customerEmail: "secret-family@example.com",
      nowIso: "2026-01-01T00:00:00.000Z",
    });
    const res = await handleOperator(req("/operator/fulfilments?state=stuck"), env, createSlidingWindowLimiter());
    const text = await res.text();
    expect(JSON.parse(text).fulfilments).toHaveLength(1);
    expect(text).not.toContain("secret-family");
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
  STRIPE_PRICE_ID_ANNUAL: "price_test_family",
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

  it("creates a session for the configured price on that customer", async () => {
    const env = makeEnv(TEST_CLOCK);
    const stub = stripeStub(ON_CLOCK);
    const res = await handleOperator(req("/operator/test-clock-checkout", "POST", { customer_id: "cus_ABC123" }), env, createSlidingWindowLimiter(), stub);
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ url: "https://checkout.stripe.com/c/pay/cs_test_x" });
    expect(stub.create).toHaveBeenCalledWith({
      customer: "cus_ABC123",
      priceId: "price_test_family",
      successUrl: "https://staging.example.workers.dev/?welcome=1",
      cancelUrl: "https://staging.example.workers.dev/",
    });
  });

  it("the real session builder puts the price id in metadata for the webhook", async () => {
    const { readFileSync } = await import("node:fs");
    const code = readFileSync(new URL("../../src/routes/operator.ts", import.meta.url), "utf8");
    expect(code).toMatch(/metadata:\s*\{\s*price_id:\s*priceId,\s*origin:\s*"test_clock",\s*\[BEDE_CHECKOUT_METADATA\.key\]:\s*BEDE_CHECKOUT_METADATA\.value\s*\}/);
  });
});
