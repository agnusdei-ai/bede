/**
 * Refunds and disputes (src/billing/holds.ts): a hold, recorded and alerted,
 * never an automatic revocation while the owner's decision is pending.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Env } from "../../src/types";
import type { PaymentEvent } from "../../src/adapters/base";
import { createTestD1 } from "../helpers/d1sqlite";
import { applyHold, type HoldDeps } from "../../src/billing/holds";
import { REFUND_AND_DISPUTE_POLICY } from "../../src/billing/refund_policy";
import { extendLicenseForRenewal } from "../../src/license/issue";
import { handleOperator } from "../../src/routes/operator";
import { createSlidingWindowLimiter } from "../../src/ratelimit";

const { sendSpy } = vi.hoisted(() => ({
  sendSpy: vi.fn<(input: { to: string; subject: string; html: string }) => Promise<void>>(),
}));
vi.mock("../../src/email/resend", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../src/email/resend")>();
  return { ...actual, createResendClient: vi.fn(() => ({ send: sendSpy })) };
});

const ALERTS = "operator@example.invalid";
/** A customer Bede already knows is never looked up in Stripe. */
const NEVER_ASKED = async (): Promise<boolean> => {
  throw new Error("customerHasBedeSubscription should not be asked");
};
const QUIET = { info: () => {}, error: () => {} };

function makeEnv(): Env {
  return {
    DB: createTestD1(),
    RESEND_API_KEY: "re_test",
    RESEND_FROM_ADDRESS: "Bede <licenses@bede.example>",
    OPERATOR_ALERT_EMAIL: ALERTS,
    OPERATOR_TOKEN: "tok",
  } as Env;
}

async function seed(env: Env): Promise<void> {
  await env.DB.prepare("insert into customers (id, email, created_at) values ('c1', 'family@example.com', '2026-10-01T00:00:00Z')").bind().run();
  await env.DB.prepare(
    `insert into licenses (id, customer_id, tier, seats, max_activations, status, valid_until,
       payment_provider, external_customer_id, external_subscription_id, license_key, created_at)
     values ('lic_1', 'c1', 'core', 6, 2, 'active', '2027-01-01T00:00:00.000Z', 'stripe', 'cus_1', 'sub_1', 'key-secret-0001', '2026-10-01T00:00:00Z')`,
  ).bind().run();
}

const refund: PaymentEvent = {
  external_event_id: "evt_r",
  type: "charge_refunded",
  customer_email: "",
  external_customer_id: "cus_1",
  external_subscription_id: "",
  tier: "core",
  seats: 6,
  provider: "stripe",
  external_charge_id: "ch_1",
  refund_full: true,
};

const dispute: PaymentEvent = {
  ...refund,
  external_event_id: "evt_d",
  type: "charge_disputed",
  external_customer_id: "",
  external_dispute_id: "dp_1",
};

async function row(env: Env) {
  return (await env.DB.prepare("select status, revoked_by, hold_reason, hold_operation_id from licenses where id = 'lic_1'").bind().first<{
    status: string;
    revoked_by: string | null;
    hold_reason: string | null;
    hold_operation_id: string | null;
  }>())!;
}

beforeEach(() => {
  sendSpy.mockReset();
  sendSpy.mockResolvedValue(undefined);
});

describe("refunds and disputes", () => {
  it("the policy is hold for both until the owner decides (flipping it must change this test)", () => {
    expect(REFUND_AND_DISPUTE_POLICY).toEqual({ refund: "hold", dispute: "hold" });
  });

  it("a refund places a hold, records it, alerts without customer data, and leaves the licence active", async () => {
    const env = makeEnv();
    await seed(env);
    const result = await applyHold(env, refund);
    expect(result).toMatchObject({ held: 1, revoked: 0, unresolved: false });
    expect(await row(env)).toMatchObject({ status: "active", hold_reason: "refund", hold_operation_id: result.operationId });
    const alert = sendSpy.mock.calls[0]![0];
    expect(alert.to).toBe(ALERTS);
    expect(alert.html).toContain(result.operationId);
    expect(alert.html).not.toMatch(/family@example\.com|key-secret|cus_1|ch_1/);
  });

  it("a dispute finds the customer from the charge and places a dispute hold", async () => {
    const env = makeEnv();
    await seed(env);
    const deps: HoldDeps = { retrieveChargeCustomer: vi.fn(async () => "cus_1"), customerHasBedeSubscription: NEVER_ASKED };
    await applyHold(env, dispute, REFUND_AND_DISPUTE_POLICY, deps);
    expect(deps.retrieveChargeCustomer).toHaveBeenCalledWith("ch_1");
    expect((await row(env)).hold_reason).toBe("dispute");
  });

  it("a dispute whose charge cannot be read (403) is recorded as unresolved and alerted, and holds nothing", async () => {
    const env = makeEnv();
    await seed(env);
    const deps: HoldDeps = {
      retrieveChargeCustomer: async () => {
        throw Object.assign(new Error("forbidden"), { statusCode: 403 });
      },
      customerHasBedeSubscription: NEVER_ASKED,
    };
    const result = await applyHold(env, dispute, REFUND_AND_DISPUTE_POLICY, deps);
    expect(result.unresolved).toBe(true);
    expect((await row(env)).hold_reason).toBeNull();
    const ledger = await env.DB.prepare("select action, outcome, provider_detail from billing_events").bind().first<{ action: string; outcome: string; provider_detail: string }>();
    expect(ledger).toEqual({ action: "dispute_opened", outcome: "pending", provider_detail: "customer_unresolved" });
    expect(sendSpy).toHaveBeenCalledTimes(1);
  });

  it("a renewal does not clear a hold", async () => {
    const env = makeEnv();
    await seed(env);
    await applyHold(env, refund);
    await extendLicenseForRenewal({
      db: env.DB,
      event: { ...refund, type: "subscription_renewed", external_subscription_id: "sub_1", term_end: "2028-01-01T00:00:00.000Z" },
      logger: QUIET,
      fallbackTermDays: 365,
    });
    expect((await row(env)).hold_reason).toBe("refund");
  });

  it("with automatic revocation turned on, the licence is revoked administratively and a renewal leaves it revoked", async () => {
    const env = makeEnv();
    await seed(env);
    await applyHold(env, refund, { refund: "revoke", dispute: "hold" });
    expect(await row(env)).toMatchObject({ status: "revoked", revoked_by: "refund" });
    await extendLicenseForRenewal({
      db: env.DB,
      event: { ...refund, type: "subscription_renewed", external_subscription_id: "sub_1", term_end: "2028-01-01T00:00:00.000Z" },
      logger: QUIET,
      fallbackTermDays: 365,
    });
    expect((await row(env)).status).toBe("revoked");
  });

  it("the operator sees held licences and releases a hold, which is recorded", async () => {
    const env = makeEnv();
    await seed(env);
    await applyHold(env, refund);
    const limiter = createSlidingWindowLimiter();
    const req = (path: string, method = "GET") =>
      new Request(`https://license.example.com${path}`, { method, headers: { authorization: "Bearer tok", "cf-connecting-ip": "203.0.113.9" } });
    const listed = (await (await handleOperator(req("/operator/licenses?hold=1"), env, limiter)).json()) as { licenses: { id: string; hold_reason: string }[] };
    expect(listed.licenses.map((l) => [l.id, l.hold_reason])).toEqual([["lic_1", "refund"]]);
    const released = await handleOperator(req("/operator/licenses/lic_1/release-hold", "POST"), env, limiter);
    expect(released.status).toBe(200);
    expect((await row(env)).hold_reason).toBeNull();
    const ledger = await env.DB.prepare("select actor_kind from billing_events where action = 'license_hold_released'").bind().first<{ actor_kind: string }>();
    expect(ledger!.actor_kind).toBe("operator");
    const empty = (await (await handleOperator(req("/operator/licenses?hold=1"), env, limiter)).json()) as { licenses: unknown[] };
    expect(empty.licenses).toHaveLength(0);
    expect((await handleOperator(req("/operator/licenses/lic_1/release-hold", "POST"), env, limiter)).status).toBe(409);
  });
});

describe("a refund or dispute on another product sharing the Stripe account", () => {
  async function counts(env: Env) {
    const n = async (sql: string) => (await env.DB.prepare(sql).bind().first<{ n: number }>())!.n;
    return {
      flags: await n("select count(*) as n from customer_billing_flags"),
      ledger: await n("select count(*) as n from billing_events"),
    };
  }
  function envWithPrice(): Env {
    return { ...makeEnv(), STRIPE_PRICE_ID_ANNUAL: "price_family" } as Env;
  }

  it("a customer with no Bede licence, purchase or subscription: no flag, no ledger row, no alert", async () => {
    const env = envWithPrice();
    await seed(env); // cus_1 is Bede's; cus_bakery is not
    const asked = vi.fn(async (_c: string, prices: readonly string[]) => {
      expect(prices).toEqual(["price_family"]);
      return false;
    });
    const result = await applyHold(env, { ...refund, external_customer_id: "cus_bakery" }, REFUND_AND_DISPUTE_POLICY, {
      retrieveChargeCustomer: async () => null,
      customerHasBedeSubscription: asked,
    });
    expect(asked).toHaveBeenCalledWith("cus_bakery", ["price_family"]);
    expect(result).toMatchObject({ held: 0, unresolved: false, notBede: true });
    expect(await counts(env)).toEqual({ flags: 0, ledger: 0 });
    expect(sendSpy).not.toHaveBeenCalled();
    expect((await row(env)).hold_reason).toBeNull();
  });

  it("a later Bede purchase by that customer is not held for the other product's refund", async () => {
    const env = envWithPrice();
    await applyHold(env, { ...refund, external_customer_id: "cus_bakery" }, REFUND_AND_DISPUTE_POLICY, {
      retrieveChargeCustomer: async () => null,
      customerHasBedeSubscription: async () => false,
    });
    const { holdIfCustomerFlagged } = await import("../../src/billing/holds");
    await env.DB.prepare("insert into customers (id, email, created_at) values ('c2', 'b@example.com', '2026-10-01T00:00:00Z')").bind().run();
    await env.DB.prepare(
      `insert into licenses (id, customer_id, tier, seats, max_activations, status, valid_until,
         payment_provider, external_customer_id, external_subscription_id, license_key, created_at)
       values ('lic_2', 'c2', 'core', 6, 2, 'active', '2027-01-01T00:00:00.000Z', 'stripe', 'cus_bakery', 'sub_2', 'k2', '2026-10-01T00:00:00Z')`,
    ).bind().run();
    expect(await holdIfCustomerFlagged(env, "lic_2", "cus_bakery", "provider_webhook")).toEqual({ held: false, revoked: false });
  });

  it("a guest charge (no customer at all) is another product's: nothing stored, no alert", async () => {
    const env = envWithPrice();
    const result = await applyHold(env, { ...dispute, external_customer_id: "" }, REFUND_AND_DISPUTE_POLICY, {
      retrieveChargeCustomer: async () => null,
      customerHasBedeSubscription: NEVER_ASKED,
    });
    expect(result).toMatchObject({ unresolved: false, notBede: true });
    expect(await counts(env)).toEqual({ flags: 0, ledger: 0 });
    expect(sendSpy).not.toHaveBeenCalled();
  });

  it("a Bede purchase still being fulfilled is recognised without asking Stripe", async () => {
    const env = envWithPrice();
    await env.DB.prepare(
      `insert into fulfilments (operation_id, payment_provider, kind, source, external_subscription_id, external_customer_id, state, created_at, updated_at)
       values ('op_x', 'stripe', 'issue', 'webhook', 'sub_9', 'cus_new', 'failed', '2026-10-01T00:00:00Z', '2026-10-01T00:00:00Z')`,
    ).bind().run();
    await applyHold(env, { ...refund, external_customer_id: "cus_new" }, REFUND_AND_DISPUTE_POLICY, {
      retrieveChargeCustomer: async () => null,
      customerHasBedeSubscription: NEVER_ASKED,
    });
    expect((await counts(env)).flags).toBe(1);
  });

  it("a cancellation tombstone alone is not a sign of a Bede customer (written for any product's ended subscription)", async () => {
    const env = envWithPrice();
    await env.DB.prepare(
      `insert into fulfilments (operation_id, payment_provider, kind, source, external_subscription_id, external_customer_id, state, error_code, attempts, created_at, updated_at)
       values ('op_t', 'stripe', 'issue', 'webhook', 'sub_bakery', 'cus_bakery', 'failed', 'ended_before_checkout', 0, '2026-10-01T00:00:00Z', '2026-10-01T00:00:00Z')`,
    ).bind().run();
    const asked = vi.fn(async () => false);
    await applyHold(env, { ...refund, external_customer_id: "cus_bakery" }, REFUND_AND_DISPUTE_POLICY, {
      retrieveChargeCustomer: async () => null,
      customerHasBedeSubscription: asked,
    });
    expect(asked).toHaveBeenCalledTimes(1);
    expect((await counts(env)).flags).toBe(0);
  });

  it("with no price configured, Stripe is still asked (with no prices), and a customer it says is not Bede's is ignored", async () => {
    const env = makeEnv(); // no STRIPE_PRICE_ID_ANNUAL, as production and staging ship
    await seed(env);
    const asked = vi.fn(async (_c: string, prices: readonly string[]) => {
      expect(prices).toEqual([]);
      return false;
    });
    const result = await applyHold(env, { ...refund, external_customer_id: "cus_bakery" }, REFUND_AND_DISPUTE_POLICY, {
      retrieveChargeCustomer: async () => null,
      customerHasBedeSubscription: asked,
    });
    expect(asked).toHaveBeenCalledTimes(1);
    expect(result).toMatchObject({ held: 0, unresolved: false, notBede: true });
    expect(await counts(env)).toEqual({ flags: 0, ledger: 0 });
    expect(sendSpy).not.toHaveBeenCalled();
    // A customer Bede does hold a licence for is still held, price or not.
    const ours = await applyHold(env, refund, REFUND_AND_DISPUTE_POLICY, {
      retrieveChargeCustomer: async () => null,
      customerHasBedeSubscription: NEVER_ASKED,
    });
    expect(ours.held).toBe(1);
  });

  it("when Stripe cannot say, it records conservatively (a missed hold is worse than a spare one)", async () => {
    const env = envWithPrice();
    const result = await applyHold(env, { ...refund, external_customer_id: "cus_unknown" }, REFUND_AND_DISPUTE_POLICY, {
      retrieveChargeCustomer: async () => null,
      customerHasBedeSubscription: async () => {
        throw new Error("stripe down");
      },
    });
    expect(result.notBede).toBeUndefined();
    expect((await counts(env)).flags).toBe(1);
    expect(sendSpy).toHaveBeenCalledTimes(1);
  });
});
