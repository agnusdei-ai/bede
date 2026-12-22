/**
 * EMAIL_RECIPIENT_ALLOWLIST, enforced in the one place every email leaves the
 * Worker (createResendClient). These tests use the REAL client: the global
 * fetch is stubbed per test, and test/helpers/no-network.ts fails any test in
 * which a refused send reached it.
 */

import { readFileSync, readdirSync, statSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it, vi } from "vitest";
import type { Env } from "../../src/types";
import {
  RecipientNotAllowedError,
  createResendClient,
  isReservedRecipient,
  parseAllowlist,
  recipientAllowed,
} from "../../src/email/resend";
import { deliverWithLedger, retryUndelivered } from "../../src/delivery";
import { sendDueTrialReminders } from "../../src/reminders";
import { createTestD1 } from "../helpers/d1sqlite";

const MAIL = { RESEND_API_KEY: "re_test", RESEND_FROM_ADDRESS: "Bede <bede@agnusdei.ai>" };

describe("reserved domains", () => {
  it("a placeholder on a reserved domain is refused before any request, even when it is on the allowlist", async () => {
    const fetchSpy = vi.fn(async () => new Response(JSON.stringify({ id: "x" }), { status: 200 }));
    vi.stubGlobal("fetch", fetchSpy);
    const client = createResendClient({ ...MAIL, EMAIL_RECIPIENT_ALLOWLIST: "owner@example.invalid" });
    for (const to of ["owner@example.invalid", "a@example.com", "a@mail.example.org", "a@x.test", "a@site.example"]) {
      const err = await client.send({ to, subject: "s", html: "h" }).catch((e: unknown) => e);
      expect(err).toBeInstanceOf(RecipientNotAllowedError);
      expect((err as RecipientNotAllowedError).code).toBe("recipient_reserved_domain");
    }
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(isReservedRecipient("owner@agnusdei.ai")).toBe(false);
    expect(isReservedRecipient("owner@notexample.com")).toBe(false);
  });

  it("a licence email to a reserved domain is recorded as refused with that reason", async () => {
    const env = { DB: createTestD1(), ...MAIL } as Env;
    await env.DB.prepare("insert into customers (id, email, created_at) values ('c1', 'owner@example.invalid', '2026-10-01')").bind().run();
    await env.DB.prepare(
      `insert into licenses (id, customer_id, tier, seats, max_activations, status, valid_until,
         payment_provider, license_key, created_at)
       values ('lic_1', 'c1', 'trial', 6, 2, 'active', null, 'none', 'key-1', '2026-10-01')`,
    ).bind().run();
    const outcome = await deliverWithLedger(env, { licenseId: "lic_1", planName: null, to: "owner@example.invalid", subject: "s", html: "h" });
    expect(outcome.status).toBe("refused");
    const row = await env.DB.prepare("select status, last_error from license_deliveries").bind().first();
    expect(row).toEqual({ status: "refused", last_error: "recipient_reserved_domain" });
  });
});

describe("the recipient allowlist", () => {
  it("refuses a stranger before anything is sent", async () => {
    const client = createResendClient({ ...MAIL, EMAIL_RECIPIENT_ALLOWLIST: "owner@agnusdei.ai" });
    await expect(client.send({ to: "stranger@not-listed.agnusdei.ai", subject: "s", html: "h", text: "t" })).rejects.toBeInstanceOf(
      RecipientNotAllowedError,
    );
    // no-network.ts asserts fetch was never called.
  });

  it("allows a listed address in any case and with padding", async () => {
    const fetchSpy = vi.fn(async () => new Response(JSON.stringify({ id: "email_1" }), { status: 200 }));
    vi.stubGlobal("fetch", fetchSpy);
    const client = createResendClient({ ...MAIL, EMAIL_RECIPIENT_ALLOWLIST: " other@agnusdei.ai , Owner@AgnusDei.AI " });
    await client.send({ to: "  OWNER@agnusdei.ai", subject: "s", html: "h" });
    expect(fetchSpy).toHaveBeenCalledTimes(1);
  });

  it("empty means no restriction; set but unusable refuses everything", () => {
    expect(parseAllowlist(undefined)).toBeNull();
    expect(parseAllowlist("  ")).toBeNull();
    expect(recipientAllowed({ EMAIL_RECIPIENT_ALLOWLIST: "" }, "anyone@example.com")).toBe(true);
    expect(parseAllowlist(",,")).toEqual([]);
    expect(recipientAllowed({ EMAIL_RECIPIENT_ALLOWLIST: ",," }, "anyone@example.com")).toBe(false);
    expect(recipientAllowed({ EMAIL_RECIPIENT_ALLOWLIST: "not-an-address" }, "not-an-address")).toBe(false);
  });

  it("a refused licence email is recorded as refused, never as sent, and is not retried", async () => {
    const env = { DB: createTestD1(), ...MAIL, EMAIL_RECIPIENT_ALLOWLIST: "owner@agnusdei.ai" } as Env;
    await env.DB.prepare("insert into customers (id, email, created_at) values ('c1', 'stranger@not-listed.agnusdei.ai', '2026-10-01')").bind().run();
    await env.DB.prepare(
      `insert into licenses (id, customer_id, tier, seats, max_activations, status, valid_until,
         payment_provider, license_key, created_at)
       values ('lic_1', 'c1', 'trial', 6, 2, 'active', null, 'none', 'key-1', '2026-10-01')`,
    ).bind().run();
    const outcome = await deliverWithLedger(env, { licenseId: "lic_1", planName: null, to: "stranger@not-listed.agnusdei.ai", subject: "s", html: "h" });
    expect(outcome.status).toBe("refused");
    const row = await env.DB.prepare("select status, sent_at, next_attempt_at, last_error from license_deliveries").bind().first();
    expect(row).toEqual({ status: "refused", sent_at: null, next_attempt_at: null, last_error: "recipient_not_allowlisted" });
    const retried = await retryUndelivered(env, new Date(Date.now() + 86_400_000).toISOString());
    expect(retried.considered).toBe(0);
    const licence = await env.DB.prepare("select status, license_key from licenses").bind().first();
    expect(licence).toEqual({ status: "active", license_key: "key-1" });
  });

  it("a trial reminder to a stranger is not recorded as sent", async () => {
    const env = { DB: createTestD1(), ...MAIL, EMAIL_RECIPIENT_ALLOWLIST: "owner@agnusdei.ai" } as Env;
    const payload = Buffer.from(JSON.stringify({ tier: "trial", issued: "2026-10-09", expires: "2026-10-15", seats: 6 })).toString("base64url");
    await env.DB.prepare("insert into customers (id, email, created_at) values ('c1', 'stranger@not-listed.agnusdei.ai', '2026-10-09')").bind().run();
    await env.DB.prepare(
      `insert into licenses (id, customer_id, tier, seats, max_activations, status, valid_until,
         payment_provider, license_key, created_at)
       values ('lic_t', 'c1', 'trial', 6, 2, 'active', null, 'none', ?, '2026-10-09')`,
    ).bind(`${payload}.sig`).run();
    const run = await sendDueTrialReminders(env, "2026-10-11");
    expect(run.considered).toBe(1);
    expect(run.sent).toBe(0);
    expect(await env.DB.prepare("select count(*) as n from trial_reminders").bind().first()).toEqual({ n: 0 });
  });

  it("every send in src goes through createResendClient(env), and only it calls the provider", () => {
    const root = fileURLToPath(new URL("../../src/", import.meta.url));
    const files: string[] = [];
    const walk = (dir: string) => {
      for (const entry of readdirSync(dir)) {
        const full = `${dir}/${entry}`;
        if (statSync(full).isDirectory()) walk(full);
        else if (entry.endsWith(".ts")) files.push(full);
      }
    };
    walk(root);
    for (const file of files) {
      const code = readFileSync(file, "utf8").replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
      if (!file.endsWith("email/resend.ts")) {
        expect(code, file).not.toMatch(/RESEND_URL|api\.resend\.com/);
      }
      for (const call of code.matchAll(/createResendClient\(([^)]*)\)/g)) {
        if (file.endsWith("email/resend.ts")) continue;
        expect(call[1], file).toBe("env");
      }
    }
  });
});

describe("staging without an allowlist", () => {
  it("refuses every send instead of writing to anyone", async () => {
    const fetchSpy = vi.fn(async () => new Response(JSON.stringify({ id: "x" }), { status: 200 }));
    vi.stubGlobal("fetch", fetchSpy);
    for (const allowlist of [undefined, ""]) {
      const client = createResendClient({ ...MAIL, EMAIL_RECIPIENT_ALLOWLIST: allowlist, BEDE_ENVIRONMENT: "staging" });
      const err = await client.send({ to: "stranger@agnusdei.ai", subject: "s", html: "h" }).catch((e: unknown) => e);
      expect(err).toBeInstanceOf(RecipientNotAllowedError);
    }
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(recipientAllowed({ EMAIL_RECIPIENT_ALLOWLIST: "", BEDE_ENVIRONMENT: "production" }, "a@agnusdei.ai")).toBe(true);
    expect(recipientAllowed({ EMAIL_RECIPIENT_ALLOWLIST: "" }, "a@agnusdei.ai")).toBe(true);
    vi.unstubAllGlobals();
  });
});
