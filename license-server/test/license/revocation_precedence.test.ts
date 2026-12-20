/**
 * A dunning revocation is the only kind a paid renewal reverses. An operator
 * revoke, a cancellation, or a refund/dispute revoke landing on a licence
 * already revoked for a failed payment must replace that reason, or the next
 * payment (the family paying the open invoice from Stripe's dunning email, or
 * a delayed redelivery) reactivates the licence with no operator action.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Env } from "../../src/types";
import type { PaymentEvent } from "../../src/adapters/base";
import { createTestD1 } from "../helpers/d1sqlite";
import { extendLicenseForRenewal, revokeLicenseForEvent } from "../../src/license/issue";
import { handleOperator } from "../../src/routes/operator";
import { createSlidingWindowLimiter } from "../../src/ratelimit";
import { applyHold } from "../../src/billing/holds";

const { sendSpy } = vi.hoisted(() => ({
  sendSpy: vi.fn<(input: { to: string; subject: string; html: string }) => Promise<void>>(),
}));
vi.mock("../../src/email/resend", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../src/email/resend")>();
  return { ...actual, createResendClient: vi.fn(() => ({ send: sendSpy })) };
});

const QUIET = { info: () => {}, error: () => {} };

function makeEnv(): Env {
  return {
    DB: createTestD1(),
    OPERATOR_TOKEN: "tok",
    RESEND_API_KEY: "re_test",
    RESEND_FROM_ADDRESS: "Bede <licenses@bede.example>",
    OPERATOR_ALERT_EMAIL: "operator@example.invalid",
  } as Env;
}

async function seed(env: Env): Promise<void> {
  await env.DB.prepare("insert into customers (id, email, created_at) values ('c1', 'family@example.com', '2026-10-01')").bind().run();
  await env.DB.prepare(
    `insert into licenses (id, customer_id, tier, seats, max_activations, status, valid_until,
       payment_provider, external_customer_id, external_subscription_id, license_key, created_at)
     values ('lic_1', 'c1', 'core', 6, 2, 'active', '2027-01-01T00:00:00.000Z', 'stripe', 'cus_1', 'sub_1', 'k', '2026-10-01')`,
  ).bind().run();
}

const base: PaymentEvent = {
  external_event_id: "evt_base",
  type: "payment_failed",
  customer_email: "family@example.com",
  external_customer_id: "cus_1",
  external_subscription_id: "sub_1",
  tier: "core",
  seats: 6,
  provider: "stripe",
};

async function dunningRevoke(env: Env): Promise<void> {
  const out = await revokeLicenseForEvent({
    db: env.DB,
    event: { ...base, external_event_id: "evt_fail", type: "payment_failed", past_dunning: true },
    logger: QUIET,
  });
  expect(out.revoked).toBe(true);
}

async function renew(env: Env) {
  return extendLicenseForRenewal({
    db: env.DB,
    event: { ...base, external_event_id: "evt_paid", type: "subscription_renewed", term_end: "2028-01-01T00:00:00.000Z" },
    logger: QUIET,
    fallbackTermDays: 365,
  });
}

async function licence(env: Env) {
  return env.DB.prepare("select status, revoked_by from licenses where id = 'lic_1'").bind().first<{ status: string; revoked_by: string | null }>();
}

beforeEach(() => {
  sendSpy.mockReset();
  sendSpy.mockResolvedValue(undefined);
});

describe("a stronger revocation replaces a dunning one", () => {
  it("control: a dunning revocation alone is reactivated by the payment", async () => {
    const env = makeEnv();
    await seed(env);
    await dunningRevoke(env);
    expect((await renew(env)).reactivated).toBe(true);
    expect(await licence(env)).toEqual({ status: "active", revoked_by: null });
  });

  it("operator revoke after dunning, then a renewal: stays revoked, and the change of reason is recorded", async () => {
    const env = makeEnv();
    await seed(env);
    await dunningRevoke(env);
    const res = await handleOperator(
      new Request("https://x.example/operator/licenses/lic_1/revoke", {
        method: "POST",
        headers: { authorization: "Bearer tok", "cf-connecting-ip": "203.0.113.9" },
      }),
      env,
      createSlidingWindowLimiter(),
    );
    expect(res.status).toBe(200);
    expect(await licence(env)).toEqual({ status: "revoked", revoked_by: "operator" });
    const ledger = await env.DB
      .prepare("select actor_kind, provider_detail from billing_events where action = 'license_revoked' and actor_kind = 'operator'")
      .bind()
      .first<{ actor_kind: string; provider_detail: string }>();
    expect(ledger?.provider_detail).toContain("replaced provider_dunning");
    const result = await renew(env);
    expect(result.reactivated).toBe(false);
    expect(result.stillRevoked).toBe(true);
    expect(await licence(env)).toEqual({ status: "revoked", revoked_by: "operator" });
  });

  it("a second operator revoke is still a no-op with no ledger row", async () => {
    const env = makeEnv();
    await seed(env);
    const limiter = createSlidingWindowLimiter();
    const revoke = () =>
      handleOperator(
        new Request("https://x.example/operator/licenses/lic_1/revoke", {
          method: "POST",
          headers: { authorization: "Bearer tok", "cf-connecting-ip": "203.0.113.9" },
        }),
        env,
        limiter,
      );
    await revoke();
    await revoke();
    const n = await env.DB.prepare("select count(*) as n from billing_events where action = 'license_revoked'").bind().first<{ n: number }>();
    expect(n?.n).toBe(1);
  });

  it("cancellation after dunning, then a late renewal: stays revoked", async () => {
    const env = makeEnv();
    await seed(env);
    await dunningRevoke(env);
    const cancelled = await revokeLicenseForEvent({
      db: env.DB,
      event: { ...base, external_event_id: "evt_cancel", type: "subscription_cancelled" },
      logger: QUIET,
    });
    expect(cancelled).toMatchObject({ revoked: true, reason: "relabelled", licenseId: "lic_1" });
    expect(await licence(env)).toEqual({ status: "revoked", revoked_by: "provider_cancelled" });
    expect((await renew(env)).stillRevoked).toBe(true);
    expect((await licence(env))?.status).toBe("revoked");
  });

  it("a failed payment never overwrites an operator revocation", async () => {
    const env = makeEnv();
    await seed(env);
    await env.DB.prepare("update licenses set status = 'revoked', revoked_by = 'operator'").bind().run();
    const out = await revokeLicenseForEvent({
      db: env.DB,
      event: { ...base, external_event_id: "evt_fail2", past_dunning: true },
      logger: QUIET,
    });
    expect(out.revoked).toBe(false);
    expect(await licence(env)).toEqual({ status: "revoked", revoked_by: "operator" });
  });

  it("with the revoke policy on, a refund after dunning replaces the reason and a renewal leaves it revoked", async () => {
    const env = makeEnv();
    await seed(env);
    await dunningRevoke(env);
    const held = await applyHold(
      env,
      { ...base, external_event_id: "evt_r", type: "charge_refunded", external_charge_id: "ch_1", refund_full: true },
      { refund: "revoke", dispute: "hold" },
    );
    expect(held.revoked).toBe(1);
    expect(await licence(env)).toEqual({ status: "revoked", revoked_by: "refund" });
    expect((await renew(env)).stillRevoked).toBe(true);
    expect((await licence(env))?.status).toBe("revoked");
  });
});
