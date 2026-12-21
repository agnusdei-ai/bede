/**
 * Every price lives in src/pricing.json. These tests hold that file to the
 * pricing decisions (docs/DECISIONS.md entry 67, docs/SELLING_BEDE.md) and
 * to the pricing reference, and hold the code that shows or sells a price to
 * that file: none of it may carry a dollar figure of its own.
 */

import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { LICENSE_TERMS, PLANS, annualSavingCents, dollars, familyPlan, licensablePlans, openCheckoutPlans, planById, readLicenseTerms } from "../src/pricing";
import { entitlementForPlanId } from "../src/license/entitlements";

const ROOT = join(import.meta.dirname, "..", "..");
const SRC = join(import.meta.dirname, "..", "src");
const REFERENCE = readFileSync(join(ROOT, "docs", "marketing", "membership-pricing.html"), "utf8");
const SELLING = readFileSync(join(ROOT, "docs", "SELLING_BEDE.md"), "utf8");
const VALOR = readFileSync(join(ROOT, "docs", "VALOR_PRICING.md"), "utf8");
const CAMPUS = readFileSync(join(ROOT, "docs", "CAMPUS_LOCATION_PRICING.md"), "utf8");

describe("src/pricing.json", () => {
  it("Family is $199 a month and $1,999 a year, so paying yearly saves $389 (entry 67)", () => {
    expect(familyPlan("monthly")).toMatchObject({ amount_cents: 19_900, currency: "usd", children: 6, lookup_key: "bede_family_monthly" });
    expect(familyPlan("annual")).toMatchObject({ amount_cents: 199_900, currency: "usd", children: 6, lookup_key: "bede_family_annual" });
    expect(dollars(annualSavingCents())).toBe("$389");
  });

  it("agrees with the pricing reference's figures", () => {
    const text = REFERENCE.replace(/<[^>]+>/g, "");
    expect(text).toContain(`${dollars(familyPlan("monthly").amount_cents)}/month`);
    expect(text).toContain(`${dollars(familyPlan("annual").amount_cents)}/year`);
    expect(text).toContain(`save ${dollars(annualSavingCents())}`);
  });

  it("School is $3,500 per location per month and $25 per learner per month, by inquiry only", () => {
    const school = PLANS.filter((p) => p.audience === "school");
    expect(school.map((p) => [p.id, p.amount_cents, p.unit, p.cadence, p.checkout, p.lookup_key])).toEqual([
      ["school_location", 350_000, "location", "monthly", false, null],
      ["school_location_founding", 260_000, "location", "monthly", false, null],
      ["school_learner", 2_500, "learner", "monthly", false, null],
      ["school_evaluation", 95_000, "evaluation", "one_time", false, null],
    ]);
    expect(SELLING).toContain("$3,500 per physical school location\nper month");
    expect(SELLING).toContain("$25/learner/month");
  });

  it("a campus is priced per physical location, not per household (CAMPUS_LOCATION_PRICING.md, VALOR_PRICING.md)", () => {
    for (const id of ["school_location", "school_location_founding"]) {
      expect(planById(id), id).toMatchObject({
        audience: "school",
        unit: "location",
        children: null,
        learner_scope: "unlimited_at_location",
        commitment_months: 12,
        hardware_included: false,
      });
    }
    expect(planById("school_learner")).toMatchObject({ unit: "learner", minimum_units: 25, commitment_months: 12 });
    expect(CAMPUS).toContain("$3,500 USD per month per\nphysical school location");
    expect(VALOR).toContain("**$2,600 per physical campus per month**");
    expect(VALOR).toContain("25-seat minimum");
    expect(VALOR).toContain("**$950 total**");
    expect(LICENSE_TERMS.campus).toEqual({
      signed_tier: "campus_location",
      learner_scope: "unlimited_at_location",
      locations_per_license: 1,
      commitment_months: 12,
      hardware_included: false,
    });
  });

  it("the co-op offer is from $149 per family per month, ten families minimum", () => {
    expect(planById("coop_family")).toMatchObject({ audience: "coop", unit: "family", amount_cents: 14_900, price_is_from: true, minimum_units: 10, checkout: false });
    expect(REFERENCE.replace(/<[^>]+>/g, "")).toContain(`from ${dollars(14_900)}/family/month`);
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
      expect(code, path).not.toMatch(/\b(19_?900|199_?900|214_?900|350_?000)\b/);
    }
  });
});

describe("license_terms", () => {
  it("holds the terms a key is signed with", () => {
    expect(LICENSE_TERMS.trial).toEqual({ days: 30, children: 6 });
    expect(LICENSE_TERMS.family).toEqual({ max_activations: 2, annual_term_days: 365, signed_expiry_years: 5 });
    expect(LICENSE_TERMS.trial.children).toBe(familyPlan("annual").children);
  });

  it("refuses a missing or malformed term rather than signing with it", () => {
    const good = JSON.parse(readFileSync(join(SRC, "pricing.json"), "utf8"));
    expect(readLicenseTerms(good)).toEqual(LICENSE_TERMS);
    for (const [group, name, bad] of [
      ["trial", "days", 0],
      ["trial", "children", 6.5],
      ["family", "max_activations", "2"],
      ["family", "annual_term_days", undefined],
    ] as const) {
      const copy = structuredClone(good);
      copy.license_terms[group][name] = bad;
      expect(() => readLicenseTerms(copy), `${group}.${name}`).toThrow(`license_terms.${group}.${name}`);
    }
    expect(() => readLicenseTerms({})).toThrow("license_terms.campus");
    const household = structuredClone(good);
    household.license_terms.campus.learner_scope = "household";
    expect(() => readLicenseTerms(household)).toThrow("license_terms.campus");
  });
});
