/**
 * Tax at checkout (docs/DECISIONS.md entry 69, "Freeze exception: checkout
 * tax"). Every price in src/pricing.json is before tax. Before a family is
 * sent to Stripe, checkout asks Stripe Tax what is owed at the billing
 * address and decides from Stripe's own answer whether the sale may go on.
 *
 * What this module does NOT decide, because it is the owner's to record:
 *
 *   - the product's tax classification. STRIPE_PRODUCT_TAX_CODE stays unset
 *     until the owner records it; while it is unset checkout refuses and
 *     /v1/health says so. There is no default and no fallback code.
 *   - where Bede must collect. TAX_COLLECTION_REQUIRED_STATES and
 *     TAX_NO_OBLIGATION_STATES record the owner's answer per state; a state in
 *     neither list is unresolved, and an unresolved obligation never becomes
 *     "not required".
 *
 * A zero result is never taken as "nothing is owed" on its own. Three cases
 * are told apart, and only the first proceeds:
 *
 *   (a) established zero: Stripe gives a reason that settles it (not subject
 *       to tax, product exempt, zero rated), or Stripe is not collecting in a
 *       state whose obligation the owner has recorded as none;
 *   (b) zero because registration or configuration is missing: Stripe is not
 *       collecting in a state the owner recorded as requiring collection, or
 *       Stripe cannot calculate there at all;
 *   (c) the obligation is unresolved: Stripe is not collecting in a state the
 *       owner has not recorded either way.
 *
 * A zero with no reason, or with a reason this module does not recognise,
 * blocks too. A calculation that fails blocks; nothing here ever charges zero
 * because an answer could not be had.
 */

import type Stripe from "stripe";
import type { Env } from "./types";
import { stripeClient } from "./stripe_client";

/** The 50 states and the District of Columbia, as two-letter codes. */
export const US_JURISDICTIONS = [
  "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "HI", "ID", "IL", "IN", "IA", "KS",
  "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC",
  "ND", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY",
] as const;

export type Jurisdiction = (typeof US_JURISDICTIONS)[number];

export function isJurisdiction(value: string): value is Jurisdiction {
  return (US_JURISDICTIONS as readonly string[]).includes(value);
}

/** A Stripe product tax code: "txcd_" then eight digits. */
const TAX_CODE = /^txcd_\d{8}$/;

export type TaxCodeSetting = "set" | "unset" | "invalid";

export function productTaxCodeSetting(env: Pick<Env, "STRIPE_PRODUCT_TAX_CODE">): TaxCodeSetting {
  const value = (env.STRIPE_PRODUCT_TAX_CODE ?? "").trim();
  if (value.length === 0) return "unset";
  return TAX_CODE.test(value) ? "set" : "invalid";
}

/** The configured tax code, or null while it is unset or malformed. */
export function productTaxCode(env: Pick<Env, "STRIPE_PRODUCT_TAX_CODE">): string | null {
  return productTaxCodeSetting(env) === "set" ? (env.STRIPE_PRODUCT_TAX_CODE ?? "").trim() : null;
}

/** What the owner has recorded about collecting in a state. */
export type Obligation = "required" | "none" | "unresolved";

function stateList(value: string | undefined): Set<string> {
  return new Set((value ?? "").split(",").map((s) => s.trim().toUpperCase()).filter((s) => s.length > 0));
}

/** A state named in both lists is a contradiction, so it counts as unresolved. */
export function obligationFor(
  env: Pick<Env, "TAX_COLLECTION_REQUIRED_STATES" | "TAX_NO_OBLIGATION_STATES">,
  state: string,
): Obligation {
  const required = stateList(env.TAX_COLLECTION_REQUIRED_STATES).has(state);
  const none = stateList(env.TAX_NO_OBLIGATION_STATES).has(state);
  if (required && none) return "unresolved";
  if (required) return "required";
  if (none) return "none";
  return "unresolved";
}

/** How many of the 51 jurisdictions have a recorded obligation, for /v1/health. */
export function obligationCounts(
  env: Pick<Env, "TAX_COLLECTION_REQUIRED_STATES" | "TAX_NO_OBLIGATION_STATES">,
): Record<Obligation, number> {
  const counts: Record<Obligation, number> = { required: 0, none: 0, unresolved: 0 };
  for (const state of US_JURISDICTIONS) counts[obligationFor(env, state)]++;
  return counts;
}

/** A US billing address, as checkout collects it. */
export interface BillingAddress {
  readonly line1: string;
  readonly line2: string | null;
  readonly city: string;
  readonly state: string;
  readonly postal_code: string;
  readonly country: string;
}

/** Reasons that establish a zero on their own. */
const ESTABLISHING_ZERO: ReadonlySet<string> = new Set(["not_subject_to_tax", "product_exempt", "product_exempt_holiday", "zero_rated"]);

/** Reasons that come with tax being charged. */
const TAXED: ReadonlySet<string> = new Set([
  "standard_rated",
  "reduced_rated",
  "proportionally_rated",
  "portion_standard_rated",
  "portion_reduced_rated",
  "portion_product_exempt",
  "taxable_basis_reduced",
]);

export type TaxStatus = "taxed" | "established_zero" | "blocked";

export type BlockReason =
  /** Outside the 50 states and D.C.: nothing is configured there. */
  | "destination_not_configured"
  /** (b) Stripe is not collecting where the owner recorded collection as required. */
  | "registration_missing"
  /** (b) Stripe cannot calculate tax there. */
  | "calculation_not_supported"
  /** (c) Stripe is not collecting, and the owner has recorded nothing for the state. */
  | "obligation_unresolved"
  /** A zero with no reason, or a reason this module does not recognise. */
  | "zero_unexplained"
  | "reason_unrecognised"
  /** The price came back tax-inclusive; prices here are before tax. */
  | "tax_inclusive"
  /** Stripe could not be asked, or did not answer. */
  | "calculation_failed"
  /** Stripe did not say which state it taxed. */
  | "jurisdiction_missing"
  /** Stripe taxed a different state from the billing address given. */
  | "jurisdiction_mismatch";

export interface TaxDecision {
  readonly status: TaxStatus;
  readonly destination: string;
  /** Tax in cents; 0 when blocked. */
  readonly taxCents: number;
  /** The amount before tax plus the tax, in cents. */
  readonly totalCents: number;
  /** Stripe's taxability reasons, in breakdown order. */
  readonly reasons: readonly string[];
  readonly obligation: Obligation;
  readonly blockReason: BlockReason | null;
}

/** The fields of a Stripe tax calculation this module reads. */
export type CalculationAnswer = Pick<Stripe.Tax.Calculation, "amount_total" | "tax_amount_exclusive" | "tax_amount_inclusive" | "tax_breakdown" | "customer_details">;

/** Stripe's answer reduced to what the rules read, so a tax calculation and
 * an invoice (a renewal) are judged by the same rules. */
export interface TaxAnswer {
  readonly taxExclusive: number;
  readonly taxInclusive: number;
  /** The jurisdiction Stripe says it used: the state on each breakdown entry,
   * and the state on the address Stripe taxed. Null where Stripe gave none. */
  readonly breakdown: ReadonlyArray<{ readonly inclusive: boolean; readonly reason: string; readonly state: string | null }>;
  readonly addressState: string | null;
}

export function answerFromCalculation(calc: CalculationAnswer): TaxAnswer {
  return {
    taxExclusive: calc.tax_amount_exclusive,
    taxInclusive: calc.tax_amount_inclusive ?? 0,
    breakdown: (calc.tax_breakdown ?? []).map((entry) => ({
      inclusive: entry.inclusive === true,
      reason: String(entry.taxability_reason ?? ""),
      state: entry.tax_rate_details?.state ?? null,
    })),
    addressState: calc.customer_details?.address?.state ?? null,
  };
}

function blocked(destination: string, obligation: Obligation, blockReason: BlockReason, reasons: readonly string[], amount: number): TaxDecision {
  return { status: "blocked", destination, taxCents: 0, totalCents: amount, reasons, obligation, blockReason };
}

/**
 * Decide from Stripe's answer whether a sale may go on. Pure.
 *
 * The obligation is looked up for the state STRIPE says it taxed (each
 * breakdown entry's state, and the state of the address it taxed), never the
 * state typed into the form: a ZIP code in one state with another state
 * chosen would otherwise be judged under the wrong state's record. A missing
 * or different state blocks.
 */
export function classifyTaxCalculation(
  env: Pick<Env, "TAX_COLLECTION_REQUIRED_STATES" | "TAX_NO_OBLIGATION_STATES">,
  address: Pick<BillingAddress, "state" | "country">,
  amountCents: number,
  answer: TaxAnswer,
): TaxDecision {
  const destination = `${address.country}-${address.state}`;
  const reasons = answer.breakdown.map((entry) => entry.reason);
  if (address.country !== "US" || !isJurisdiction(address.state)) {
    return blocked(destination, "unresolved", "destination_not_configured", reasons, amountCents);
  }
  const breakdownStates = answer.breakdown.map((e) => e.state).filter((s): s is string => typeof s === "string" && s.length > 0);
  if (breakdownStates.length === 0) return blocked(destination, "unresolved", "jurisdiction_missing", reasons, amountCents);
  const reported = new Set([...breakdownStates, ...(answer.addressState ? [answer.addressState] : [])].map((s) => s.toUpperCase()));
  if (reported.size !== 1 || !reported.has(address.state)) {
    const taxed = [...new Set(breakdownStates.map((st) => st.toUpperCase()))].join("+");
    return blocked(`US-${taxed}`, "unresolved", "jurisdiction_mismatch", reasons, amountCents);
  }
  const obligation = obligationFor(env, address.state);
  if (answer.taxInclusive !== 0 || answer.breakdown.some((entry) => entry.inclusive)) {
    return blocked(destination, obligation, "tax_inclusive", reasons, amountCents);
  }
  if (reasons.includes("not_supported")) {
    return blocked(destination, obligation, "calculation_not_supported", reasons, amountCents);
  }
  const tax = answer.taxExclusive;
  if (!Number.isInteger(tax) || tax < 0) return blocked(destination, obligation, "calculation_failed", reasons, amountCents);

  const notCollecting = reasons.includes("not_collecting");
  if (notCollecting) {
    if (obligation === "required") return blocked(destination, obligation, "registration_missing", reasons, amountCents);
    if (obligation === "unresolved") return blocked(destination, obligation, "obligation_unresolved", reasons, amountCents);
  }
  for (const reason of reasons) {
    if (reason === "not_collecting") continue;
    if (!ESTABLISHING_ZERO.has(reason) && !TAXED.has(reason)) {
      return blocked(destination, obligation, "reason_unrecognised", reasons, amountCents);
    }
  }
  if (tax === 0) {
    // A zero needs at least one reason that settles it. "not_collecting" in a
    // state recorded as none settles it; nothing else does by itself.
    const settled = reasons.length > 0 && reasons.every((r) => ESTABLISHING_ZERO.has(r) || (r === "not_collecting" && obligation === "none"));
    if (!settled) return blocked(destination, obligation, "zero_unexplained", reasons, amountCents);
    return { status: "established_zero", destination, taxCents: 0, totalCents: amountCents, reasons, obligation, blockReason: null };
  }
  if (!reasons.some((r) => TAXED.has(r))) return blocked(destination, obligation, "reason_unrecognised", reasons, amountCents);
  return { status: "taxed", destination, taxCents: tax, totalCents: amountCents + tax, reasons, obligation, blockReason: null };
}

/** Ask Stripe Tax what is owed on one line at a billing address. A Stripe
 * error propagates; the caller blocks on it. */
export async function calculateTax(
  env: Env,
  input: { amountCents: number; currency: string; taxCode: string; reference: string; address: BillingAddress },
): Promise<CalculationAnswer> {
  const calc = await stripeClient(env).tax.calculations.create({
    currency: input.currency,
    line_items: [{ amount: input.amountCents, reference: input.reference, tax_code: input.taxCode, tax_behavior: "exclusive" }],
    customer_details: {
      address: {
        line1: input.address.line1,
        line2: input.address.line2 ?? undefined,
        city: input.address.city,
        state: input.address.state,
        postal_code: input.address.postal_code,
        country: input.address.country,
      },
      address_source: "billing",
    },
  });
  return calc;
}

/** Ask, then decide. A failed or malformed answer is a block, never a zero. */
export async function decideTax(
  env: Env,
  input: { amountCents: number; currency: string; taxCode: string; reference: string; address: BillingAddress },
): Promise<TaxDecision> {
  const destination = `${input.address.country}-${input.address.state}`;
  if (input.address.country !== "US" || !isJurisdiction(input.address.state)) {
    return blocked(destination, "unresolved", "destination_not_configured", [], input.amountCents);
  }
  let answer: CalculationAnswer;
  try {
    answer = await calculateTax(env, input);
  } catch (err) {
    console.error(`[license-server] tax calculation failed for ${destination}: ${err instanceof Error ? err.message : String(err)}`);
    return blocked(destination, obligationFor(env, input.address.state), "calculation_failed", [], input.amountCents);
  }
  if (answer === null || typeof answer !== "object" || typeof answer.tax_amount_exclusive !== "number") {
    return blocked(destination, obligationFor(env, input.address.state), "calculation_failed", [], input.amountCents);
  }
  return classifyTaxCalculation(env, input.address, input.amountCents, answerFromCalculation(answer));
}
