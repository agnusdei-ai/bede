/**
 * /v1/health additions: migration 0008; once a Stripe key is set, the Stripe
 * secrets and the operator alert address (presence only); and for every open
 * checkout, a live Stripe price that matches src/pricing.json.
 */

import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { assumeOfferRestrictionsEnforcedForTests } from "../src/pricing";
import Database from "better-sqlite3";
import type { Env } from "../src/types";
import { handleHealth, stripeKeyMode, type HealthDeps, type LivePrice } from "../src/routes/health";
import { createTestD1 } from "./helpers/d1sqlite";
import { VECTOR } from "./vectors/cross-language";

beforeEach(() => assumeOfferRestrictionsEnforcedForTests(true));
afterEach(() => assumeOfferRestrictionsEnforcedForTests(false));

const TAX_CODE = "txcd_10000000";
const ANNUAL: LivePrice = {
  lookup_key: "bede_family_annual",
  unit_amount: 259_900,
  currency: "usd",
  interval: "year",
  interval_count: 1,
  tax_behavior: "exclusive",
  tax_code: TAX_CODE,
  product_id: "prod_family",
};
/** The founding plan's own recurring yearly price (entry 70; no coupon). */
const FOUNDING: LivePrice = {
  ...ANNUAL,
  lookup_key: "bede_family_founding_annual",
  unit_amount: 199_900,
  product_id: "prod_family_founding",
};
/** Mock Stripe answers: Stripe Tax's settings active. */
const TAX_DEPS: { taxSettingsStatus: () => Promise<string> } = {
  taxSettingsStatus: async () => "active",
};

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
      product_tax_code: "unset",
      tax_obligations: { required: 0, none: 0, unresolved: 51 },
      trials: "closed",
      deposit_checkout: "off",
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
    STRIPE_PRODUCT_TAX_CODE: TAX_CODE,
  };
  const annual: LivePrice = ANNUAL;
  const report = async (prices: LivePrice[] | Error) => {
    const res = await handleHealth(env(open), {
      ...TAX_DEPS,
      prices: async () => {
        if (prices instanceof Error) throw prices;
        return prices;
      },
    });
    return { status: res.status, body: (await res.json()) as { checks: Record<string, boolean>; info: { stripe_price_mismatches: string[] } } };
  };

  it("passes when the live price matches pricing.json", async () => {
    const { status, body } = await report([annual, FOUNDING]);
    expect(status).toBe(200);
    expect(body.checks.stripe_prices).toBe(true);
    expect((await report([annual])).status, "the founding price is not needed").toBe(200);
  });

  for (const [what, price] of [
    ["amount", { ...annual, unit_amount: 214_900 }],
    ["currency", { ...annual, currency: "eur" }],
    ["cadence", { ...annual, interval: "month" }],
    ["interval count", { ...annual, interval_count: 3 }],
    ["tax behaviour (tax-inclusive)", { ...annual, tax_behavior: "inclusive" }],
    ["tax behaviour (unspecified)", { ...annual, tax_behavior: "unspecified" }],
    ["product tax code", { ...annual, tax_code: "txcd_99999999" }],
  ] as const) {
    it(`fails when the live price's ${what} differs, naming the lookup key`, async () => {
      const { status, body } = await report([price, FOUNDING]);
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
    STRIPE_PRODUCT_TAX_CODE: TAX_CODE,
  };
  const prices = async () => [ANNUAL, FOUNDING];
  const body = async (res: Response) => (await res.json()) as { checks: Record<string, boolean>; info: Record<string, unknown> };

  it("fails portal_configuration while checkout is open and no bpc_ id is set", async () => {
    for (const value of [undefined, "", "price_wrong"]) {
      const res = await handleHealth(env({ ...open, STRIPE_PORTAL_CONFIGURATION: value }), { ...TAX_DEPS, prices });
      expect(res.status).toBe(503);
      expect((await body(res)).checks.portal_configuration).toBe(false);
    }
    const ok = await handleHealth(env({ ...open, STRIPE_PORTAL_CONFIGURATION: "bpc_123" }), { ...TAX_DEPS, prices });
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


describe("tax setup while checkout is open (mock Stripe answers)", () => {
  const open = {
    STRIPE_CHECKOUT_LOOKUP_KEYS: "bede_family_annual",
    STRIPE_PORTAL_CONFIGURATION: "bpc_x",
    STRIPE_SECRET_KEY: "sk_test_x",
    STRIPE_WEBHOOK_SECRET: "whsec_x",
    OPERATOR_ALERT_EMAIL: "ops@agnusdei.ai",
    STRIPE_PRODUCT_TAX_CODE: TAX_CODE,
  };
  const prices = async () => [ANNUAL, FOUNDING];
  const run = async (overrides: Partial<Env>, deps: HealthDeps = {}) => {
    const res = await handleHealth(env({ ...open, ...overrides }), { ...TAX_DEPS, prices, ...deps });
    return { status: res.status, body: (await res.json()) as { checks: Record<string, boolean>; info: Record<string, unknown> } };
  };

  it("passes with a tax code and active Stripe Tax, and asks nothing about a founding price it does not sell", async () => {
    const { status, body } = await run({});
    expect(status).toBe(200);
    expect(body.checks).toMatchObject({ product_tax_code: true, stripe_tax_active: true });
    expect(body.checks).not.toHaveProperty("founding_price");
    expect(body.info.product_tax_code).toBe("set");
  });

  it("fails while the product tax code is unset or malformed, and never echoes it", async () => {
    for (const code of [undefined, "", "txcd_1"]) {
      const { status, body } = await run({ STRIPE_PRODUCT_TAX_CODE: code });
      expect(status).toBe(503);
      expect(body.checks.product_tax_code).toBe(false);
    }
  });

  it("fails while Stripe Tax is not active or cannot be asked", async () => {
    expect((await run({}, { taxSettingsStatus: async () => "pending" })).body.checks.stripe_tax_active).toBe(false);
    expect((await run({}, { taxSettingsStatus: async () => { throw new Error("down"); } })).status).toBe(503);
  });

  it("checks the founding price while the founding plan is open: a wrong amount, a wrong cadence or no price fails it", async () => {
    for (const keys of ["bede_family_founding_annual"]) {
      for (const founding of [
        { ...FOUNDING, unit_amount: 259_900 },
        { ...FOUNDING, unit_amount: 139_900 },
        { ...FOUNDING, interval: "month" },
        { ...FOUNDING, interval_count: 2 },
        { ...FOUNDING, interval: null, interval_count: null },
        null,
      ]) {
        const live = founding === null ? [ANNUAL] : [ANNUAL, founding];
        const { status, body } = await run({ STRIPE_CHECKOUT_LOOKUP_KEYS: keys }, { prices: async () => live });
        expect(status, `${keys} ${JSON.stringify(founding)}`).toBe(503);
        expect(body.checks.founding_price).toBe(false);
        expect(body.info.stripe_price_mismatches).toContain("bede_family_founding_annual");
      }
      const ok = await run({ STRIPE_CHECKOUT_LOOKUP_KEYS: keys });
      expect(ok.status, keys).toBe(200);
      expect(ok.body.checks.founding_price).toBe(true);
    }
  });

  it("asks Stripe about no coupon", async () => {
    const { body } = await run({});
    expect(body.checks).not.toHaveProperty("introductory_price");
  });

  it("fails while an approved offer restriction is unenforced", async () => {
    assumeOfferRestrictionsEnforcedForTests(false);
    const { status, body } = await run({ STRIPE_CHECKOUT_LOOKUP_KEYS: "bede_family_founding_annual" });
    expect(status).toBe(503);
    expect(body.checks.offer_restrictions_enforced).toBe(false);
    expect((await run({})).status, "the standard plan has no restriction").toBe(200);
  });

  it("reports recorded tax obligations by count and the deposit setting, without failing on them", async () => {
    const { status, body } = await run({ TAX_COLLECTION_REQUIRED_STATES: "TX, ny", TAX_NO_OBLIGATION_STATES: "OR", FAMILY_DEPOSIT_CHECKOUT: "enabled" });
    expect(status).toBe(200);
    expect(body.info.tax_obligations).toEqual({ required: 2, none: 1, unresolved: 48 });
    expect(body.info.deposit_checkout).toBe("requested");
  });
});
