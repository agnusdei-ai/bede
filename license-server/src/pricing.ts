/**
 * Every Bede price, read from one file: src/pricing.json.
 *
 * The storefront prints these figures, checkout finds the Stripe price by the
 * plan's lookup key, the licence a subscription earns comes from the plan
 * named in the subscription's `bede_plan` metadata, and /v1/health compares
 * each open checkout's live Stripe price with the amount, currency and
 * cadence written here. Change a price in pricing.json and every one of those
 * follows; the tests compare the file with docs/marketing/membership-pricing.html.
 */

import data from "./pricing.json";
import type { Env } from "./types";

export type BillingCadence = "annual" | "monthly";
/** How a plan is billed: a recurring cadence, or once (a school's paid evaluation). */
export type PlanCadence = BillingCadence | "one_time";
export type PlanAudience = "family" | "coop" | "school";

export interface Plan {
  /** Written into a subscription's `metadata.bede_plan` at checkout. */
  readonly id: string;
  readonly label: string;
  readonly audience: PlanAudience;
  readonly cadence: PlanCadence;
  /** In the currency's minor units (cents). */
  readonly amount_cents: number;
  readonly currency: string;
  readonly unit: "household" | "family" | "location" | "learner" | "evaluation";
  /** The household cap signed into the licence; null for plans that issue no
   * family licence. */
  readonly children: number | null;
  /** The Stripe price lookup key; null for plans sold by inquiry. */
  readonly lookup_key: string | null;
  /** Whether the storefront can ever sell this plan by checkout. */
  readonly checkout: boolean;
  /** A starting price ("from $149"), not a fixed one. */
  readonly price_is_from?: boolean;
  /** The smallest number of units sold (a co-op's ten families). */
  readonly minimum_units?: number;
  /** A minimum term in months. */
  readonly commitment_months?: number;
  /** A campus plan's learners: unlimited at its one signed location. */
  readonly learner_scope?: "unlimited_at_location";
  /** Whether hardware is in the price (never, for a campus). */
  readonly hardware_included?: boolean;
  /** When a promotional plan can be signed. */
  readonly enrollment_window?: string;
  /** Where the figure was decided. */
  readonly source?: string;
}

export const PLANS: readonly Plan[] = Object.freeze((data as { plans: Plan[] }).plans.map((p) => Object.freeze({ ...p })));

/** The metadata key checkout writes the plan id under. */
export const PLAN_METADATA_KEY = "bede_plan";

/** What a core license carries besides its price: pricing.json's
 * `license_terms`. Checked once, when the Worker loads, so a missing or
 * malformed term stops the Worker instead of signing a key with it. */
export interface LicenseTerms {
  readonly trial: { readonly days: number; readonly children: number };
  readonly family: {
    readonly max_activations: number;
    readonly annual_term_days: number;
    readonly signed_expiry_years: number;
  };
  /** What a school campus license carries instead of a household cap. */
  readonly campus: {
    readonly signed_tier: "campus_location";
    readonly learner_scope: "unlimited_at_location";
    readonly locations_per_license: number;
    readonly commitment_months: number;
    readonly hardware_included: false;
  };
}

export function readLicenseTerms(raw: unknown): LicenseTerms {
  const section = (raw as { license_terms?: unknown } | null)?.license_terms;
  const whole = (group: string, name: string): number => {
    const value = (section as Record<string, Record<string, unknown> | undefined> | undefined)?.[group]?.[name];
    if (typeof value !== "number" || !Number.isInteger(value) || value < 1) {
      throw new Error(`pricing.json license_terms.${group}.${name} must be a positive whole number`);
    }
    return value;
  };
  const campus = (section as Record<string, Record<string, unknown> | undefined> | undefined)?.campus;
  if (campus?.signed_tier !== "campus_location" || campus.learner_scope !== "unlimited_at_location" || campus.hardware_included !== false) {
    throw new Error("pricing.json license_terms.campus must name the campus_location tier, unlimited_at_location learners and no hardware");
  }
  return Object.freeze({
    campus: Object.freeze({
      signed_tier: "campus_location" as const,
      learner_scope: "unlimited_at_location" as const,
      locations_per_license: whole("campus", "locations_per_license"),
      commitment_months: whole("campus", "commitment_months"),
      hardware_included: false as const,
    }),
    trial: Object.freeze({ days: whole("trial", "days"), children: whole("trial", "children") }),
    family: Object.freeze({
      max_activations: whole("family", "max_activations"),
      annual_term_days: whole("family", "annual_term_days"),
      signed_expiry_years: whole("family", "signed_expiry_years"),
    }),
  });
}

export const LICENSE_TERMS: LicenseTerms = readLicenseTerms(data);

/** How many installs may bind one family license. */
export const FAMILY_MAX_ACTIVATIONS = LICENSE_TERMS.family.max_activations;

const NUMBER_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"] as const;

/** A count as page copy writes it: "six" up to ten, digits above. */
export function countWord(n: number): string {
  return Number.isInteger(n) && n >= 0 && n < NUMBER_WORDS.length ? NUMBER_WORDS[n]! : String(n);
}

export function planById(id: string | null | undefined): Plan | null {
  if (typeof id !== "string" || id.length === 0) return null;
  return PLANS.find((p) => p.id === id) ?? null;
}

export function planByLookupKey(key: string | null | undefined): Plan | null {
  if (typeof key !== "string" || key.length === 0) return null;
  return PLANS.find((p) => p.lookup_key === key) ?? null;
}

/** The family plan for a cadence. */
export function familyPlan(cadence: BillingCadence): Plan {
  const plan = PLANS.find((p) => p.audience === "family" && p.cadence === cadence);
  if (!plan) throw new Error(`pricing.json has no family ${cadence} plan`);
  return plan;
}

/** The plans whose subscriptions earn a family licence. */
export function licensablePlans(): Plan[] {
  return PLANS.filter((p) => p.audience === "family" && p.children !== null);
}

/** "$1,999", "$199", "$3,500", "$25". Cents are shown only when there are any. */
export function dollars(cents: number): string {
  const whole = cents % 100 === 0;
  return `$${(cents / 100).toLocaleString("en-US", {
    minimumFractionDigits: whole ? 0 : 2,
    maximumFractionDigits: whole ? 0 : 2,
  })}`;
}

/** What a year costs on the monthly plan, less the annual price. */
export function annualSavingCents(): number {
  return familyPlan("monthly").amount_cents * 12 - familyPlan("annual").amount_cents;
}

/** The lookup keys this deployment opens for checkout: STRIPE_CHECKOUT_LOOKUP_KEYS
 * (comma separated, a `vars` entry per environment), kept only where the plan
 * exists and allows checkout. Empty means no checkout, which is production's
 * setting until it sells. */
export function openCheckoutPlans(env: Pick<Env, "STRIPE_CHECKOUT_LOOKUP_KEYS">): Plan[] {
  const wanted = (env.STRIPE_CHECKOUT_LOOKUP_KEYS ?? "")
    .split(",")
    .map((k) => k.trim())
    .filter((k) => k.length > 0);
  const open: Plan[] = [];
  for (const key of wanted) {
    const plan = planByLookupKey(key);
    if (plan === null || !plan.checkout) {
      console.error(`STRIPE_CHECKOUT_LOOKUP_KEYS names ${key}, which pricing.json does not sell by checkout; ignored`);
      continue;
    }
    if (!open.includes(plan)) open.push(plan);
  }
  return open;
}

/** Stripe's recurring interval for a cadence; null for a one-time plan. */
export function stripeInterval(cadence: PlanCadence): "year" | "month" | null {
  if (cadence === "one_time") return null;
  return cadence === "annual" ? "year" : "month";
}
