/**
 * Every Bede price, read from one file: src/pricing.json.
 *
 * The storefront prints these figures, checkout finds the Stripe price by the
 * plan's lookup key, the licence a subscription earns comes from the plan
 * named in the subscription's `bede_plan` metadata, and /v1/health compares
 * each open checkout's live Stripe price with the amount, currency and
 * cadence written here. Change a price in pricing.json and every one of those
 * follows; the tests compare the file with docs/marketing/membership-pricing.html.
 *
 * Checkout sells the Family Membership by the year only: entry 79 publishes a
 * monthly price that no plan here sells. The founding price and the standard
 * price are two plans with two Stripe prices; neither uses a coupon (entry 70).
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
  /** True for the founding price: the first 100 qualifying households keep it
   * while they renew continuously (entry 70), through its own recurring
   * Stripe price. False for the price every other household pays. Family
   * plans only. */
  readonly founding?: boolean;
  /** The optional deposit. Its purchase path stays closed (see
   * DEPOSIT_PURCHASE_OPEN). */
  readonly deposit?: Deposit;
  /** Approved restrictions on the founding price (entries 69 and 70).
   * Recorded, not enforced: how places are counted and enforced, and the
   * deadline's exact boundary, are open. */
  readonly offer_restrictions?: OfferRestrictions;
}

export interface OfferRestrictions {
  readonly first_qualifying_families: number;
  /** A successful deposit before this date, Central time (the exact
   * boundary is open: entry 70). */
  readonly deposit_before: string;
  readonly onboarding_begins: string;
  readonly approved: boolean;
  readonly enforced: boolean;
  /** Who qualifies for the founding price (trials, complimentary licences)
   * is not decided; false keeps checkout closed. */
  readonly eligibility_rules_decided: boolean;
  readonly open: readonly string[];
}

export interface Deposit {
  readonly amount_cents: number;
  /** The founding price minus amount_cents, checked when the file loads. */
  readonly balance_cents: number;
  readonly currency: string;
  /** A one-time Stripe price, before tax. */
  readonly lookup_key: string;
  /** Recorded owner decision, in words. Not a schedule: nothing charges on it. */
  readonly balance_due: string;
}

/** Every amount is whole positive cents, a deposit sits only on the founding
 * plan, and the deposit plus the balance is exactly the founding price.
 * Throws at load, so a file that disagrees cannot be deployed. */
export function checkPriceList(plans: readonly Plan[]): void {
  for (const plan of plans) {
    for (const [name, value] of [["amount_cents", plan.amount_cents], ["deposit", plan.deposit?.amount_cents], ["balance", plan.deposit?.balance_cents]] as const) {
      if (value !== undefined && !(Number.isInteger(value) && value > 0)) throw new Error(`pricing.json: ${plan.id} ${name} must be whole positive cents`);
    }
    if (plan.deposit) {
      if (plan.founding !== true) throw new Error(`pricing.json: ${plan.id} has a deposit but is not the founding plan`);
      if (plan.deposit.amount_cents + plan.deposit.balance_cents !== plan.amount_cents) {
        throw new Error(`pricing.json: ${plan.id} deposit plus balance must equal the founding price`);
      }
      if (plan.deposit.currency !== plan.currency) throw new Error(`pricing.json: ${plan.id} deposit currency differs`);
    }
  }
  const family = plans.filter((p) => p.audience === "family");
  if (family.length > 0) {
    if (family.some((p) => p.cadence !== "annual")) throw new Error("pricing.json: every Family plan is yearly (checkout sells no monthly plan, entry 79)");
    if (family.filter((p) => p.founding === true).length !== 1) throw new Error("pricing.json: exactly one Family plan is the founding price");
    if (family.filter((p) => p.founding !== true).length !== 1) throw new Error("pricing.json: exactly one Family plan is the standard price");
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
 * Family plan has any, checkout refuses it and /v1/health fails: an approved
 * limit nothing enforces would sell past it. The founding plan has them; the
 * standard plan has none and is sold on its own (decision 74). */
export function unenforcedRestrictions(plan: Plan): string[] {
  if (restrictionsAssumedEnforced) return [];
  const r = plan.offer_restrictions;
  if (!r) return [];
  return [
    ...(r.approved && !r.enforced ? ["first_qualifying_families", "deposit_before"] : []),
    // The founding-price eligibility gate predates entry 70 and needs an
    // owner-approved redesign (see introductoryAlreadyUsed in
    // routes/storefront.ts); undecided, it keeps checkout shut.
    ...(r.eligibility_rules_decided ? [] : ["founding_eligibility"]),
  ];
}

let restrictionsAssumedEnforced = false;
/** Test seam: lets tests exercise the purchase flow as if enforcement
 * existed. Never called outside tests. */
export function assumeOfferRestrictionsEnforcedForTests(value: boolean): void {
  restrictionsAssumedEnforced = value;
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

/** The founding Family plan, kept while renewing. */
export function foundingPlan(plans: readonly Plan[] = PLANS): Plan {
  const plan = plans.find((p) => p.audience === "family" && p.founding === true);
  if (!plan) throw new Error("pricing.json has no founding Family plan");
  return plan;
}

/** The standard Family plan, the only one checkout can sell today. */
export function standardPlan(plans: readonly Plan[] = PLANS): Plan {
  const plan = plans.find((p) => p.audience === "family" && p.founding !== true);
  if (!plan) throw new Error("pricing.json has no standard Family plan");
  return plan;
}

/** The plans whose subscriptions earn a family licence. */
export function licensablePlans(): Plan[] {
  return PLANS.filter((p) => p.audience === "family" && p.children !== null);
}

/** The published monthly price and the offer terms it goes with. Checkout does
 * not sell the monthly price (docs/DECISIONS.md entry 79). */
export const FAMILY_PRICING = Object.freeze((data as {
  family_pricing: { monthly_cents: number; annual_prepay_discount_percent: number; founding_households: number };
}).family_pricing);

/** "$1,999", "$199", "$3,500", "$25". Cents are shown only when there are any. */
export function dollars(cents: number): string {
  const whole = cents % 100 === 0;
  return `$${(cents / 100).toLocaleString("en-US", {
    minimumFractionDigits: whole ? 0 : 2,
    maximumFractionDigits: whole ? 0 : 2,
  })}`;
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
