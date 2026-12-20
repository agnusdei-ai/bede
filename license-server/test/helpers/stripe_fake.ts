/**
 * A Stripe stand-in installed through src/stripe_client.ts's test seam, so the
 * code under test makes its real calls (retrieve, search, prices, checkout,
 * portal) and the mode check in stripeClient() still runs. Only the methods
 * the Worker uses exist; any other is undefined and fails loudly.
 */

import { afterEach } from "vitest";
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
  recurring: { interval: string; interval_count: number };
}

export class StripeFake {
  readonly subscriptions = new Map<string, FakeSubscription>();
  prices: FakePrice[] = [];
  readonly calls: string[] = [];
  readonly sessions: Array<Record<string, unknown>> = [];
  readonly portals: Array<Record<string, unknown>> = [];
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
        list: async (params: { lookup_keys: string[] }) => {
          this.calls.push(`prices.list ${params.lookup_keys.join(",")}`);
          return { data: this.prices.filter((p) => params.lookup_keys.includes(p.lookup_key)) };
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
