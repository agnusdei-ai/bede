/**
 * /v1/health additions: migration 0008, and once a price is configured, the
 * Stripe secrets and the operator alert address (presence only).
 */

import { describe, expect, it } from "vitest";
import Database from "better-sqlite3";
import type { Env } from "../src/types";
import { handleHealth, stripeKeyMode } from "../src/routes/health";
import { createTestD1 } from "./helpers/d1sqlite";
import { VECTOR } from "./vectors/cross-language";

function env(overrides: Partial<Env> = {}): Env {
  return {
    DB: createTestD1(),
    ED25519_PRIVATE_KEY: VECTOR.private_key_pem,
    RESEND_API_KEY: "re_SENTINEL_resend",
    RESEND_FROM_ADDRESS: "Bede <bede@agnusdei.ai>",
    ...overrides,
  } as Env;
}

describe("GET /v1/health", () => {
  it("a trial-only deployment (no price, no Stripe secrets, no alert address) is healthy", async () => {
    const res = await handleHealth(env());
    expect(res.status).toBe(200);
    const body = (await res.json()) as { checks: Record<string, boolean> };
    expect(body.checks).not.toHaveProperty("stripe_webhook_secret");
  });

  it("with a price set, a missing webhook secret fails the check", async () => {
    const res = await handleHealth(
      env({ STRIPE_PRICE_ID_ANNUAL: "price_x", STRIPE_SECRET_KEY: "sk_test_SENTINEL", OPERATOR_ALERT_EMAIL: "ops@example.invalid" }),
    );
    expect(res.status).toBe(503);
    const body = (await res.json()) as { checks: Record<string, boolean> };
    expect(body.checks).toMatchObject({ stripe_secret_key: true, stripe_webhook_secret: false, operator_alert_email: true });
  });

  it("with a price set, everything present passes", async () => {
    const res = await handleHealth(
      env({
        STRIPE_PRICE_ID_ANNUAL: "price_x",
        STRIPE_SECRET_KEY: "rk_test_SENTINEL",
        STRIPE_WEBHOOK_SECRET: "whsec_SENTINEL",
        OPERATOR_ALERT_EMAIL: "ops@example.invalid",
        EMAIL_RECIPIENT_ALLOWLIST: "ops@example.invalid",
      }),
    );
    expect(res.status).toBe(200);
    const text = await res.text();
    for (const secret of ["SENTINEL", "ops@example.invalid", "price_x"]) expect(text).not.toContain(secret);
    expect(JSON.parse(text).info).toEqual({
      stripe_key_mode: "test",
      email_allowlist: "restricted",
      placeholder_address: true,
      last_stripe_reconciliation: "never",
    });
  });

  it("flags a committed .invalid placeholder address, and not a real one", async () => {
    const flagged = await handleHealth(env({ OPERATOR_ALERT_EMAIL: "ops@agnusdei.ai", EMAIL_RECIPIENT_ALLOWLIST: "ops@agnusdei.ai, owner@example.invalid" }));
    expect(((await flagged.json()) as { info: { placeholder_address: boolean } }).info.placeholder_address).toBe(true);
    // Every reserved domain the mail client refuses counts, not only .invalid.
    const exampleCom = await handleHealth(env({ OPERATOR_ALERT_EMAIL: "ops@example.com" }));
    expect(((await exampleCom.json()) as { info: { placeholder_address: boolean } }).info.placeholder_address).toBe(true);
    const real = await handleHealth(env({ OPERATOR_ALERT_EMAIL: "ops@agnusdei.ai", EMAIL_RECIPIENT_ALLOWLIST: "ops@agnusdei.ai" }));
    expect(((await real.json()) as { info: { placeholder_address: boolean } }).info.placeholder_address).toBe(false);
  });

  it("a database without migration 0008 fails schema_0008", async () => {
    const sqlite = new Database(":memory:");
    const { readFileSync, readdirSync } = await import("node:fs");
    const dir = new URL("../migrations/", import.meta.url);
    for (const file of readdirSync(dir).filter((f) => f.endsWith(".sql") && !f.startsWith("0008")).sort()) {
      sqlite.exec(readFileSync(new URL(file, dir), "utf8"));
    }
    const db = {
      prepare: (sql: string) => {
        const stmt = sqlite.prepare(sql);
        const m = (p: unknown[]) => ({
          run: () => ({ meta: { changes: stmt.run(...(p as never[])).changes } }),
          first: () => stmt.get(...(p as never[])) ?? null,
          all: () => ({ results: stmt.all(...(p as never[])) }),
        });
        return { bind: (...p: unknown[]) => m(p), ...m([]) };
      },
    } as unknown as D1Database;
    const res = await handleHealth(env({ DB: db }));
    expect(res.status).toBe(503);
    expect(((await res.json()) as { checks: Record<string, boolean> }).checks.schema_0008).toBe(false);
  });

  it("reads the key mode from the prefix only", () => {
    expect(stripeKeyMode("sk_test_1")).toBe("test");
    expect(stripeKeyMode("rk_test_1")).toBe("test");
    expect(stripeKeyMode("sk_live_1")).toBe("live");
    expect(stripeKeyMode("rk_live_1")).toBe("live");
    // A mistyped or wrong value is never reported as live.
    expect(stripeKeyMode("pk_live_1")).toBe("unknown");
    expect(stripeKeyMode("whsec_1")).toBe("unknown");
    expect(stripeKeyMode("")).toBe("unset");
  });
});
