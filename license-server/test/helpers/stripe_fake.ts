/**
 * A Stripe stand-in installed through src/stripe_client.ts's test seam, so the
 * code under test makes its real calls (retrieve, search, prices, checkout,
 * portal) and the mode check in stripeClient() still runs. Only the methods
 * the Worker uses exist; any other is undefined and fails loudly.
 */

import { afterEach } from "vitest";
import type Stripe from "stripe";
import { setStripeFactoryForTests } from "../../src/stripe_client";

export interface FakeSubscription {
  id: string;
  status: string;
  metadata: Record<string, string>;
  customer: { id: string; object: "customer"; email: string | null };
  items: { data: Array<{ current_period_end: number }> };
  latest_invoice: { id: string; object: "invoice"; status: string; amount_due: number } | null;
}

export function fakeSubscription(input: {
  id: string;
  status?: string;
  plan?: string | null;
  customerId?: string;
  email?: string | null;
  periodEnd?: number;
  /** The latest invoice's state: paid (default), open (money not yet in), or
   * free (nothing was due). */
  invoice?: "paid" | "open" | "free";
}): FakeSubscription {
  const invoice = input.invoice ?? "paid";
  return {
    id: input.id,
    status: input.status ?? "active",
    metadata: input.plan === null ? {} : { bede_plan: input.plan ?? "family_annual" },
    customer: { id: input.customerId ?? `cus_${input.id}`, object: "customer", email: input.email === undefined ? "family@example.com" : input.email },
    items: { data: [{ current_period_end: input.periodEnd ?? 1_900_000_000 }] },
    latest_invoice: {
      id: `in_${input.id}`,
      object: "invoice",
      status: invoice === "open" ? "open" : invoice === "free" ? "draft" : "paid",
      amount_due: invoice === "open" ? 199_900 : 0,
    },
  };
}

export interface FakePrice {
  id: string;
  lookup_key: string;
  unit_amount: number;
  currency: string;
  recurring: { interval: string; interval_count: number } | null;
  /** Defaults to "exclusive" (before tax). */
  tax_behavior?: string;
  /** The product's tax code, returned when the product is expanded. */
  tax_code?: string | null;
}

/** The price list the storefront and health tests start from: the regular
 * annual price, before tax, on a product with the sample tax code. */
export const SAMPLE_TAX_CODE = "txcd_10000000";
export function annualFakePrice(overrides: Partial<FakePrice> = {}): FakePrice {
  return {
    id: "price_live_annual",
    lookup_key: "bede_family_annual",
    unit_amount: 259_900,
    currency: "usd",
    recurring: { interval: "year", interval_count: 1 },
    tax_behavior: "exclusive",
    tax_code: SAMPLE_TAX_CODE,
    ...overrides,
  };
}

/** A Stripe coupon as coupons.retrieve returns it (the fields read). */
export interface FakeCoupon {
  id: string;
  amount_off: number | null;
  currency: string | null;
  duration: "once" | "repeating" | "forever";
  valid: boolean;
  applies_to?: { products: string[] } | null;
  max_redemptions?: number | null;
  redeem_by?: number | null;
}

/** Answers tax.calculations.create for an address: return a calculation, or
 * throw to model Stripe failing. */
export type TaxAnswerer = (params: TaxCalculationParams) => Stripe.Tax.Calculation;
export type TaxCalculationParams = Stripe.Tax.CalculationCreateParams;

/** A calculation in the exact shape the pinned SDK types declare. */
export function fakeCalculation(input: {
  amount: number;
  tax: number;
  state: string;
  reasons: string[];
  inclusive?: boolean;
  /** The state Stripe reports it taxed, when it differs from the address
   * given (a ZIP code in another state). null: Stripe names no state. */
  taxedState?: string | null;
}): Stripe.Tax.Calculation {
  const taxed = input.taxedState === undefined ? input.state : input.taxedState;
  const breakdown: Stripe.Tax.Calculation.TaxBreakdown[] = input.reasons.map((reason, i) => ({
    amount: i === 0 ? input.tax : 0,
    inclusive: input.inclusive ?? false,
    tax_rate_details: {
      country: "US",
      flat_amount: null,
      percentage_decimal: input.tax > 0 && i === 0 ? ((input.tax / input.amount) * 100).toFixed(4) : "0.0",
      rate_type: "percentage",
      state: taxed,
      tax_type: "sales_tax",
    },
    taxability_reason: reason as Stripe.Tax.Calculation.TaxBreakdown.TaxabilityReason,
    taxable_amount: input.amount,
  }));
  const calc: Stripe.Tax.Calculation = {
    id: `taxcalc_${input.state}`,
    object: "tax.calculation",
    amount_total: input.amount + input.tax,
    currency: "usd",
    customer: null,
    customer_details: {
      address: { city: "Sample City", country: "US", line1: "1 Sample Street", line2: null, postal_code: "00000", state: input.state },
      address_source: "billing",
      ip_address: null,
      tax_ids: [],
      taxability_override: "none",
    },
    expires_at: null,
    livemode: false,
    ship_from_details: null,
    shipping_cost: null,
    tax_amount_exclusive: input.inclusive ? 0 : input.tax,
    tax_amount_inclusive: input.inclusive ? input.tax : 0,
    tax_breakdown: breakdown,
    tax_date: 1_766_000_000,
  };
  return calc;
}

export class StripeFake {
  readonly subscriptions = new Map<string, FakeSubscription>();
  prices: FakePrice[] = [];
  readonly calls: string[] = [];
  readonly sessions: Array<Record<string, unknown>> = [];
  readonly portals: Array<Record<string, unknown>> = [];
  readonly customers: Array<Record<string, unknown>> = [];
  readonly taxCalculations: TaxCalculationParams[] = [];
  coupons: FakeCoupon[] = [{ id: "bede_family_first_year", amount_off: 60_000, currency: "usd", duration: "once", valid: true, applies_to: { products: ["prod_family"] }, max_redemptions: null, redeem_by: null }];
  /** Customers already on the Stripe account, for customers.list by email. */
  existingCustomers: Array<{ id: string; email: string }> = [];
  /** Default: taxed at a flat sample 5% with "standard_rated". */
  taxAnswer: TaxAnswerer = (params) => {
    const amount = params.line_items[0]!.amount;
    const state = String(params.customer_details?.address?.state ?? "");
    return fakeCalculation({ amount, tax: Math.round(amount * 0.05), state, reasons: ["standard_rated"] });
  };
  taxSettingsStatus = "active";
  /** Throws from search() on the given page number (0-based). */
  failSearchOnPage: number | null = null;
  pageSize = 100;
  keysSeen: string[] = [];
  /** What search returns for an id instead of the current object: search is
   * eventually consistent, retrieve is not. */
  readonly staleSearch = new Map<string, FakeSubscription>();

  put(sub: FakeSubscription): void {
    this.subscriptions.set(sub.id, sub);
  }

  client(): unknown {
    return {
      subscriptions: {
        retrieve: async (id: string) => {
          this.calls.push(`subscriptions.retrieve ${id}`);
          const sub = this.subscriptions.get(id);
          if (!sub) throw Object.assign(new Error("No such subscription"), { statusCode: 404, code: "resource_missing" });
          return structuredClone(sub);
        },
        search: async (params: { query: string; page?: string }) => {
          this.calls.push(`subscriptions.search ${params.page ?? ""}`);
          const index = params.page ? Number(params.page) : 0;
          if (this.failSearchOnPage === index) throw Object.assign(new Error("boom"), { statusCode: 500 });
          const plans = [...params.query.matchAll(/"bede_plan"\]:"([^"]+)"/g)].map((m) => m[1]);
          const all = [...this.subscriptions.values()].filter((s) => plans.includes(s.metadata["bede_plan"] ?? ""));
          const page = all
            .slice(index * this.pageSize, (index + 1) * this.pageSize)
            .map((sub) => this.staleSearch.get(sub.id) ?? sub);
          const hasMore = (index + 1) * this.pageSize < all.length;
          return { data: structuredClone(page), has_more: hasMore, next_page: hasMore ? String(index + 1) : null };
        },
        list: async (params: { customer: string }) => {
          this.calls.push(`subscriptions.list ${params.customer}`);
          return { data: [...this.subscriptions.values()].filter((s) => s.customer.id === params.customer), has_more: false };
        },
      },
      prices: {
        list: async (params: { lookup_keys: string[]; expand?: string[] }) => {
          this.calls.push(`prices.list ${params.lookup_keys.join(",")}`);
          const expanded = (params.expand ?? []).includes("data.product");
          return {
            data: this.prices
              .filter((p) => params.lookup_keys.includes(p.lookup_key))
              .map(({ tax_code, ...p }) => ({
                ...p,
                tax_behavior: p.tax_behavior ?? "exclusive",
                product: expanded ? { id: "prod_family", object: "product", tax_code: tax_code ?? null } : "prod_family",
              })),
          };
        },
      },
      coupons: {
        retrieve: async (id: string, params?: { expand?: string[] }) => {
          this.calls.push(`coupons.retrieve ${id}`);
          const c = this.coupons.find((x) => x.id === id);
          if (!c) throw Object.assign(new Error("No such coupon"), { statusCode: 404, code: "resource_missing" });
          // applies_to is returned only when expanded, as Stripe does.
          const expanded = (params?.expand ?? []).includes("applies_to");
          return { ...c, applies_to: expanded ? c.applies_to ?? null : undefined, max_redemptions: c.max_redemptions ?? null, redeem_by: c.redeem_by ?? null, object: "coupon" };
        },
      },
      customers: {
        list: async (params: { email?: string }) => {
          this.calls.push(`customers.list`);
          return { data: this.existingCustomers.filter((c) => c.email === params.email), has_more: false };
        },
        create: async (params: Record<string, unknown>) => {
          this.calls.push("customers.create");
          this.customers.push(params);
          return { id: `cus_new_${this.customers.length}`, object: "customer" };
        },
      },
      tax: {
        calculations: {
          create: async (params: TaxCalculationParams) => {
            this.calls.push(`tax.calculations.create ${String(params.customer_details?.address?.state ?? "")}`);
            this.taxCalculations.push(params);
            return this.taxAnswer(params);
          },
        },
        settings: {
          retrieve: async () => {
            this.calls.push("tax.settings.retrieve");
            return { object: "tax.settings", status: this.taxSettingsStatus };
          },
        },
      },
      checkout: {
        sessions: {
          create: async (params: Record<string, unknown>) => {
            this.calls.push("checkout.sessions.create");
            this.sessions.push(params);
            return { url: "https://checkout.stripe.com/c/pay/cs_test_fake" };
          },
        },
      },
      billingPortal: {
        sessions: {
          create: async (params: Record<string, unknown>) => {
            this.calls.push("billingPortal.sessions.create");
            this.portals.push(params);
            return { url: "https://billing.stripe.com/p/session/test_fake" };
          },
        },
      },
    };
  }

  install(): this {
    setStripeFactoryForTests((key) => {
      this.keysSeen.push(key);
      return this.client() as never;
    });
    return this;
  }
}

afterEach(() => setStripeFactoryForTests(null));
