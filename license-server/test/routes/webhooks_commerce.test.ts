/**
 * Commerce correctness on the webhook path, over real SQLite:
 *
 *   A. a failure after the claim no longer loses a paid licence;
 *   B. a renewal does not undo an administrative revocation;
 *   C. refunds and disputes place a hold (never an automatic revocation);
 *   F. one opaque operation id traces payment -> licence -> delivery;
 *   I. a payload older than API version 2025-03-31.basil is refused loudly;
 *   J. customer.subscription.updated (cancel_at_period_end) is not a revocation.
 *
 * Each case below was checked to fail when its change is reverted (see the PR).
 */

import { createHmac } from "node:crypto";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { alertIfNeeded } from "../../src/reconcile";
import { handleStripeWebhook } from "../../src/routes/webhooks";
import type { Env } from "../../src/types";
import { createTestD1 } from "../helpers/d1sqlite";
import { VECTOR } from "../vectors/cross-language";

const { sendSpy } = vi.hoisted(() => ({
  sendSpy: vi.fn<(input: { to: string; subject: string; html: string }) => Promise<void>>(),
}));

vi.mock("../../src/email/resend", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../src/email/resend")>();
  return { ...actual, createResendClient: vi.fn(() => ({ send: sendSpy })) };
});

vi.mock("../../src/config", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../src/config")>();
  return {
    ...actual,
    configuredEntitlements: () => [
      {
        priceId: "price_test_family",
        tier: "core" as const,
        seats: 6,
        maxActivations: 2,
        cadence: "annual" as const,
        termDays: 365,
        planName: "Bede Annual Family Membership",
      },
    ],
  };
});

const SECRET = "whsec_test_secret_abcdef0123456789";
const ALERTS = "operator@example.invalid";

function stripeEvent(
  id: string,
  type: string,
  dataObject: Record<string, unknown>,
  apiVersion: string | null = "2025-09-30.clover",
): string {
  return JSON.stringify({
    id,
    object: "event",
    api_version: apiVersion,
    created: Math.floor(Date.now() / 1000),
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
  metadata: { price_id: "price_test_family" },
};

const CYCLE_INVOICE = {
  object: "invoice",
  id: "in_cycle_1",
  billing_reason: "subscription_cycle",
  customer: "cus_test_1",
  customer_email: "family@example.com",
  parent: { type: "subscription_details", subscription_details: { subscription: "sub_test_1" } },
  lines: {
    data: [{ period: { start: 1795000000, end: 1831507200 }, pricing: { price_details: { price: "price_test_family" } } }],
  },
  next_payment_attempt: null,
};

function makeEnv(overrides: Partial<Env> = {}): Env {
  return {
    DB: createTestD1(),
    STRIPE_WEBHOOK_SECRET: SECRET,
    ED25519_PRIVATE_KEY: VECTOR.private_key_pem,
    RESEND_API_KEY: "re_test_key",
    RESEND_FROM_ADDRESS: "Bede <licenses@bede.example>",
    OPERATOR_ALERT_EMAIL: ALERTS,
    ...overrides,
  } as Env;
}

/** A D1 that throws a non-UNIQUE error for the first statements matching
 * `pattern`, then behaves. */
function flakyDb(db: D1Database, pattern: RegExp, times = 1): D1Database {
  let left = times;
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

async function count(db: D1Database, sql: string, ...params: unknown[]): Promise<number> {
  const row = await db.prepare(sql).bind(...params).first<{ n: number }>();
  return row?.n ?? -1;
}

const licenceEmails = () => sendSpy.mock.calls.filter(([input]) => input.to === "family@example.com");
const alertEmails = () => sendSpy.mock.calls.filter(([input]) => input.to === ALERTS);

beforeEach(() => {
  sendSpy.mockReset();
  sendSpy.mockResolvedValue(undefined);
});

describe("A. a failure after the claim no longer loses a paid licence", () => {
  it("a signing key that fails releases the claim, and Stripe's retry issues exactly one licence", async () => {
    const env = makeEnv({ ED25519_PRIVATE_KEY: "-----BEGIN PRIVATE KEY-----\nAAAA\n-----END PRIVATE KEY-----" });
    const payload = stripeEvent("evt_bad_key", "checkout.session.completed", SESSION);
    const first = await handleStripeWebhook(signedRequest(payload), env);
    expect(first.status).toBe(500);
    expect(await count(env.DB, "select count(*) as n from webhook_events")).toBe(0);
    const row = await env.DB.prepare("select state, error_code from fulfilments").bind().first<{ state: string; error_code: string }>();
    expect(row).toEqual({ state: "failed", error_code: "signing_key_invalid" });

    const fixed = { ...env, ED25519_PRIVATE_KEY: VECTOR.private_key_pem } as Env;
    const retry = await handleStripeWebhook(signedRequest(payload), fixed);
    expect(retry.status).toBe(200);
    expect(await count(env.DB, "select count(*) as n from licenses")).toBe(1);
    expect(licenceEmails()).toHaveLength(1);
    const after = await env.DB.prepare("select state, attempts from fulfilments").bind().first<{ state: string; attempts: number }>();
    expect(after).toEqual({ state: "delivered", attempts: 2 });
  });

  it("a database error on the licence insert releases the claim and records database_error", async () => {
    const base = makeEnv();
    const env = { ...base, DB: flakyDb(base.DB, /^\s*insert into licenses/i) } as Env;
    const res = await handleStripeWebhook(signedRequest(stripeEvent("evt_db", "checkout.session.completed", SESSION)), env);
    expect(res.status).toBe(500);
    expect(await count(base.DB, "select count(*) as n from webhook_events")).toBe(0);
    expect(await count(base.DB, "select count(*) as n from licenses")).toBe(0);
    const row = await base.DB.prepare("select state, error_code from fulfilments").bind().first<{ state: string; error_code: string }>();
    expect(row).toEqual({ state: "failed", error_code: "database_error" });
  });

  it("a licence inserted whose delivery never started is delivered once by the retry", async () => {
    const base = makeEnv();
    const env = { ...base, DB: flakyDb(base.DB, /insert into license_deliveries/i) } as Env;
    const payload = stripeEvent("evt_half", "checkout.session.completed", SESSION);
    expect((await handleStripeWebhook(signedRequest(payload), env)).status).toBe(500);
    expect(await count(base.DB, "select count(*) as n from licenses")).toBe(1);
    expect(await count(base.DB, "select count(*) as n from license_deliveries")).toBe(0);
    expect(licenceEmails()).toHaveLength(0);

    const retry = await handleStripeWebhook(signedRequest(payload), env);
    expect(retry.status).toBe(200);
    expect(await count(base.DB, "select count(*) as n from licenses")).toBe(1);
    expect(await count(base.DB, "select count(*) as n from license_deliveries where status = 'sent'")).toBe(1);
    expect(licenceEmails()).toHaveLength(1);
  });

  it("an unmapped price on our own checkout leaves a failed fulfilment row, holding no address", async () => {
    const env = makeEnv();
    const res = await handleStripeWebhook(
      signedRequest(
        stripeEvent("evt_unmapped", "checkout.session.completed", {
          ...SESSION,
          metadata: { price_id: "price_other", bede_checkout: "family" },
        }),
      ),
      env,
    );
    expect(res.status).toBe(200);
    const row = await env.DB
      .prepare("select state, error_code, customer_email from fulfilments")
      .bind()
      .first<{ state: string; error_code: string }>();
    expect(row).toEqual({ state: "failed", error_code: "unmapped_price", customer_email: null });
    expect(await count(env.DB, "select count(*) as n from licenses")).toBe(0);
  });

  it("another product's checkout on the same account stores nothing: no row, no address", async () => {
    const env = makeEnv();
    const res = await handleStripeWebhook(
      signedRequest(stripeEvent("evt_other", "checkout.session.completed", { ...SESSION, metadata: { price_id: "price_other" } })),
      env,
    );
    expect(res.status).toBe(200);
    expect(await count(env.DB, "select count(*) as n from fulfilments")).toBe(0);
    expect(await count(env.DB, "select count(*) as n from customers")).toBe(0);
  });

  it("checkouts with no subscription never share a row keyed on an empty id", async () => {
    const env = makeEnv();
    for (const [id, email] of [
      ["evt_pay_1", "one@example.com"],
      ["evt_pay_2", "two@example.com"],
    ] as const) {
      const res = await handleStripeWebhook(
        signedRequest(
          stripeEvent(id, "checkout.session.completed", {
            ...SESSION,
            subscription: null,
            customer_details: { email },
            payment_status: "paid",
            metadata: { price_id: "price_test_family", bede_checkout: "family" },
          }),
        ),
        env,
      );
      expect(res.status).toBe(200);
    }
    expect(await count(env.DB, "select count(*) as n from fulfilments")).toBe(0);
    expect(await count(env.DB, "select count(*) as n from licenses")).toBe(0);
  });

  it("a cancellation that finds no licence makes the purchase terminal: no retry or late redelivery issues it", async () => {
    const env = makeEnv();
    // The first delivery fails on the licence insert and is left for a retry.
    const flaky = { ...env, DB: flakyDb(env.DB, /insert into licenses/) } as Env;
    expect((await handleStripeWebhook(signedRequest(stripeEvent("evt_buy", "checkout.session.completed", SESSION)), flaky)).status).toBe(500);
    // The family is refunded and the subscription cancelled before any retry.
    const cancelled = await handleStripeWebhook(
      signedRequest(
        stripeEvent("evt_gone", "customer.subscription.deleted", {
          object: "subscription",
          id: "sub_test_1",
          customer: "cus_test_1",
          metadata: {},
        }),
      ),
      env,
    );
    expect(cancelled.status).toBe(200);
    const row = await env.DB.prepare("select state, error_code from fulfilments").bind().first();
    expect(row).toEqual({ state: "failed", error_code: "subscription_not_live" });
    // Stripe redelivers the checkout: nothing is issued.
    const late = await handleStripeWebhook(signedRequest(stripeEvent("evt_buy", "checkout.session.completed", SESSION)), env);
    expect(late.status).toBe(200);
    expect(await count(env.DB, "select count(*) as n from licenses")).toBe(0);
    expect(sendSpy.mock.calls.filter(([i]) => i.to === "family@example.com")).toHaveLength(0);
    const ledger = await env.DB
      .prepare("select outcome from billing_events where action = 'license_issued'")
      .bind()
      .first();
    expect(ledger).toEqual({ outcome: "refused" });
  });

  it("concurrent deliveries of one purchase issue one licence, one row and one email", async () => {
    const env = makeEnv();
    const a = stripeEvent("evt_race_a", "checkout.session.completed", SESSION);
    const b = stripeEvent("evt_race_b", "checkout.session.completed", SESSION);
    const results = await Promise.all([
      handleStripeWebhook(signedRequest(a), env),
      handleStripeWebhook(signedRequest(a), env),
      handleStripeWebhook(signedRequest(b), env),
    ]);
    for (const res of results) expect(res.status).toBe(200);
    expect(await count(env.DB, "select count(*) as n from licenses")).toBe(1);
    expect(await count(env.DB, "select count(*) as n from fulfilments")).toBe(1);
    expect(licenceEmails()).toHaveLength(1);
  });

  it("the issued licence is on the ledger with the provider as the actor and the operation id", async () => {
    const env = makeEnv();
    await handleStripeWebhook(signedRequest(stripeEvent("evt_ledger", "checkout.session.completed", SESSION)), env);
    const op = await env.DB.prepare("select operation_id from fulfilments").bind().first<{ operation_id: string }>();
    const ledger = await env.DB
      .prepare("select action, actor_kind, operation_id from billing_events where action = 'license_issued'")
      .bind()
      .first<{ action: string; actor_kind: string; operation_id: string }>();
    expect(ledger).toEqual({ action: "license_issued", actor_kind: "provider_webhook", operation_id: op!.operation_id });
    const delivery = await env.DB.prepare("select operation_id from license_deliveries").bind().first<{ operation_id: string }>();
    expect(delivery!.operation_id).toBe(op!.operation_id);
  });
});

async function purchased(env: Env): Promise<void> {
  await handleStripeWebhook(signedRequest(stripeEvent("evt_buy", "checkout.session.completed", SESSION)), env);
  sendSpy.mockClear();
}

async function licence(env: Env): Promise<{ status: string; revoked_by: string | null; valid_until: string; hold_reason: string | null }> {
  return (await env.DB
    .prepare("select status, revoked_by, valid_until, hold_reason from licenses")
    .bind()
    .first<{ status: string; revoked_by: string | null; valid_until: string; hold_reason: string | null }>())!;
}

describe("B. a renewal does not undo a revocation", () => {
  it("an operator revoke stays revoked through a paid renewal, which is recorded and alerted", async () => {
    const env = makeEnv();
    await purchased(env);
    await env.DB.prepare("update licenses set status = 'revoked', revoked_by = 'operator'").bind().run();
    const res = await handleStripeWebhook(signedRequest(stripeEvent("evt_cycle", "invoice.paid", CYCLE_INVOICE)), env);
    expect(res.status).toBe(200);
    const row = await licence(env);
    expect(row.status).toBe("revoked");
    expect(row.revoked_by).toBe("operator");
    expect(row.valid_until).toBe(new Date(1831507200 * 1000).toISOString());
    const ledger = await env.DB
      .prepare("select outcome, provider_detail from billing_events where action = 'license_renewed'")
      .bind()
      .first<{ outcome: string; provider_detail: string }>();
    expect(ledger).toEqual({ outcome: "refused", provider_detail: "paid while revoked; status kept" });
    expect(alertEmails()).toHaveLength(1);
    expect(alertEmails()[0]![0].html).not.toContain("family@example.com");
  });

  it("a revocation for a failed payment is lifted by the next paid invoice", async () => {
    const env = makeEnv();
    await purchased(env);
    await handleStripeWebhook(signedRequest(stripeEvent("evt_fail", "invoice.payment_failed", CYCLE_INVOICE)), env);
    expect(await licence(env)).toMatchObject({ status: "revoked", revoked_by: "provider_dunning" });
    await handleStripeWebhook(signedRequest(stripeEvent("evt_paid", "invoice.paid", { ...CYCLE_INVOICE, id: "in_cycle_2" })), env);
    expect(await licence(env)).toMatchObject({ status: "active", revoked_by: null });
    expect(alertEmails()).toHaveLength(0);
  });

  it("an operator revoke on top of a dunning revocation survives the family paying the open invoice", async () => {
    const env = makeEnv({ OPERATOR_TOKEN: "tok" });
    await purchased(env);
    await handleStripeWebhook(signedRequest(stripeEvent("evt_fail", "invoice.payment_failed", CYCLE_INVOICE)), env);
    const { handleOperator } = await import("../../src/routes/operator");
    const { createSlidingWindowLimiter } = await import("../../src/ratelimit");
    const id = (await env.DB.prepare("select id from licenses").bind().first<{ id: string }>())!.id;
    await handleOperator(
      new Request(`https://x.example/operator/licenses/${id}/revoke`, {
        method: "POST",
        headers: { authorization: "Bearer tok", "cf-connecting-ip": "203.0.113.2" },
      }),
      env,
      createSlidingWindowLimiter(),
    );
    await handleStripeWebhook(signedRequest(stripeEvent("evt_paid", "invoice.paid", { ...CYCLE_INVOICE, id: "in_cycle_2" })), env);
    expect(await licence(env)).toMatchObject({ status: "revoked", revoked_by: "operator" });
  });

  it("a cancelled subscription stays revoked through a late paid invoice", async () => {
    const env = makeEnv();
    await purchased(env);
    await handleStripeWebhook(
      signedRequest(stripeEvent("evt_del", "customer.subscription.deleted", { object: "subscription", id: "sub_test_1", customer: "cus_test_1", metadata: {} })),
      env,
    );
    expect(await licence(env)).toMatchObject({ status: "revoked", revoked_by: "provider_cancelled" });
    await handleStripeWebhook(signedRequest(stripeEvent("evt_late", "invoice.paid", CYCLE_INVOICE)), env);
    expect((await licence(env)).status).toBe("revoked");
  });
});

const REFUND = { object: "charge", id: "ch_1", customer: "cus_test_1", refunded: true };

describe("A. a renewal retried after a partial failure adds one term, not two", () => {
  it("no term_end in the invoice: a failure after the extension, then Stripe's retry, extends once", async () => {
    const base = makeEnv();
    await purchased(base);
    const start = (await licence(base)).valid_until;
    // No line periods, so the fallback term applies.
    const noPeriod = { ...CYCLE_INVOICE, lines: { data: [{ pricing: { price_details: { price: "price_test_family" } } }] } };
    const payload = stripeEvent("evt_cycle_np", "invoice.paid", noPeriod);
    // The extension lands, then the bookkeeping after it fails once.
    const env = { ...base, DB: flakyDb(base.DB, /set state = 'issued'/i) } as Env;
    const first = await handleStripeWebhook(signedRequest(payload), env);
    expect(first.status).toBe(500);
    const retry = await handleStripeWebhook(signedRequest(payload), base);
    expect(retry.status).toBe(200);
    const end = (await licence(base)).valid_until;
    const days = (Date.parse(end) - Date.parse(start)) / 86_400_000;
    expect(Math.round(days)).toBe(365);
    // A third delivery of the same invoice changes nothing.
    await handleStripeWebhook(signedRequest(stripeEvent("evt_cycle_np_again", "invoice.paid", noPeriod)), base);
    expect((await licence(base)).valid_until).toBe(end);
  });
});

describe("C. refunds and disputes hold the licence, and never revoke it automatically", () => {
  it("a refund holds the licence, records it, alerts the operator and leaves it active", async () => {
    const env = makeEnv();
    await purchased(env);
    const res = await handleStripeWebhook(signedRequest(stripeEvent("evt_refund", "charge.refunded", REFUND)), env);
    expect(res.status).toBe(200);
    const row = await licence(env);
    expect(row.status).toBe("active");
    expect(row.hold_reason).toBe("refund");
    const actions = await env.DB
      .prepare("select action, actor_kind, operation_id from billing_events where action in ('refund_received', 'license_hold_placed') order by action")
      .bind()
      .all<{ action: string; actor_kind: string; operation_id: string }>();
    const rows = actions.results ?? [];
    expect(rows.map((r) => r.action)).toEqual(["license_hold_placed", "refund_received"]);
    expect(new Set(rows.map((r) => r.actor_kind))).toEqual(new Set(["provider_webhook"]));
    expect(rows[0]!.operation_id).toBe(rows[1]!.operation_id);
    expect(alertEmails()).toHaveLength(1);
    const alert = alertEmails()[0]![0];
    expect(alert.html).not.toMatch(/family@example\.com|cus_test_1|ch_1/);
  });

  it("a later renewal does not clear the hold", async () => {
    const env = makeEnv();
    await purchased(env);
    await handleStripeWebhook(signedRequest(stripeEvent("evt_refund2", "charge.refunded", REFUND)), env);
    await handleStripeWebhook(signedRequest(stripeEvent("evt_cycle2", "invoice.paid", CYCLE_INVOICE)), env);
    expect((await licence(env)).hold_reason).toBe("refund");
  });
});

describe("I. a payload older than API version 2025-03-31.basil is refused loudly", () => {
  it("answers 400 naming the version and writes nothing", async () => {
    const env = makeEnv();
    await purchased(env);
    const before = await count(env.DB, "select count(*) as n from webhook_events");
    const res = await handleStripeWebhook(
      signedRequest(stripeEvent("evt_old", "invoice.paid", { ...CYCLE_INVOICE, parent: undefined, subscription: "sub_test_1" }, "2024-06-20")),
      env,
    );
    expect(res.status).toBe(400);
    expect(await res.json()).toEqual({ error: "unsupported_api_version", api_version: "2024-06-20" });
    expect(await count(env.DB, "select count(*) as n from webhook_events")).toBe(before);
  });

  it("the last version before basil (2025-02-24.acacia) is refused", async () => {
    const env = makeEnv();
    const res = await handleStripeWebhook(
      signedRequest(stripeEvent("evt_acacia", "checkout.session.completed", SESSION, "2025-02-24.acacia")),
      env,
    );
    expect(res.status).toBe(400);
    expect(await res.json()).toEqual({ error: "unsupported_api_version", api_version: "2025-02-24.acacia" });
    expect(await count(env.DB, "select count(*) as n from licenses")).toBe(0);
  });

  it("with no version, a legacy invoice shape is refused too", async () => {
    const env = makeEnv();
    const legacy: Record<string, unknown> = { ...CYCLE_INVOICE, subscription: "sub_test_1" };
    delete legacy["parent"];
    const res = await handleStripeWebhook(signedRequest(stripeEvent("evt_legacy", "invoice.paid", legacy, null)), env);
    expect(res.status).toBe(400);
    expect(await count(env.DB, "select count(*) as n from webhook_events")).toBe(0);
  });

  it("the pinned version and later ones are accepted", async () => {
    for (const version of ["2025-03-31.basil", "2025-09-30.clover"]) {
      const env = makeEnv();
      const res = await handleStripeWebhook(
        signedRequest(stripeEvent(`evt_ok_${version}`, "checkout.session.completed", SESSION, version)),
        env,
      );
      expect(res.status).toBe(200);
      expect(await count(env.DB, "select count(*) as n from licenses")).toBe(1);
    }
  });
});

describe("J. cancel at period end is not a revocation", () => {
  it("customer.subscription.updated with cancel_at_period_end leaves the licence active", async () => {
    const env = makeEnv();
    await purchased(env);
    const res = await handleStripeWebhook(
      signedRequest(stripeEvent("evt_upd", "customer.subscription.updated", { object: "subscription", id: "sub_test_1", cancel_at_period_end: true })),
      env,
    );
    expect(res.status).toBe(200);
    expect(((await res.json()) as { handled: boolean }).handled).toBe(false);
    expect((await licence(env)).status).toBe("active");
  });
});

describe("K. a final payment failure for an invoice already paid does not revoke", () => {
  it("a final failure delivered after the invoice.paid that settled it leaves the licence active, and is recorded", async () => {
    const env = makeEnv();
    await purchased(env);
    await handleStripeWebhook(signedRequest(stripeEvent("evt_paid", "invoice.paid", CYCLE_INVOICE)), env);
    // Stripe delivers the final failure for the same invoice late.
    const res = await handleStripeWebhook(signedRequest(stripeEvent("evt_fail_late", "invoice.payment_failed", CYCLE_INVOICE)), env);
    expect(res.status).toBe(200);
    expect(await licence(env)).toMatchObject({ status: "active", revoked_by: null });
    const ledger = await env.DB
      .prepare("select outcome, provider_detail from billing_events where action = 'license_revoked'")
      .bind()
      .first();
    expect(ledger).toEqual({
      outcome: "refused",
      provider_detail: "final payment failure for an invoice already paid; not revoked",
    });
  });

  it("a final failure for a period the licence already covers does not revoke either", async () => {
    const env = makeEnv();
    await purchased(env);
    await env.DB.prepare("update licenses set valid_until = ?").bind(new Date(1831507200 * 1000).toISOString()).run();
    await handleStripeWebhook(
      signedRequest(stripeEvent("evt_fail_other", "invoice.payment_failed", { ...CYCLE_INVOICE, id: "in_other_invoice" })),
      env,
    );
    expect((await licence(env)).status).toBe("active");
  });
});

describe("L. a revoke landing between the read and the update is reported as still revoked", () => {
  it("an operator re-label of a dunning revocation mid-renewal keeps the licence revoked, records refused and alerts", async () => {
    const env = makeEnv();
    await purchased(env);
    await handleStripeWebhook(signedRequest(stripeEvent("evt_fail", "invoice.payment_failed", CYCLE_INVOICE)), env);
    expect(await licence(env)).toMatchObject({ status: "revoked", revoked_by: "provider_dunning" });
    sendSpy.mockClear();
    // The operator's revoke lands just before extendTo's update.
    const racing = {
      prepare(sql: string) {
        const stmt = env.DB.prepare(sql);
        if (!/returning status/.test(sql)) return stmt;
        const relabel = () =>
          env.DB.prepare("update licenses set revoked_by = 'operator' where status = 'revoked'").bind().run();
        return {
          bind: (...params: unknown[]) => {
            const bound = stmt.bind(...params);
            return {
              ...bound,
              first: async <T>() => {
                await relabel();
                return bound.first<T>();
              },
              run: async () => {
                await relabel();
                return bound.run();
              },
            };
          },
        };
      },
    } as unknown as D1Database;
    const res = await handleStripeWebhook(
      signedRequest(stripeEvent("evt_paid", "invoice.paid", { ...CYCLE_INVOICE, id: "in_cycle_2" })),
      { ...env, DB: racing } as Env,
    );
    expect(res.status).toBe(200);
    expect(await licence(env)).toMatchObject({ status: "revoked", revoked_by: "operator" });
    const ledger = await env.DB
      .prepare("select outcome, provider_detail from billing_events where action = 'license_renewed'")
      .bind()
      .first();
    expect(ledger).toEqual({ outcome: "refused", provider_detail: "paid while revoked; status kept" });
    expect(alertEmails()).toHaveLength(1);
  });
});

describe("M. the first invoice of a subscription is covered by the issue", () => {
  it("a subscription_create invoice.paid with no period end, after the checkout, does not add a second term", async () => {
    const env = makeEnv();
    await purchased(env);
    const start = (await licence(env)).valid_until;
    const first = {
      ...CYCLE_INVOICE,
      id: "in_first",
      billing_reason: "subscription_create",
      lines: { data: [{ pricing: { price_details: { price: "price_test_family" } } }] },
    };
    const res = await handleStripeWebhook(signedRequest(stripeEvent("evt_first_paid", "invoice.paid", first)), env);
    expect(res.status).toBe(200);
    expect((await licence(env)).valid_until).toBe(start);
  });
});

describe("N. another product's renewal on the same Stripe account stores nothing and raises no alarm", () => {
  const OTHER_RENEWAL = {
    ...CYCLE_INVOICE,
    id: "in_other_1",
    customer: "cus_other",
    parent: { type: "subscription_details", subscription_details: { subscription: "sub_other" } },
    lines: {
      data: [{ period: { start: 1795000000, end: 1831507200 }, pricing: { price_details: { price: "price_other_product" } } }],
    },
  };

  it("an invoice.paid on a price we do not sell, for a subscription we hold nothing for, opens no row and sends no alert", async () => {
    const env = makeEnv();
    const res = await handleStripeWebhook(signedRequest(stripeEvent("evt_other_renew", "invoice.paid", OTHER_RENEWAL)), env);
    expect(res.status).toBe(200);
    expect(await count(env.DB, "select count(*) as n from fulfilments")).toBe(0);
    expect(await count(env.DB, "select count(*) as n from billing_events")).toBe(0);
    expect(await alertIfNeeded(env, new Date(Date.now() + 31 * 60_000).toISOString(), null)).toBe("nothing_to_report");
    expect(alertEmails()).toHaveLength(0);
  });

  it("another product's subscription cancelled first (leaving a tombstone), then its open invoice paid: still no row, no alert", async () => {
    const env = makeEnv();
    const deleted = await handleStripeWebhook(
      signedRequest(
        stripeEvent("evt_other_del", "customer.subscription.deleted", {
          object: "subscription",
          id: "sub_other",
          customer: "cus_other",
          metadata: {},
        }),
      ),
      env,
    );
    expect(deleted.status).toBe(200);
    const res = await handleStripeWebhook(signedRequest(stripeEvent("evt_other_late", "invoice.paid", OTHER_RENEWAL)), env);
    expect(res.status).toBe(200);
    expect(await count(env.DB, "select count(*) as n from fulfilments where kind = 'renew'")).toBe(0);
    expect(await alertIfNeeded(env, new Date(Date.now() + 31 * 60_000).toISOString(), null)).toBe("nothing_to_report");
    expect(alertEmails()).toHaveLength(0);
  });

  it("a renewal on an unmapped price for a subscription we DO hold still renews", async () => {
    const env = makeEnv();
    await purchased(env);
    const before = (await licence(env)).valid_until;
    const res = await handleStripeWebhook(
      signedRequest(
        stripeEvent("evt_held_renew", "invoice.paid", {
          ...OTHER_RENEWAL,
          customer: "cus_test_1",
          parent: { type: "subscription_details", subscription_details: { subscription: "sub_test_1" } },
        }),
      ),
      env,
    );
    expect(res.status).toBe(200);
    expect((await licence(env)).valid_until).not.toBe(before);
    expect(await count(env.DB, "select count(*) as n from fulfilments where kind = 'renew' and state = 'issued'")).toBe(1);
  });
});
