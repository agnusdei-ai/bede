/**
 * POST /v1/webhooks/stripe over real SQLite and a Stripe stand-in: a bad or
 * missing signature or the wrong mode writes nothing; a duplicate is claimed
 * once; every subscription event syncs from Stripe's current state, so the
 * order events arrive in does not change the licence; a failure releases the
 * claim so Stripe retries.
 */

import { createHmac } from "node:crypto";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { handleStripeWebhook } from "../../src/routes/webhooks";
import type { Env } from "../../src/types";
import { createTestD1 } from "../helpers/d1sqlite";
import { StripeFake, fakeSubscription } from "../helpers/stripe_fake";
import { VECTOR } from "../vectors/cross-language";

const { sendSpy } = vi.hoisted(() => ({ sendSpy: vi.fn(async (_input: { to: string }) => ({ id: "msg_1" })) }));
vi.mock("../../src/email/resend", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../src/email/resend")>();
  return { ...actual, createResendClient: vi.fn(() => ({ send: sendSpy })) };
});

const SECRET = "whsec_test_secret_abcdef0123456789";

function stripeEvent(id: string, type: string, dataObject: Record<string, unknown>, livemode = false): string {
  return JSON.stringify({
    id,
    object: "event",
    api_version: "2025-09-30.clover",
    created: Math.floor(Date.now() / 1000),
    livemode,
    data: { object: dataObject },
    type,
  });
}

function signed(payload: string, secret = SECRET): Request {
  const t = Math.floor(Date.now() / 1000);
  const v1 = createHmac("sha256", secret).update(`${t}.${payload}`).digest("hex");
  return new Request("https://license.example.com/v1/webhooks/stripe", {
    method: "POST",
    headers: { "content-type": "application/json", "stripe-signature": `t=${t},v1=${v1}` },
    body: payload,
  });
}

const checkout = (id: string, sub = "sub_1") =>
  stripeEvent(id, "checkout.session.completed", {
    object: "checkout.session",
    id: "cs_1",
    customer: "cus_sub_1",
    customer_details: { email: "family@example.com" },
    payment_status: "paid",
    subscription: sub,
  });
const deleted = (id: string, sub = "sub_1") =>
  stripeEvent(id, "customer.subscription.deleted", { object: "subscription", id: sub, customer: "cus_sub_1" });
const invoicePaid = (id: string, sub = "sub_1") =>
  stripeEvent(id, "invoice.paid", {
    object: "invoice",
    id: "in_1",
    customer: "cus_sub_1",
    parent: { type: "subscription_details", subscription_details: { subscription: sub } },
    lines: { data: [] },
  });

function makeEnv(overrides: Partial<Env> = {}): Env {
  return {
    DB: createTestD1(),
    STRIPE_SECRET_KEY: "sk_test_fake",
    STRIPE_WEBHOOK_SECRET: SECRET,
    ED25519_PRIVATE_KEY: VECTOR.private_key_pem,
    RESEND_API_KEY: "re_test_key",
    RESEND_FROM_ADDRESS: "Bede <licenses@bede.example>",
    ...overrides,
  } as Env;
}

async function count(env: Env, table: string): Promise<number> {
  return (await env.DB.prepare(`select count(*) as n from ${table}`).first<{ n: number }>())!.n;
}
async function status(env: Env): Promise<string | null> {
  return (await env.DB.prepare("select status from licenses").first<{ status: string }>())?.status ?? null;
}

let stripe: StripeFake;
beforeEach(() => {
  sendSpy.mockClear();
  stripe = new StripeFake().install();
});

describe("verification", () => {
  it("answers 400 with zero database writes on a tampered delivery", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1" }));
    const payload = checkout("evt_1");
    const t = Math.floor(Date.now() / 1000);
    const v1 = createHmac("sha256", SECRET).update(`${t}.${payload}`).digest("hex");
    const res = await handleStripeWebhook(
      new Request("https://x/v1/webhooks/stripe", {
        method: "POST",
        headers: { "stripe-signature": `t=${t},v1=${v1}` },
        body: payload.replace("cus_sub_1", "cus_attacker"),
      }),
      env,
    );
    expect(res.status).toBe(400);
    expect(await count(env, "webhook_events")).toBe(0);
    expect(await count(env, "licenses")).toBe(0);
    expect(stripe.calls).toEqual([]);
  });

  it("answers 400 with zero writes when the signature header is missing", async () => {
    const env = makeEnv();
    const res = await handleStripeWebhook(new Request("https://x", { method: "POST", body: checkout("evt_1") }), env);
    expect(res.status).toBe(400);
    expect(await count(env, "webhook_events")).toBe(0);
  });

  it("refuses an event in the other mode from the deployment, before any write or Stripe call", async () => {
    const env = makeEnv({ BEDE_ENVIRONMENT: "production", STRIPE_SECRET_KEY: "sk_live_fake" });
    stripe.put(fakeSubscription({ id: "sub_1" }));
    const res = await handleStripeWebhook(signed(checkout("evt_1")), env);
    expect(res.status).toBe(400);
    expect(await res.json()).toMatchObject({ error: "stripe_mode_mismatch" });
    expect(await count(env, "webhook_events")).toBe(0);
    expect(stripe.calls).toEqual([]);
  });
});

describe("sync from the event's subscription", () => {
  it("a checkout issues the licence from the subscription's state", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1" }));
    const res = await handleStripeWebhook(signed(checkout("evt_1")), env);
    expect(await res.json()).toMatchObject({ outcome: "issued" });
    expect(await status(env)).toBe("active");
    expect(sendSpy).toHaveBeenCalledTimes(1);
  });

  it("the same event delivered twice is claimed once", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1" }));
    await handleStripeWebhook(signed(checkout("evt_1")), env);
    const second = await handleStripeWebhook(signed(checkout("evt_1")), env);
    expect(await second.json()).toMatchObject({ deduplicated: true });
    expect(await count(env, "webhook_events")).toBe(1);
    expect(await count(env, "licenses")).toBe(1);
    expect(sendSpy).toHaveBeenCalledTimes(1);
  });

  it("distinct events about the same subscription make one licence and one email", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1" }));
    await handleStripeWebhook(signed(invoicePaid("evt_inv")), env);
    await handleStripeWebhook(signed(checkout("evt_co")), env);
    expect(await count(env, "licenses")).toBe(1);
    expect(sendSpy).toHaveBeenCalledTimes(1);
  });

  it("a cancellation that arrives before its checkout leaves no licence, in either order", async () => {
    for (const order of [["deleted", "checkout"], ["checkout", "deleted"]] as const) {
      const env = makeEnv();
      // Stripe's current state: the subscription is over.
      stripe.put(fakeSubscription({ id: "sub_1", status: "canceled" }));
      for (const which of order) {
        await handleStripeWebhook(signed(which === "deleted" ? deleted(`evt_d_${order[0]}`) : checkout(`evt_c_${order[0]}`)), env);
      }
      expect(await count(env, "licenses")).toBe(0);
    }
    expect(sendSpy).not.toHaveBeenCalled();
  });

  it("a late checkout after the cancellation never reactivates the revoked licence", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1" }));
    await handleStripeWebhook(signed(checkout("evt_1")), env);
    stripe.put(fakeSubscription({ id: "sub_1", status: "canceled" }));
    await handleStripeWebhook(signed(deleted("evt_2")), env);
    expect(await status(env)).toBe("revoked");
    // Stripe redelivers the original checkout under a new event id.
    await handleStripeWebhook(signed(checkout("evt_3")), env);
    expect(await status(env)).toBe("revoked");
  });

  it("another product's subscription event stores nothing but the claim", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_other", plan: null }));
    const res = await handleStripeWebhook(signed(checkout("evt_1", "sub_other")), env);
    expect(await res.json()).toMatchObject({ outcome: "not_bede" });
    expect(await count(env, "licenses")).toBe(0);
    expect(await count(env, "customers")).toBe(0);
  });

  it("a checkout with no subscription is acknowledged without a claim or a Stripe call", async () => {
    const env = makeEnv();
    const res = await handleStripeWebhook(signed(checkout("evt_1", "")), env);
    expect(res.status).toBe(200);
    expect(await count(env, "webhook_events")).toBe(0);
    expect(stripe.calls).toEqual([]);
  });

  it("a failed sync releases the claim and answers 500, so Stripe's retry is processed", async () => {
    const env = makeEnv();
    const fail = vi.fn(async () => {
      throw new Error("D1_ERROR: database is down");
    });
    const res = await handleStripeWebhook(signed(checkout("evt_1")), env, { sync: fail });
    expect(res.status).toBe(500);
    expect(await count(env, "webhook_events")).toBe(0);
    stripe.put(fakeSubscription({ id: "sub_1" }));
    const retry = await handleStripeWebhook(signed(checkout("evt_1")), env);
    expect(await retry.json()).toMatchObject({ outcome: "issued" });
  });

  it("acknowledges a verified event type it has no decision for, without a claim", async () => {
    const env = makeEnv();
    const res = await handleStripeWebhook(signed(stripeEvent("evt_x", "invoice.created", { object: "invoice" })), env);
    expect(await res.json()).toEqual({ received: true, handled: false });
    expect(await count(env, "webhook_events")).toBe(0);
  });
});
