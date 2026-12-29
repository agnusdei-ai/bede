import { householdFixture } from "./helpers/household";
import { asBuyer } from "./helpers/buyer";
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
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { handleFamilyAnnualCheckout, handleFamilyDepositCheckout } from "../src/routes/storefront";
import { handleStripeWebhook } from "../src/routes/webhooks";
import { createSlidingWindowLimiter } from "../src/ratelimit";
import { answerFromCalculation, classifyTaxCalculation as classifyRaw, obligationFor, US_JURISDICTIONS, type BlockReason, type TaxStatus } from "../src/tax";
import { DEPOSIT_PURCHASE_OPEN, assumeOfferRestrictionsEnforcedForTests, foundingPlan, standardPlan, unenforcedRestrictions } from "../src/pricing";
import { entitlementForPlanId } from "../src/license/entitlements";
import type { Env } from "../src/types";
import { createTestD1 } from "./helpers/d1sqlite";
import { SAMPLE_TAX_CODE, StripeFake, annualFakePrice, fakeCalculation, fakeSubscription, foundingFakePrice } from "./helpers/stripe_fake";
import { VECTOR } from "./vectors/cross-language";

const { sendSpy } = vi.hoisted(() => ({ sendSpy: vi.fn(async (_input: { to: string }) => ({ id: "msg_1" })) }));
vi.mock("../src/email/resend", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../src/email/resend")>();
  return { ...actual, createResendClient: vi.fn(() => ({ send: sendSpy })) };
});

/** These tests open the founding plan, so the deposit and the (pre-entry-70)
 * eligibility gate apply. Which plan a real checkout sells is undecided: see
 * "which Family plan checkout sells" below. */
const FOUNDING = foundingPlan().amount_cents;
const classifyTaxCalculation = (
  env: Parameters<typeof classifyRaw>[0],
  address: Parameters<typeof classifyRaw>[1],
  amount: number,
  calc: ReturnType<typeof fakeCalculation>,
) => classifyRaw(env, address, amount, answerFromCalculation(calc));

let stripe: StripeFake;
beforeEach(() => {
  // The purchase flow is exercised as if enforcement existed; the tests
  // that it does not exist yet turn this off.
  assumeOfferRestrictionsEnforcedForTests(true);
  sendSpy.mockClear();
  stripe = new StripeFake().install();
  stripe.prices = [foundingFakePrice(), annualFakePrice()];
});
afterEach(() => assumeOfferRestrictionsEnforcedForTests(false));

function checkoutEnv(overrides: Partial<Env> = {}): Env {
  return {
    HOUSEHOLDS: householdFixture,
    DB: createTestD1(),
    STRIPE_SECRET_KEY: "sk_test_x",
    STRIPE_CHECKOUT_LOOKUP_KEYS: "bede_family_founding_annual",
    STRIPE_PRODUCT_TAX_CODE: SAMPLE_TAX_CODE,
    ...overrides,
  } as Env;
}

function post(state: string, ip = "203.0.113.50"): Request {
  return new Request("https://license.example.com/checkout/family-annual", {
    method: "POST",
    headers: { cookie: "__Host-bede=fixture", "cf-connecting-ip": ip },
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
      stripe.prices = [foundingFakePrice(), annualFakePrice()];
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
  const decide = (state: string, tax: number, reasons: string[], extra: { inclusive?: boolean; taxedState?: string | null } = {}) =>
    classifyTaxCalculation(env, { state, country: "US" }, FOUNDING, fakeCalculation({ amount: FOUNDING, tax, state, reasons, ...extra }));

  it("(a) proceeds: a reason that settles it, or not collecting where the obligation is recorded as none", () => {
    for (const reason of ["not_subject_to_tax", "product_exempt", "product_exempt_holiday", "zero_rated"]) {
      expect(decide("NY", 0, [reason])).toMatchObject({ status: "established_zero", taxCents: 0, totalCents: FOUNDING, reasons: [reason] });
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
    expect(classifyTaxCalculation(both, { state: "NY", country: "US" }, FOUNDING, fakeCalculation({ amount: FOUNDING, tax: 0, state: "NY", reasons: ["not_collecting"] })).status).toBe("blocked");
    // Unset lists: every state is unresolved.
    expect(US_JURISDICTIONS.every((s) => obligationFor({}, s) === "unresolved")).toBe(true);
  });

  it("blocks a zero with no reason, or with a reason it does not recognise", () => {
    // No breakdown at all: no reason and no jurisdiction, so it blocks.
    expect(decide("NY", 0, [])).toMatchObject({ status: "blocked", blockReason: "jurisdiction_missing" });
    expect(decide("NY", 0, ["something_new"])).toMatchObject({ status: "blocked", blockReason: "reason_unrecognised" });
    expect(decide("NY", 0, ["customer_exempt"])).toMatchObject({ status: "blocked", blockReason: "reason_unrecognised" });
    expect(decide("NY", 0, ["reverse_charge"])).toMatchObject({ status: "blocked", blockReason: "reason_unrecognised" });
    // A taxed reason with a zero is not an explanation of the zero.
    expect(decide("NY", 0, ["standard_rated"])).toMatchObject({ status: "blocked", blockReason: "zero_unexplained" });
  });

  it("judges the state Stripe taxed, never the state typed: a mismatch or a missing state blocks", () => {
    // The form says OR (recorded as no obligation); the ZIP is in CA
    // (unresolved); Stripe is not collecting in CA. That must block.
    expect(decide("OR", 0, ["not_collecting"], { taxedState: "CA" })).toMatchObject({ status: "blocked", blockReason: "jurisdiction_mismatch", destination: "US-CA" });
    expect(decide("OR", 0, ["not_subject_to_tax"], { taxedState: "CA" }).blockReason).toBe("jurisdiction_mismatch");
    expect(decide("TX", 500, ["standard_rated"], { taxedState: "OK" }).blockReason).toBe("jurisdiction_mismatch");
    expect(decide("OR", 0, ["not_collecting"], { taxedState: null })).toMatchObject({ status: "blocked", blockReason: "jurisdiction_missing" });
    expect(decide("NY", 0, [], { taxedState: null }).status).toBe("blocked");
    // Agreeing states still decide as before.
    expect(decide("OR", 0, ["not_collecting"], { taxedState: "OR" }).status).toBe("established_zero");
  });

  it("blocks tax with no recognised taxed reason, a tax-inclusive answer, and anywhere outside the 50 states and D.C.", () => {
    expect(decide("NY", 500, ["something_new"])).toMatchObject({ status: "blocked", blockReason: "reason_unrecognised" });
    expect(decide("NY", 500, ["standard_rated"], { inclusive: true })).toMatchObject({ status: "blocked", blockReason: "tax_inclusive" });
    for (const [state, country] of [["PR", "US"], ["ON", "CA"], ["TX", "MX"]]) {
      expect(classifyTaxCalculation(env, { state: state!, country: country! }, FOUNDING, fakeCalculation({ amount: FOUNDING, tax: 0, state: state!, reasons: ["not_subject_to_tax"] })).blockReason).toBe("destination_not_configured");
    }
  });

  it("records a legitimate zero with its reason and lets the sale go on", async () => {
    stripe.taxAnswer = (p) => fakeCalculation({ amount: p.line_items[0]!.amount, tax: 0, state: "NH", reasons: ["not_subject_to_tax"] });
    const env = checkoutEnv();
    const response = await handleFamilyAnnualCheckout(post("NH"), env, createSlidingWindowLimiter());
    expect(response.status).toBe(200);
    expect(await response.json()).toMatchObject({ tax_status: "established_zero", tax_cents: 0, total_cents: FOUNDING, tax_reasons: ["not_subject_to_tax"] });
    expect(stripe.sessions[0]).toMatchObject({ metadata: { bede_tax_status: "established_zero", bede_tax_reasons: "not_subject_to_tax" } });
    expect((await ledger(env))[0]!.provider_detail).toContain("reasons=not_subject_to_tax");
  });

  it("blocks a calculation failure with a clear page, charges nothing, and creates no session", async () => {
    stripe.taxAnswer = () => {
      throw Object.assign(new Error("mock timeout"), { statusCode: 504 });
    };
    const req = new Request("https://license.example.com/checkout/family-annual", {
      method: "POST",
      headers: { cookie: "__Host-bede=fixture", accept: "text/html" },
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
      headers: { cookie: "__Host-bede=fixture", accept: "text/html" },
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

  it("the deposit and the balance add up to the founding price; a deposit names no plan that issues a licence", () => {
    const deposit = foundingPlan().deposit!;
    expect(deposit.amount_cents + deposit.balance_cents).toBe(FOUNDING);
    expect(FOUNDING - deposit.amount_cents).toBe(deposit.balance_cents);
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
      // Turning renewal off or on is the only change made to one.
      const other = code.replace(/subscriptions\s*\.update\(\s*\w+,\s*(?:sub\.cancel_at_period_end \? )?\{ cancel_at[^;]*/g, (change) => {
        expect(change, path).not.toMatch(/items|price|metadata|billing_/);
        return "";
      });
      expect(other, path).not.toMatch(/subscriptions\s*\.(update|migrate|resume)|subscriptionItems\.|proration_behavior/);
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

describe("the tax charged is compared with the tax shown, once, on the first paid invoice (mock webhook events)", () => {
  const withAlerts = (): Env => ({ ...webhookEnv(), OPERATOR_ALERT_EMAIL: "ops@agnusdei.ai" }) as Env;
  const shown = { bede_plan: "family_annual", bede_tax_cents: "9995", bede_tax_destination: "US-TX" };
  const firstInvoice = (id: string, sub: string, charged: number | null, state: string | null, metadata: Record<string, string> = shown) =>
    event(id, "invoice.paid", {
      object: "invoice",
      id: `in_${id}`,
      customer: `cus_${sub}`,
      billing_reason: "subscription_create",
      customer_address: state === null ? null : { country: "US", state, postal_code: "78701", city: null, line1: null, line2: null },
      total_taxes: charged === null ? null : [{ amount: charged, tax_behavior: "exclusive", tax_rate_details: { tax_rate: "txr_1" }, taxability_reason: "standard_rated", taxable_amount: 199_900, type: "tax_rate_details" }],
      parent: { type: "subscription_details", subscription_details: { subscription: sub, metadata } },
      lines: { data: [] },
    });
  // As Checkout may send it with billing_address_collection "auto": no state.
  const completedWithoutState = (id: string, sub: string) =>
    sessionCompleted(id, sub, {
      customer: `cus_${sub}`,
      metadata: shown,
      total_details: { amount_discount: 60_000, amount_shipping: 0, amount_tax: 9_995 },
      customer_details: { email: "family@example.com", address: { country: "US", state: null, postal_code: "78701", city: null, line1: null, line2: null } },
    });
  async function licence(env: Env) {
    return env.DB.prepare("select status, hold_reason from licenses").first<{ status: string; hold_reason: string | null }>();
  }
  const alerts = () => sendSpy.mock.calls.map((c) => c[0] as { to: string }).filter((m) => m.to === "ops@agnusdei.ai");

  it("a completed session with no state on it holds nothing: the session is not compared", async () => {
    const env = withAlerts();
    stripe.put(fakeSubscription({ id: "sub_s" }));
    const res = await handleStripeWebhook(signed(completedWithoutState("evt_s", "sub_s")), env);
    expect(await res.json()).not.toHaveProperty("tax_check");
    expect(await licence(env)).toMatchObject({ status: "active", hold_reason: null });
    expect(alerts()).toHaveLength(0);
  });

  it("a match on the first invoice leaves the licence unheld", async () => {
    const env = withAlerts();
    stripe.put(fakeSubscription({ id: "sub_m" }));
    await handleStripeWebhook(signed(completedWithoutState("evt_ms", "sub_m")), env);
    const res = await handleStripeWebhook(signed(firstInvoice("evt_m", "sub_m", 9_995, "TX")), env);
    expect(await res.json()).toMatchObject({ tax_check: "match" });
    expect(await licence(env)).toMatchObject({ status: "active", hold_reason: null });
    expect(alerts()).toHaveLength(0);
  });

  for (const [what, charged, state] of [["amount", 12_000, "TX"], ["state", 9_995, "CA"], ["missing amount", null, "TX"], ["missing state", 9_995, null]] as const) {
    it(`a mismatched ${what} holds the licence, records it once and alerts once with an opaque id only`, async () => {
      const env = withAlerts();
      stripe.put(fakeSubscription({ id: "sub_x" }));
      await handleStripeWebhook(signed(completedWithoutState("evt_xs", "sub_x")), env);
      const res = await handleStripeWebhook(signed(firstInvoice("evt_x", "sub_x", charged, state)), env);
      expect(await res.json()).toMatchObject({ tax_check: "mismatch" });
      expect(await licence(env)).toMatchObject({ status: "active", hold_reason: "tax_mismatch" });
      const rows = await ledger(env);
      expect(rows.filter((r) => r.action === "checkout_tax_mismatch")).toHaveLength(1);
      expect(rows.some((r) => r.action === "license_hold_placed")).toBe(true);
      const sent = alerts();
      expect(sent).toHaveLength(1);
      const body = JSON.stringify(sent[0]);
      expect(body).toMatch(/op_[0-9a-f-]{36}/);
      for (const secret of ["family@example.com", "cus_sub_x", "sub_x", "9995", "12000"]) expect(body).not.toContain(secret);
    });
  }

  it("out of order and duplicated: the invoice before the session, the same invoice twice, and a re-sent invoice event give one flag and one alert", async () => {
    const env = withAlerts();
    stripe.put(fakeSubscription({ id: "sub_o" }));
    const invoice = firstInvoice("evt_inv1", "sub_o", 12_000, "TX");
    expect(await (await handleStripeWebhook(signed(invoice), env)).json()).toMatchObject({ tax_check: "mismatch" });
    await handleStripeWebhook(signed(completedWithoutState("evt_sess", "sub_o")), env);
    expect(await (await handleStripeWebhook(signed(invoice), env)).json()).toMatchObject({ deduplicated: true });
    // The same invoice under a new event id (in_evt_inv1 is the invoice id).
    const resent = JSON.parse(invoice) as { id: string };
    resent.id = "evt_inv1_resent";
    await handleStripeWebhook(signed(JSON.stringify(resent)), env);
    expect((await ledger(env)).filter((r) => r.action === "checkout_tax_mismatch")).toHaveLength(1);
    expect(alerts()).toHaveLength(1);
    expect(await licence(env)).toMatchObject({ hold_reason: "tax_mismatch" });
    expect(await count(env, "licenses")).toBe(1);
  });

  it("a subscription with no recorded tax (bought before this change) is not judged", async () => {
    const env = withAlerts();
    stripe.put(fakeSubscription({ id: "sub_old2" }));
    const res = await handleStripeWebhook(signed(firstInvoice("evt_o", "sub_old2", 0, "TX", { bede_plan: "family_annual" })), env);
    expect(await res.json()).toMatchObject({ tax_check: "not_recorded" });
    expect(await licence(env)).toMatchObject({ hold_reason: null });
  });
});

describe("approved offer restrictions that nothing enforces keep checkout shut", () => {
  it("undecided founding eligibility (trials, complimentary licences) keeps it shut even once the restrictions are enforced", async () => {
    assumeOfferRestrictionsEnforcedForTests(false);
    // As a non-Family plan, so the plan's own restrictions are read.
    const plan = { ...foundingPlan(), audience: "school" as const };
    const enforcedOnly = { ...plan, offer_restrictions: { ...plan.offer_restrictions!, enforced: true } };
    expect(unenforcedRestrictions(enforcedOnly)).toEqual(["founding_eligibility"]);
    const allDecided = { ...plan, offer_restrictions: { ...plan.offer_restrictions!, enforced: true, eligibility_rules_decided: true } };
    expect(unenforcedRestrictions(allDecided)).toEqual([]);
  });

  it("the first 100 families and the deposit deadline are approved and unenforced, so checkout refuses the founding plan before any Stripe call", async () => {
    assumeOfferRestrictionsEnforcedForTests(false);
    const codes = ["first_qualifying_families", "deposit_before", "founding_eligibility"];
    expect(unenforcedRestrictions(foundingPlan())).toEqual(codes);
    for (const keys of ["bede_family_founding_annual"]) {
      for (const req of [post("TX"), new Request("https://license.example.com/checkout/family-annual")]) {
        const response = await handleFamilyAnnualCheckout(req, checkoutEnv({ STRIPE_CHECKOUT_LOOKUP_KEYS: keys }), createSlidingWindowLimiter());
        expect(response.status, keys).toBe(503);
        expect(await response.json()).toEqual({ error: "offer_restrictions_not_enforced" });
      }
    }
    expect(stripe.calls).toEqual([]);
    expect(stripe.calls).toEqual([]);
  });
});

describe("renewal invoices are checked with the same rules (mock invoice.created events)", () => {
  const withAlerts = (extra: Partial<Env> = {}): Env => ({ ...webhookEnv(), OPERATOR_ALERT_EMAIL: "ops@agnusdei.ai", ...extra }) as Env;
  const drafted = (id: string, input: { taxes: ReadonlyArray<{ amount: number; reason: string; state?: string }>; state?: string; status?: string; plan?: boolean; recorded?: boolean; reason?: string }) =>
    event(id, "invoice.created", {
      object: "invoice",
      id: `in_${id}`,
      customer: "cus_r",
      billing_reason: input.reason ?? "subscription_cycle",
      subtotal: 259_900,
      automatic_tax: { enabled: true, status: input.status ?? "complete", liability: null, disabled_reason: null, provider: "stripe" },
      customer_address: { country: "US", state: input.state ?? "TX", postal_code: "78701", city: null, line1: null, line2: null },
      total_taxes: input.taxes.map((t) => ({ amount: t.amount, tax_behavior: "exclusive", tax_rate_details: { tax_rate: "txr_1", ...(t.state ? { state: t.state } : {}) }, taxability_reason: t.reason, taxable_amount: 259_900, type: "tax_rate_details" })),
      parent: {
        type: "subscription_details",
        subscription_details: {
          subscription: "sub_r",
          metadata: input.plan === false ? {} : input.recorded === false ? { bede_plan: "family_annual" } : { bede_plan: "family_annual", bede_tax_destination: "US-TX", bede_tax_cents: "9995" },
        },
      },
      lines: { data: [] },
    });

  it("a taxed renewal passes, records nothing and alerts nobody", async () => {
    const env = withAlerts();
    const res = await handleStripeWebhook(signed(drafted("evt_r1", { taxes: [{ amount: 13_000, reason: "standard_rated" }] })), env);
    expect(await res.json()).toMatchObject({ renewal_tax: "ok" });
    expect(await ledger(env)).toEqual([]);
    expect(sendSpy).not.toHaveBeenCalled();
  });

  for (const [what, input, reason] of [
    ["a zero with no tax lines", { taxes: [] }, "jurisdiction_missing"],
    ["not collecting in an unresolved state", { taxes: [{ amount: 0, reason: "not_collecting" }] }, "obligation_unresolved"],
    ["automatic tax that did not complete", { taxes: [{ amount: 13_000, reason: "standard_rated" }], status: "requires_location_inputs" }, "automatic_tax_requires_location_inputs"],
    ["an unrecognised reason", { taxes: [{ amount: 0, reason: "something_new" }] }, "reason_unrecognised"],
  ] as const) {
    it(`${what} is recorded and the operator is alerted; nothing is changed`, async () => {
      const env = withAlerts();
      const res = await handleStripeWebhook(signed(drafted(`evt_${reason}`, input)), env);
      expect(await res.json()).toMatchObject({ renewal_tax: reason });
      const rows = await ledger(env);
      expect(rows).toHaveLength(1);
      expect(rows[0]).toMatchObject({ action: "renewal_tax_flagged", outcome: "refused" });
      expect(sendSpy).toHaveBeenCalledTimes(1);
      expect(stripe.calls).toEqual([]);
    });
  }

  it("an established zero passes (not collecting where the obligation is recorded as none)", async () => {
    const env = withAlerts({ TAX_NO_OBLIGATION_STATES: "TX" });
    const res = await handleStripeWebhook(signed(drafted("evt_rz", { taxes: [{ amount: 0, reason: "not_collecting" }] })), env);
    expect(await res.json()).toMatchObject({ renewal_tax: "ok" });
  });

  it("the same failing renewal is judged when the subscription carries the checkout-tax record, and not when it does not", async () => {
    const env = withAlerts();
    expect(await (await handleStripeWebhook(signed(drafted("evt_rec", { taxes: [] })), env)).json()).toMatchObject({ renewal_tax: "jurisdiction_missing" });
    expect(await (await handleStripeWebhook(signed(drafted("evt_norec", { taxes: [], recorded: false })), env)).json()).toMatchObject({ handled: false });
    expect((await ledger(env)).filter((r) => r.action === "renewal_tax_flagged")).toHaveLength(1);
  });

  it("a renewal for a subscription sold before tax at checkout (no bede_tax_* record) is not judged", async () => {
    const env = withAlerts();
    expect(await (await handleStripeWebhook(signed(drafted("evt_pre", { taxes: [], recorded: false })), env)).json()).toMatchObject({ handled: false });
    expect(await ledger(env)).toEqual([]);
    expect(sendSpy).not.toHaveBeenCalled();
  });

  it("a line Stripe reports in another state than the address is flagged as a jurisdiction mismatch", async () => {
    const env = withAlerts();
    const res = await handleStripeWebhook(signed(drafted("evt_js", { taxes: [{ amount: 13_000, reason: "standard_rated", state: "OK" }] })), env);
    expect(await res.json()).toMatchObject({ renewal_tax: "jurisdiction_mismatch" });
  });

  it("a non-Bede invoice, or a first invoice, is acknowledged and not judged", async () => {
    const env = withAlerts();
    expect(await (await handleStripeWebhook(signed(drafted("evt_n1", { taxes: [], plan: false })), env)).json()).toMatchObject({ handled: false });
    expect(await (await handleStripeWebhook(signed(drafted("evt_n2", { taxes: [], reason: "subscription_create" })), env)).json()).toMatchObject({ handled: false });
    expect(await ledger(env)).toEqual([]);
  });
});

describe("which Family plan checkout sells is not chosen in code", () => {
  it("sells the one Family plan a deployment opens, at that plan's own price and with no coupon", async () => {
    for (const [keys, plan] of [["bede_family_founding_annual", foundingPlan()], ["bede_family_annual", standardPlan()]] as const) {
      stripe = new StripeFake().install();
      stripe.prices = [foundingFakePrice(), annualFakePrice()];
      const env = checkoutEnv({ STRIPE_CHECKOUT_LOOKUP_KEYS: keys });
      const request = plan.founding ? post("TX") : await asBuyer(env, post("TX"));
      const response = await handleFamilyAnnualCheckout(request, env, createSlidingWindowLimiter());
      expect(response.status, keys).toBe(200);
      expect(await response.json()).toMatchObject({ subtotal_cents: plan.amount_cents });
      expect(stripe.sessions[0], keys).toMatchObject({
        line_items: [{ price: plan.founding ? "price_live_founding" : "price_live_annual", quantity: 1 }],
        subscription_data: { metadata: { bede_plan: plan.id } },
      });
      expect(stripe.sessions[0], keys).not.toHaveProperty("discounts");
      expect(stripe.calls.some((c) => c.startsWith("coupons")), keys).toBe(false);
    }
  });

  it("refuses as not configured when a deployment opens both Family plans, or neither", async () => {
    for (const keys of ["bede_family_founding_annual,bede_family_annual", ""]) {
      const response = await handleFamilyAnnualCheckout(post("TX"), checkoutEnv({ STRIPE_CHECKOUT_LOOKUP_KEYS: keys }), createSlidingWindowLimiter());
      expect(response.status, keys).toBe(503);
      expect(await response.json()).toEqual({ error: "checkout_not_configured" });
    }
    expect(stripe.calls).toEqual([]);
  });
});

describe("the pre-entry-70 eligibility gate still applies to the founding plan", () => {
  async function seedLicence(env: Env, email: string, tier: "core" | "trial") {
    await env.DB.prepare("insert into customers (id, email, created_at) values (?, ?, ?)").bind("cust_1", email, "2026-01-01T00:00:00Z").run();
    await env.DB
      .prepare(
        "insert into licenses (id, customer_id, tier, seats, max_activations, status, valid_until, payment_provider, license_key, created_at) values (?, 'cust_1', ?, 6, 2, 'active', null, ?, 'k', ?)",
      )
      .bind("lic_1", tier, tier === "trial" ? "none" : "stripe", "2026-01-01T00:00:00Z")
      .run();
  }

  it("refuses when this email already has a paid or complimentary licence, before any tax calculation or customer", async () => {
    const env = checkoutEnv();
    await seedLicence(env, "family@example.com", "core");
    const response = await handleFamilyAnnualCheckout(post("TX"), env, createSlidingWindowLimiter());
    expect(response.status).toBe(409);
    expect(await response.json()).toEqual({ error: "introductory_already_used" });
    expect(stripe.taxCalculations).toEqual([]);
    expect(stripe.customers).toEqual([]);
    expect(stripe.sessions).toEqual([]);
  });

  it("a trial licence does not use up the first year", async () => {
    const env = checkoutEnv();
    await seedLicence(env, "family@example.com", "trial");
    expect((await handleFamilyAnnualCheckout(post("TX"), env, createSlidingWindowLimiter())).status).toBe(200);
  });

  it("refuses when a Stripe customer with this email has any subscription, in any status", async () => {
    stripe.existingCustomers = [{ id: "cus_prior", email: "family@example.com" }];
    stripe.put(fakeSubscription({ id: "sub_prior", customerId: "cus_prior", status: "canceled" }));
    const response = await handleFamilyAnnualCheckout(post("TX"), checkoutEnv(), createSlidingWindowLimiter());
    expect(response.status).toBe(409);
    expect(await response.json()).toEqual({ error: "introductory_already_used" });
    expect(stripe.sessions).toEqual([]);
  });

  it("a Stripe customer with no subscriptions does not use it up", async () => {
    stripe.existingCustomers = [{ id: "cus_abandoned", email: "family@example.com" }];
    expect((await handleFamilyAnnualCheckout(post("TX"), checkoutEnv(), createSlidingWindowLimiter())).status).toBe(200);
  });

  it("the email is lowercased before the reuse check and the Stripe customer", async () => {
    stripe.existingCustomers = [{ id: "cus_prior2", email: "family@example.com" }];
    stripe.put(fakeSubscription({ id: "sub_prior2", customerId: "cus_prior2" }));
    const req = new Request("https://license.example.com/checkout/family-annual", {
      method: "POST",
      headers: { cookie: "__Host-bede=fixture" },
      body: new URLSearchParams({ email: "Family@Example.COM", line1: "1 Sample Street", city: "Sample City", state: "TX", postal_code: "78701" }),
    });
    expect(await (await handleFamilyAnnualCheckout(req, checkoutEnv(), createSlidingWindowLimiter())).json()).toEqual({ error: "introductory_already_used" });
    stripe.existingCustomers = [];
    const ok = new Request("https://license.example.com/checkout/family-annual", {
      method: "POST",
      headers: { cookie: "__Host-bede=fixture" },
      body: new URLSearchParams({ email: "New@Example.COM", line1: "1 Sample Street", city: "Sample City", state: "TX", postal_code: "78701" }),
    });
    expect((await handleFamilyAnnualCheckout(ok, checkoutEnv(), createSlidingWindowLimiter())).status).toBe(200);
    expect(stripe.customers[0]).toMatchObject({ email: "new@example.com" });
  });

  it("the customer is created only after the tax decision passes", async () => {
    stripe.taxAnswer = (p) => fakeCalculation({ amount: p.line_items[0]!.amount, tax: 0, state: "NY", reasons: ["not_collecting"] });
    await handleFamilyAnnualCheckout(post("NY"), checkoutEnv(), createSlidingWindowLimiter());
    expect(stripe.calls).toContain("tax.calculations.create NY");
    expect(stripe.customers).toEqual([]);
  });
});

describe("the restriction test seam", () => {
  it("is called nowhere in src but where it is defined", () => {
    const SRC = join(import.meta.dirname, "..", "src");
    const files = (dir: string): string[] =>
      readdirSync(dir).flatMap((n) => (statSync(join(dir, n)).isDirectory() ? files(join(dir, n)) : n.endsWith(".ts") ? [join(dir, n)] : []));
    for (const path of files(SRC)) {
      const uses = (readFileSync(path, "utf8").match(/assumeOfferRestrictionsEnforcedForTests/g) ?? []).length;
      expect(uses, path).toBe(path.endsWith("pricing.ts") ? 1 : 0);
    }
  });
});

describe("unresolved tax at family checkout", () => {
  // Hold the provider answer constant across all jurisdictions. The rotating
  // scenario matrix above only exercises this branch for a subset of states.
  it.each(US_JURISDICTIONS)("refuses %s before creating a customer or a session", async (state) => {
    stripe.taxAnswer = ({ line_items }) =>
      fakeCalculation({ amount: line_items[0]!.amount, tax: 0, state, reasons: ["not_collecting"] });
    const env = checkoutEnv({ TAX_COLLECTION_REQUIRED_STATES: "", TAX_NO_OBLIGATION_STATES: "" });
    const response = await handleFamilyAnnualCheckout(post(state), env, createSlidingWindowLimiter());

    expect(response.status).toBe(409);
    expect(await response.json()).toEqual({ error: "obligation_unresolved" });
    expect(stripe.taxCalculations).toHaveLength(1);
    expect(stripe.customers).toHaveLength(0);
    expect(stripe.sessions).toHaveLength(0);
    expect((await ledger(env))[0]).toMatchObject({ action: "checkout_tax_decided", outcome: "refused" });
    expect(sendSpy).not.toHaveBeenCalled();
  });
});

describe("verified founding orders", () => {
  async function elapsedOrder() {
    const env = checkoutEnv();
    const run = () => handleFamilyAnnualCheckout(post("TX"), env, createSlidingWindowLimiter());
    expect((await run()).status).toBe(200);
    await env.DB.prepare("update membership_orders set expires=unixepoch()-1").run();
    const order = await env.DB.prepare("select customer,session,operation from membership_orders")
      .first<{ customer: string; session: string; operation: string }>();
    const expired = { id: order!.session, customer: order!.customer, metadata: { bede_operation: order!.operation },
      mode: "subscription", livemode: false, status: "expired", payment_status: "unpaid", subscription: null };
    return { env, run, expired };
  }

  it.each([
    { status: "complete", payment_status: "paid" }, { status: "complete" }, { status: "open" },
    { subscription: "sub_pending" }, { customer: "other" }, { metadata: {} }, { id: "other" },
    { mode: "payment" }, { livemode: true }, { payment_status: "paid" }, null,
  ])("blocks a second purchase after local expiry with readback %j", async override => {
    const { run, expired } = await elapsedOrder();
    stripe.checkoutReadback = override && { ...expired, ...override };
    expect((await run()).status).toBe(override ? 409 : 503);
    expect(stripe.sessions).toHaveLength(1);
    expect(stripe.customers).toHaveLength(1);
  });

  it("releases an expired unpaid checkout only once under concurrent retries", async () => {
    const { env, run, expired } = await elapsedOrder();
    stripe.checkoutReadback = expired;
    expect((await Promise.all([run(), run()])).map(r => r.status).sort()).toEqual([200, 409]);
    expect(await env.DB.prepare("select count(*) as n from reserved_membership_orders").first()).toEqual({ n: 1 });
    expect(await env.DB.prepare("select count(*) as n from membership_orders").first()).toEqual({ n: 2 });
  });

  it("allows only one pending session across two requests for the same household", async () => {
    const env = checkoutEnv();
    const run = () => handleFamilyAnnualCheckout(post("TX"), env, createSlidingWindowLimiter());
    const responses = await Promise.all([run(), run()]);
    expect(responses.map(r => r.status).sort()).toEqual([200, 409]);
    expect(stripe.calls.filter(c => c.startsWith("checkout.sessions.expire"))).toHaveLength(1);
    expect(await env.DB.prepare("select count(*) as n from membership_orders").first()).toEqual({ n: 1 });
  });

  it("requests independent review before selling a second founding offer at a shared address", async () => {
    let independentReview = false;
    const env = checkoutEnv({ HOUSEHOLDS: { resolve: async () => ({
      household: "second", adultVerified: true, activated: true, canPurchase: true,
      residenceToken: "same-residence", independentReview,
    }) } });
    await env.DB.prepare("insert into membership_trials values ('first','trial-id','same-residence')").run();
    const run = () => handleFamilyAnnualCheckout(post("TX"), env, createSlidingWindowLimiter());
    expect(await (await run()).json()).toEqual({ error: "household_review" });
    expect(stripe.sessions).toHaveLength(0);
    independentReview = true;
    expect((await run()).status).toBe(200);
  });
});
