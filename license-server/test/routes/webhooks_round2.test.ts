/**
 * Round 2 of the licensing acceptance dry run, over real SQLite with the real
 * config module (the price comes from STRIPE_PRICE_ID_ANNUAL):
 *
 *   N. a cancellation that arrives before the checkout leaves a tombstone, so
 *      the late checkout issues nothing;
 *   O. a cancellation landing while a checkout is being issued cannot be
 *      undone by that issue (markIssued refuses a terminal row, and the
 *      licence it had just inserted is revoked, never emailed);
 *   P. a refund or dispute recorded before the licence existed holds the
 *      licence when it is issued later (by the webhook or the reconciliation);
 *   Q. a webhook event in the wrong Stripe mode for this deployment is refused.
 *
 * Each case was checked to fail with its fix reverted (see the PR).
 */

import { createHmac } from "node:crypto";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { handleStripeWebhook } from "../../src/routes/webhooks";
import type { HoldDeps } from "../../src/billing/holds";
import type { Env } from "../../src/types";
import { createTestD1 } from "../helpers/d1sqlite";
import { VECTOR } from "../vectors/cross-language";
import { beginFulfilment } from "../../src/fulfilment";
import { fulfilIssue } from "../../src/fulfil_issue";
import { alertIfNeeded, reconcileStripe, type ReconcileDeps } from "../../src/reconcile";

const { sendSpy } = vi.hoisted(() => ({
  sendSpy: vi.fn<(input: { to: string; subject: string; html: string }) => Promise<void>>(),
}));
vi.mock("../../src/email/resend", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../src/email/resend")>();
  return { ...actual, createResendClient: vi.fn(() => ({ send: sendSpy })) };
});

const SECRET = "whsec_test_secret_round2_0123456789";
const PRICE = "price_test_family";
const ALERTS = "operator@example.invalid";
const QUIET = { info: () => {}, error: () => {} };

function stripeEvent(id: string, type: string, dataObject: Record<string, unknown>, livemode?: boolean): string {
  return JSON.stringify({
    id,
    object: "event",
    api_version: "2025-09-30.clover",
    created: Math.floor(Date.now() / 1000),
    ...(livemode === undefined ? {} : { livemode }),
    data: { object: dataObject },
    type,
  });
}

function signedRequest(payload: string): Request {
  const t = Math.floor(Date.now() / 1000);
  const v1 = createHmac("sha256", SECRET).update(`${t}.${payload}`).digest("hex");
  return new Request("https://license.example.com/v1/webhooks/stripe", {
    method: "POST",
    headers: { "content-type": "application/json", "stripe-signature": `t=${t},v1=${v1}` },
    body: payload,
  });
}

const SESSION = {
  object: "checkout.session",
  id: "cs_test_1",
  customer: "cus_test_1",
  customer_details: { email: "family@example.com" },
  payment_status: "paid",
  subscription: "sub_test_1",
  metadata: { price_id: PRICE },
};
const DELETED = { object: "subscription", id: "sub_test_1", customer: "cus_test_1", metadata: {} };
const REFUND = { object: "charge", id: "ch_1", customer: "cus_test_1", refunded: true };

function makeEnv(overrides: Partial<Env> = {}): Env {
  return {
    DB: createTestD1(),
    STRIPE_WEBHOOK_SECRET: SECRET,
    ED25519_PRIVATE_KEY: VECTOR.private_key_pem,
    RESEND_API_KEY: "re_test_key",
    RESEND_FROM_ADDRESS: "Bede <licenses@bede.example>",
    STRIPE_PRICE_ID_ANNUAL: PRICE,
    OPERATOR_ALERT_EMAIL: ALERTS,
    ...overrides,
  } as Env;
}

/** A D1 that throws for the first statement matching `pattern`. */
function flakyDb(db: D1Database, pattern: RegExp): D1Database {
  let left = 1;
  return {
    prepare(sql: string) {
      if (pattern.test(sql) && left > 0) {
        left -= 1;
        const boom = () => {
          throw new Error("D1_ERROR: database is locked");
        };
        return { bind: () => ({ run: boom, first: boom, all: boom }), run: boom, first: boom, all: boom };
      }
      return db.prepare(sql);
    },
  } as unknown as D1Database;
}

/** A D1 that runs `hook` once, just before the first statement matching
 * `pattern` executes: the exact interleaving of a concurrent request. */
function interleavedDb(db: D1Database, pattern: RegExp, hook: () => Promise<void>): D1Database {
  let fired = false;
  return {
    prepare(sql: string) {
      const real = db.prepare(sql);
      if (!pattern.test(sql) || fired) return real;
      const gate = async <T>(fn: () => T | Promise<T>): Promise<T> => {
        if (!fired) {
          fired = true;
          await hook();
        }
        return await fn();
      };
      return {
        bind: (...params: unknown[]) => {
          const bound = real.bind(...params);
          return {
            run: () => gate(() => bound.run()),
            first: () => gate(() => bound.first()),
            all: () => gate(() => bound.all()),
          };
        },
        run: () => gate(() => real.run()),
        first: () => gate(() => real.first()),
        all: () => gate(() => real.all()),
      };
    },
  } as unknown as D1Database;
}

async function count(db: D1Database, sql: string): Promise<number> {
  return (await db.prepare(sql).bind().first<{ n: number }>())?.n ?? -1;
}

const licenceEmails = () => sendSpy.mock.calls.filter(([input]) => input.to === "family@example.com");
const alertEmails = () => sendSpy.mock.calls.filter(([input]) => input.to === ALERTS);
const active = (env: Env) => count(env.DB, "select count(*) as n from licenses where status = 'active'");

beforeEach(() => {
  sendSpy.mockReset();
  sendSpy.mockResolvedValue(undefined);
});

describe("N. a cancellation before the checkout leaves a tombstone", () => {
  it("deleted, then the checkout: no licence, no email, and the operator is told", async () => {
    const env = makeEnv();
    expect((await handleStripeWebhook(signedRequest(stripeEvent("evt_del", "customer.subscription.deleted", DELETED)), env)).status).toBe(200);
    const late = await handleStripeWebhook(signedRequest(stripeEvent("evt_buy", "checkout.session.completed", SESSION)), env);
    expect(late.status).toBe(200);
    expect(await count(env.DB, "select count(*) as n from licenses")).toBe(0);
    expect(licenceEmails()).toHaveLength(0);
    const row = await env.DB.prepare("select state, error_code from fulfilments").bind().first();
    // A paid checkout was seen for a subscription that had already ended: the
    // row now says so, and the alert names it.
    expect(row).toEqual({ state: "failed", error_code: "subscription_not_live" });
    const outcome = await alertIfNeeded(env, new Date(Date.now() + 31 * 60_000).toISOString(), null);
    expect(outcome).toBe("sent");
    expect(alertEmails()[0]![0].html).toContain("subscription_not_live");
  });

  it("the first checkout fails before its row, then deleted, then the retry: nothing issued", async () => {
    const env = makeEnv();
    const flaky = { ...env, DB: flakyDb(env.DB, /insert into fulfilments/) } as Env;
    expect((await handleStripeWebhook(signedRequest(stripeEvent("evt_buy", "checkout.session.completed", SESSION)), flaky)).status).toBe(500);
    await handleStripeWebhook(signedRequest(stripeEvent("evt_del", "customer.subscription.deleted", DELETED)), env);
    const retry = await handleStripeWebhook(signedRequest(stripeEvent("evt_buy", "checkout.session.completed", SESSION)), env);
    expect(retry.status).toBe(200);
    expect(await count(env.DB, "select count(*) as n from licenses")).toBe(0);
    expect(licenceEmails()).toHaveLength(0);
  });

  it("another product's cancelled subscription (no checkout ever) raises no alert", async () => {
    const env = makeEnv();
    await handleStripeWebhook(
      signedRequest(stripeEvent("evt_other", "customer.subscription.deleted", { ...DELETED, id: "sub_other" })),
      env,
    );
    expect(await alertIfNeeded(env, new Date(Date.now() + 31 * 60_000).toISOString(), null)).toBe("nothing_to_report");
  });

  it("a cancellation of a subscription that already has its licence revokes it and leaves no tombstone", async () => {
    const env = makeEnv();
    await handleStripeWebhook(signedRequest(stripeEvent("evt_buy", "checkout.session.completed", SESSION)), env);
    await handleStripeWebhook(signedRequest(stripeEvent("evt_del", "customer.subscription.deleted", DELETED)), env);
    expect(await active(env)).toBe(0);
    const row = await env.DB.prepare("select state from fulfilments").bind().first();
    expect(row).toEqual({ state: "delivered" });
  });
});

describe("O. a cancellation during issuance cannot be undone by it", () => {
  async function opened(env: Env): Promise<string> {
    return (
      await beginFulfilment(env.DB, {
        kind: "issue",
        source: "webhook",
        provider: "stripe",
        externalEventId: "evt_buy",
        externalSubscriptionId: "sub_test_1",
        externalCustomerId: "cus_test_1",
        priceId: PRICE,
        customerEmail: "family@example.com",
        nowIso: new Date().toISOString(),
      })
    ).operationId;
  }

  it("cancelled before fulfilIssue runs: nothing is issued", async () => {
    const env = makeEnv();
    const op = await opened(env);
    await handleStripeWebhook(signedRequest(stripeEvent("evt_del", "customer.subscription.deleted", DELETED)), env);
    const outcome = await fulfilIssue(env, op, QUIET);
    expect(outcome).toEqual({ state: "failed", code: "subscription_not_live" });
    expect(await count(env.DB, "select count(*) as n from licenses")).toBe(0);
    expect(licenceEmails()).toHaveLength(0);
  });

  it("cancelled between the licence check and the licence insert: the new licence is revoked, never emailed", async () => {
    const env = makeEnv();
    const op = await opened(env);
    const racing = {
      ...env,
      DB: interleavedDb(env.DB, /^\s*insert into licenses/i, async () => {
        await handleStripeWebhook(signedRequest(stripeEvent("evt_del", "customer.subscription.deleted", DELETED)), env);
      }),
    } as Env;
    const outcome = await fulfilIssue(racing, op, QUIET);
    expect(outcome).toEqual({ state: "failed", code: "subscription_not_live" });
    expect(await active(env)).toBe(0);
    expect(licenceEmails()).toHaveLength(0);
    const row = await env.DB.prepare("select state, error_code from fulfilments").bind().first();
    expect(row).toEqual({ state: "failed", error_code: "subscription_not_live" });
  });

  it("cancelled between the licence insert and markIssued: still revoked, never emailed, row stays terminal", async () => {
    const env = makeEnv();
    const op = await opened(env);
    const racing = {
      ...env,
      DB: interleavedDb(env.DB, /set state = 'issued'/i, async () => {
        await handleStripeWebhook(signedRequest(stripeEvent("evt_del", "customer.subscription.deleted", DELETED)), env);
      }),
    } as Env;
    const outcome = await fulfilIssue(racing, op, QUIET);
    expect(outcome).toEqual({ state: "failed", code: "subscription_not_live" });
    expect(await active(env)).toBe(0);
    expect(licenceEmails()).toHaveLength(0);
    const row = await env.DB.prepare("select state, error_code from fulfilments").bind().first();
    expect(row).toEqual({ state: "failed", error_code: "subscription_not_live" });
  });
});

describe("P. a refund recorded before the licence existed holds it when issued", () => {
  // Stripe says the refunded customer holds a Bede subscription (the purchase
  // whose checkout webhook was lost).
  const bede: { hold: HoldDeps } = {
    hold: { retrieveChargeCustomer: async () => null, customerHasBedeSubscription: async () => true },
  };
  const notBede: { hold: HoldDeps } = {
    hold: { retrieveChargeCustomer: async () => null, customerHasBedeSubscription: async () => false },
  };
  function deps(): ReconcileDeps {
    return {
      async listPaidInvoices() {
        return {
          invoices: [
            {
              id: "in_first",
              subscriptionId: "sub_test_1",
              billingReason: "subscription_create",
              paidAt: Math.floor(Date.now() / 1000) - 3600,
              customerId: "cus_test_1",
              customerEmail: "family@example.com",
              priceId: PRICE,
              periodEnd: null,
            },
          ],
          truncated: false,
        };
      },
      async retrieveSubscriptionStatus() {
        return "active";
      },
      async retrieveCustomerEmail() {
        return "family@example.com";
      },
    };
  }

  it("refund with no licence, then the hourly reconciliation issues: the licence is held and the operator told", async () => {
    const env = makeEnv({ STRIPE_SECRET_KEY: "sk_test_reconcile" });
    const refund = await handleStripeWebhook(signedRequest(stripeEvent("evt_refund", "charge.refunded", REFUND, false)), env, bede);
    expect(((await refund.json()) as { held: number }).held).toBe(0);
    sendSpy.mockClear();
    const run = await reconcileStripe(env, new Date().toISOString(), deps(), QUIET);
    expect(run.retried).toBe(1);
    const lic = await env.DB.prepare("select status, hold_reason, hold_operation_id from licenses").bind().first<{
      status: string;
      hold_reason: string | null;
      hold_operation_id: string | null;
    }>();
    // Held, not revoked: the owner has not decided on automatic revocation.
    expect(lic).toMatchObject({ status: "active", hold_reason: "refund" });
    expect(lic!.hold_operation_id).toMatch(/^op_/);
    const held = alertEmails().filter(([i]) => /held/i.test(i.subject));
    expect(held).toHaveLength(1);
    expect(held[0]![0].html).not.toMatch(/family@example\.com|cus_test_1/);
    const placed = await count(env.DB, "select count(*) as n from billing_events where action = 'license_hold_placed'");
    expect(placed).toBe(1);
  });

  it("a refund recorded before the checkout holds the licence the webhook then issues", async () => {
    const env = makeEnv();
    await handleStripeWebhook(signedRequest(stripeEvent("evt_refund", "charge.refunded", REFUND)), env, bede);
    await handleStripeWebhook(signedRequest(stripeEvent("evt_buy", "checkout.session.completed", SESSION)), env);
    const lic = await env.DB.prepare("select status, hold_reason from licenses").bind().first();
    expect(lic).toEqual({ status: "active", hold_reason: "refund" });
  });

  it("another customer's refund does not hold this family's licence", async () => {
    const env = makeEnv();
    await handleStripeWebhook(signedRequest(stripeEvent("evt_refund", "charge.refunded", { ...REFUND, customer: "cus_other" })), env, notBede);
    await handleStripeWebhook(signedRequest(stripeEvent("evt_buy", "checkout.session.completed", SESSION)), env);
    const lic = await env.DB.prepare("select hold_reason from licenses").bind().first();
    expect(lic).toEqual({ hold_reason: null });
  });
});

describe("Q. a webhook event in the wrong Stripe mode is refused", () => {
  it("production refuses a test-mode checkout: 400, no licence, no writes", async () => {
    const env = makeEnv({ BEDE_ENVIRONMENT: "production" });
    const res = await handleStripeWebhook(
      signedRequest(stripeEvent("evt_test_card", "checkout.session.completed", SESSION, false)),
      env,
    );
    expect(res.status).toBe(400);
    expect(((await res.json()) as { error: string }).error).toBe("stripe_mode_mismatch");
    expect(await count(env.DB, "select count(*) as n from licenses")).toBe(0);
    expect(await count(env.DB, "select count(*) as n from webhook_events")).toBe(0);
    expect(await count(env.DB, "select count(*) as n from fulfilments")).toBe(0);
  });

  it("production refuses an event that does not say which mode it is in", async () => {
    const env = makeEnv({ BEDE_ENVIRONMENT: "production" });
    const res = await handleStripeWebhook(signedRequest(stripeEvent("evt_unknown", "checkout.session.completed", SESSION)), env);
    expect(res.status).toBe(400);
  });

  it("staging refuses a live-mode event", async () => {
    const env = makeEnv({ BEDE_ENVIRONMENT: "staging" });
    const res = await handleStripeWebhook(signedRequest(stripeEvent("evt_live", "checkout.session.completed", SESSION, true)), env);
    expect(res.status).toBe(400);
  });

  it("production accepts a live-mode event, staging a test-mode one", async () => {
    const prod = makeEnv({ BEDE_ENVIRONMENT: "production" });
    expect((await handleStripeWebhook(signedRequest(stripeEvent("evt_l", "checkout.session.completed", SESSION, true)), prod)).status).toBe(200);
    expect(await count(prod.DB, "select count(*) as n from licenses")).toBe(1);
    const staging = makeEnv({ BEDE_ENVIRONMENT: "staging", ED25519_PRIVATE_KEY: VECTOR.private_key_pem });
    const res = await handleStripeWebhook(signedRequest(stripeEvent("evt_t", "customer.subscription.deleted", DELETED, false)), staging);
    expect(res.status).toBe(200);
  });

  it("with no environment set, a key's own mode decides: a test key refuses a live event", async () => {
    const env = makeEnv({ STRIPE_SECRET_KEY: "sk_test_x" });
    const res = await handleStripeWebhook(signedRequest(stripeEvent("evt_live2", "checkout.session.completed", SESSION, true)), env);
    expect(res.status).toBe(400);
  });
});

describe("R. a checkout whose money has not arrived issues nothing", () => {
  const UNPAID = { ...SESSION, payment_status: "unpaid" };

  it("payment_status unpaid (a bank debit still clearing): no licence, no email", async () => {
    const env = makeEnv();
    const res = await handleStripeWebhook(signedRequest(stripeEvent("evt_unpaid", "checkout.session.completed", UNPAID)), env);
    expect(res.status).toBe(200);
    expect(await res.json()).toMatchObject({ issued: false, awaiting_payment: true });
    expect(await count(env.DB, "select count(*) as n from licenses")).toBe(0);
    expect(await count(env.DB, "select count(*) as n from fulfilments")).toBe(0);
    expect(sendSpy).not.toHaveBeenCalled();
  });

  it("the payment then clears: async_payment_succeeded issues one licence and one email", async () => {
    const env = makeEnv();
    await handleStripeWebhook(signedRequest(stripeEvent("evt_unpaid", "checkout.session.completed", UNPAID)), env);
    const res = await handleStripeWebhook(
      signedRequest(stripeEvent("evt_cleared", "checkout.session.async_payment_succeeded", SESSION)),
      env,
    );
    expect(((await res.json()) as { issued: unknown }).issued).toMatchObject({ delivered_to: "family@example.com" });
    expect(await count(env.DB, "select count(*) as n from licenses where status = 'active'")).toBe(1);
    expect(sendSpy).toHaveBeenCalledTimes(1);
  });

  it("nothing owed (no_payment_required) is issued", async () => {
    const env = makeEnv();
    await handleStripeWebhook(
      signedRequest(stripeEvent("evt_free", "checkout.session.completed", { ...SESSION, payment_status: "no_payment_required" })),
      env,
    );
    expect(await count(env.DB, "select count(*) as n from licenses")).toBe(1);
  });
});
