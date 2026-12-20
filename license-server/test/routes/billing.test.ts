/**
 * A family's own billing routes: the Stripe Customer Portal by licence key,
 * and "send my key again" by email. Neither can be used to find out which keys
 * or addresses exist, and the resend only ever writes to the address on file.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";
import worker from "../../src/index";
import { handleBillingPortal, handleKeyResend } from "../../src/routes/billing";
import { handleCancelState } from "../../src/routes/cancel";
import { createSlidingWindowLimiter } from "../../src/ratelimit";
import type { Env } from "../../src/types";
import { createTestD1 } from "../helpers/d1sqlite";
import { StripeFake } from "../helpers/stripe_fake";

const { sendSpy } = vi.hoisted(() => ({ sendSpy: vi.fn(async (_input: { to: string; html: string }) => ({ id: "m" })) }));
vi.mock("../../src/email/resend", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../src/email/resend")>();
  return { ...actual, createResendClient: vi.fn(() => ({ send: sendSpy })) };
});

function makeEnv(overrides: Partial<Env> = {}): Env {
  return {
    DB: createTestD1(),
    STRIPE_SECRET_KEY: "sk_test_x",
    RESEND_API_KEY: "re_test",
    RESEND_FROM_ADDRESS: "Bede <licenses@bede.example>",
    PUBLIC_BASE_URL: "https://licensing.example",
    ...overrides,
  } as Env;
}

async function seed(env: Env): Promise<void> {
  await env.DB.prepare("insert into customers (id, email, created_at) values ('c1', 'family@example.com', '2026-10-01')").run();
  await env.DB.prepare(
    `insert into licenses (id, customer_id, tier, seats, max_activations, status, valid_until,
       payment_provider, external_customer_id, external_subscription_id, license_key, created_at)
     values ('lic_1', 'c1', 'core', 6, 2, 'active', '2027-01-01T00:00:00.000Z', 'stripe', 'cus_1', 'sub_1', 'KEY-ONE', '2026-10-01')`,
  ).run();
}

const post = (path: string, body: unknown) =>
  new Request(`https://licensing.example${path}`, {
    method: "POST",
    headers: { "content-type": "application/json", "cf-connecting-ip": "203.0.113.40" },
    body: JSON.stringify(body),
  });

let stripe: StripeFake;
beforeEach(() => {
  sendSpy.mockClear();
  stripe = new StripeFake().install();
});

describe("POST /v1/billing/portal", () => {
  it("answers a portal link for the licence key's own Stripe customer", async () => {
    const env = makeEnv();
    await seed(env);
    const res = await handleBillingPortal(post("/v1/billing/portal", { license_key: "KEY-ONE" }), env, createSlidingWindowLimiter());
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ url: "https://billing.stripe.com/p/session/test_fake" });
    expect(stripe.portals).toEqual([{ customer: "cus_1", return_url: "https://licensing.example" }]);
  });

  it("uses the portal configuration named by STRIPE_PORTAL_CONFIGURATION", async () => {
    const env = makeEnv({ STRIPE_PORTAL_CONFIGURATION: "bpc_test_123" });
    await seed(env);
    await handleBillingPortal(post("/v1/billing/portal", { license_key: "KEY-ONE" }), env, createSlidingWindowLimiter());
    expect(stripe.portals[0]).toEqual({ customer: "cus_1", return_url: "https://licensing.example", configuration: "bpc_test_123" });
  });

  it("ignores a value that is not a portal configuration id", async () => {
    const env = makeEnv({ STRIPE_PORTAL_CONFIGURATION: "price_wrong" });
    await seed(env);
    vi.spyOn(console, "error").mockImplementation(() => {});
    await handleBillingPortal(post("/v1/billing/portal", { license_key: "KEY-ONE" }), env, createSlidingWindowLimiter());
    expect(stripe.portals[0]).not.toHaveProperty("configuration");
  });

  it("an unknown key answers exactly as the cancellation routes do for one, and calls Stripe for nothing", async () => {
    const env = makeEnv();
    await seed(env);
    const portal = await handleBillingPortal(post("/v1/billing/portal", { license_key: "NOT-A-KEY" }), env, createSlidingWindowLimiter());
    const cancel = await handleCancelState(post("/v1/cancel/state", { license_key: "NOT-A-KEY" }), env, createSlidingWindowLimiter());
    expect(portal.status).toBe(cancel.status);
    expect(await portal.text()).toBe(await cancel.text());
    expect(stripe.calls).toEqual([]);
  });

  it("a trial or complimentary key has no Stripe customer and is not found", async () => {
    const env = makeEnv();
    await env.DB.prepare("insert into customers (id, email, created_at) values ('c2', 'trial@example.com', '2026-10-01')").run();
    await env.DB.prepare(
      `insert into licenses (id, customer_id, tier, seats, max_activations, status, payment_provider, license_key, created_at)
       values ('lic_t', 'c2', 'trial', 6, 2, 'active', 'none', 'TRIAL-KEY', '2026-10-01')`,
    ).run();
    const res = await handleBillingPortal(post("/v1/billing/portal", { license_key: "TRIAL-KEY" }), env, createSlidingWindowLimiter());
    expect(res.status).toBe(404);
  });

  it("with a key in the other mode, answers 503 without calling Stripe", async () => {
    const env = makeEnv({ BEDE_ENVIRONMENT: "production" });
    await seed(env);
    const res = await handleBillingPortal(post("/v1/billing/portal", { license_key: "KEY-ONE" }), env, createSlidingWindowLimiter());
    expect(res.status).toBe(503);
    expect(stripe.keysSeen).toEqual([]);
  });
});

describe("POST /v1/key/resend", () => {
  it("emails the stored key to the address on file", async () => {
    const env = makeEnv();
    await seed(env);
    const res = await handleKeyResend(post("/v1/key/resend", { email: " Family@Example.com " }), env, createSlidingWindowLimiter());
    expect(res.status).toBe(202);
    expect(sendSpy).toHaveBeenCalledTimes(1);
    expect(sendSpy.mock.calls[0]![0].to).toBe("family@example.com");
    expect(sendSpy.mock.calls[0]![0].html).toContain("KEY-ONE");
  });

  it("answers identically whether or not the address matched, and sends nothing for an unknown one", async () => {
    const env = makeEnv();
    await seed(env);
    const matched = await handleKeyResend(post("/v1/key/resend", { email: "family@example.com" }), env, createSlidingWindowLimiter());
    sendSpy.mockClear();
    const unknown = await handleKeyResend(post("/v1/key/resend", { email: "stranger@example.com" }), env, createSlidingWindowLimiter());
    expect(unknown.status).toBe(matched.status);
    expect(await unknown.text()).toBe(await matched.text());
    expect(sendSpy).not.toHaveBeenCalled();
  });

  it("never mails a revoked licence's key", async () => {
    const env = makeEnv();
    await seed(env);
    await env.DB.prepare("update licenses set status = 'revoked'").run();
    await handleKeyResend(post("/v1/key/resend", { email: "family@example.com" }), env, createSlidingWindowLimiter());
    expect(sendSpy).not.toHaveBeenCalled();
  });
});

describe("resend timing and cooldown", () => {
  function ctx() {
    const pending: Promise<unknown>[] = [];
    return { pending, waitUntil: (p: Promise<unknown>) => void pending.push(p) };
  }

  it("answers before any lookup or email, and does the work in the background", async () => {
    const env = makeEnv();
    await seed(env);
    const c = ctx();
    const res = await handleKeyResend(post("/v1/key/resend", { email: "family@example.com" }), env, createSlidingWindowLimiter(), c);
    expect(res.status).toBe(202);
    expect(sendSpy).not.toHaveBeenCalled();
    expect(c.pending).toHaveLength(1);
    await Promise.all(c.pending);
    expect(sendSpy).toHaveBeenCalledTimes(1);
  });

  it("an unknown address also schedules the same background work, so the timing does not tell", async () => {
    const env = makeEnv();
    const c = ctx();
    await handleKeyResend(post("/v1/key/resend", { email: "stranger@example.com" }), env, createSlidingWindowLimiter(), c);
    expect(c.pending).toHaveLength(1);
    await Promise.all(c.pending);
    expect(sendSpy).not.toHaveBeenCalled();
  });

  it("sends one key email per licence per 15 minutes, however often it is asked", async () => {
    const env = makeEnv();
    await seed(env);
    for (let i = 0; i < 3; i++) {
      await handleKeyResend(post("/v1/key/resend", { email: "family@example.com" }), env, createSlidingWindowLimiter());
    }
    expect(sendSpy).toHaveBeenCalledTimes(1);
    await env.DB.prepare("update key_resends set last_sent_at = ?").bind(new Date(Date.now() - 16 * 60_000).toISOString()).run();
    await handleKeyResend(post("/v1/key/resend", { email: "family@example.com" }), env, createSlidingWindowLimiter());
    expect(sendSpy).toHaveBeenCalledTimes(2);
  });

  it("the Worker passes its execution context, so the email goes out in the background", async () => {
    const env = makeEnv();
    await seed(env);
    const c = ctx();
    const res = await worker.fetch(post("/v1/key/resend", { email: "family@example.com" }), env, c as never);
    expect(res.status).toBe(202);
    expect(c.pending).toHaveLength(1);
    await Promise.all(c.pending);
    expect(sendSpy).toHaveBeenCalledTimes(1);
  });
});

describe("the routes are wired", () => {
  it("the Worker serves both, POST only, and refuses a cross-site request before the route", async () => {
    const env = makeEnv();
    await seed(env);
    const ok = await worker.fetch(post("/v1/key/resend", { email: "family@example.com" }), env);
    expect(ok.status).toBe(202);
    const get = await worker.fetch(new Request("https://licensing.example/v1/billing/portal"), env);
    expect(get.status).toBe(405);
    const cross = await worker.fetch(
      new Request("https://licensing.example/v1/billing/portal", {
        method: "POST",
        headers: { "content-type": "application/json", "sec-fetch-site": "cross-site" },
        body: JSON.stringify({ license_key: "KEY-ONE" }),
      }),
      env,
    );
    expect(cross.status).toBe(403);
  });
});
