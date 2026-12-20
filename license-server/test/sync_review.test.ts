/**
 * Review fixes for the sync step: a terminal Stripe state is terminal here
 * too, a stale read never moves a licence backwards, and a licence Bede holds
 * is acted on even when its subscription lost its plan tag.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";
import { syncSubscription } from "../src/sync";
import { applyHold } from "../src/billing/holds";
import { handleOperator } from "../src/routes/operator";
import { createSlidingWindowLimiter } from "../src/ratelimit";
import type { Env } from "../src/types";
import { createTestD1 } from "./helpers/d1sqlite";
import { StripeFake, fakeSubscription } from "./helpers/stripe_fake";
import { VECTOR } from "./vectors/cross-language";

const { sendSpy } = vi.hoisted(() => ({ sendSpy: vi.fn(async (_input: { to: string }) => ({ id: "m" })) }));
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
    OPERATOR_TOKEN: "tok",
  } as Env;
}
const row = async (env: Env) =>
  await env.DB.prepare("select id, status, revoked_by, valid_until from licenses").first<{ id: string; status: string; revoked_by: string | null; valid_until: string }>();
const count = async (env: Env) => (await env.DB.prepare("select count(*) as n from licenses").first<{ n: number }>())!.n;
const sync = (env: Env) => syncSubscription(env, "sub_1", { actor: "provider_webhook" });

let stripe: StripeFake;
beforeEach(() => {
  sendSpy.mockClear();
  stripe = new StripeFake().install();
});

describe("a cancelled subscription is terminal", () => {
  it("a stale active read never reactivates a cancelled licence", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1" }));
    await sync(env);
    stripe.put(fakeSubscription({ id: "sub_1", status: "canceled" }));
    await sync(env);
    stripe.put(fakeSubscription({ id: "sub_1" })); // a stale read
    expect((await sync(env)).outcome).not.toBe("reactivated");
    expect(await row(env)).toMatchObject({ status: "revoked", revoked_by: "provider_cancelled" });
  });

  it("an operator revoke replaces provider_cancelled, and a stale active read cannot undo it", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1" }));
    await sync(env);
    stripe.put(fakeSubscription({ id: "sub_1", status: "canceled" }));
    await sync(env);
    const { id } = (await row(env))!;
    const req = new Request(`https://x/operator/licenses/${id}/revoke`, { method: "POST", headers: { authorization: "Bearer tok" } });
    await handleOperator(req, env, createSlidingWindowLimiter());
    expect((await row(env))!.revoked_by).toBe("operator");
    stripe.put(fakeSubscription({ id: "sub_1" }));
    await sync(env);
    expect(await row(env)).toMatchObject({ status: "revoked", revoked_by: "operator" });
  });

  it("a policy revoke for a refund replaces provider_cancelled", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1" }));
    await sync(env);
    stripe.put(fakeSubscription({ id: "sub_1", status: "canceled" }));
    await sync(env);
    await applyHold(
      env,
      { external_event_id: "e", type: "charge_refunded", provider: "stripe", external_customer_id: "cus_sub_1", external_subscription_id: "", external_charge_id: "ch", refund_full: true },
      { refund: "revoke", dispute: "hold" },
    );
    expect((await row(env))!.revoked_by).toBe("refund");
  });

  it("an unpaid licence cancelled later becomes provider_cancelled, so a stale active read cannot reactivate it", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1" }));
    await sync(env);
    stripe.put(fakeSubscription({ id: "sub_1", status: "unpaid" }));
    await sync(env);
    stripe.put(fakeSubscription({ id: "sub_1", status: "canceled" }));
    await sync(env);
    expect((await row(env))!.revoked_by).toBe("provider_cancelled");
    stripe.put(fakeSubscription({ id: "sub_1" }));
    await sync(env);
    expect((await row(env))!.status).toBe("revoked");
  });

  it("a cancellation synced before any licence exists stops a later stale active read issuing one", async () => {
    for (const status of ["canceled", "incomplete_expired"]) {
      const env = makeEnv();
      stripe.put(fakeSubscription({ id: "sub_1", status }));
      await sync(env);
      stripe.put(fakeSubscription({ id: "sub_1" }));
      expect((await sync(env)).outcome).toBe("ended");
      expect(await count(env)).toBe(0);
    }
    expect(sendSpy).not.toHaveBeenCalled();
  });
});

describe("valid_until never moves backwards", () => {
  it("a stale read with an earlier period end leaves the later one", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1", periodEnd: 1_930_000_000 }));
    await sync(env);
    stripe.put(fakeSubscription({ id: "sub_1", periodEnd: 1_900_000_000 }));
    await sync(env);
    expect((await row(env))!.valid_until).toBe(new Date(1_930_000_000_000).toISOString());
  });
});

describe("a licence Bede holds is acted on whatever its tag says", () => {
  for (const plan of [null, "school_location", "not_a_plan"]) {
    it(`a cancellation revokes a held licence whose subscription's plan tag is ${plan ?? "missing"}`, async () => {
      const env = makeEnv();
      stripe.put(fakeSubscription({ id: "sub_1" }));
      await sync(env);
      stripe.put(fakeSubscription({ id: "sub_1", status: "canceled", plan }));
      expect((await sync(env)).outcome).toBe("revoked");
      expect((await row(env))!.status).toBe("revoked");
    });
  }

  it("a renewal of a held licence with no tag still moves valid_until", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1", periodEnd: 1_900_000_000 }));
    await sync(env);
    stripe.put(fakeSubscription({ id: "sub_1", plan: null, periodEnd: 1_930_000_000 }));
    expect((await sync(env)).outcome).toBe("updated");
  });

  it("an untagged subscription with no licence still stores nothing", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1", plan: null, status: "canceled" }));
    expect((await sync(env)).outcome).toBe("not_bede");
    expect((await env.DB.prepare("select count(*) as n from ended_subscriptions").first<{ n: number }>())!.n).toBe(0);
  });
});
