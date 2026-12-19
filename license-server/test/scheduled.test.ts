/**
 * The invocation guard for the reconciliation: the REAL scheduled handler
 * (src/index.ts) runs it on every tick, and the Stripe pass only on the tick in
 * the first quarter of an hour. A reconciliation nothing calls would leave every
 * stuck purchase stuck, with all of test/reconcile.test.ts still green.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";
import worker from "../src/index";
import type { Env } from "../src/types";
import { createTestD1 } from "./helpers/d1sqlite";
import { VECTOR } from "./vectors/cross-language";
import { beginFulfilment, markFailed } from "../src/fulfilment";

const { sendSpy } = vi.hoisted(() => ({ sendSpy: vi.fn(async (_input: { to: string }) => {}) }));
vi.mock("../src/email/resend", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../src/email/resend")>();
  return { ...actual, createResendClient: vi.fn(() => ({ send: sendSpy })) };
});

function makeEnv(): Env {
  return {
    DB: createTestD1(),
    ED25519_PRIVATE_KEY: VECTOR.private_key_pem,
    RESEND_API_KEY: "re_test",
    RESEND_FROM_ADDRESS: "Bede <licenses@bede.example>",
    STRIPE_PRICE_ID_ANNUAL: "price_test_family",
  } as Env;
}

async function stuck(env: Env): Promise<void> {
  const begun = await beginFulfilment(env.DB, {
    kind: "issue",
    source: "webhook",
    provider: "stripe",
    externalSubscriptionId: "sub_1",
    priceId: "price_test_family",
    customerEmail: "family@example.com",
    nowIso: "2026-01-01T00:00:00.000Z",
  });
  await markFailed(env.DB, begun.operationId, "database_error", "2026-01-01T00:00:00.000Z");
}

const tick = (minute: number) =>
  ({ cron: "*/15 * * * *", scheduledTime: Date.UTC(2026, 11, 19, 10, minute), noRetry() {} }) as unknown as ScheduledController;

beforeEach(() => sendSpy.mockClear());

describe("the scheduled handler runs the reconciliation", () => {
  it("retries a stuck purchase on an ordinary tick, without the hourly Stripe pass", async () => {
    const env = makeEnv();
    await stuck(env);
    await worker.scheduled(tick(30), env);
    // The retry ran: with no Stripe key it cannot confirm the subscription is
    // still live, so it issues nothing and records why (src/reconcile.ts).
    expect(await env.DB.prepare("select count(*) as n from licenses").bind().first()).toEqual({ n: 0 });
    expect(await env.DB.prepare("select attempts, error_code from fulfilments").bind().first()).toEqual({
      attempts: 2,
      error_code: "subscription_check_unavailable",
    });
    expect(await env.DB.prepare("select scope from reconciliation_runs order by scope").bind().all()).toEqual({
      results: [{ scope: "local" }],
    });
  });

  it("the daily 14:00 cron sends reminders only, so the reconciliation and its alert do not run twice with the 15-minute tick", async () => {
    const env = makeEnv();
    await stuck(env);
    const daily = { cron: "0 14 * * *", scheduledTime: Date.UTC(2026, 11, 19, 14, 0), noRetry() {} } as unknown as ScheduledController;
    await worker.scheduled(daily, env);
    expect(await env.DB.prepare("select count(*) as n from reconciliation_runs").bind().first()).toEqual({ n: 0 });
    expect(await env.DB.prepare("select count(*) as n from licenses").bind().first()).toEqual({ n: 0 });
    // The 15-minute tick at the same minute does the reconciliation, once.
    await worker.scheduled(tick(0), env);
    expect(await env.DB.prepare("select count(*) as n from reconciliation_runs where scope = 'stripe'").bind().first()).toEqual({ n: 1 });
  });

  it("adds the Stripe pass on the tick in the first quarter of the hour", async () => {
    const env = makeEnv();
    await worker.scheduled(tick(0), env);
    // No STRIPE_SECRET_KEY here, so the pass records not_configured and makes no request.
    expect(
      await env.DB.prepare("select scope, outcome from reconciliation_runs where scope = 'stripe'").bind().first(),
    ).toEqual({ scope: "stripe", outcome: "not_configured" });
  });
});
