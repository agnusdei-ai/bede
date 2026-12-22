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
  annualSavingCents,
  checkPriceList,
  dollars,
  familyPlan,
  firstYearCents,
  introductoryDiscountCents,
  licensablePlans,
  openCheckoutPlans,
  planById,
} from "../src/pricing";
import { entitlementForPlanId } from "../src/license/entitlements";

const ROOT = join(import.meta.dirname, "..", "..");
const SRC = join(import.meta.dirname, "..", "src");
const REFERENCE = readFileSync(join(ROOT, "docs", "marketing", "membership-pricing.html"), "utf8");
const SELLING = readFileSync(join(ROOT, "docs", "SELLING_BEDE.md"), "utf8");

describe("src/pricing.json", () => {
  it("Family is $199 a month; annual is $1,999 the first year, then $2,599 a year, before tax (entry 69)", () => {
    expect(familyPlan("monthly")).toMatchObject({ amount_cents: 19_900, currency: "usd", children: 6, lookup_key: "bede_family_monthly" });
    expect(familyPlan("annual")).toMatchObject({
      amount_cents: 259_900,
      first_year_cents: 199_900,
      introductory_coupon_id: "bede_family_first_year",
      currency: "usd",
      children: 6,
      lookup_key: "bede_family_annual",
    });
    expect(firstYearCents(familyPlan("annual"))).toBe(199_900);
    expect(introductoryDiscountCents(familyPlan("annual"))).toBe(60_000);
    // The saving is the first year's against twelve months; the regular year
    // is not a saving and nothing says it is.
    expect(dollars(annualSavingCents())).toBe("$389");
  });

  it("the deposit is $999 and the balance is the first year less the deposit ($1,000)", () => {
    const deposit = familyPlan("annual").deposit!;
    expect(deposit).toMatchObject({ amount_cents: 99_900, balance_cents: 100_000, currency: "usd", lookup_key: "bede_family_deposit" });
    expect(deposit.amount_cents + deposit.balance_cents).toBe(firstYearCents(familyPlan("annual")));
    expect(deposit.balance_due).toBe("seven days before the confirmed onboarding date");
    expect(DEPOSIT_PURCHASE_OPEN).toBe(false);
  });

  it("records the approved first-100 limit and the deposit deadline as approved and not yet enforced", () => {
    expect(familyPlan("annual").offer_restrictions).toEqual({
      first_qualifying_families: 100,
      deposit_before: "2027-01-15",
      onboarding_begins: "2027-01-22",
      approved: true,
      enforced: false,
      eligibility_rules_decided: false,
      open: [
        "how families are counted and what qualifies a family",
        "how the limit and the deadline are enforced",
        "the time zone of the deadline",
        "whether a free trial uses up the introductory first year (owner recommendation: it should not, if the household otherwise qualifies)",
        "whether a complimentary licence uses up the introductory first year (it must not count automatically; a short evaluation licence and a complimentary full-year membership are different cases)",
      ],
    });
  });

  it("refuses at load a price list whose deposit and balance do not add up to the first year", () => {
    const annual = familyPlan("annual");
    expect(() => checkPriceList([annual])).not.toThrow();
    expect(() => checkPriceList([{ ...annual, deposit: { ...annual.deposit!, balance_cents: 100_100 } }])).toThrow(/deposit plus balance/);
    expect(() => checkPriceList([{ ...annual, deposit: { ...annual.deposit!, amount_cents: 99_800 } }])).toThrow(/deposit plus balance/);
    expect(() => checkPriceList([{ ...annual, first_year_cents: 300_000 }])).toThrow(/first year costs more/);
    expect(() => checkPriceList([{ ...annual, introductory_coupon_id: undefined }])).toThrow(/no introductory coupon/);
    expect(() => checkPriceList([{ ...annual, first_year_cents: undefined }])).toThrow(/no first-year price/);
    expect(() => checkPriceList([{ ...annual, deposit: { ...annual.deposit!, amount_cents: 99_900.5 } }])).toThrow(/whole positive cents/);
  });

  it("agrees with the pricing reference's figures", () => {
    // Entries 69 and 70: the reference states the founding and regular
    // yearly prices, and no monthly Family price or first-year saving.
    // (family_monthly still exists in pricing.json; removing it is a
    // separate licence-server change.)
    const text = REFERENCE.replace(/<[^>]+>/g, "").replace(/\s+/g, " ");
    expect(text).toContain(`Founding families: ${dollars(firstYearCents(familyPlan("annual")))} a year, kept while you renew.`);
    expect(text).toContain(`After the first 100: ${dollars(familyPlan("annual").amount_cents)} a year.`);
    expect(text).not.toContain(`${dollars(familyPlan("monthly").amount_cents)}/month`);
    expect(text).not.toMatch(/save \$/i);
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

  it("only the annual family plan can be sold by checkout", () => {
    expect(PLANS.filter((p) => p.checkout).map((p) => p.id)).toEqual(["family_annual"]);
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
    expect(licensablePlans().map((p) => p.id)).toEqual(["family_monthly", "family_annual"]);
    expect(entitlementForPlanId("family_annual")).toMatchObject({ tier: "core", seats: 6, maxActivations: 2, cadence: "annual" });
    expect(entitlementForPlanId("family_monthly")).toMatchObject({ seats: 6, cadence: "monthly" });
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
    expect(openCheckoutPlans({ STRIPE_CHECKOUT_LOOKUP_KEYS: "bede_family_monthly,price_123" })).toEqual([]);
  });

  it("production and staging ship with no checkout open", () => {
    const wrangler = readFileSync(join(import.meta.dirname, "..", "wrangler.jsonc"), "utf8");
    const values = [...wrangler.matchAll(/"STRIPE_CHECKOUT_LOOKUP_KEYS":\s*"([^"]*)"/g)].map((m) => m[1]);
    expect(values).toEqual(["", ""]);
    // And no tax code, recorded obligation or deposit switch ships set.
    for (const name of ["STRIPE_PRODUCT_TAX_CODE", "TAX_COLLECTION_REQUIRED_STATES", "TAX_NO_OBLIGATION_STATES", "FAMILY_DEPOSIT_CHECKOUT"]) {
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
