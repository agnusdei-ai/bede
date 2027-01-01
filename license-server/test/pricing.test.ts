/**
 * Every price lives in src/pricing.json. These tests hold that file to the
 * pricing decisions (docs/DECISIONS.md entry 67, docs/SELLING_BEDE.md) and
 * to the pricing reference, and hold the code that shows or sells a price to
 * that file: none of it may carry a dollar figure of its own.
 */

import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  DEPOSIT_PURCHASE_OPEN,
  PLANS,
  checkPriceList,
  dollars,
  FAMILY_PRICING,
  foundingPlan,
  licensablePlans,
  openCheckoutPlans,
  planById,
  standardPlan,
  unenforcedRestrictions,
} from "../src/pricing";
import { entitlementForPlanId } from "../src/license/entitlements";

const ROOT = join(import.meta.dirname, "..", "..");
const SRC = join(import.meta.dirname, "..", "src");
const REFERENCE = readFileSync(join(ROOT, "docs", "marketing", "membership-pricing.html"), "utf8");
const SELLING = readFileSync(join(ROOT, "docs", "SELLING_BEDE.md"), "utf8");

describe("src/pricing.json", () => {
  it("yearly Family amounts follow $449 a month less 10% (entry 79); checkout sells no monthly plan yet", () => {
    expect(foundingPlan()).toMatchObject({
      id: "family_founding_annual",
      amount_cents: 484_920,
      cadence: "annual",
      currency: "usd",
      children: 6,
      lookup_key: "bede_family_founding_annual",
      founding: true,
    });
    expect(standardPlan()).toMatchObject({
      id: "family_annual",
      amount_cents: 484_920,
      cadence: "annual",
      currency: "usd",
      children: 6,
      lookup_key: "bede_family_annual",
      founding: false,
    });
    const family = PLANS.filter((p) => p.audience === "family");
    expect(family.map((p) => p.id)).toEqual(["family_founding_annual", "family_annual"]);
    expect(family.every((p) => p.cadence === "annual")).toBe(true);
    expect(planById("family_monthly")).toBeNull();
    // The founding price is a price of its own, never a coupon.
    const raw = readFileSync(join(SRC, "pricing.json"), "utf8");
    expect(raw).not.toMatch(/first_year_cents|introductory_coupon_id|bede_family_first_year|bede_family_monthly/);
  });

  it("the deposit sits on the founding plan, is $999, and the balance is the founding price less the deposit", () => {
    const deposit = foundingPlan().deposit!;
    expect(deposit).toMatchObject({ amount_cents: 99_900, balance_cents: 385_020, currency: "usd", lookup_key: "bede_family_deposit" });
    expect(deposit.amount_cents + deposit.balance_cents).toBe(foundingPlan().amount_cents);
    expect(deposit.balance_due).toBe("seven days before the confirmed onboarding date");
    expect(standardPlan().deposit).toBeUndefined();
    expect(DEPOSIT_PURCHASE_OPEN).toBe(false);
  });

  it("records the approved first-100 limit and the deposit deadline as approved and not yet enforced", () => {
    expect(foundingPlan().offer_restrictions).toMatchObject({
      first_qualifying_families: 100,
      deposit_before: "2027-01-15",
      onboarding_begins: "2027-01-22",
      approved: true,
      enforced: false,
      eligibility_rules_decided: false,
    });
  });

  it("refuses the founding plan while its restrictions are unenforced, and holds the standard plan to none (decision 74)", () => {
    const codes = ["first_qualifying_families", "deposit_before", "founding_eligibility"];
    expect(unenforcedRestrictions(foundingPlan())).toEqual(codes);
    expect(unenforcedRestrictions(standardPlan())).toEqual([]);
    expect(standardPlan().offer_restrictions ?? null).toBeNull();
  });

  it("refuses at load a price list whose deposit and balance do not add up to the founding price", () => {
    const founding = foundingPlan();
    const standard = standardPlan();
    expect(() => checkPriceList([founding, standard])).not.toThrow();
    expect(() => checkPriceList([{ ...founding, deposit: { ...founding.deposit!, balance_cents: 385_120 } }, standard])).toThrow(/deposit plus balance/);
    expect(() => checkPriceList([{ ...founding, deposit: { ...founding.deposit!, amount_cents: 99_800 } }, standard])).toThrow(/deposit plus balance/);
    expect(() => checkPriceList([{ ...founding, amount_cents: 259_900 }, standard])).toThrow(/deposit plus balance/);
    expect(() => checkPriceList([{ ...founding, deposit: { ...founding.deposit!, amount_cents: 99_900.5 } }, standard])).toThrow(/whole positive cents/);
    expect(() => checkPriceList([founding, { ...standard, deposit: founding.deposit }])).toThrow(/not the founding plan/);
    expect(() => checkPriceList([founding, { ...standard, cadence: "monthly" }])).toThrow(/every Family plan is yearly/);
    expect(() => checkPriceList([founding, { ...standard, founding: true }])).toThrow(/exactly one Family plan is the founding price/);
    expect(() => checkPriceList([founding])).toThrow(/exactly one Family plan is the standard price/);
  });

  it("agrees with the pricing reference's figures (entry 79)", () => {
    const text = REFERENCE.replace(/<[^>]+>/g, "").replace(/\s+/g, " ");
    expect(text).toContain(`${dollars(FAMILY_PRICING.monthly_cents)} a month.`);
    expect(text).toContain(`Pay a year in advance and save ${FAMILY_PRICING.annual_prepay_discount_percent}%: ${dollars(standardPlan().amount_cents)} a year.`);
    expect(text).toContain(`on an annual contract: ${dollars(foundingPlan().amount_cents)} a year, kept while you renew.`);
    expect(text).not.toMatch(/\$1,999|\$2,599|\$199\/month|per child, per month/i);
  });


  it("School is $3,500 per location per month and $25 per learner per month, by inquiry only", () => {
    const school = PLANS.filter((p) => p.audience === "school");
    expect(school.map((p) => [p.id, p.amount_cents, p.unit, p.cadence, p.checkout, p.lookup_key])).toEqual([
      ["school_location", 350_000, "location", "monthly", false, null],
      ["school_learner", 2_500, "learner", "monthly", false, null],
    ]);
    expect(SELLING).toContain("$3,500 per physical school location\nper month");
    expect(SELLING).toContain("$25/learner/month");
  });

  it("only the two yearly Family plans can ever be sold by checkout", () => {
    expect(PLANS.filter((p) => p.checkout).map((p) => p.id)).toEqual(["family_founding_annual", "family_annual"]);
  });

  it("plan ids and lookup keys are unique, and every amount is whole cents", () => {
    expect(new Set(PLANS.map((p) => p.id)).size).toBe(PLANS.length);
    const keys = PLANS.map((p) => p.lookup_key).filter((k) => k !== null);
    expect(new Set(keys).size).toBe(keys.length);
    for (const plan of PLANS) expect(Number.isInteger(plan.amount_cents) && plan.amount_cents > 0, plan.id).toBe(true);
  });
});

describe("what a plan issues", () => {
  it("each family plan issues a core licence for its children; a school plan issues none", () => {
    expect(licensablePlans().map((p) => p.id)).toEqual(["family_founding_annual", "family_annual"]);
    expect(entitlementForPlanId("family_annual")).toMatchObject({ tier: "core", seats: 6, maxActivations: 2, cadence: "annual" });
    expect(entitlementForPlanId("family_founding_annual")).toMatchObject({ tier: "core", seats: 6, maxActivations: 2, cadence: "annual" });
    expect(entitlementForPlanId("family_monthly")).toBeNull();
    expect(entitlementForPlanId("school_location")).toBeNull();
    expect(entitlementForPlanId("nonsense")).toBeNull();
    expect(planById(undefined)).toBeNull();
  });
});

describe("which checkouts a deployment opens", () => {
  it("only lookup keys of plans that allow checkout, and nothing when unset", () => {
    expect(openCheckoutPlans({}).map((p) => p.id)).toEqual([]);
    expect(openCheckoutPlans({ STRIPE_CHECKOUT_LOOKUP_KEYS: "" })).toEqual([]);
    expect(openCheckoutPlans({ STRIPE_CHECKOUT_LOOKUP_KEYS: " bede_family_annual , bede_family_annual" }).map((p) => p.id)).toEqual(["family_annual"]);
    expect(openCheckoutPlans({ STRIPE_CHECKOUT_LOOKUP_KEYS: "bede_family_founding_annual" }).map((p) => p.id)).toEqual(["family_founding_annual"]);
    expect(openCheckoutPlans({ STRIPE_CHECKOUT_LOOKUP_KEYS: "bede_family_monthly,price_123" })).toEqual([]);
  });

  it("production and staging ship with no checkout open", () => {
    const wrangler = readFileSync(join(import.meta.dirname, "..", "wrangler.jsonc"), "utf8");
    const values = [...wrangler.matchAll(/"STRIPE_CHECKOUT_LOOKUP_KEYS":\s*"([^"]*)"/g)].map((m) => m[1]);
    expect(values).toEqual(["", ""]);
    // Only staging identifies the test product. Neither environment declares
    // a tax obligation, opens checkout or enables the deposit path.
    const taxCodes = [...wrangler.matchAll(/"STRIPE_PRODUCT_TAX_CODE":\s*"([^"]*)"/g)].map((m) => m[1]);
    expect(taxCodes).toEqual(["", "txcd_10202001"]);
    for (const name of ["TAX_COLLECTION_REQUIRED_STATES", "TAX_NO_OBLIGATION_STATES", "FAMILY_DEPOSIT_CHECKOUT"]) {
      const set = [...wrangler.matchAll(new RegExp(`"${name}":\\s*"([^"]*)"`, "g"))].map((m) => m[1]);
      expect(set, name).toEqual(["", ""]);
    }
  });
});

describe("no code carries a price of its own", () => {
  function files(dir: string): string[] {
    return readdirSync(dir).flatMap((name) => {
      const path = join(dir, name);
      return statSync(path).isDirectory() ? files(path) : path.endsWith(".ts") ? [path] : [];
    });
  }

  it("no source file states a dollar figure or a cents amount outside src/pricing.json", () => {
    for (const path of files(SRC)) {
      const code = readFileSync(path, "utf8").replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
      expect(code, path).not.toMatch(/\$\d[\d,]*/);
      expect(code, path).not.toMatch(/\b(19_?900|199_?900|214_?900|259_?900|99_?900|350_?000)\b/);
    }
  });
});
