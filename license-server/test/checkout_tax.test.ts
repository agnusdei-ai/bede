/**
 * Tax at checkout (docs/DECISIONS.md entry 69), deposit closure, duplicate
 * payment events, and existing-subscription protection.
 *
 * These tests drive the real checkout handler, the real tax classification
 * and the real webhook path against MOCK Stripe answers (the stand-in in
 * test/helpers/stripe_fake.ts, whose tax calculations are typed against the
 * pinned stripe SDK). They establish how the application behaves for each
 * kind of answer. They are not a Stripe integration test and say nothing
 * about which tax is actually owed in any state: the per-state answers below
 * are sample scenarios assigned by position, not tax facts. The same matrix
 * against Stripe test mode on staging is scripts/tax-matrix-staging.mjs,
 * which has NOT been run.
 *
 * The matrix is written to test-output/tax-matrix.json on every run.
 */

import { createHmac } from "node:crypto";
import { mkdirSync, readFileSync, readdirSync, statSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { handleFamilyAnnualCheckout, handleFamilyDepositCheckout } from "../src/routes/storefront";
import { handleStripeWebhook } from "../src/routes/webhooks";
import { createSlidingWindowLimiter } from "../src/ratelimit";
import { classifyTaxCalculation, obligationFor, US_JURISDICTIONS, type BlockReason, type TaxStatus } from "../src/tax";
import { DEPOSIT_PURCHASE_OPEN, familyPlan, firstYearCents } from "../src/pricing";
import { entitlementForPlanId } from "../src/license/entitlements";
import type { Env } from "../src/types";
import { createTestD1 } from "./helpers/d1sqlite";
import { SAMPLE_TAX_CODE, StripeFake, annualFakePrice, fakeCalculation, fakeSubscription } from "./helpers/stripe_fake";
import { VECTOR } from "./vectors/cross-language";

const { sendSpy } = vi.hoisted(() => ({ sendSpy: vi.fn(async (_input: { to: string }) => ({ id: "msg_1" })) }));
vi.mock("../src/email/resend", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../src/email/resend")>();
  return { ...actual, createResendClient: vi.fn(() => ({ send: sendSpy })) };
});

const FIRST_YEAR = firstYearCents(familyPlan("annual"));

let stripe: StripeFake;
beforeEach(() => {
  sendSpy.mockClear();
  stripe = new StripeFake().install();
  stripe.prices = [annualFakePrice()];
});

function checkoutEnv(overrides: Partial<Env> = {}): Env {
  return {
    DB: createTestD1(),
    STRIPE_SECRET_KEY: "sk_test_x",
    STRIPE_CHECKOUT_LOOKUP_KEYS: "bede_family_annual",
    STRIPE_PRODUCT_TAX_CODE: SAMPLE_TAX_CODE,
    ...overrides,
  } as Env;
}

function post(state: string, ip = "203.0.113.50"): Request {
  return new Request("https://license.example.com/checkout/family-annual", {
    method: "POST",
    headers: { "cf-connecting-ip": ip },
    body: new URLSearchParams({ email: "family@example.com", line1: "1 Sample Street", city: "Sample City", state, postal_code: "00000" }),
  });
}

async function ledger(env: Env): Promise<Array<{ action: string; outcome: string; provider_detail: string }>> {
  const rows = await env.DB.prepare("select action, outcome, provider_detail from billing_events order by occurred_at").all<{ action: string; outcome: string; provider_detail: string }>();
  return rows.results;
}

/** Sample scenarios, assigned to jurisdictions by position so every scenario
 * meets many states. NOT tax facts. */
type Scenario = "taxed" | "not_subject_to_tax" | "not_collecting_recorded_none" | "not_collecting_recorded_required" | "not_collecting_unresolved" | "calculation_fails";
const SCENARIOS: Scenario[] = [
  "taxed",
  "not_subject_to_tax",
  "not_collecting_recorded_none",
  "not_collecting_recorded_required",
  "not_collecting_unresolved",
  "calculation_fails",
];
const EXPECTED: Record<Scenario, { status: TaxStatus; block: BlockReason | null }> = {
  taxed: { status: "taxed", block: null },
  not_subject_to_tax: { status: "established_zero", block: null },
  not_collecting_recorded_none: { status: "established_zero", block: null },
  not_collecting_recorded_required: { status: "blocked", block: "registration_missing" },
  not_collecting_unresolved: { status: "blocked", block: "obligation_unresolved" },
  calculation_fails: { status: "blocked", block: "calculation_failed" },
};

describe("all 50 states and D.C. through the real checkout and tax path (mock Stripe answers)", () => {
  it("has 51 jurisdictions", () => {
    expect(US_JURISDICTIONS).toHaveLength(51);
    expect(new Set(US_JURISDICTIONS).size).toBe(51);
    expect(US_JURISDICTIONS).toContain("DC");
  });

  it("decides each one by Stripe's answer and the recorded obligation, and records the matrix", async () => {
    const scenarioOf = (i: number) => SCENARIOS[i % SCENARIOS.length]!;
    const none = US_JURISDICTIONS.filter((_, i) => scenarioOf(i) === "not_collecting_recorded_none");
    const required = US_JURISDICTIONS.filter((_, i) => scenarioOf(i) === "not_collecting_recorded_required" || scenarioOf(i) === "taxed");
    const rows: Array<Record<string, unknown>> = [];

    for (const [i, state] of US_JURISDICTIONS.entries()) {
      const scenario = scenarioOf(i);
      stripe = new StripeFake().install();
      stripe.prices = [annualFakePrice()];
      stripe.taxAnswer = (params) => {
        const amount = params.line_items[0]!.amount;
        if (scenario === "calculation_fails") throw Object.assign(new Error("mock tax failure"), { statusCode: 500 });
        if (scenario === "taxed") return fakeCalculation({ amount, tax: 10_000 + i, state, reasons: ["standard_rated"] });
        if (scenario === "not_subject_to_tax") return fakeCalculation({ amount, tax: 0, state, reasons: ["not_subject_to_tax"] });
        return fakeCalculation({ amount, tax: 0, state, reasons: ["not_collecting"] });
      };
      const env = checkoutEnv({ TAX_NO_OBLIGATION_STATES: none.join(","), TAX_COLLECTION_REQUIRED_STATES: required.join(",") });
      const response = await handleFamilyAnnualCheckout(post(state), env, createSlidingWindowLimiter());
      const body = (await response.json()) as Record<string, unknown>;
      const want = EXPECTED[scenario];
      const allowed = want.status !== "blocked";

      expect(response.status, `${state} ${scenario}`).toBe(allowed ? 200 : scenario === "calculation_fails" ? 502 : 409);
      expect(stripe.taxCalculations, state).toHaveLength(1);
      expect(stripe.taxCalculations[0]!.customer_details?.address?.state).toBe(state);
      expect(stripe.sessions, state).toHaveLength(allowed ? 1 : 0);
      expect(stripe.customers, state).toHaveLength(allowed ? 1 : 0);
      if (allowed) {
        expect(body).toMatchObject({ tax_status: want.status, destination: `US-${state}` });
        expect(stripe.sessions[0]).toMatchObject({ automatic_tax: { enabled: true }, metadata: { bede_tax_status: want.status } });
      } else {
        expect(body).toEqual({ error: want.block });
      }
      const recorded = await ledger(env);
      expect(recorded, state).toHaveLength(1);
      expect(recorded[0]!.action).toBe("checkout_tax_decided");
      expect(recorded[0]!.outcome).toBe(allowed ? "confirmed" : "refused");
      expect(recorded[0]!.provider_detail).toContain(`status=${want.status}`);

      rows.push({
        destination: `US-${state}`,
        sample_scenario: scenario,
        recorded_obligation: obligationFor(env, state),
        calculation: scenario === "calculation_fails" ? "failed" : "answered",
        tax_status: want.status,
        tax_cents: allowed ? body["tax_cents"] : null,
        zero_tax_reason: want.status === "established_zero" ? (body["tax_reasons"] as string[]).join(",") : null,
        block_reason: want.block,
        session_created: allowed,
      });
    }

    const dir = join(import.meta.dirname, "..", "test-output");
    mkdirSync(dir, { recursive: true });
    writeFileSync(
      join(dir, "tax-matrix.json"),
      `${JSON.stringify({ source: "mock Stripe answers (application behaviour only; not a Stripe integration, not tax facts)", staging: "NOT RUN", rows }, null, 2)}\n`,
    );
    expect(rows).toHaveLength(51);
    for (const scenario of SCENARIOS) expect(rows.some((r) => r["sample_scenario"] === scenario), scenario).toBe(true);
  });
});

describe("a zero is never taken as 'nothing owed' on its own", () => {
  const env = { TAX_NO_OBLIGATION_STATES: "OR", TAX_COLLECTION_REQUIRED_STATES: "TX" };
  const decide = (state: string, tax: number, reasons: string[], extra: { inclusive?: boolean } = {}) =>
    classifyTaxCalculation(env, { state, country: "US" }, FIRST_YEAR, fakeCalculation({ amount: FIRST_YEAR, tax, state, reasons, ...extra }));

  it("(a) proceeds: a reason that settles it, or not collecting where the obligation is recorded as none", () => {
    for (const reason of ["not_subject_to_tax", "product_exempt", "product_exempt_holiday", "zero_rated"]) {
      expect(decide("NY", 0, [reason])).toMatchObject({ status: "established_zero", taxCents: 0, totalCents: FIRST_YEAR, reasons: [reason] });
    }
    expect(decide("OR", 0, ["not_collecting"])).toMatchObject({ status: "established_zero", obligation: "none" });
  });

  it("(b) blocks: not collecting where collection is recorded as required, or Stripe cannot calculate", () => {
    expect(decide("TX", 0, ["not_collecting"])).toMatchObject({ status: "blocked", blockReason: "registration_missing", taxCents: 0 });
    expect(decide("NY", 0, ["not_supported"])).toMatchObject({ status: "blocked", blockReason: "calculation_not_supported" });
  });

  it("(c) blocks: not collecting where nothing is recorded; an unknown never becomes 'not required'", () => {
    expect(decide("NY", 0, ["not_collecting"])).toMatchObject({ status: "blocked", blockReason: "obligation_unresolved", obligation: "unresolved" });
    // Named in both lists is a contradiction, so it is unresolved too.
    const both = { TAX_NO_OBLIGATION_STATES: "NY", TAX_COLLECTION_REQUIRED_STATES: "NY" };
    expect(obligationFor(both, "NY")).toBe("unresolved");
    expect(classifyTaxCalculation(both, { state: "NY", country: "US" }, FIRST_YEAR, fakeCalculation({ amount: FIRST_YEAR, tax: 0, state: "NY", reasons: ["not_collecting"] })).status).toBe("blocked");
    // Unset lists: every state is unresolved.
    expect(US_JURISDICTIONS.every((s) => obligationFor({}, s) === "unresolved")).toBe(true);
  });

  it("blocks a zero with no reason, or with a reason it does not recognise", () => {
    expect(decide("NY", 0, [])).toMatchObject({ status: "blocked", blockReason: "zero_unexplained" });
    expect(decide("NY", 0, ["something_new"])).toMatchObject({ status: "blocked", blockReason: "reason_unrecognised" });
    expect(decide("NY", 0, ["customer_exempt"])).toMatchObject({ status: "blocked", blockReason: "reason_unrecognised" });
    expect(decide("NY", 0, ["reverse_charge"])).toMatchObject({ status: "blocked", blockReason: "reason_unrecognised" });
    // A taxed reason with a zero is not an explanation of the zero.
    expect(decide("NY", 0, ["standard_rated"])).toMatchObject({ status: "blocked", blockReason: "zero_unexplained" });
  });

  it("blocks tax with no recognised taxed reason, a tax-inclusive answer, and anywhere outside the 50 states and D.C.", () => {
    expect(decide("NY", 500, ["something_new"])).toMatchObject({ status: "blocked", blockReason: "reason_unrecognised" });
    expect(decide("NY", 500, ["standard_rated"], { inclusive: true })).toMatchObject({ status: "blocked", blockReason: "tax_inclusive" });
    for (const [state, country] of [["PR", "US"], ["ON", "CA"], ["TX", "MX"]]) {
      expect(classifyTaxCalculation(env, { state: state!, country: country! }, FIRST_YEAR, fakeCalculation({ amount: FIRST_YEAR, tax: 0, state: state!, reasons: ["not_subject_to_tax"] })).blockReason).toBe("destination_not_configured");
    }
  });

  it("records a legitimate zero with its reason and lets the sale go on", async () => {
    stripe.taxAnswer = (p) => fakeCalculation({ amount: p.line_items[0]!.amount, tax: 0, state: "NH", reasons: ["not_subject_to_tax"] });
    const env = checkoutEnv();
    const response = await handleFamilyAnnualCheckout(post("NH"), env, createSlidingWindowLimiter());
    expect(response.status).toBe(200);
    expect(await response.json()).toMatchObject({ tax_status: "established_zero", tax_cents: 0, total_cents: FIRST_YEAR, tax_reasons: ["not_subject_to_tax"] });
    expect(stripe.sessions[0]).toMatchObject({ metadata: { bede_tax_status: "established_zero", bede_tax_reasons: "not_subject_to_tax" } });
    expect((await ledger(env))[0]!.provider_detail).toContain("reasons=not_subject_to_tax");
  });

  it("blocks a calculation failure with a clear page, charges nothing, and creates no session", async () => {
    stripe.taxAnswer = () => {
      throw Object.assign(new Error("mock timeout"), { statusCode: 504 });
    };
    const req = new Request("https://license.example.com/checkout/family-annual", {
      method: "POST",
      headers: { accept: "text/html" },
      body: new URLSearchParams({ email: "family@example.com", line1: "1 Sample Street", city: "Sample City", state: "NY", postal_code: "10001" }),
    });
    const response = await handleFamilyAnnualCheckout(req, checkoutEnv(), createSlidingWindowLimiter());
    expect(response.status).toBe(502);
    const page = await response.text();
    expect(page).toContain("We could not work out the tax");
    expect(page).toContain("Nothing was charged");
    expect(stripe.sessions).toEqual([]);
    expect(stripe.customers).toEqual([]);
  });

  it("blocks an unconfigured destination with a clear page", async () => {
    stripe.taxAnswer = (p) => fakeCalculation({ amount: p.line_items[0]!.amount, tax: 0, state: "NY", reasons: ["not_collecting"] });
    const req = new Request("https://license.example.com/checkout/family-annual", {
      method: "POST",
      headers: { accept: "text/html" },
      body: new URLSearchParams({ email: "family@example.com", line1: "1 Sample Street", city: "Sample City", state: "NY", postal_code: "10001" }),
    });
    const response = await handleFamilyAnnualCheckout(req, checkoutEnv(), createSlidingWindowLimiter());
    expect(response.status).toBe(409);
    expect(await response.text()).toContain("We cannot sell to that state online yet");
    expect(stripe.sessions).toEqual([]);
  });
});

describe("the deposit purchase path is closed", () => {
  it("refuses with or without its setting, on every environment, and never calls Stripe", async () => {
    expect(DEPOSIT_PURCHASE_OPEN).toBe(false);
    for (const env of [{}, { FAMILY_DEPOSIT_CHECKOUT: "enabled" }, { FAMILY_DEPOSIT_CHECKOUT: "enabled", BEDE_ENVIRONMENT: "staging" }]) {
      for (const method of ["GET", "POST"]) {
        const response = handleFamilyDepositCheckout(new Request("https://license.example.com/checkout/family-deposit", { method }), env as Env);
        expect(response.status).toBe(503);
        expect(await response.json()).toEqual({ error: "FAMILY_DEPOSIT_CHECKOUT" in env ? "deposit_mechanics_unresolved" : "deposit_not_open" });
      }
    }
    expect(stripe.calls).toEqual([]);
  });

  it("the deposit and the balance add up to the first year; a deposit names no plan that issues a licence", () => {
    const deposit = familyPlan("annual").deposit!;
    expect(deposit.amount_cents + deposit.balance_cents).toBe(FIRST_YEAR);
    expect(FIRST_YEAR - deposit.amount_cents).toBe(deposit.balance_cents);
    expect(entitlementForPlanId("family_deposit")).toBeNull();
  });

  it("no source file charges off-session, schedules a charge, or makes a payment intent", () => {
    const SRC = join(import.meta.dirname, "..", "src");
    const files = (dir: string): string[] =>
      readdirSync(dir).flatMap((n) => (statSync(join(dir, n)).isDirectory() ? files(join(dir, n)) : n.endsWith(".ts") ? [join(dir, n)] : []));
    for (const path of files(SRC)) {
      const code = readFileSync(path, "utf8").replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
      expect(code, path).not.toMatch(/off_session|paymentIntents\.create|invoiceItems\.create|subscriptionSchedules|invoices\.pay/);
    }
  });
});

const SECRET = "whsec_test_secret_abcdef0123456789";
function signed(payload: string): Request {
  const t = Math.floor(Date.now() / 1000);
  const v1 = createHmac("sha256", SECRET).update(`${t}.${payload}`).digest("hex");
  return new Request("https://license.example.com/v1/webhooks/stripe", {
    method: "POST",
    headers: { "content-type": "application/json", "stripe-signature": `t=${t},v1=${v1}` },
    body: payload,
  });
}
function event(id: string, type: string, object: Record<string, unknown>): string {
  return JSON.stringify({ id, object: "event", api_version: "2025-09-30.clover", created: Math.floor(Date.now() / 1000), livemode: false, data: { object }, type });
}
function webhookEnv(): Env {
  return {
    DB: createTestD1(),
    STRIPE_SECRET_KEY: "sk_test_fake",
    STRIPE_WEBHOOK_SECRET: SECRET,
    ED25519_PRIVATE_KEY: VECTOR.private_key_pem,
    RESEND_API_KEY: "re_test_key",
    RESEND_FROM_ADDRESS: "Bede <licenses@bede.example>",
  } as Env;
}
async function count(env: Env, table: string): Promise<number> {
  return (await env.DB.prepare(`select count(*) as n from ${table}`).first<{ n: number }>())!.n;
}
const sessionCompleted = (id: string, sub: string, extra: Record<string, unknown> = {}) =>
  event(id, "checkout.session.completed", { object: "checkout.session", id: `cs_${id}`, customer: `cus_${sub}`, customer_details: { email: "family@example.com" }, payment_status: "paid", subscription: sub, ...extra });

describe("duplicate payment events", () => {
  it("the same payment event twice, and a second event about it, make one licence and one email", async () => {
    const env = webhookEnv();
    stripe.put(fakeSubscription({ id: "sub_dup" }));
    await handleStripeWebhook(signed(sessionCompleted("evt_a", "sub_dup")), env);
    await handleStripeWebhook(signed(sessionCompleted("evt_a", "sub_dup")), env);
    await handleStripeWebhook(signed(event("evt_b", "invoice.paid", { object: "invoice", id: "in_x", customer: "cus_sub_dup", parent: { type: "subscription_details", subscription_details: { subscription: "sub_dup" } }, lines: { data: [] } })), env);
    expect(await count(env, "licenses")).toBe(1);
    expect(sendSpy).toHaveBeenCalledTimes(1);
  });

  it("a one-time payment with no subscription (a deposit, were one ever taken) issues no licence, so a deposit plus a balance can never make two", async () => {
    const env = webhookEnv();
    const res = await handleStripeWebhook(signed(sessionCompleted("evt_dep", "", { mode: "payment", metadata: { bede_plan: "family_deposit" } })), env);
    expect(res.status).toBe(200);
    expect(await count(env, "licenses")).toBe(0);
    stripe.put(fakeSubscription({ id: "sub_after" }));
    await handleStripeWebhook(signed(sessionCompleted("evt_sub", "sub_after")), env);
    await handleStripeWebhook(signed(sessionCompleted("evt_sub2", "sub_after")), env);
    expect(await count(env, "licenses")).toBe(1);
    expect(sendSpy).toHaveBeenCalledTimes(1);
  });
});

describe("existing subscriptions are never re-priced", () => {
  it("a subscription bought before this change syncs on its own terms: nothing is written to Stripe", async () => {
    const env = webhookEnv();
    // Sold at the earlier $1,999 a year; its period end is its own.
    stripe.put(fakeSubscription({ id: "sub_old", periodEnd: 1_800_000_000 }));
    for (const id of ["evt_o1", "evt_o2", "evt_o3"]) await handleStripeWebhook(signed(sessionCompleted(id, "sub_old")), env);
    const row = await env.DB.prepare("select status, valid_until from licenses").first<{ status: string; valid_until: string }>();
    expect(row!.status).toBe("active");
    expect(row!.valid_until.slice(0, 10)).toBe(new Date(1_800_000_000 * 1000).toISOString().slice(0, 10));
    expect(stripe.calls.every((c) => c.startsWith("subscriptions.retrieve"))).toBe(true);
    expect(stripe.sessions).toEqual([]);
  });

  it("no source file updates, migrates or re-prices a subscription", () => {
    const SRC = join(import.meta.dirname, "..", "src");
    const files = (dir: string): string[] =>
      readdirSync(dir).flatMap((n) => (statSync(join(dir, n)).isDirectory() ? files(join(dir, n)) : n.endsWith(".ts") ? [join(dir, n)] : []));
    for (const path of files(SRC)) {
      const code = readFileSync(path, "utf8").replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
      expect(code, path).not.toMatch(/subscriptions\.(update|migrate|resume)|subscriptionItems\.|proration_behavior/);
    }
    // The sync reads; it never compares prices.
    const sync = readFileSync(join(SRC, "sync.ts"), "utf8");
    expect(sync).not.toMatch(/priceMismatches|prices\.list|amount_cents/);
  });
});

describe("the staging matrix script (NOT RUN against staging)", () => {
  it("has one sample address for each of the 50 states and D.C.", () => {
    const file = JSON.parse(readFileSync(join(import.meta.dirname, "..", "scripts", "tax-matrix-addresses.json"), "utf8")) as { addresses: Array<{ state: string; postal_code: string }> };
    expect(file.addresses.map((a) => a.state).sort()).toEqual([...US_JURISDICTIONS].sort());
    for (const a of file.addresses) expect(a.postal_code, a.state).toMatch(/^\d{5}$/);
  });

  it("refuses a live key and posts to the real checkout route", () => {
    const script = readFileSync(join(import.meta.dirname, "..", "scripts", "tax-matrix-staging.mjs"), "utf8");
    expect(script).toContain('"STRIPE_TEST_KEY must be a Stripe TEST key"');
    expect(script).toContain("/checkout/family-annual");
    expect(script).toContain("Status: NOT RUN");
  });
});
