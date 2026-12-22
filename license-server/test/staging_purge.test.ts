/**
 * Staging data is disposable: the daily cron deletes staging customers and
 * licences older than STAGING_RETENTION_DAYS, through the REAL scheduled
 * handler. Production (and an unset BEDE_ENVIRONMENT) never runs it.
 */

import { describe, expect, it, vi } from "vitest";
import worker from "../src/index";
import type { Env } from "../src/types";
import { createTestD1 } from "./helpers/d1sqlite";
import { VECTOR } from "./vectors/cross-language";
import { STAGING_RETENTION_DAYS, purgeStagingData } from "../src/staging_purge";
import { syncSubscription } from "../src/sync";
import { StripeFake, fakeSubscription } from "./helpers/stripe_fake";

vi.mock("../src/email/resend", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../src/email/resend")>();
  return { ...actual, createResendClient: vi.fn(() => ({ send: async () => {} })) };
});

const daysAgo = (n: number) => new Date(Date.now() - n * 86_400_000).toISOString();

async function seeded(environment: string | undefined): Promise<Env> {
  const env = {
    DB: createTestD1(),
    ED25519_PRIVATE_KEY: VECTOR.private_key_pem,
    RESEND_API_KEY: "re_x",
    RESEND_FROM_ADDRESS: "Bede <bede@agnusdei.ai>",
    ...(environment === undefined ? {} : { BEDE_ENVIRONMENT: environment }),
  } as Env;
  const old = daysAgo(STAGING_RETENTION_DAYS + 1);
  const fresh = daysAgo(1);
  for (const [id, email, at] of [
    ["c_old", "stranger@somewhere.org", old],
    ["c_new", "owner@agnusdei.ai", fresh],
  ] as const) {
    await env.DB.prepare("insert into customers (id, email, created_at) values (?, ?, ?)").bind(id, email, at).run();
    await env.DB.prepare(
      `insert into licenses (id, customer_id, tier, seats, max_activations, status, valid_until,
         payment_provider, license_key, created_at)
       values (?, ?, 'trial', 6, 2, 'active', null, 'none', ?, ?)`,
    ).bind(`l_${id}`, id, `key_${id}`, at).run();
    await env.DB.prepare(
      `insert into license_deliveries (license_id, status, attempts, first_attempt_at, last_attempt_at)
       values (?, 'refused', 1, ?, ?)`,
    ).bind(`l_${id}`, at, at).run();
    await env.DB.prepare(
      `insert into activations (id, license_id, install_id, first_seen_at, last_heartbeat_at) values (?, ?, ?, ?, ?)`,
    ).bind(`a_${id}`, `l_${id}`, `i_${id}`, at, at).run();
  }
  return env;
}

async function n(env: Env, table: string): Promise<number> {
  return (await env.DB.prepare(`select count(*) as n from ${table}`).bind().first<{ n: number }>())!.n;
}

const daily = { cron: "0 14 * * *", scheduledTime: Date.now(), noRetry() {} } as unknown as ScheduledController;

describe("the staging purge", () => {
  it("the daily cron on staging deletes customers and licences older than the window, and keeps newer ones", async () => {
    const env = await seeded("staging");
    await worker.scheduled(daily, env);
    expect(await n(env, "customers")).toBe(1);
    expect(await n(env, "licenses")).toBe(1);
    expect(await n(env, "license_deliveries")).toBe(1);
    expect(await n(env, "activations")).toBe(1);
    const left = await env.DB.prepare("select email from customers").bind().first();
    expect(left).toEqual({ email: "owner@agnusdei.ai" });
  });

  it("production never runs it, nor does an unset or mistyped environment", async () => {
    for (const environment of ["production", undefined, "Staging", "stage"]) {
      const env = await seeded(environment);
      await worker.scheduled(daily, env);
      expect(await n(env, "customers"), String(environment)).toBe(2);
      expect(await n(env, "licenses"), String(environment)).toBe(2);
      expect((await purgeStagingData(env, new Date().toISOString())).ran).toBe(false);
      expect(await n(env, "customers")).toBe(2);
    }
  });
});

describe("a purged test subscription is not issued again", () => {
  it("records the purged licence's subscription as ended, so the next sync issues nothing", async () => {
    const env = { ...(await seeded("staging")), STRIPE_SECRET_KEY: "sk_test_x" } as Env;
    const old = daysAgo(STAGING_RETENTION_DAYS + 1);
    await env.DB.prepare(
      `insert into licenses (id, customer_id, tier, seats, max_activations, status, valid_until,
         payment_provider, external_subscription_id, license_key, created_at)
       values ('l_paid', 'c_old', 'core', 6, 2, 'active', null, 'stripe', 'sub_live', 'key_paid', ?)`,
    ).bind(old).run();
    await purgeStagingData(env, new Date().toISOString());
    new StripeFake().install().put(fakeSubscription({ id: "sub_live" }));
    expect((await syncSubscription(env, "sub_live", { actor: "system_cron" })).outcome).toBe("ended");
    expect(await env.DB.prepare("select count(*) as n from licenses where external_subscription_id = 'sub_live'").first()).toEqual({ n: 0 });
  });
});
