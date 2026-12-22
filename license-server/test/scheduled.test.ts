/**
 * The invocation guard for the reconciliation: the REAL scheduled handler
 * (src/index.ts) syncs every Bede subscription on the tick in the first
 * quarter of an hour, and not on the other ticks or the daily cron. A
 * reconciliation nothing calls would leave every lost webhook lost, with all
 * of test/reconcile.test.ts still green.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";
import worker from "../src/index";
import type { Env } from "../src/types";
import { createTestD1 } from "./helpers/d1sqlite";
import { StripeFake, fakeSubscription } from "./helpers/stripe_fake";
import { VECTOR } from "./vectors/cross-language";

const { sendSpy } = vi.hoisted(() => ({ sendSpy: vi.fn(async (_input: { to: string }) => {}) }));
vi.mock("../src/email/resend", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../src/email/resend")>();
  return { ...actual, createResendClient: vi.fn(() => ({ send: sendSpy })) };
});

function makeEnv(): Env {
  return {
    DB: createTestD1(),
    STRIPE_SECRET_KEY: "sk_test_fake",
    ED25519_PRIVATE_KEY: VECTOR.private_key_pem,
    RESEND_API_KEY: "re_test",
    RESEND_FROM_ADDRESS: "Bede <licenses@bede.example>",
  } as Env;
}

const tick = (minute: number) =>
  ({ cron: "*/15 * * * *", scheduledTime: Date.UTC(2026, 11, 19, 10, minute), noRetry() {} }) as unknown as ScheduledController;
const licences = async (env: Env) => (await env.DB.prepare("select count(*) as n from licenses").first<{ n: number }>())!.n;

let stripe: StripeFake;
beforeEach(() => {
  sendSpy.mockClear();
  stripe = new StripeFake().install();
  stripe.put(fakeSubscription({ id: "sub_lost" }));
});

describe("the scheduled handler runs the reconciliation", () => {
  it("syncs from Stripe on the tick in the first quarter of the hour", async () => {
    const env = makeEnv();
    await worker.scheduled(tick(0), env);
    expect(await licences(env)).toBe(1);
    expect(await env.DB.prepare("select outcome from reconciliation_runs where scope = 'stripe'").first()).toEqual({ outcome: "ok" });
  });

  it("does not call Stripe on the other ticks", async () => {
    const env = makeEnv();
    await worker.scheduled(tick(30), env);
    expect(stripe.calls).toEqual([]);
    expect(await licences(env)).toBe(0);
  });

  it("the daily 14:00 cron sends reminders only, so the reconciliation runs once with the 15-minute tick", async () => {
    const env = makeEnv();
    const daily = { cron: "0 14 * * *", scheduledTime: Date.UTC(2026, 11, 19, 14, 0), noRetry() {} } as unknown as ScheduledController;
    await worker.scheduled(daily, env);
    expect(await env.DB.prepare("select count(*) as n from reconciliation_runs").first()).toEqual({ n: 0 });
    await worker.scheduled(tick(0), env);
    expect(await env.DB.prepare("select count(*) as n from reconciliation_runs where scope = 'stripe'").first()).toEqual({ n: 1 });
  });
});
