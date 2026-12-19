/**
 * The real Stripe-backed listPaidInvoices (src/reconcile.ts
 * stripeReconcileDeps), with the Stripe client replaced by a fake list call:
 * it must say when it stopped before Stripe ran out of invoices, and it must
 * ask for invoices by creation time over the dunning window.
 */

import { describe, expect, it, vi } from "vitest";

const { listSpy } = vi.hoisted(() => ({ listSpy: vi.fn() }));
vi.mock("../src/billing/subscription", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../src/billing/subscription")>();
  return { ...actual, stripeClient: vi.fn(() => ({ invoices: { list: listSpy } })) };
});

import { stripeReconcileDeps } from "../src/reconcile";

function page(n: number, hasMore: boolean) {
  return {
    has_more: hasMore,
    data: Array.from({ length: n }, (_, i) => ({
      id: `in_${Math.random().toString(36).slice(2)}_${i}`,
      billing_reason: "subscription_cycle",
      status_transitions: { paid_at: 1 },
      customer: "cus_1",
      customer_email: null,
      parent: { type: "subscription_details", subscription_details: { subscription: "sub_1" } },
      lines: { data: [] },
    })),
  };
}

describe("stripeReconcileDeps.listPaidInvoices", () => {
  it("reports truncated when Stripe still has more after the last page", async () => {
    listSpy.mockReset();
    listSpy.mockImplementation(async () => page(100, true));
    const out = await stripeReconcileDeps({ STRIPE_SECRET_KEY: "sk_test_x" }).listPaidInvoices(123);
    expect(out.truncated).toBe(true);
    expect(listSpy.mock.calls[0]![0]).toMatchObject({ status: "paid", created: { gte: 123 } });
  });

  it("is not truncated when Stripe runs out", async () => {
    listSpy.mockReset();
    listSpy.mockImplementationOnce(async () => page(100, true)).mockImplementationOnce(async () => page(3, false));
    const out = await stripeReconcileDeps({ STRIPE_SECRET_KEY: "sk_test_x" }).listPaidInvoices(123);
    expect(out.truncated).toBe(false);
    expect(out.invoices).toHaveLength(103);
  });
});
