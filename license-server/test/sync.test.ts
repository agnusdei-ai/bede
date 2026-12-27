/**
 * syncSubscription: the licence follows the subscription's state in Stripe.
 * Every case goes through the real retrieve call against a Stripe stand-in
 * (test/helpers/stripe_fake.ts), over real SQLite.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";
import { syncSubscription } from "../src/sync";
import type { Env } from "../src/types";
import { createTestD1 } from "./helpers/d1sqlite";
import { StripeFake, fakeSubscription } from "./helpers/stripe_fake";
import { VECTOR } from "./vectors/cross-language";

const { sendSpy } = vi.hoisted(() => ({ sendSpy: vi.fn(async (_input: { to: string; subject: string }) => ({ id: "msg_1" })) }));
vi.mock("../src/email/resend", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../src/email/resend")>();
  return { ...actual, createResendClient: vi.fn(() => ({ send: sendSpy })) };
});

export function makeEnv(overrides: Partial<Env> = {}): Env {
  return {
    DB: createTestD1(),
    STRIPE_SECRET_KEY: "sk_test_fake",
    STRIPE_WEBHOOK_SECRET: "whsec_test",
    ED25519_PRIVATE_KEY: VECTOR.private_key_pem,
    RESEND_API_KEY: "re_test",
    RESEND_FROM_ADDRESS: "Bede <licenses@bede.example>",
    OPERATOR_ALERT_EMAIL: "ops@bede.example",
    ...overrides,
  } as Env;
}

async function licence(env: Env, sub = "sub_1") {
  return await env.DB
    .prepare("select id, status, revoked_by, valid_until, seats, tier from licenses where external_subscription_id = ?")
    .bind(sub)
    .first<{ id: string; status: string; revoked_by: string | null; valid_until: string; seats: number; tier: string }>();
}

async function count(env: Env, table: string): Promise<number> {
  return (await env.DB.prepare(`select count(*) as n from ${table}`).first<{ n: number }>())!.n;
}

const keyEmails = () => sendSpy.mock.calls.filter(([input]) => input.to === "family@example.com").length;

let stripe: StripeFake;
beforeEach(() => {
  sendSpy.mockClear();
  stripe = new StripeFake().install();
});

describe("a live subscription", () => {
  it("issues one licence on the first sync, valid until the current period end, and emails the key", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1", periodEnd: 1_900_000_000 }));
    const result = await syncSubscription(env, "sub_1", { actor: "provider_webhook" });
    expect(result.outcome).toBe("issued");
    const row = await licence(env);
    expect(row).toMatchObject({ status: "active", tier: "core", seats: 6, valid_until: new Date(1_900_000_000_000).toISOString() });
    expect(keyEmails()).toBe(1);
    expect(stripe.calls).toContain("subscriptions.retrieve sub_1");
  });

  it("is idempotent: a second sync of the same state changes nothing and sends nothing", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1" }));
    await syncSubscription(env, "sub_1", { actor: "provider_webhook" });
    const again = await syncSubscription(env, "sub_1", { actor: "system_cron" });
    expect(again.outcome).toBe("unchanged");
    expect(await count(env, "licenses")).toBe(1);
    expect(keyEmails()).toBe(1);
  });

  it("two concurrent syncs of a new subscription make one licence and send one email", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1" }));
    const [a, b] = await Promise.all([
      syncSubscription(env, "sub_1", { actor: "provider_webhook" }),
      syncSubscription(env, "sub_1", { actor: "system_cron" }),
    ]);
    expect([a.outcome, b.outcome].sort()).toEqual(["issued", "unchanged"]);
    expect(await count(env, "licenses")).toBe(1);
    expect(keyEmails()).toBe(1);
  });

  it("only paid active terms can follow a trialing subscription", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1", status: "trialing", periodEnd: 1_900_000_000 }));
    await syncSubscription(env, "sub_1", { actor: "provider_webhook" });
    expect(await licence(env)).toBeNull();
    stripe.put(fakeSubscription({ id: "sub_1", periodEnd: 1_930_000_000 }));
    expect((await syncSubscription(env, "sub_1", { actor: "provider_webhook" })).outcome).toBe("issued");
    expect((await licence(env))!.valid_until).toBe(new Date(1_930_000_000_000).toISOString());
  });

  it("issues from the plan tag, whatever price the subscription was bought on", async () => {
    const env = makeEnv();
    const sub = fakeSubscription({ id: "sub_old", plan: "family_annual" });
    (sub.items.data[0] as Record<string, unknown>)["price"] = { id: "price_from_2025_no_longer_sold", unit_amount: 214_900 };
    stripe.put(sub);
    expect((await syncSubscription(env, "sub_old", { actor: "system_cron" })).outcome).toBe("issued");
    expect((await licence(env, "sub_old"))!.status).toBe("active");
  });

  it("issues nothing to a live subscription whose customer has no email", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1", email: null }));
    expect((await syncSubscription(env, "sub_1", { actor: "system_cron" })).outcome).toBe("incomplete_data");
    expect(await count(env, "licenses")).toBe(0);
  });

  it("holds a licence issued for a customer with a refund on record", async () => {
    const env = makeEnv();
    await env.DB
      .prepare(
        `insert into customer_billing_flags (id, payment_provider, external_customer_id, reason, operation_id, created_at)
         values ('f1', 'stripe', 'cus_sub_1', 'refund', 'op_x', '2026-01-01T00:00:00Z')`,
      )
      .run();
    stripe.put(fakeSubscription({ id: "sub_1" }));
    await syncSubscription(env, "sub_1", { actor: "system_cron" });
    const row = await env.DB.prepare("select hold_reason, status from licenses").first<{ hold_reason: string; status: string }>();
    expect(row).toEqual({ hold_reason: "refund", status: "active" });
  });
});

describe("another product's subscription", () => {
  it("stores nothing at all when the subscription carries no Bede plan tag", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_other", plan: null }));
    expect((await syncSubscription(env, "sub_other", { actor: "provider_webhook" })).outcome).toBe("not_bede");
    for (const table of ["licenses", "customers", "billing_events", "license_deliveries"]) {
      expect(await count(env, table)).toBe(0);
    }
    expect(sendSpy).not.toHaveBeenCalled();
  });

  it("stores nothing for a plan that issues no family licence", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_school", plan: "school_location" }));
    expect((await syncSubscription(env, "sub_school", { actor: "provider_webhook" })).outcome).toBe("unknown_plan");
    expect(await count(env, "licenses")).toBe(0);
  });
});

describe("an ended subscription", () => {
  for (const status of ["canceled", "unpaid", "incomplete_expired"]) {
    it(`a ${status} subscription is never issued`, async () => {
      const env = makeEnv();
      stripe.put(fakeSubscription({ id: "sub_1", status }));
      await syncSubscription(env, "sub_1", { actor: "provider_webhook" });
      expect(await count(env, "licenses")).toBe(0);
      expect(sendSpy).not.toHaveBeenCalled();
    });
  }

  it("revokes a live licence once Stripe says cancelled, and a later sync never reactivates it", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1" }));
    await syncSubscription(env, "sub_1", { actor: "provider_webhook" });
    stripe.put(fakeSubscription({ id: "sub_1", status: "canceled" }));
    expect((await syncSubscription(env, "sub_1", { actor: "provider_webhook" })).outcome).toBe("revoked");
    expect(await licence(env)).toMatchObject({ status: "revoked", revoked_by: "provider_cancelled" });
    expect((await syncSubscription(env, "sub_1", { actor: "system_cron" })).outcome).toBe("unchanged");
    expect((await licence(env))!.status).toBe("revoked");
  });

  it("an unpaid subscription revokes for the failed payment, and paying it reactivates the licence", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1" }));
    await syncSubscription(env, "sub_1", { actor: "provider_webhook" });
    stripe.put(fakeSubscription({ id: "sub_1", status: "unpaid" }));
    await syncSubscription(env, "sub_1", { actor: "provider_webhook" });
    expect(await licence(env)).toMatchObject({ status: "revoked", revoked_by: "provider_dunning" });
    stripe.put(fakeSubscription({ id: "sub_1", status: "active", periodEnd: 1_950_000_000 }));
    expect((await syncSubscription(env, "sub_1", { actor: "provider_webhook" })).outcome).toBe("reactivated");
    expect(await licence(env)).toMatchObject({ status: "active", revoked_by: null });
  });
});

describe("states that change nothing", () => {
  it("past_due keeps the licence as it is while Stripe retries", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1", periodEnd: 1_900_000_000 }));
    await syncSubscription(env, "sub_1", { actor: "provider_webhook" });
    stripe.put(fakeSubscription({ id: "sub_1", status: "past_due", periodEnd: 1_930_000_000 }));
    expect((await syncSubscription(env, "sub_1", { actor: "provider_webhook" })).outcome).toBe("unchanged");
    expect(await licence(env)).toMatchObject({ status: "active", valid_until: new Date(1_900_000_000_000).toISOString() });
  });

  it("an incomplete subscription issues nothing", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1", status: "incomplete" }));
    await syncSubscription(env, "sub_1", { actor: "provider_webhook" });
    expect(await count(env, "licenses")).toBe(0);
  });

  it("a subscription Stripe does not know is not_found and stores nothing", async () => {
    const env = makeEnv();
    expect((await syncSubscription(env, "sub_missing", { actor: "operator" })).outcome).toBe("not_found");
    expect(await count(env, "licenses")).toBe(0);
  });
});

describe("a revocation the provider did not make", () => {
  for (const by of ["operator", "refund", "dispute"]) {
    it(`a licence revoked by ${by} stays revoked when Stripe says active, and the operator is told once per new term`, async () => {
      const env = makeEnv();
      stripe.put(fakeSubscription({ id: "sub_1", periodEnd: 1_900_000_000 }));
      await syncSubscription(env, "sub_1", { actor: "provider_webhook" });
      await env.DB.prepare("update licenses set status = 'revoked', revoked_by = ?").bind(by).run();
      sendSpy.mockClear();
      stripe.put(fakeSubscription({ id: "sub_1", periodEnd: 1_930_000_000 }));
      expect((await syncSubscription(env, "sub_1", { actor: "provider_webhook" })).outcome).toBe("kept_revoked");
      expect(await licence(env)).toMatchObject({ status: "revoked", revoked_by: by });
      await syncSubscription(env, "sub_1", { actor: "system_cron" });
      const alerts = sendSpy.mock.calls.filter(([input]) => input.to === "ops@bede.example");
      expect(alerts).toHaveLength(1);
      expect(alerts[0]![0].subject).toContain("revoked licence");
    });
  }
});

describe("the mode check", () => {
  it("a test key on production is refused before Stripe is asked", async () => {
    const env = makeEnv({ BEDE_ENVIRONMENT: "production", STRIPE_SECRET_KEY: "sk_test_fake" });
    stripe.put(fakeSubscription({ id: "sub_1" }));
    await expect(syncSubscription(env, "sub_1", { actor: "provider_webhook" })).rejects.toThrow(/test Stripe key is refused/);
    expect(stripe.keysSeen).toEqual([]);
    expect(await count(env, "licenses")).toBe(0);
  });
});

describe("renewal recovery clock", () => {
  it("gates online lessons at day seven and requires notice and fault clearance at day thirty", async () => {
    const { handleValidate } = await import("../src/routes/runtime");
    const { createSlidingWindowLimiter } = await import("../src/ratelimit");
    const env = makeEnv({ OPERATOR_TOKEN: "fixture" });
    const due = Math.floor(Date.now()/1000);
    const input = { id: "sub_1", plan: "family_founding_annual" };
    stripe.put(fakeSubscription({ ...input, periodEnd: due }));
    const sync = () => syncSubscription(env, input.id, { actor: "system_cron" });
    await sync();
    const key = await env.DB.prepare("select license_key from licenses").first<{ license_key: string }>();
    const validate = async () => (await handleValidate(new Request("https://test.invalid/v1/validate", {
      method: "POST", body: JSON.stringify({ license_key: key!.license_key, install_id: "host" }),
    }), env, createSlidingWindowLimiter())).json();
    const failed = fakeSubscription({ ...input, status: "unpaid", invoice: "open" });
    Object.assign(failed.items.data[0]!, { current_period_start: due });
    Object.assign(failed.latest_invoice!, { billing_reason: "subscription_cycle", attempted: true,
      collection_method: "charge_automatically", customer: failed.customer.id,
      parent: { subscription_details: { subscription: input.id } }, lines: { data: [{ period: { start: due } }] } });
    stripe.put(failed);
    const now = vi.spyOn(Date, "now");
    const advance = (seconds: number) => now.mockReturnValue((due + seconds) * 1000);
    const { handleOperator } = await import("../src/routes/operator");
    const review = (faultClear: boolean, token = "fixture", invoice = failed.latest_invoice!.id) =>
      handleOperator(new Request("https://test.invalid/operator/subscriptions/sub_1/recovery", {
        method: "POST", headers: { authorization: "Bearer " + token },
        body: JSON.stringify({ invoice, noticeSent: due + 10, faultClear }),
      }), env, createSlidingWindowLimiter());
    const released = () => env.DB.prepare("select released from membership_recovery").first();
    try {
      advance(7 * 86400 - 1);
      await sync();
      expect(await validate()).toMatchObject({ status: "active" });
      advance(7 * 86400);
      await sync();
      expect(await validate()).toMatchObject({ status: "revoked" });
      advance(30 * 86400);
      await sync();
      expect(await released()).toEqual({ released: 0 });
      expect((await review(true, "wrong")).status).toBe(401);
      expect((await review(true, "fixture", "other")).status).toBe(409);
      expect((await review(false)).status).toBe(200);
      await sync();
      expect(await released()).toEqual({ released: 0 });
      expect((await review(true)).status).toBe(200);
      await sync();
      expect(await released()).toEqual({ released: 1 });
    } finally { now.mockRestore(); }
  });
});
