import { householdFixture } from "./helpers/household";
/**
 * The delivery ledger (src/delivery.ts): a license key that does not reach the
 * mail provider is recorded, retried, visible to the operator, and recoverable
 * by the customer — it is never silently lost, and a key the provider already
 * accepted is never re-sent by a repeat request.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";
import { handleTrial } from "../src/routes/trial";
import { handleHealth } from "../src/routes/health";
import { handleOperator } from "../src/routes/operator";
import { deliverWithLedger, getDelivery, retryUndelivered, MAX_DELIVERY_ATTEMPTS } from "../src/delivery";
import { createSlidingWindowLimiter } from "../src/ratelimit";
import { ResendDeliveryError } from "../src/email/resend";
import type { Env } from "../src/types";
import { createTestD1 } from "./helpers/d1sqlite";
import { VECTOR } from "./vectors/cross-language";

const { sendSpy } = vi.hoisted(() => ({
  sendSpy: vi.fn<(input: { to: string }) => Promise<void | { id?: string }>>(),
}));

vi.mock("../src/email/resend", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../src/email/resend")>();
  return { ...actual, createResendClient: vi.fn(() => ({ send: sendSpy })) };
});

function makeEnv(extra: Partial<Env> = {}): Env {
  return {
    FAMILY_TRIALS: "enabled",
    HOUSEHOLDS: householdFixture,
    DB: createTestD1(),
    ED25519_PRIVATE_KEY: VECTOR.private_key_pem,
    RESEND_API_KEY: "re_test",
    RESEND_FROM_ADDRESS: "Bede <licenses@bede.example>",
    ...extra,
  } as Env;
}

let ipCounter = 0;
function trialRequest(email: string): Request {
  ipCounter += 1;
  return new Request("https://license.example.com/v1/trial", {
    method: "POST",
    headers: { cookie: "__Host-bede=fixture", "content-type": "application/json", "cf-connecting-ip": `203.0.113.${(ipCounter % 250) + 1}` },
    body: JSON.stringify({ email }),
  });
}

async function startTrial(env: Env, email = "family@example.com") {
  const response = await handleTrial(trialRequest(email), env, createSlidingWindowLimiter());
  return { status: response.status, body: (await response.json()) as { status: string; expires: string } };
}

async function onlyLicenseId(env: Env): Promise<string> {
  const row = await env.DB.prepare("select id from licenses").first<{ id: string }>();
  return row!.id;
}

async function ago(env: Env, licenseId: string, minutes: number): Promise<void> {
  const when = new Date(Date.now() - minutes * 60_000).toISOString();
  await env.DB
    .prepare("update license_deliveries set last_attempt_at = ?, next_attempt_at = ? where license_id = ?")
    .bind(when, when, licenseId)
    .run();
}

beforeEach(() => {
  sendSpy.mockReset();
  sendSpy.mockResolvedValue({ id: "msg_1" });
});

describe("trial delivery", () => {
  it("records the provider's message id when the email is accepted", async () => {
    const env = makeEnv();
    const { body } = await startTrial(env);
    expect(body.status).toBe("trial_issued");
    const row = await getDelivery(env.DB, await onlyLicenseId(env));
    expect(row).toMatchObject({ status: "sent", attempts: 1, provider_message_id: "msg_1", last_error: null });
    expect(row!.sent_at).not.toBeNull();
  });

  it("keeps the key and says so when the provider refuses, instead of a 500", async () => {
    sendSpy.mockRejectedValue(new ResendDeliveryError(503, "internal_server_error"));
    const env = makeEnv();
    const { status, body } = await startTrial(env);
    expect(status).toBe(200);
    expect(body.status).toBe("trial_created_email_delayed");
    const row = await getDelivery(env.DB, await onlyLicenseId(env));
    expect(row).toMatchObject({ status: "failed", attempts: 1 });
    expect(row!.last_error).toBe("resend_503_internal_server_error");
    expect(row!.next_attempt_at).not.toBeNull();
    // The reason never carries the key itself.
    const stored = await env.DB.prepare("select license_key from licenses").first<{ license_key: string }>();
    expect(row!.last_error).not.toContain(stored!.license_key);
  });

  it("lets the customer recover by asking again once the cooldown has passed", async () => {
    sendSpy.mockRejectedValueOnce(new Error("Resend delivery failed (503)"));
    const env = makeEnv();
    await startTrial(env);
    const id = await onlyLicenseId(env);

    // Asking again immediately does not hammer the provider.
    const tooSoon = await startTrial(env);
    expect(tooSoon.body.status).toBe("trial_created_email_delayed");
    expect(sendSpy).toHaveBeenCalledTimes(1);

    await ago(env, id, 3);
    const recovered = await startTrial(env);
    expect(recovered.body.status).toBe("trial_issued");
    expect(sendSpy).toHaveBeenCalledTimes(2);
    expect(await getDelivery(env.DB, id)).toMatchObject({ status: "sent", attempts: 2 });
  });

  it("never re-sends a key the provider already accepted, however often it is asked", async () => {
    const env = makeEnv();
    await startTrial(env);
    for (let i = 0; i < 3; i += 1) {
      const again = await startTrial(env);
      expect(again.body.status).toBe("already_active");
    }
    expect(sendSpy).toHaveBeenCalledTimes(1);
  });

  it("sends once when two attempts overlap", async () => {
    const env = makeEnv();
    await startTrial(env);
    const id = await onlyLicenseId(env);
    await env.DB.prepare("update license_deliveries set status = 'failed' where license_id = ?").bind(id).run();
    sendSpy.mockClear();
    const input = { licenseId: id, planName: null, to: "family@example.com", subject: "s", html: "h" };
    const [a, b] = await Promise.all([deliverWithLedger(env, input), deliverWithLedger(env, input)]);
    expect([a.status, b.status].sort()).toEqual(["busy", "sent"]);
    expect(sendSpy).toHaveBeenCalledTimes(1);
  });
});

describe("purchase delivery", () => {
  it("records a refused email instead of throwing, so the claimed event is not lost", async () => {
    sendSpy.mockRejectedValue(new Error("Resend delivery failed (422): bad sender"));
    const env = makeEnv();
    await env.DB.prepare("insert into customers (id, email, created_at) values ('c1', 'buyer@example.com', 'now')").run();
    await env.DB
      .prepare(
        `insert into licenses (id, customer_id, tier, seats, max_activations, status, payment_provider, license_key, created_at)
         values ('l1', 'c1', 'core', 6, 2, 'active', 'stripe', 'KEY.SIG', 'now')`,
      )
      .run();
    const outcome = await deliverWithLedger(env, {
      licenseId: "l1",
      planName: "Monthly Family Membership",
      to: "buyer@example.com",
      subject: "Your Bede license key",
      html: "<p>Monthly Family Membership</p>",
    });
    expect(outcome.status).toBe("failed");
    expect(await getDelivery(env.DB, "l1")).toMatchObject({ status: "failed", plan_name: "Monthly Family Membership" });

    // The retry writes the same plan name the first attempt would have.
    sendSpy.mockResolvedValue({ id: "msg_2" });
    await ago(env, "l1", 10);
    expect((await retryUndelivered(env, new Date().toISOString())).sent).toBe(1);
    const html = (sendSpy.mock.calls.at(-1)![0] as unknown as { html: string }).html;
    expect(html).toContain("Monthly Family Membership");
  });
});

describe("scheduled retry", () => {
  it("re-sends a failed key once it is due, and not before", async () => {
    sendSpy.mockRejectedValueOnce(new Error("Resend delivery failed (500)"));
    const env = makeEnv();
    await startTrial(env);
    const id = await onlyLicenseId(env);

    const early = await retryUndelivered(env, new Date().toISOString());
    expect(early).toEqual({ considered: 0, sent: 0, failed: 0 });

    await ago(env, id, 10);
    const due = await retryUndelivered(env, new Date().toISOString());
    expect(due).toEqual({ considered: 1, sent: 1, failed: 0 });
    expect(await getDelivery(env.DB, id)).toMatchObject({ status: "sent", attempts: 2 });
  });

  it("backs off and stops after the attempt limit, leaving the key for the operator", async () => {
    sendSpy.mockRejectedValue(new Error("Resend delivery failed (500)"));
    const env = makeEnv();
    await startTrial(env);
    const id = await onlyLicenseId(env);
    for (let i = 1; i < MAX_DELIVERY_ATTEMPTS; i += 1) {
      await ago(env, id, 10_000);
      await retryUndelivered(env, new Date().toISOString());
    }
    const row = await getDelivery(env.DB, id);
    expect(row).toMatchObject({ status: "failed", attempts: MAX_DELIVERY_ATTEMPTS, next_attempt_at: null });
    const calls = sendSpy.mock.calls.length;
    await ago(env, id, 10_000);
    expect(await retryUndelivered(env, new Date().toISOString())).toEqual({ considered: 0, sent: 0, failed: 0 });
    expect(sendSpy.mock.calls.length).toBe(calls);
  });

  it("does not mail a revoked license", async () => {
    sendSpy.mockRejectedValueOnce(new Error("Resend delivery failed (500)"));
    const env = makeEnv();
    await startTrial(env);
    const id = await onlyLicenseId(env);
    await env.DB.prepare("update licenses set status = 'revoked' where id = ?").bind(id).run();
    await ago(env, id, 10);
    expect(await retryUndelivered(env, new Date().toISOString())).toEqual({ considered: 0, sent: 0, failed: 0 });
  });

  it("reclaims an attempt that was left pending by a Worker that died", async () => {
    const env = makeEnv();
    await startTrial(env);
    const id = await onlyLicenseId(env);
    await env.DB.prepare("update license_deliveries set status = 'pending' where license_id = ?").bind(id).run();
    await ago(env, id, 30);
    const run = await retryUndelivered(env, new Date().toISOString());
    expect(run.sent).toBe(1);
  });
});

describe("operator visibility", () => {
  const TOKEN = "op_token";

  function op(env: Env, path: string, method = "GET"): Promise<Response> {
    return handleOperator(
      new Request(`https://license.example.com${path}`, {
        method,
        headers: { authorization: `Bearer ${TOKEN}`, "cf-connecting-ip": "203.0.113.9" },
      }),
      env,
      createSlidingWindowLimiter(),
    );
  }

  it("lists keys that have not gone out, with the email masked, and resends them", async () => {
    sendSpy.mockRejectedValueOnce(new Error("Resend delivery failed (500)"));
    const env = makeEnv({ OPERATOR_TOKEN: TOKEN });
    await startTrial(env, "someone@example.com");
    const id = await onlyLicenseId(env);

    const listed = (await (await op(env, "/operator/deliveries")).json()) as {
      deliveries: Array<{ license_id: string; email: string; status: string; last_error: string }>;
    };
    expect(listed.deliveries).toHaveLength(1);
    expect(listed.deliveries[0]!.status).toBe("failed");
    expect(listed.deliveries[0]!.email).not.toContain("someone@example.com");

    await ago(env, id, 5);
    const resent = await op(env, `/operator/licenses/${id}/resend`, "POST");
    expect(resent.status).toBe(200);
    const after = (await (await op(env, "/operator/deliveries")).json()) as { deliveries: unknown[] };
    expect(after.deliveries).toHaveLength(0);
  });

  it("resends a key even when it is already marked sent (the email never arrived)", async () => {
    const env = makeEnv({ OPERATOR_TOKEN: TOKEN });
    await startTrial(env);
    const id = await onlyLicenseId(env);
    sendSpy.mockClear();
    const resent = await op(env, `/operator/licenses/${id}/resend`, "POST");
    expect(resent.status).toBe(200);
    expect(sendSpy).toHaveBeenCalledTimes(1);
    expect((await getDelivery(env.DB, id))!.attempts).toBe(2);
  });
});

describe("GET /v1/health", () => {
  it("passes when the database, ledger, signing key and email settings are all in place", async () => {
    const res = await handleHealth(makeEnv());
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({
      ok: true,
      checks: {
        database: true,
        delivery_ledger: true,
        schema_0008: true,
        schema_0009: true,
        schema_0010: true,
        schema_0011: true,
        schema_0012: true,
        schema_0014: true,
        schema_0015: true,
        signing_key: true,
        email_key: true,
        email_sender: true,
      },
      info: {
        stripe_key_mode: "unset",
        email_allowlist: "none",
        placeholder_address: false,
        last_stripe_reconciliation: "never",
        stripe_price_mismatches: [],
        portal_configuration: "unset",
        product_tax_code: "unset",
        tax_obligations: { required: 0, none: 0, unresolved: 51 },
        trials: "open",
        deposit_checkout: "off",
      },
    });
  });

  it("fails closed and names what is missing, without echoing any value", async () => {
    const res = await handleHealth(makeEnv({ ED25519_PRIVATE_KEY: "not a key", RESEND_API_KEY: "" }));
    expect(res.status).toBe(503);
    const text = await res.text();
    expect(JSON.parse(text).checks).toMatchObject({ signing_key: false, email_key: false, database: true });
    expect(text).not.toContain("not a key");
    expect(text).not.toContain("re_test");
  });
});
