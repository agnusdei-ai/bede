/**
 * A sync that finds a licence whose email never began finishes that delivery.
 * Another sync of the same subscription can be doing the same thing at the
 * same moment, so each test runs one at the point where the first has just
 * read that there is no delivery row.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";
import { syncSubscription } from "../src/sync";
import type { Env } from "../src/types";
import { createTestD1 } from "./helpers/d1sqlite";
import { StripeFake, fakeSubscription } from "./helpers/stripe_fake";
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

const keyEmails = () => sendSpy.mock.calls.filter(([m]) => m.to === "family@example.com").length;
const sync = (env: Env) => syncSubscription(env, "sub_1", { actor: "provider_webhook" });

/** The same database, running `between` once, right after the first read of
 * the delivery ledger finds no row. */
function afterMissingDelivery(env: Env, between: () => Promise<unknown>): Env {
  let done = false;
  const prepare = (sql: string) => {
    const statement = env.DB.prepare(sql);
    if (!sql.includes("select * from license_deliveries")) return statement;
    return {
      bind: (...params: unknown[]) => ({
        first: async () => {
          const row = await statement.bind(...params).first();
          if (row === null && !done) {
            done = true;
            await between();
          }
          return row;
        },
      }),
    };
  };
  return { ...env, DB: { prepare } as unknown as D1Database };
}

let stripe: StripeFake;
let env: Env;
beforeEach(async () => {
  sendSpy.mockReset();
  sendSpy.mockImplementation(async () => ({ id: "m" }));
  stripe = new StripeFake().install();
  stripe.put(fakeSubscription({ id: "sub_1", customerId: "cus_1" }));
  env = makeEnv();
  // A licence whose sync stopped after the insert: no delivery row.
  await sync(env);
  await env.DB.prepare("delete from license_deliveries").run();
  sendSpy.mockClear();
});

describe("finishing an interrupted delivery", () => {
  it("two syncs finishing it at once send the key once", async () => {
    await sync(afterMissingDelivery(env, () => sync(env)));
    expect(keyEmails()).toBe(1);
  });

  it("a cancellation synced in between stops the email", async () => {
    await sync(
      afterMissingDelivery(env, async () => {
        stripe.put(fakeSubscription({ id: "sub_1", customerId: "cus_1", status: "canceled" }));
        await sync(env);
      }),
    );
    const row = await env.DB.prepare("select status, revoked_by from licenses").first();
    expect(row).toEqual({ status: "revoked", revoked_by: "provider_cancelled" });
    expect(keyEmails()).toBe(0);
  });

  it("a refund already on record still holds the licence", async () => {
    await env.DB
      .prepare(
        `insert into customer_billing_flags (id, payment_provider, external_customer_id, reason, operation_id, created_at)
         values ('f1', 'stripe', 'cus_1', 'refund', 'op_refund', '2026-12-01T00:00:00Z')`,
      )
      .run();
    await sync(env);
    const row = await env.DB.prepare("select status, hold_reason from licenses").first();
    expect(row).toEqual({ status: "active", hold_reason: "refund" });
    expect(keyEmails()).toBe(1);
  });
});
