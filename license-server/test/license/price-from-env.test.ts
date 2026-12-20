/**
 * The annual Family price id comes from the deploy variable
 * `STRIPE_PRICE_ID_ANNUAL`, not from a constant in source.
 *
 * It used to be `ANNUAL_FAMILY_ENTITLEMENT.priceId = ""`, which the runbook
 * told the operator to edit in `src/config.ts` before deploying. That made one
 * build unable to serve both a staging Worker (a Stripe test-mode price) and
 * production (the live price), and it turned a configuration step into a code
 * change. The licensing acceptance run on the frozen release found it.
 *
 * These tests run the REAL `src/config.ts` (no module mock), through the real
 * checkout route and the real webhook dispatcher over SQLite, so they prove
 * the value is read on the path that spends it, not only by the function that
 * reads it.
 */
import { createHmac } from "node:crypto";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  annualPriceId,
  configuredEntitlements,
  familyAnnualEntitlement,
} from "../../src/config";
import { handleFamilyAnnualCheckout, checkoutAvailable } from "../../src/routes/storefront";
import { handleStripeWebhook } from "../../src/routes/webhooks";
import { createSlidingWindowLimiter } from "../../src/ratelimit";
import type { Env } from "../../src/types";
import { createTestD1 } from "../helpers/d1sqlite";
import { VECTOR } from "../vectors/cross-language";

const { sendSpy, createSessionSpy } = vi.hoisted(() => ({
  sendSpy: vi.fn<(input: { to: string }) => Promise<void>>(),
  createSessionSpy: vi.fn<(params: Record<string, unknown>) => Promise<{ url: string | null }>>(),
}));

vi.mock("../../src/email/resend", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../src/email/resend")>();
  return { ...actual, createResendClient: vi.fn(() => ({ send: sendSpy })) };
});

// The real Stripe SDK verifies the webhook signatures; only Checkout Session
// creation is intercepted, so no request leaves the test.
vi.mock("stripe", async (importOriginal) => {
  const actual = await importOriginal<typeof import("stripe")>();
  const RealStripe = actual.default as unknown as new (...args: unknown[]) => object;
  class CheckoutInterceptedStripe extends RealStripe {
    checkout = { sessions: { create: createSessionSpy } };
  }
  Object.assign(CheckoutInterceptedStripe, actual.default);
  return { ...actual, default: CheckoutInterceptedStripe };
});

const LIVE_PRICE = "price_live_annual_family";
const SECRET = "whsec_test_secret_abcdef0123456789";

function makeEnv(price?: string): Env {
  const env: Record<string, unknown> = {
    DB: createTestD1(),
    STRIPE_SECRET_KEY: "sk_test_x",
    STRIPE_WEBHOOK_SECRET: SECRET,
    ED25519_PRIVATE_KEY: VECTOR.private_key_pem,
    RESEND_API_KEY: "re_test_key",
    RESEND_FROM_ADDRESS: "Bede <licenses@bede.example>",
  };
  if (price !== undefined) env["STRIPE_PRICE_ID_ANNUAL"] = price;
  return env as unknown as Env;
}

function signedSessionEvent(id: string, priceId: string): Request {
  const payload = JSON.stringify({
    id,
    object: "event",
    api_version: "2025-09-30.clover",
    livemode: false,
    created: Math.floor(Date.now() / 1000),
    type: "checkout.session.completed",
    data: {
      object: {
        object: "checkout.session",
        id: `cs_${id}`,
        customer: "cus_test_123",
        customer_details: { email: "family@example.com" },
        payment_status: "paid",
        customer_email: "family@example.com",
        subscription: "sub_test_123",
        metadata: { price_id: priceId },
      },
    },
  });
  const t = Math.floor(Date.now() / 1000);
  const v1 = createHmac("sha256", SECRET).update(`${t}.${payload}`).digest("hex");
  return new Request("https://license.example.com/v1/webhooks/stripe", {
    method: "POST",
    headers: { "content-type": "application/json", "stripe-signature": `t=${t},v1=${v1}` },
    body: payload,
  });
}

async function licenseCount(env: Env): Promise<number> {
  const row = await env.DB.prepare("select count(*) as n from licenses").bind().first<{ n: number }>();
  return row?.n ?? -1;
}

function checkout(env: Env): Promise<Response> {
  return handleFamilyAnnualCheckout(
    new Request("https://license.example.com/checkout/family-annual", {
      headers: { "cf-connecting-ip": "203.0.113.40" },
    }),
    env,
    createSlidingWindowLimiter(),
  );
}

beforeEach(() => {
  sendSpy.mockReset();
  sendSpy.mockResolvedValue(undefined);
  createSessionSpy.mockReset();
  createSessionSpy.mockResolvedValue({ url: "https://checkout.stripe.example/session" });
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("the annual price id is read from STRIPE_PRICE_ID_ANNUAL", () => {
  it.each([
    ["missing", undefined],
    ["empty", ""],
    ["whitespace", "   "],
  ])("maps to nothing when the setting is %s", (_label, value) => {
    const env = value === undefined ? {} : { STRIPE_PRICE_ID_ANNUAL: value };
    expect(annualPriceId(env)).toBe("");
    expect(configuredEntitlements(env)[0]?.priceId).toBe("");
    expect(familyAnnualEntitlement(env)).toBeNull();
  });

  it("resolves the annual row, trimmed, when it is set", () => {
    const row = familyAnnualEntitlement({ STRIPE_PRICE_ID_ANNUAL: `  ${LIVE_PRICE}\n` });
    expect(row?.priceId).toBe(LIVE_PRICE);
    expect(row?.cadence).toBe("annual");
    expect(row?.tier).toBe("core");
    expect(row?.seats).toBe(6);
  });

  it("refuses a value that is not a Stripe price id, and says so", () => {
    const logged = vi.spyOn(console, "error").mockImplementation(() => {});
    for (const value of ["prod_abc123", "1999", "sk_live_oops"]) {
      expect(familyAnnualEntitlement({ STRIPE_PRICE_ID_ANNUAL: value })).toBeNull();
    }
    expect(logged).toHaveBeenCalled();
    expect(String(logged.mock.calls[0]?.[0])).toContain("STRIPE_PRICE_ID_ANNUAL");
    // The offending value is not echoed: a pasted secret key must not land in logs.
    for (const call of logged.mock.calls) expect(String(call[0])).not.toContain("sk_live_oops");
  });
});

describe("the checkout route reads the setting from its own env", () => {
  it("answers 503 and never calls Stripe when the setting is unset", async () => {
    const env = makeEnv();
    expect(checkoutAvailable(env)).toBe(false);
    const response = await checkout(env);
    expect(response.status).toBe(503);
    expect(await response.json()).toEqual({ error: "checkout_not_configured" });
    expect(createSessionSpy).not.toHaveBeenCalled();
  });

  it("creates a session for exactly the configured price when it is set", async () => {
    const env = makeEnv(LIVE_PRICE);
    expect(checkoutAvailable(env)).toBe(true);
    const response = await checkout(env);
    expect(response.status).toBe(303);
    const params = createSessionSpy.mock.calls[0]![0] as {
      line_items: { price: string }[];
      metadata: { price_id: string };
    };
    expect(params.line_items[0]!.price).toBe(LIVE_PRICE);
    expect(params.metadata.price_id).toBe(LIVE_PRICE);
  });
});

describe("the webhook maps a purchase through the same setting", () => {
  it("issues nothing for any price while the setting is unset", async () => {
    const env = makeEnv();
    for (const [i, price] of [LIVE_PRICE, "price_anything", ""].entries()) {
      const response = await handleStripeWebhook(signedSessionEvent(`evt_unset_${i}`, price), env);
      expect(response.status).toBe(200);
    }
    expect(await licenseCount(env)).toBe(0);
    expect(sendSpy).not.toHaveBeenCalled();
  });

  it("issues one license for a purchase of the configured price", async () => {
    const env = makeEnv(LIVE_PRICE);
    const response = await handleStripeWebhook(signedSessionEvent("evt_set_1", LIVE_PRICE), env);
    expect(response.status).toBe(200);
    expect(await licenseCount(env)).toBe(1);
    expect(sendSpy).toHaveBeenCalledTimes(1);
  });

  it("issues nothing for a different price while the setting is set", async () => {
    const env = makeEnv(LIVE_PRICE);
    const response = await handleStripeWebhook(signedSessionEvent("evt_set_2", "price_some_other"), env);
    expect(response.status).toBe(200);
    expect(await response.json()).toMatchObject({ issued: false });
    expect(await licenseCount(env)).toBe(0);
    expect(sendSpy).not.toHaveBeenCalled();
  });
});

describe("the deployment declares the setting, and source does not hold a price", () => {
  const ROOT = join(import.meta.dirname, "..", "..");

  it("wrangler.jsonc declares STRIPE_PRICE_ID_ANNUAL under vars", () => {
    const raw = readFileSync(join(ROOT, "wrangler.jsonc"), "utf8");
    const stripped = raw
      .split("\n")
      .map((line) => line.replace(/(^|\s)\/\/.*$/, ""))
      .join("\n");
    const config = JSON.parse(stripped) as { vars?: Record<string, unknown> };
    expect(config.vars).toHaveProperty("STRIPE_PRICE_ID_ANNUAL");
    expect(typeof config.vars?.["STRIPE_PRICE_ID_ANNUAL"]).toBe("string");
  });

  it("the shipped entitlement constant carries no price id", () => {
    const source = readFileSync(join(ROOT, "src", "license", "entitlements.ts"), "utf8");
    expect(source).not.toMatch(/priceId:\s*"price_/);
  });
});
