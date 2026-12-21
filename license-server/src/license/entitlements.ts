/**
 * What a licence carries, derived from the plan a subscription names.
 *
 * The plan comes from the subscription's `metadata.bede_plan`, which checkout
 * writes, never from a Stripe price id. A family who bought on an older price
 * still names the same plan and is still issued. A plan pricing.json does not
 * list, or one that issues no family licence, maps to nothing.
 */

import { FAMILY_MAX_ACTIVATIONS, LICENSE_TERMS, planById, type BillingCadence, type Plan } from "../pricing";

export type { BillingCadence };

export interface EntitlementConfig {
  readonly planId: string;
  readonly cadence: BillingCadence;
  /** Signed tier emitted into the licence payload. */
  readonly tier: "core";
  /** Household seat cap signed into the licence. */
  readonly seats: number;
  /** How many installs may bind this licence. */
  readonly maxActivations: number;
  /** Plan name for the delivery email. */
  readonly planName: string;
}

export function entitlementForPlan(plan: Plan | null): EntitlementConfig | null {
  if (plan === null || plan.audience !== "family" || plan.children === null || plan.cadence === "one_time") return null;
  return {
    planId: plan.id,
    cadence: plan.cadence,
    tier: "core",
    seats: plan.children,
    maxActivations: FAMILY_MAX_ACTIVATIONS,
    planName: `Bede ${plan.cadence === "annual" ? "Annual" : "Monthly"} ${plan.label}`,
  };
}

export function entitlementForPlanId(planId: string | null | undefined): EntitlementConfig | null {
  return entitlementForPlan(planById(planId));
}

/** The annual Family entitlement, used for a complimentary licence. */
export function annualFamilyEntitlement(): EntitlementConfig {
  const found = entitlementForPlanId("family_annual");
  if (!found) throw new Error("pricing.json has no family_annual plan");
  return found;
}

/** Days in the annual term, for a complimentary license's valid_until:
 * pricing.json's `license_terms.family.annual_term_days`. */
export const ANNUAL_TERM_DAYS = LICENSE_TERMS.family.annual_term_days;
