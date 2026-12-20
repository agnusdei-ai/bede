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
}

export const PLANS: readonly Plan[] = Object.freeze((data as { plans: Plan[] }).plans.map((p) => Object.freeze({ ...p })));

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

/** Stripe's recurring interval for a cadence. */
export function stripeInterval(cadence: BillingCadence): "year" | "month" {
  return cadence === "annual" ? "year" : "month";
}
