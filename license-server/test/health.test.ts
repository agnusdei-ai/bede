/**
 * /v1/health additions: migration 0008; once a Stripe key is set, the Stripe
 * secrets and the operator alert address (presence only); and for every open
 * checkout, a live Stripe price that matches src/pricing.json.
 */

import { describe, expect, it } from "vitest";
import Database from "better-sqlite3";
import type { Env } from "../src/types";
import { handleHealth, stripeKeyMode, type LivePrice } from "../src/routes/health";
import { createTestD1 } from "./helpers/d1sqlite";
import { VECTOR } from "./vectors/cross-language";

function env(overrides: Partial<Env> = {}): Env {
  return {
    DB: createTestD1(),
    ED25519_PRIVATE_KEY: VECTOR.private_key_pem,
    RESEND_API_KEY: "re_SENTINEL_resend",
    RESEND_FROM_ADDRESS: "Bede <bede@agnusdei.ai>",
    ...overrides,
  } as Env;
}

describe("GET /v1/health", () => {
  it("a trial-only deployment (no checkout, no Stripe secrets, no alert address) is healthy", async () => {
    const res = await handleHealth(env());
    expect(res.status).toBe(200);
    const body = (await res.json()) as { checks: Record<string, boolean> };
    expect(body.checks).not.toHaveProperty("stripe_webhook_secret");
  });

  it("with a Stripe key set, a missing webhook secret fails the check", async () => {
    const res = await handleHealth(
      env({ STRIPE_SECRET_KEY: "sk_test_SENTINEL", OPERATOR_ALERT_EMAIL: "ops@example.invalid" }),
    );
    expect(res.status).toBe(503);
    const body = (await res.json()) as { checks: Record<string, boolean> };
    expect(body.checks).toMatchObject({ stripe_secret_key: true, stripe_webhook_secret: false, operator_alert_email: true });
  });

  it("with a Stripe key set, everything present passes", async () => {
    const res = await handleHealth(
      env({
        STRIPE_SECRET_KEY: "rk_test_SENTINEL",
        STRIPE_WEBHOOK_SECRET: "whsec_SENTINEL",
        OPERATOR_ALERT_EMAIL: "ops@example.invalid",
        EMAIL_RECIPIENT_ALLOWLIST: "ops@example.invalid",
      }),
    );
    expect(res.status).toBe(200);
    const text = await res.text();
    for (const secret of ["SENTINEL", "ops@example.invalid"]) expect(text).not.toContain(secret);
    expect(JSON.parse(text).info).toEqual({
      stripe_key_mode: "test",
      email_allowlist: "restricted",
      placeholder_address: true,
      last_stripe_reconciliation: "never",
      stripe_price_mismatches: [],
      portal_configuration: "unset",
    });
  });

  it("flags a committed .invalid placeholder address, and not a real one", async () => {
    const flagged = await handleHealth(env({ OPERATOR_ALERT_EMAIL: "ops@agnusdei.ai", EMAIL_RECIPIENT_ALLOWLIST: "ops@agnusdei.ai, owner@example.invalid" }));
    expect(((await flagged.json()) as { info: { placeholder_address: boolean } }).info.placeholder_address).toBe(true);
    // Every reserved domain the mail client refuses counts, not only .invalid.
    const exampleCom = await handleHealth(env({ OPERATOR_ALERT_EMAIL: "ops@example.com" }));
    expect(((await exampleCom.json()) as { info: { placeholder_address: boolean } }).info.placeholder_address).toBe(true);
    const real = await handleHealth(env({ OPERATOR_ALERT_EMAIL: "ops@agnusdei.ai", EMAIL_RECIPIENT_ALLOWLIST: "ops@agnusdei.ai" }));
    expect(((await real.json()) as { info: { placeholder_address: boolean } }).info.placeholder_address).toBe(false);
  });

  it("a database without migration 0008 fails schema_0008", async () => {
    const sqlite = new Database(":memory:");
    const { readFileSync, readdirSync } = await import("node:fs");
    const dir = new URL("../migrations/", import.meta.url);
    for (const file of readdirSync(dir).filter((f) => f.endsWith(".sql") && !f.startsWith("0008")).sort()) {
      sqlite.exec(readFileSync(new URL(file, dir), "utf8"));
    }
    const db = {
      prepare: (sql: string) => {
        const stmt = sqlite.prepare(sql);
        const m = (p: unknown[]) => ({
          run: () => ({ meta: { changes: stmt.run(...(p as never[])).changes } }),
          first: () => stmt.get(...(p as never[])) ?? null,
          all: () => ({ results: stmt.all(...(p as never[])) }),
        });
        return { bind: (...p: unknown[]) => m(p), ...m([]) };
      },
    } as unknown as D1Database;
    const res = await handleHealth(env({ DB: db }));
    expect(res.status).toBe(503);
    expect(((await res.json()) as { checks: Record<string, boolean> }).checks.schema_0008).toBe(false);
  });

  it("reads the key mode from the prefix only", () => {
    expect(stripeKeyMode("sk_test_1")).toBe("test");
    expect(stripeKeyMode("rk_test_1")).toBe("test");
    expect(stripeKeyMode("sk_live_1")).toBe("live");
    expect(stripeKeyMode("rk_live_1")).toBe("live");
    // A mistyped or wrong value is never reported as live.
    expect(stripeKeyMode("pk_live_1")).toBe("unknown");
    expect(stripeKeyMode("whsec_1")).toBe("unknown");
    expect(stripeKeyMode("")).toBe("unset");
  });

  const selling = {
    STRIPE_WEBHOOK_SECRET: "whsec_x",
    OPERATOR_ALERT_EMAIL: "ops@agnusdei.ai",
  };

  it("production with a test-mode Stripe key fails (a 4242 card would mint a real licence)", async () => {
    const res = await handleHealth(env({ ...selling, BEDE_ENVIRONMENT: "production", STRIPE_SECRET_KEY: "sk_test_x" }));
    expect(res.status).toBe(503);
    expect(((await res.json()) as { checks: Record<string, boolean> }).checks.stripe_key_mode_matches).toBe(false);
  });

  it("staging with a live-mode Stripe key fails", async () => {
    const res = await handleHealth(
      env({ ...selling, BEDE_ENVIRONMENT: "staging", STRIPE_SECRET_KEY: "sk_live_x", EMAIL_RECIPIENT_ALLOWLIST: "ops@agnusdei.ai" }),
    );
    expect(res.status).toBe(503);
    expect(((await res.json()) as { checks: Record<string, boolean> }).checks.stripe_key_mode_matches).toBe(false);
  });

  it("each environment with its own mode passes", async () => {
    const prod = await handleHealth(env({ ...selling, BEDE_ENVIRONMENT: "production", STRIPE_SECRET_KEY: "rk_live_x" }));
    expect(prod.status).toBe(200);
    const staging = await handleHealth(
      env({ ...selling, BEDE_ENVIRONMENT: "staging", STRIPE_SECRET_KEY: "sk_test_x", EMAIL_RECIPIENT_ALLOWLIST: "ops@agnusdei.ai" }),
    );
    expect(staging.status).toBe(200);
  });

  it("production with an unrecognisable key value fails rather than passing as live", async () => {
    const res = await handleHealth(env({ ...selling, BEDE_ENVIRONMENT: "production", STRIPE_SECRET_KEY: "pk_live_x" }));
    expect(res.status).toBe(503);
  });

  it("staging with no recipient allowlist fails", async () => {
    for (const allowlist of [undefined, "", "   "]) {
      const res = await handleHealth(env({ BEDE_ENVIRONMENT: "staging", EMAIL_RECIPIENT_ALLOWLIST: allowlist }));
      expect(res.status).toBe(503);
      const body = (await res.json()) as { checks: Record<string, boolean> };
      expect(body.checks.email_allowlist_restricted).toBe(false);
    }
    const ok = await handleHealth(env({ BEDE_ENVIRONMENT: "staging", EMAIL_RECIPIENT_ALLOWLIST: "ops@agnusdei.ai" }));
    expect(ok.status).toBe(200);
  });

  it("production needs no allowlist", async () => {
    const res = await handleHealth(env({ BEDE_ENVIRONMENT: "production" }));
    expect(res.status).toBe(200);
    expect(((await res.json()) as { checks: Record<string, boolean> }).checks).not.toHaveProperty("email_allowlist_restricted");
  });
});

describe("the live Stripe price of every open checkout", () => {
  const open = {
    STRIPE_CHECKOUT_LOOKUP_KEYS: "bede_family_annual",
    STRIPE_PORTAL_CONFIGURATION: "bpc_x",
    STRIPE_SECRET_KEY: "sk_test_x",
    STRIPE_WEBHOOK_SECRET: "whsec_x",
    OPERATOR_ALERT_EMAIL: "ops@agnusdei.ai",
  };
  const annual: LivePrice = { lookup_key: "bede_family_annual", unit_amount: 199_900, currency: "usd", interval: "year", interval_count: 1 };
  const report = async (prices: LivePrice[] | Error) => {
    const res = await handleHealth(env(open), {
      prices: async () => {
        if (prices instanceof Error) throw prices;
        return prices;
      },
    });
    return { status: res.status, body: (await res.json()) as { checks: Record<string, boolean>; info: { stripe_price_mismatches: string[] } } };
  };

  it("passes when the live price matches pricing.json", async () => {
    const { status, body } = await report([annual]);
    expect(status).toBe(200);
    expect(body.checks.stripe_prices).toBe(true);
  });

  for (const [what, price] of [
    ["amount", { ...annual, unit_amount: 214_900 }],
    ["currency", { ...annual, currency: "eur" }],
    ["cadence", { ...annual, interval: "month" }],
    ["interval count", { ...annual, interval_count: 3 }],
  ] as const) {
    it(`fails when the live price's ${what} differs, naming the lookup key`, async () => {
      const { status, body } = await report([price]);
      expect(status).toBe(503);
      expect(body.checks.stripe_prices).toBe(false);
      expect(body.info.stripe_price_mismatches).toEqual(["bede_family_annual"]);
    });
  }

  it("fails when Stripe has no price with that lookup key, or cannot be asked", async () => {
    expect((await report([])).status).toBe(503);
    expect((await report(new Error("down"))).status).toBe(503);
  });

  it("asks nothing and checks nothing while no checkout is open", async () => {
    const res = await handleHealth(env({ STRIPE_SECRET_KEY: "sk_test_x", STRIPE_WEBHOOK_SECRET: "w", OPERATOR_ALERT_EMAIL: "ops@agnusdei.ai" }), {
      prices: async () => {
        throw new Error("should not be asked");
      },
    });
    expect(res.status).toBe(200);
    expect(((await res.json()) as { checks: Record<string, boolean> }).checks).not.toHaveProperty("stripe_prices");
  });
});

describe("the Customer Portal configuration", () => {
  const open = {
    STRIPE_CHECKOUT_LOOKUP_KEYS: "bede_family_annual",
    STRIPE_SECRET_KEY: "sk_test_x",
    STRIPE_WEBHOOK_SECRET: "whsec_x",
    OPERATOR_ALERT_EMAIL: "ops@agnusdei.ai",
  };
  const prices = async () => [{ lookup_key: "bede_family_annual", unit_amount: 199_900, currency: "usd", interval: "year", interval_count: 1 }];
  const body = async (res: Response) => (await res.json()) as { checks: Record<string, boolean>; info: Record<string, unknown> };

  it("fails portal_configuration while checkout is open and no bpc_ id is set", async () => {
    for (const value of [undefined, "", "price_wrong"]) {
      const res = await handleHealth(env({ ...open, STRIPE_PORTAL_CONFIGURATION: value }), { prices });
      expect(res.status).toBe(503);
      expect((await body(res)).checks.portal_configuration).toBe(false);
    }
    const ok = await handleHealth(env({ ...open, STRIPE_PORTAL_CONFIGURATION: "bpc_123" }), { prices });
    expect(ok.status).toBe(200);
  });

  it("is info only while checkout is closed", async () => {
    const res = await handleHealth(env({ STRIPE_SECRET_KEY: "sk_test_x", STRIPE_WEBHOOK_SECRET: "w", OPERATOR_ALERT_EMAIL: "ops@agnusdei.ai" }));
    expect(res.status).toBe(200);
    const b = await body(res);
    expect(b.checks).not.toHaveProperty("portal_configuration");
    expect(b.info.portal_configuration).toBe("unset");
  });
});

