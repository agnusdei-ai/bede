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
export type PlanAudience = "family" | "school";

export interface Plan {
  /** Written into a subscription's `metadata.bede_plan` at checkout. */
  readonly id: string;
  readonly label: string;
  readonly audience: PlanAudience;
  readonly cadence: BillingCadence;
  /** In the currency's minor units (cents). */
  readonly amount_cents: number;
  readonly currency: string;
  readonly unit: "household" | "location" | "learner";
  /** The household cap signed into the licence; null for plans that issue no
   * family licence. */
  readonly children: number | null;
  /** The Stripe price lookup key; null for plans sold by inquiry. */
  readonly lookup_key: string | null;
  /** Whether the storefront can ever sell this plan by checkout. */
  readonly checkout: boolean;
  /** What the first year costs, when it differs from amount_cents (the
   * regular price the Stripe price carries). Family annual only. */
  readonly first_year_cents?: number;
  /** The Stripe coupon (by id) that takes the first year from amount_cents
   * down to first_year_cents, once. */
  readonly introductory_coupon_id?: string;
  /** The optional deposit. Its purchase path stays closed (see
   * DEPOSIT_PURCHASE_OPEN). */
  readonly deposit?: Deposit;
  /** Approved restrictions on the introductory offer (entry 69). Recorded,
   * not enforced: how they are counted and enforced, and the deadline's
   * time zone, are open. */
  readonly offer_restrictions?: OfferRestrictions;
}

export interface OfferRestrictions {
  readonly first_qualifying_families: number;
  /** A successful deposit before this date (time zone open). */
  readonly deposit_before: string;
  readonly onboarding_begins: string;
  readonly approved: boolean;
  readonly enforced: boolean;
  /** Who has already had the first year (trials, complimentary licences) is
   * not decided; false keeps checkout closed. */
  readonly eligibility_rules_decided: boolean;
  readonly open: readonly string[];
}

export interface Deposit {
  readonly amount_cents: number;
  /** first_year_cents minus amount_cents, checked when the file loads. */
  readonly balance_cents: number;
  readonly currency: string;
  /** A one-time Stripe price, before tax. */
  readonly lookup_key: string;
  /** Recorded owner decision, in words. Not a schedule: nothing charges on it. */
  readonly balance_due: string;
}

/** The first-year price, the regular price, the deposit and the balance must
 * agree. Throws at load, so a file that disagrees cannot be deployed. */
export function checkPriceList(plans: readonly Plan[]): void {
  for (const plan of plans) {
    for (const [name, value] of [["amount_cents", plan.amount_cents], ["first_year_cents", plan.first_year_cents], ["deposit", plan.deposit?.amount_cents], ["balance", plan.deposit?.balance_cents]] as const) {
      if (value !== undefined && !(Number.isInteger(value) && value > 0)) throw new Error(`pricing.json: ${plan.id} ${name} must be whole positive cents`);
    }
    const firstYear = plan.first_year_cents;
    if (firstYear !== undefined) {
      if (firstYear > plan.amount_cents) throw new Error(`pricing.json: ${plan.id} first year costs more than the regular price`);
      if (firstYear < plan.amount_cents && !plan.introductory_coupon_id) throw new Error(`pricing.json: ${plan.id} has a first-year price but no introductory coupon`);
    }
    if (plan.deposit) {
      if (firstYear === undefined) throw new Error(`pricing.json: ${plan.id} has a deposit but no first-year price`);
      if (plan.deposit.amount_cents + plan.deposit.balance_cents !== firstYear) {
        throw new Error(`pricing.json: ${plan.id} deposit plus balance must equal the first-year price`);
      }
      if (plan.deposit.currency !== plan.currency) throw new Error(`pricing.json: ${plan.id} deposit currency differs`);
    }
  }
}

export const PLANS: readonly Plan[] = Object.freeze((data as { plans: Plan[] }).plans.map((p) => Object.freeze({ ...p })));
checkPriceList(PLANS);

/** The deposit purchase path is closed. How the balance is requested or
 * charged, how the deposit and its tax are credited, and refund and
 * rescheduling are not decided (docs/LICENSE_SERVER_SETUP.md, "Deposit").
 * The balance's due date is recorded, and it is never a permission to charge
 * a saved payment method: nothing here charges off-session or on a schedule.
 * Opening the path is a code change made after those decisions. */
export const DEPOSIT_PURCHASE_OPEN = false;

/** Approved offer restrictions that the code does not enforce yet. While a
 * plan has any, checkout refuses it and /v1/health fails: an approved limit
 * nothing enforces would sell past it. */
export function unenforcedRestrictions(plan: Plan): string[] {
  if (restrictionsAssumedEnforced) return [];
  const r = plan.offer_restrictions;
  if (!r) return [];
  return [
    ...(r.approved && !r.enforced ? ["first_qualifying_families", "deposit_before"] : []),
    ...(r.eligibility_rules_decided ? [] : ["first_year_eligibility"]),
  ];
}

let restrictionsAssumedEnforced = false;
/** Test seam: lets tests exercise the purchase flow as if enforcement
 * existed. Never called outside tests. */
export function assumeOfferRestrictionsEnforcedForTests(value: boolean): void {
  restrictionsAssumedEnforced = value;
}

/** What the first year costs: first_year_cents where set, else amount_cents. */
export function firstYearCents(plan: Plan): number {
  return plan.first_year_cents ?? plan.amount_cents;
}

/** The introductory coupon's amount off: regular minus first year. */
export function introductoryDiscountCents(plan: Plan): number {
  return plan.amount_cents - firstYearCents(plan);
}

/** The metadata key checkout writes the plan id under. */
export const PLAN_METADATA_KEY = "bede_plan";

/** How many installs may bind one family licence. */
export const FAMILY_MAX_ACTIVATIONS = 2;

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

/** What a year costs on the monthly plan, less the annual plan's FIRST year
 * (entry 69: the regular year at amount_cents is not a saving). */
export function annualSavingCents(): number {
  return familyPlan("monthly").amount_cents * 12 - firstYearCents(familyPlan("annual"));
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

/** Stripe's recurring interval for a cadence. */
export function stripeInterval(cadence: BillingCadence): "year" | "month" {
  return cadence === "annual" ? "year" : "month";
}
