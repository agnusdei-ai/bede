/**
 * Second review of the sync step: interrupted issuance and delivery, money
 * that has not arrived, a cancellation overlapping an issuance, and a stale
 * read lifting a dunning revocation.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";
import { syncSubscription, type SubscriptionState } from "../src/sync";
import { retryUndelivered } from "../src/delivery";
import { setStripeFactoryForTests } from "../src/stripe_client";
import type { Env } from "../src/types";
import { createTestD1 } from "./helpers/d1sqlite";
import { StripeFake, fakeSubscription, type FakeSubscription } from "./helpers/stripe_fake";
import { VECTOR } from "./vectors/cross-language";

const { sendSpy } = vi.hoisted(() => ({ sendSpy: vi.fn(async (_input: { to: string }) => ({ id: "m" }) as unknown) }));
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
    OPERATOR_ALERT_EMAIL: "ops@bede.example",
  } as Env;
}
const licences = async (env: Env) =>
  (await env.DB.prepare("select id, status, revoked_by from licenses").all<{ id: string; status: string; revoked_by: string | null }>()).results ?? [];
const keyEmails = () => sendSpy.mock.calls.filter(([m]) => m.to === "family@example.com").length;
const sync = (env: Env, state?: SubscriptionState) =>
  syncSubscription(env, "sub_1", state === undefined ? { actor: "provider_webhook" } : { actor: "provider_webhook", state });

const live: SubscriptionState = {
  id: "sub_1", status: "active", plan: "family_annual", customerId: "cus_1", customerEmail: "family@example.com",
  currentPeriodEnd: 1_900_000_000, latestInvoicePaid: true,
};
const cancelled: SubscriptionState = { ...live, status: "canceled" };

let stripe: StripeFake;
beforeEach(() => {
  sendSpy.mockReset();
  sendSpy.mockImplementation(async () => ({ id: "m" }));
  stripe = new StripeFake().install();
});

describe("interrupted issuance or delivery", () => {
  it("a failed send is delivered by the delivery retry, and a second sync mints no second licence", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1" }));
    sendSpy.mockRejectedValueOnce(new Error("Resend delivery failed (503)"));
    expect((await sync(env)).outcome).toBe("issued");
    expect(keyEmails()).toBe(1);
    await sync(env);
    expect(await licences(env)).toHaveLength(1);
    await env.DB.prepare("update license_deliveries set next_attempt_at = ?").bind(new Date(Date.now() - 1000).toISOString()).run();
    expect((await retryUndelivered(env, new Date().toISOString())).sent).toBe(1);
    expect(keyEmails()).toBe(2);
  });

  it("a sync that died after the insert and before the email is finished by the next sync, once", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1" }));
    await sync(env);
    // As if the Worker stopped before the delivery ledger row was written.
    await env.DB.prepare("delete from license_deliveries").run();
    sendSpy.mockClear();
    await sync(env);
    await sync(env);
    expect(keyEmails()).toBe(1);
    expect(await licences(env)).toHaveLength(1);
  });
});

describe("only money that has arrived issues a licence", () => {
  it("an active subscription whose latest invoice is still open issues nothing, then issues once it is paid", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1", invoice: "open" }));
    expect((await sync(env)).outcome).toBe("awaiting_payment");
    expect(await licences(env)).toHaveLength(0);
    expect(stripe.calls).toContain("subscriptions.retrieve sub_1");
    stripe.put(fakeSubscription({ id: "sub_1", invoice: "paid" }));
    expect((await sync(env)).outcome).toBe("issued");
  });

  it("a latest invoice with nothing due cannot issue a paid license", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1", invoice: "free" }));
    expect((await sync(env)).outcome).toBe("awaiting_payment");
  });

  it("the retrieve expands the latest invoice", async () => {
    const env = makeEnv();
    const seen: unknown[] = [];
    setStripeFactoryForTests(() => ({
      subscriptions: { retrieve: async (_id: string, params: unknown) => { seen.push(params); return fakeSubscription({ id: "sub_1" }); } },
    }) as never);
    await sync(env);
    expect(seen[0]).toEqual({ expand: ["customer", "latest_invoice"] });
  });
});

describe("a cancellation overlapping an issuance", () => {
  it("injected overlapping states: no active licence and no key email", async () => {
    const env = makeEnv();
    await Promise.all([sync(env, live), sync(env, cancelled)]);
    expect((await licences(env)).filter((l) => l.status === "active")).toEqual([]);
    expect(keyEmails()).toBe(0);
  });

  it("the cancelled sync running first, then a stale active one: nothing issued", async () => {
    const env = makeEnv();
    await Promise.all([sync(env, cancelled), sync(env, live)]);
    expect((await licences(env)).filter((l) => l.status === "active")).toEqual([]);
  });

  it("cancelled while the first sync is in flight: no active licence; a key email at most before the revoke", async () => {
    const env = makeEnv();
    let release!: () => void;
    const gate = new Promise<void>((r) => (release = r));
    let current: FakeSubscription = fakeSubscription({ id: "sub_1", customerId: "cus_1" });
    let calls = 0;
    setStripeFactoryForTests(() => ({
      subscriptions: {
        retrieve: async () => {
          calls += 1;
          const snapshot = structuredClone(current);
          if (calls === 1) {
            // The first sync has read active; now the subscription is cancelled.
            current = fakeSubscription({ id: "sub_1", customerId: "cus_1", status: "canceled" });
            await gate;
          }
          return snapshot;
        },
      },
    }) as never);
    const first = sync(env);
    await new Promise((r) => setTimeout(r, 0));
    const second = sync(env); // reads canceled while the first is still in flight
    await second;
    release();
    await first;
    expect((await licences(env)).filter((l) => l.status === "active")).toEqual([]);
    expect(keyEmails()).toBe(0);
  });
});

/** A D1 whose statements can run a hook just before or just after the
 * licence insert, standing in for a cancellation synced at that moment. */
function withHook(env: Env, when: "before" | "after", hook: () => void): Env {
  const db = env.DB;
  const wrapped = {
    prepare(sql: string) {
      const stmt = db.prepare(sql);
      if (!sql.includes("insert into licenses")) return stmt;
      const run = async (bound: D1PreparedStatement) => {
        if (when === "before") hook();
        const result = await bound.run();
        if (when === "after") hook();
        return result;
      };
      return { bind: (...args: unknown[]) => { const b = stmt.bind(...args); return { ...b, run: () => run(b) }; } };
    },
  } as unknown as D1Database;
  return { ...env, DB: wrapped };
}

function endSub(env: Env): () => void {
  return () =>
    void env.DB.prepare(
      "insert into ended_subscriptions (payment_provider, external_subscription_id, status, ended_at) values ('stripe', 'sub_1', 'canceled', 'now')",
    ).run();
}

describe("the two points a cancellation can land during an issuance", () => {
  it("recorded just before the licence insert: the insert does not happen at all", async () => {
    const env = makeEnv();
    expect((await sync(withHook(env, "before", endSub(env)), live)).outcome).toBe("ended");
    expect(await licences(env)).toEqual([]);
    expect(keyEmails()).toBe(0);
  });

  it("recorded just after the licence insert: the same sync revokes it and sends nothing", async () => {
    const env = makeEnv();
    expect((await sync(withHook(env, "after", endSub(env)), live)).outcome).toBe("ended");
    expect(await licences(env)).toEqual([expect.objectContaining({ status: "revoked", revoked_by: "provider_cancelled" })]);
    expect(keyEmails()).toBe(0);
  });
});

describe("a stale read and a dunning revocation", () => {
  it("is lifted only when the latest invoice is paid", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1" }));
    await sync(env);
    stripe.put(fakeSubscription({ id: "sub_1", status: "unpaid", invoice: "open" }));
    await sync(env);
    stripe.put(fakeSubscription({ id: "sub_1", status: "active", invoice: "open", periodEnd: 1_950_000_000 }));
    expect((await sync(env)).outcome).not.toBe("reactivated");
    expect((await licences(env))[0]).toMatchObject({ status: "revoked", revoked_by: "provider_dunning" });
    stripe.put(fakeSubscription({ id: "sub_1", status: "active", invoice: "paid", periodEnd: 1_950_000_000 }));
    expect((await sync(env)).outcome).toBe("reactivated");
  });
});
