/**
 * The hourly reconciliation lists Bede's subscriptions in Stripe and syncs
 * each one. A purchase whose webhook never arrived is found and issued, a
 * cancellation whose webhook never arrived is applied, and a run that could
 * not finish is recorded as such and alerted.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";
import { MAX_PAGES, bedeSubscriptionQuery, reconcile, reconcileStripe } from "../src/reconcile";
import type { Env } from "../src/types";
import { createTestD1 } from "./helpers/d1sqlite";
import { StripeFake, fakeSubscription } from "./helpers/stripe_fake";
import { VECTOR } from "./vectors/cross-language";

const { sendSpy } = vi.hoisted(() => ({ sendSpy: vi.fn(async (_input: { to: string; subject: string; html: string }) => ({ id: "m" })) }));
vi.mock("../src/email/resend", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../src/email/resend")>();
  return { ...actual, createResendClient: vi.fn(() => ({ send: sendSpy })) };
});

function makeEnv(overrides: Partial<Env> = {}): Env {
  return {
    DB: createTestD1(),
    STRIPE_SECRET_KEY: "sk_test_fake",
    ED25519_PRIVATE_KEY: VECTOR.private_key_pem,
    RESEND_API_KEY: "re_test",
    RESEND_FROM_ADDRESS: "Bede <licenses@bede.example>",
    OPERATOR_ALERT_EMAIL: "ops@bede.example",
    ...overrides,
  } as Env;
}

const NOW = "2026-12-20T10:05:00.000Z";
const alerts = () => sendSpy.mock.calls.filter(([m]) => m.to === "ops@bede.example");
async function lastRun(env: Env) {
  return await env.DB
    .prepare("select outcome, detail_code, checked, stranded, retried from reconciliation_runs where scope = 'stripe' order by ran_at desc limit 1")
    .first<{ outcome: string; detail_code: string | null; checked: number; stranded: number; retried: number }>();
}

let stripe: StripeFake;
beforeEach(() => {
  sendSpy.mockClear();
  stripe = new StripeFake().install();
});

describe("the hourly sync", () => {
  it("finds a purchase whose webhook was lost and issues it", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_lost" }));
    const run = await reconcileStripe(env, NOW);
    expect(run).toMatchObject({ outcome: "ok", checked: 1, changed: 1 });
    const row = await env.DB.prepare("select status from licenses where external_subscription_id = 'sub_lost'").first<{ status: string }>();
    expect(row?.status).toBe("active");
    expect(sendSpy.mock.calls.filter(([m]) => m.to === "family@example.com")).toHaveLength(1);
  });

  it("applies a cancellation whose webhook was lost", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1" }));
    await reconcileStripe(env, NOW);
    stripe.put(fakeSubscription({ id: "sub_1", status: "canceled" }));
    await reconcileStripe(env, NOW);
    const row = await env.DB.prepare("select status from licenses").first<{ status: string }>();
    expect(row?.status).toBe("revoked");
  });

  it("reads every page", async () => {
    const env = makeEnv();
    stripe.pageSize = 2;
    for (let i = 0; i < 5; i++) stripe.put(fakeSubscription({ id: `sub_${i}`, email: `f${i}@example.com` }));
    const run = await reconcileStripe(env, NOW);
    expect(run).toMatchObject({ outcome: "ok", checked: 5 });
    expect((await env.DB.prepare("select count(*) as n from licenses").first<{ n: number }>())!.n).toBe(5);
  });

  it("searches only for subscriptions tagged with a Bede plan, so another product's are never read", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_other", plan: null }));
    const run = await reconcileStripe(env, NOW);
    expect(run.checked).toBe(0);
    expect(bedeSubscriptionQuery()).toBe('metadata["bede_plan"]:"family_founding_annual" OR metadata["bede_plan"]:"family_annual"');
  });

  it("is partial when a page fails part way, and alerts", async () => {
    const env = makeEnv();
    stripe.pageSize = 1;
    stripe.put(fakeSubscription({ id: "sub_a", email: "a@example.com" }));
    stripe.put(fakeSubscription({ id: "sub_b", email: "b@example.com" }));
    stripe.failSearchOnPage = 1;
    const run = await reconcile(env, NOW, { includeStripe: true });
    expect(run).toMatchObject({ outcome: "partial", detail: "stripe_request_failed", checked: 1 });
    expect(alerts()).toHaveLength(1);
  });

  it("is an error when the first request fails, recorded and alerted, never ok", async () => {
    const env = makeEnv();
    stripe.failSearchOnPage = 0;
    await reconcile(env, NOW, { includeStripe: true });
    expect(await lastRun(env)).toMatchObject({ outcome: "error", detail_code: "stripe_request_failed" });
    expect(alerts()).toHaveLength(1);
  });

  it("stops at its page limit and says so", async () => {
    const env = makeEnv();
    const deps = { listPage: vi.fn(async () => ({ ids: [], next: "more" })) };
    const run = await reconcileStripe(env, NOW, deps);
    expect(run).toMatchObject({ outcome: "partial", detail: "stripe_list_truncated" });
    expect(deps.listPage).toHaveBeenCalledTimes(MAX_PAGES);
  });

  it("records a subscription it could not sync, and names only an operation id in the alert", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_noemail", email: null }));
    const run = await reconcile(env, NOW, { includeStripe: true });
    expect(run).toMatchObject({ outcome: "partial", detail: "sync_failed" });
    const [alert] = alerts();
    expect(alert![0].html).toMatch(/op_[0-9a-f-]+/);
    expect(alert![0].html).not.toContain("sub_noemail");
    expect(alert![0].html).not.toMatch(/by hand/i);
    const ledger = await env.DB
      .prepare("select action, subscription_id, outcome from billing_events where operation_id = ?")
      .bind(run!.failed[0])
      .first<{ action: string; subscription_id: string; outcome: string }>();
    // Not "license_issued": nothing was issued. The action says what failed.
    expect(ledger).toEqual({ action: "subscription_check_failed", subscription_id: "sub_noemail", outcome: "failed" });
  });

  it("alerts once a day while a problem lasts", async () => {
    const env = makeEnv();
    stripe.failSearchOnPage = 0;
    await reconcile(env, "2026-12-20T10:05:00.000Z", { includeStripe: true });
    await reconcile(env, "2026-12-20T11:05:00.000Z", { includeStripe: true });
    expect(alerts()).toHaveLength(1);
    await reconcile(env, "2026-12-21T11:05:00.000Z", { includeStripe: true });
    expect(alerts()).toHaveLength(2);
  });
});

describe("when Stripe cannot be asked", () => {
  it("a key in the other mode is unavailable, and Stripe is never called", async () => {
    const env = makeEnv({ BEDE_ENVIRONMENT: "production", STRIPE_SECRET_KEY: "sk_test_fake" });
    await reconcile(env, NOW, { includeStripe: true });
    expect(await lastRun(env)).toMatchObject({ outcome: "unavailable", detail_code: "stripe_mode_mismatch" });
    expect(stripe.calls).toEqual([]);
    expect(alerts()).toHaveLength(1);
  });

  it("no key on a deployment that has never sold is not_configured and alerts nobody", async () => {
    const env = makeEnv({ STRIPE_SECRET_KEY: "" });
    await reconcile(env, NOW, { includeStripe: true });
    expect(await lastRun(env)).toMatchObject({ outcome: "not_configured" });
    expect(alerts()).toHaveLength(0);
  });

  it("no key on a deployment holding Stripe licences is alerted", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1" }));
    await reconcileStripe(env, NOW);
    sendSpy.mockClear();
    await reconcile({ ...env, STRIPE_SECRET_KEY: "" } as Env, NOW, { includeStripe: true });
    expect(alerts()).toHaveLength(1);
  });

  it("an off-hour tick does not call Stripe at all", async () => {
    const env = makeEnv();
    expect(await reconcile(env, NOW, { includeStripe: false })).toBeNull();
    expect(stripe.calls).toEqual([]);
  });
});

describe("reconciliation reads the truth, not the search index", () => {
  it("writes from a retrieve, never from a stale search row", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1", status: "canceled" }));
    stripe.staleSearch.set("sub_1", fakeSubscription({ id: "sub_1", status: "active" }));
    await reconcileStripe(env, NOW);
    expect((await env.DB.prepare("select count(*) as n from licenses").first<{ n: number }>())!.n).toBe(0);
    expect(stripe.calls).toContain("subscriptions.retrieve sub_1");
  });

  it("re-syncs an active licence the search did not return, and revokes it when Stripe says cancelled", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1" }));
    await reconcileStripe(env, NOW);
    // The tag was removed in the dashboard and the subscription cancelled.
    stripe.put(fakeSubscription({ id: "sub_1", status: "canceled", plan: null }));
    const run = await reconcileStripe(env, NOW);
    expect(run.outcome).toBe("ok");
    expect((await env.DB.prepare("select status from licenses").first<{ status: string }>())!.status).toBe("revoked");
  });

  it("is partial when an active licence's subscription cannot be checked", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1" }));
    await reconcileStripe(env, NOW);
    stripe.subscriptions.delete("sub_1");
    const run = await reconcileStripe(env, NOW);
    expect(run).toMatchObject({ outcome: "partial", detail: "sync_failed" });
    expect(run.failed).toHaveLength(1);
  });
});

