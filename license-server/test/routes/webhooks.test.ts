/**
 * POST /v1/webhooks/stripe over real SQLite and a Stripe stand-in: a bad or
 * missing signature or the wrong mode writes nothing; a duplicate is claimed
 * once; every subscription event syncs from Stripe's current state, so the
 * order events arrive in does not change the licence; a failure releases the
 * claim so Stripe retries.
 */

import { readFileSync } from "node:fs";
import { htmlToText } from "../../src/email/layout";
import { retryUndelivered } from "../../src/delivery";
import stagingWorker from "../../src/staging";
import { createHash, randomBytes, createHmac } from "node:crypto";
import { beforeEach, describe, expect, it, vi } from "vitest";
import worker from "../../src/index";
import { handleStripeWebhook } from "../../src/routes/webhooks";
import type { Env } from "../../src/types";
import { createTestD1 } from "../helpers/d1sqlite";
import { StripeFake, fakeSubscription } from "../helpers/stripe_fake";
import { VECTOR } from "../vectors/cross-language";

const { sendSpy } = vi.hoisted(() => ({ sendSpy: vi.fn(async (_input: { to: string; subject: string; html: string }) => ({ id: "msg_1" })) }));
vi.mock("../../src/email/resend", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../src/email/resend")>();
  return { ...actual, createResendClient: vi.fn(() => ({ send: sendSpy })) };
});

const SECRET = "whsec_test_secret_abcdef0123456789";

function stripeEvent(id: string, type: string, dataObject: Record<string, unknown>, livemode = false): string {
  return JSON.stringify({
    id,
    object: "event",
    api_version: "2025-09-30.clover",
    created: Math.floor(Date.now() / 1000),
    livemode,
    data: { object: dataObject },
    type,
  });
}

function signed(payload: string, secret = SECRET): Request {
  const t = Math.floor(Date.now() / 1000);
  const v1 = createHmac("sha256", secret).update(`${t}.${payload}`).digest("hex");
  return new Request("https://license.example.com/v1/webhooks/stripe", {
    method: "POST",
    headers: { "content-type": "application/json", "stripe-signature": `t=${t},v1=${v1}` },
    body: payload,
  });
}

const checkout = (id: string, sub = "sub_1") =>
  stripeEvent(id, "checkout.session.completed", {
    object: "checkout.session",
    id: "cs_1",
    customer: "cus_sub_1",
    customer_details: { email: "family@example.com" },
    payment_status: "paid",
    subscription: sub,
  });
const deleted = (id: string, sub = "sub_1") =>
  stripeEvent(id, "customer.subscription.deleted", { object: "subscription", id: sub, customer: "cus_sub_1" });
const invoicePaid = (id: string, sub = "sub_1") =>
  stripeEvent(id, "invoice.paid", {
    object: "invoice",
    id: "in_1",
    customer: "cus_sub_1",
    parent: { type: "subscription_details", subscription_details: { subscription: sub } },
    lines: { data: [] },
  });

function makeEnv(overrides: Partial<Env> = {}): Env {
  return {
    DB: createTestD1(),
    STRIPE_SECRET_KEY: "sk_test_fake",
    STRIPE_WEBHOOK_SECRET: SECRET,
    ED25519_PRIVATE_KEY: VECTOR.private_key_pem,
    RESEND_API_KEY: "re_test_key",
    RESEND_FROM_ADDRESS: "Bede <licenses@bede.example>",
    ...overrides,
  } as Env;
}

async function count(env: Env, table: string): Promise<number> {
  return (await env.DB.prepare(`select count(*) as n from ${table}`).first<{ n: number }>())!.n;
}
async function status(env: Env): Promise<string | null> {
  return (await env.DB.prepare("select status from licenses").first<{ status: string }>())?.status ?? null;
}

let stripe: StripeFake;
beforeEach(() => {
  sendSpy.mockClear();
  stripe = new StripeFake().install();
});

describe("verification", () => {
  it("answers 400 with zero database writes on a tampered delivery", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1" }));
    const payload = checkout("evt_1");
    const t = Math.floor(Date.now() / 1000);
    const v1 = createHmac("sha256", SECRET).update(`${t}.${payload}`).digest("hex");
    const res = await handleStripeWebhook(
      new Request("https://x/v1/webhooks/stripe", {
        method: "POST",
        headers: { "stripe-signature": `t=${t},v1=${v1}` },
        body: payload.replace("cus_sub_1", "cus_attacker"),
      }),
      env,
    );
    expect(res.status).toBe(400);
    expect(await count(env, "webhook_events")).toBe(0);
    expect(await count(env, "licenses")).toBe(0);
    expect(stripe.calls).toEqual([]);
  });

  it("answers 400 with zero writes when the signature header is missing", async () => {
    const env = makeEnv();
    const res = await handleStripeWebhook(new Request("https://x", { method: "POST", body: checkout("evt_1") }), env);
    expect(res.status).toBe(400);
    expect(await count(env, "webhook_events")).toBe(0);
  });

  it("refuses an event in the other mode from the deployment, before any write or Stripe call", async () => {
    const env = makeEnv({ BEDE_ENVIRONMENT: "production", STRIPE_SECRET_KEY: "sk_live_fake" });
    stripe.put(fakeSubscription({ id: "sub_1" }));
    const res = await handleStripeWebhook(signed(checkout("evt_1")), env);
    expect(res.status).toBe(400);
    expect(await res.json()).toMatchObject({ error: "stripe_mode_mismatch" });
    expect(await count(env, "webhook_events")).toBe(0);
    expect(stripe.calls).toEqual([]);
  });
});

describe("sync from the event's subscription", () => {
  it("a checkout issues the licence from the subscription's state", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1" }));
    const res = await handleStripeWebhook(signed(checkout("evt_1")), env);
    expect(await res.json()).toMatchObject({ outcome: "issued" });
    expect(await status(env)).toBe("active");
    expect(sendSpy).toHaveBeenCalledTimes(1);
  });

  it("the same event delivered twice is claimed once", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1" }));
    await handleStripeWebhook(signed(checkout("evt_1")), env);
    const second = await handleStripeWebhook(signed(checkout("evt_1")), env);
    expect(await second.json()).toMatchObject({ deduplicated: true });
    expect(await count(env, "webhook_events")).toBe(1);
    expect(await count(env, "licenses")).toBe(1);
    expect(sendSpy).toHaveBeenCalledTimes(1);
  });

  it("distinct events about the same subscription make one licence and one email", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1" }));
    await handleStripeWebhook(signed(invoicePaid("evt_inv")), env);
    await handleStripeWebhook(signed(checkout("evt_co")), env);
    expect(await count(env, "licenses")).toBe(1);
    expect(sendSpy).toHaveBeenCalledTimes(1);
  });

  it("a cancellation that arrives before its checkout leaves no licence, in either order", async () => {
    for (const order of [["deleted", "checkout"], ["checkout", "deleted"]] as const) {
      const env = makeEnv();
      // Stripe's current state: the subscription is over.
      stripe.put(fakeSubscription({ id: "sub_1", status: "canceled" }));
      for (const which of order) {
        await handleStripeWebhook(signed(which === "deleted" ? deleted(`evt_d_${order[0]}`) : checkout(`evt_c_${order[0]}`)), env);
      }
      expect(await count(env, "licenses")).toBe(0);
    }
    expect(sendSpy).not.toHaveBeenCalled();
  });

  it("a late checkout after the cancellation never reactivates the revoked licence", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_1" }));
    await handleStripeWebhook(signed(checkout("evt_1")), env);
    stripe.put(fakeSubscription({ id: "sub_1", status: "canceled" }));
    await handleStripeWebhook(signed(deleted("evt_2")), env);
    expect(await status(env)).toBe("revoked");
    // Stripe redelivers the original checkout under a new event id.
    await handleStripeWebhook(signed(checkout("evt_3")), env);
    expect(await status(env)).toBe("revoked");
  });

  it("another product's subscription event stores nothing but the claim", async () => {
    const env = makeEnv();
    stripe.put(fakeSubscription({ id: "sub_other", plan: null }));
    const res = await handleStripeWebhook(signed(checkout("evt_1", "sub_other")), env);
    expect(await res.json()).toMatchObject({ outcome: "not_bede" });
    expect(await count(env, "licenses")).toBe(0);
    expect(await count(env, "customers")).toBe(0);
  });

  it("a checkout with no subscription is acknowledged without a claim or a Stripe call", async () => {
    const env = makeEnv();
    const res = await handleStripeWebhook(signed(checkout("evt_1", "")), env);
    expect(res.status).toBe(200);
    expect(await count(env, "webhook_events")).toBe(0);
    expect(stripe.calls).toEqual([]);
  });

  it("a failed sync releases the claim and answers 500, so Stripe's retry is processed", async () => {
    const env = makeEnv();
    const fail = vi.fn(async () => {
      throw new Error("D1_ERROR: database is down");
    });
    const res = await handleStripeWebhook(signed(checkout("evt_1")), env, { sync: fail });
    expect(res.status).toBe(500);
    expect(await count(env, "webhook_events")).toBe(0);
    stripe.put(fakeSubscription({ id: "sub_1" }));
    const retry = await handleStripeWebhook(signed(checkout("evt_1")), env);
    expect(await retry.json()).toMatchObject({ outcome: "issued" });
  });

  it("acknowledges a verified event type it has no decision for, without a claim", async () => {
    const env = makeEnv();
    const res = await handleStripeWebhook(signed(stripeEvent("evt_x", "invoice.created", { object: "invoice" })), env);
    expect(await res.json()).toEqual({ received: true, handled: false });
    expect(await count(env, "webhook_events")).toBe(0);
  });
});

describe("sandbox payment recovery sequences", () => {
  // Adapt the observed Stripe transitions to the local provider fixture.
  // Inject only fictional data. The network guard and mail spy remain active.
  const failedInvoice = (eventId: string) =>
    stripeEvent(eventId, "invoice.payment_failed", {
      object: "invoice",
      id: "in_1",
      customer: "cus_sub_1",
      parent: { type: "subscription_details", subscription_details: { subscription: "sub_1" } },
    });

  it.each(["incomplete", "past_due"])("recovers a first payment from %s exactly once", async (initial) => {
    const env = makeEnv();
    const customer = { id: "sub_1", email: "parent@bede-phase3.invalid" };
    stripe.put(fakeSubscription({ ...customer, status: initial, invoice: "open" }));
    // Even a checkout notification claiming success cannot prove payment.
    for (const event of [failedInvoice("evt_failed"), checkout("evt_early")]) {
      expect((await handleStripeWebhook(signed(event), env)).status).toBe(200);
    }
    expect(await count(env, "licenses")).toBe(0);
    expect(sendSpy).not.toHaveBeenCalled();

    stripe.put(fakeSubscription({ ...customer, status: "active", invoice: "paid" }));
    const paid = invoicePaid("evt_paid");
    for (const event of [paid, paid, failedInvoice("evt_late_failure"), checkout("evt_late")]) {
      expect((await handleStripeWebhook(signed(event), env)).status).toBe(200);
    }
    expect(await status(env)).toBe("active");
    expect(await count(env, "licenses")).toBe(1);
    expect(sendSpy).toHaveBeenCalledTimes(1);
    expect(sendSpy).toHaveBeenCalledWith(expect.objectContaining({ to: customer.email }));
  });

  it.each(["past_due", "canceled"])("withholds first access when a processing debit becomes %s", async (status) => {
    const env = makeEnv();
    // The sandbox reported active while the first ACH invoice was still open.
    // A subscription ID alone is insufficient evidence of payment.
    stripe.put(fakeSubscription({ id: "sub_1", status: "active", invoice: "open" }));
    const created = stripeEvent("evt_processing", "customer.subscription.created", {
      object: "subscription",
      id: "sub_1",
      customer: "cus_sub_1",
    });
    expect((await handleStripeWebhook(signed(created), env)).status).toBe(200);
    expect(await count(env, "licenses")).toBe(0);
    stripe.put(fakeSubscription({ id: "sub_1", status, invoice: "open" }));
    for (const event of [failedInvoice("evt_bank_failed"), checkout("evt_stale_checkout")]) {
      expect((await handleStripeWebhook(signed(event), env)).status).toBe(200);
    }
    expect(await count(env, "licenses")).toBe(0);
    expect(sendSpy).not.toHaveBeenCalled();
  });
});

describe("membership settlement and reversals through signed notifications", () => {
  async function fixture() {
    const { setStripeFactoryForTests } = await import("../../src/stripe_client");
    const env = makeEnv();
    const base = { customer: "cus_sub_1", livemode: false, currency: "usd" };
    const period = { start: 1800000000, end: 1831536000 };
    const invoice = { ...base, id: "in_1", status: "paid", subtotal: 259900, total: 259900,
      amount_due: 259900, amount_paid: 259900, billing_reason: "subscription_create",
      parent: { subscription_details: { subscription: "sub_1" } },
      lines: { data: [{ pricing: { price_details: { price: "price_1" } }, quantity: 1, period }] } };
    const sub = { ...fakeSubscription({ id: "sub_1" }), created: 2100000000, livemode: false,
      metadata: { bede_plan: "family_annual", bede_operation: "op" }, latest_invoice: invoice,
      items: { data: [{ price: { id: "price_1", unit_amount: 259900 }, quantity: 1,
        current_period_start: period.start, current_period_end: period.end }] } };
    const charge = { ...base, id: "ch", payment_intent: "pi", amount_captured: 259900,
      paid: true, refunded: false, disputed: false, amount_refunded: 0 };
    const refund = { id: "re", charge: "ch", status: "succeeded", currency: "usd", amount: 259900 };
    const payment = { ...base, status: "succeeded", amount_received: 259900, latest_charge: charge };
    const session = { ...base, mode: "subscription", status: "complete", payment_status: "paid",
      amount_total: 259900, subscription: "sub_1" };
    const cancel = vi.fn(async (id: string) => ({ id, status: "canceled" }));
    setStripeFactoryForTests(() => ({
      subscriptions: { retrieve: async () => sub, cancel },
      billingPortal: { sessions: { create: async (input: { customer: string; configuration: string }) =>
        ({ ...input, livemode: false, url: "https://billing.stripe.com/p/session/test_fixture" }) } },
      checkout: { sessions: { retrieve: async () => session } },
      invoicePayments: { list: async () => ({ data: [{ invoice: invoice.id,
        payment: { payment_intent: "pi" }, amount_paid: 259900 }] }) },
      paymentIntents: { retrieve: async () => payment },
      invoices: { retrieve: async () => invoice },
      charges: { retrieve: async () => charge },
      refunds: { retrieve: async () => refund, list: async () => ({ data: [refund], has_more: false }) },
    }) as never);
    await env.DB.prepare(`insert into membership_orders values
      ('op','h','cus_sub_1','family_annual','price_1','usd',259900,259900,'cs',null,2100000000,null)`).run();
    const send = (id: string, type: string) => handleStripeWebhook(
      signed(stripeEvent(id, type, { object: "refund", id: "re", charge: "ch" })), env);
    return { env, sub, invoice, charge, refund, payment, session, cancel, send };
  }

  it("requires settlement and host authorization, then preserves access when portal renewal stops", async () => {
    const { env, sub } = await fixture();
    const origin = "https://license.example.com";
    let household = "h";
    let installId = "device-a";
    const configuration = "bpc_demo";
    const staging: Env = { ...env, BEDE_ENVIRONMENT: "staging", PUBLIC_BASE_URL: origin,
      STRIPE_PORTAL_CONFIGURATION: configuration,
      HOUSEHOLDS: {
        resolve: async () => null,
        billingOwner: async cookie => cookie === "verified" ?
          { household, role: "household_owner", adultVerified: true } : null,
        authorizedHost: async token => token === "a".repeat(32) ?
          { household, installId, authorized: true } : null,
      },
    };
    const request = (path: string, method = "GET", headers: Record<string, string> = {}) =>
      worker.fetch(new Request(origin + path, { method, headers }), staging);
    const owner = { cookie: "__Host-bede=verified" };
    const manage = () => request("/membership", "GET", owner);
    const activate = () => request("/v1/membership/activate", "POST", { authorization: "Bearer " + "a".repeat(32) });
    const billing = () => request("/membership/billing", "POST", { ...owner, origin });
    expect((await request("/membership?welcome=1", "GET", owner)).status).toBe(409);
    expect((await activate()).status).toBe(409);
    expect(await count(staging, "activations")).toBe(0);
    const settle = async (payload: string) => expect((await worker.fetch(signed(payload), staging)).status).toBe(200);
    await settle(invoicePaid("paid"));
    await settle(checkout("completed"));
    await settle(invoicePaid("paid"));
    expect(await count(staging, "licenses")).toBe(1);
    expect((await request("/membership")).status).toBe(403);
    expect((await request("/membership/billing", "POST", { ...owner, origin: "https://elsewhere.example" })).status).toBe(403);
    expect((await request("/v1/membership/activate", "POST", owner)).status).toBe(403);
    household = "different";
    expect((await billing()).status).toBe(409);
    expect((await activate()).status).toBe(409);
    household = "h";
    const result = await activate();
    expect(result.status).toBe(200);
    const granted = await result.json() as { license_key: string; valid_until: string; status: string };
    expect(granted.status).toBe("active");
    expect(granted.license_key).toBeTruthy();
    expect(await (await activate()).json()).toEqual(granted);
    expect(await count(staging, "activations")).toBe(1);
    const initial = await manage();
    expect(initial.headers.get("cache-control")).toContain("no-store");
    const html = await initial.text();
    expect(html).toContain("Renewal is on");
    expect(html).not.toContain(granted.license_key);
    const redirect = await billing();
    expect(redirect.status).toBe(303);
    expect(redirect.headers.get("location")).toMatch(/^https:\/\/billing\.stripe\.com\//);
    Object.assign(sub, { cancel_at_period_end: false, cancel_at: sub.items.data[0]!.current_period_end });
    expect(await (await manage()).text()).toContain("Renewal is off");
    expect(await (await activate()).json()).toEqual(granted);
    installId = "device-b";
    expect((await activate()).status).toBe(200);
    installId = "device-c";
    expect((await activate()).status).toBe(409);
    expect(await count(staging, "activations")).toBe(2);
    Object.assign(sub, { cancel_at: null, cancel_at_period_end: true });
    expect(await (await manage()).text()).toContain("Renewal is off");
    Object.assign(sub, { cancel_at: sub.items.data[0]!.current_period_end + 86400, cancel_at_period_end: false });
    expect(await (await manage()).text()).toContain("Cancellation scheduled");
    Object.assign(sub, { customer: "another-customer" });
    expect((await billing()).status).toBe(503);
    await staging.DB.prepare("update licenses set status='revoked'").run();
    expect((await activate()).status).toBe(409);
    for (const overrides of [{ BEDE_ENVIRONMENT: "production" }, { STRIPE_SECRET_KEY: "sk_live_refused" }]) {
      const response = await worker.fetch(new Request(origin + "/membership", { headers: owner }), { ...staging, ...overrides });
      expect(response.status).toBe(404);
    }
  });

  it.each([false, true])("reconciles delayed payments once unless released (released=%s)", async released => {
    const { env } = await fixture();
    const staging = { ...env, SANDBOX_SESSIONS: true, BEDE_ENVIRONMENT: "staging",
      PUBLIC_BASE_URL: "https://bede-license-server-staging.example.workers.dev" };
    await env.DB.prepare("update membership_orders set expires=unixepoch()-1").run();
    if (released) await env.DB.prepare("insert into unpaid_checkout_releases select operation,unixepoch() from membership_orders").run();
    for (const event of [invoicePaid("late"), checkout("complete"), invoicePaid("late")]) {
      expect((await handleStripeWebhook(signed(event), staging)).status).toBe(200);
    }
    expect(await count(env, "licenses")).toBe(released ? 0 : 1);
    expect(sendSpy).toHaveBeenCalledTimes(released ? 0 : 1);
  });

  it("sends only the membership link on first delivery and retry", async () => {
    const { env } = await fixture();
    const staging = { ...env, SANDBOX_SESSIONS: true, BEDE_ENVIRONMENT: "staging",
      PUBLIC_BASE_URL: "https://bede-license-server-staging.example.workers.dev" };
    sendSpy.mockRejectedValueOnce(new Error("temporary outage"));
    await handleStripeWebhook(signed(checkout("evt_try")), staging);
    expect(sendSpy).toHaveBeenCalledTimes(1);
    await staging.DB.prepare("update license_deliveries set next_attempt_at='2000-01-01'").run();
    expect((await retryUndelivered(staging, new Date().toISOString())).sent).toBe(1);
    const license = await staging.DB.prepare("select license_key from licenses").first<{ license_key: string }>();
    expect(!!license?.license_key).toBe(true);
    expect(sendSpy).toHaveBeenCalledTimes(2);
    for (const [message] of sendSpy.mock.calls) {
      for (const content of [message.html, htmlToText(message.html)]) {
        expect(content.includes(staging.PUBLIC_BASE_URL + "/membership/sign-in?ref=")).toBe(true);
        expect(content).toContain("one-time sign-in code");
        expect((message.subject + content).includes(license!.license_key)).toBe(false);
        expect(/paste|license key|download bede/i.test(content)).toBe(false);
      }
    }
  });

  it("applies the same renewal deadline to authorized hosts, validation and membership", async () => {
    const { env } = await fixture();
    const origin = "https://license.example.com";
    const staging: Env = { ...env, BEDE_ENVIRONMENT: "staging", PUBLIC_BASE_URL: origin,
      STRIPE_PORTAL_CONFIGURATION: "bpc_test", HOUSEHOLDS: {
        resolve: async () => null,
        billingOwner: async () => ({ household: "h", role: "household_owner", adultVerified: true }),
        authorizedHost: async () => ({ household: "h", installId: "host-a", authorized: true }),
      } };
    await handleStripeWebhook(signed(checkout("evt_recover")), staging);
    const activate = () => worker.fetch(new Request(origin + "/v1/membership/activate", {
      method: "POST", headers: { authorization: "Bearer " + "x".repeat(32) },
    }), staging);
    const view = async () => (await worker.fetch(new Request(origin + "/membership", {
      headers: { cookie: "__Host-bede=verified" },
    }), staging)).text();
    const due = Math.floor(Date.now() / 1000) - 3600;
    const deadline = new Date((due + 7 * 86400) * 1000);
    await env.DB.prepare("update licenses set valid_until=?").bind(new Date(due * 1000).toISOString()).run();
    expect((await activate()).status).toBe(409);
    await env.DB.prepare("insert into membership_recovery(subscription,invoice,due,founding) values ('sub_1','in_retry',?,0)").bind(due).run();
    const result = await activate();
    expect(result.status).toBe(200);
    const data = await result.json() as { license_key: string; valid_until: string };
    expect(data.valid_until).toBe(deadline.toISOString());
    const validate = async () => (await worker.fetch(new Request(origin + "/v1/validate", {
      method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ install_id: "host-a", license_key: data.license_key }),
    }), staging)).json();
    expect(await validate()).toMatchObject({ status: "active", valid_until: deadline.toISOString() });
    expect(await view()).toContain("Temporary renewal recovery access until " + deadline.toUTCString());
    const clock = vi.spyOn(Date, "now").mockReturnValue(deadline.getTime());
    try {
      expect((await activate()).status).toBe(409);
      expect(await validate()).toMatchObject({ status: "revoked" });
      expect(await view()).not.toContain("Temporary renewal recovery");
    } finally { clock.mockRestore(); }
  });

  it("keeps host grants separate from single-use browser sign-in through checkout and logout", async () => {
    const { env, sub, cancel } = await fixture();
    const origin = "https://bede-license-server-staging.example.workers.dev";
    const sandbox = { ...env, STRIPE_SECRET_KEY: "rk_test_fixture", PUBLIC_BASE_URL: origin, BEDE_ENVIRONMENT: "staging", STRIPE_PORTAL_CONFIGURATION: "bpc_sandbox" };
    const db = env.DB;
    await db.prepare(readFileSync(new URL("../../scripts/staging-access.sql", import.meta.url), "utf8")).run();
    const grant = async (kind: string, device: string | null) => {
      const token = randomBytes(32).toString("hex");
      await db.prepare("insert into sandbox_access values (?,?, 'h', ?, unixepoch()+600)")
        .bind(createHash("sha256").update(token).digest("hex"), kind, device).run();
      return token;
    };
    const invitation = await grant("invite", null);
    const credential = await grant("host", "host-a");
    const signIn = (invite: string) => stagingWorker.fetch(new Request(origin + "/membership/sign-in", {
      method: "POST", headers: { origin, "content-type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({ invite }).toString(),
    }), sandbox);
    expect((await signIn(credential)).status).toBe(403);
    const login = await signIn(invitation);
    const cookie = login.headers.get("set-cookie")!.split(";")[0]!;
    const visit = (path: string, method = "GET") => stagingWorker.fetch(
      new Request(origin + path, { method, headers: { cookie, origin } }), sandbox);
    const activate = () => stagingWorker.fetch(new Request(origin + "/v1/membership/activate", {
      method: "POST", headers: { authorization: "Bearer " + credential },
    }), sandbox);
    expect((await activate()).status).toBe(409);
    expect((await visit("/membership?welcome=1")).status).toBe(409);
    const unrelated = signed(stripeEvent("evt_other", "customer.subscription.updated",
      { object: "subscription", id: "sub_other", customer: "cus_other" }));
    const skipped = await stagingWorker.fetch(new Request(origin + "/v1/webhooks/stripe", {
      method: "POST", body: await unrelated.text(), headers: unrelated.headers,
    }), sandbox);
    expect(await skipped.json()).toEqual({ received: true, handled: false });
    expect(await db.prepare("select 1 from webhook_events").first()).toBeNull();
    const notice = signed(checkout("evt_staging"));
    const received = await stagingWorker.fetch(new Request(origin + "/v1/webhooks/stripe", {
      method: "POST", body: await notice.text(), headers: notice.headers,
    }), sandbox);
    expect(received.status).toBe(200);
    const result = await activate();
    expect(result.status).toBe(200);
    const data = await result.json() as { license_key: string };
    expect(data.license_key).toBeTruthy();
    const page = await (await visit("/membership")).text();
    expect(page).not.toContain(data.license_key);
    expect(page).toContain("Computers linked to your membership: 1 of 2");
    expect((await visit("/membership/billing", "POST")).status).toBe(303);
    const path = "/membership/request-cancellation";
    expect(page).toContain('action="' + path + '"');
    expect(page).not.toContain('href="/cancel"');
    expect((await visit(path)).status).toBe(405);
    expect((await stagingWorker.fetch(new Request(origin + path, {
      method: "POST", headers: { origin: "https://elsewhere.example", cookie },
    }), sandbox)).status).toBe(403);
    expect(await count(env, "cancellation_requests")).toBe(0);
    Object.assign(sub, { customer: "mismatch" });
    const unavailable = await visit("/membership/billing", "POST");
    expect(unavailable.status).toBe(503);
    expect(await unavailable.text()).toContain('action="' + path + '"');
    const pending = await visit(path, "POST");
    expect(pending.status).toBe(202);
    const receipt = await pending.text();
    expect(receipt).toContain("pending review");
    expect(receipt).not.toContain(data.license_key);
    expect(await (await visit(path, "POST")).text()).toBe(receipt);
    expect(await count(env, "cancellation_requests")).toBe(1);
    expect(await db.prepare("select status from cancellation_requests").first()).toEqual({ status: "received" });
    expect(await db.prepare("select count(*) as n from billing_events where action='cancellation_requested' and outcome='pending'").first()).toEqual({ n: 1 });
    expect(cancel).not.toHaveBeenCalled();
    expect((await visit("/membership/sign-out", "POST")).status).toBe(303);
    expect((await visit(path, "POST")).status).toBe(403);
    expect((await visit("/membership")).status).toBe(403);
    expect((await activate()).status).toBe(200);
    await db.prepare("update sandbox_access set expires=0 where kind='host'").run();
    expect((await activate()).status).toBe(403);
  });

  it.each(["price", "currency", "customer", "intent", "amount", "order", "zero", "trialing", "consent"])(
    "rejects incorrect %s before issuing", async (field) => {
      const { env, sub, invoice, payment, session } = await fixture();
      if (field === "price") sub.items.data[0]!.price.id = "wrong";
      if (field === "currency") invoice.currency = "cad";
      if (field === "customer") payment.customer = "other";
      if (field === "intent") payment.status = "processing";
      if (field === "amount") payment.amount_received--;
      if (field === "order") sub.metadata.bede_operation = "unknown";
      if (field === "zero") invoice.amount_paid = invoice.amount_due = 0;
      if (field === "trialing") sub.status = "trialing";
      if (field === "consent") session.payment_status = "unpaid";
      expect((await handleStripeWebhook(signed(checkout("early")), env)).status).toBe(200);
      expect(await count(env, "licenses")).toBe(0);
      expect(sendSpy).not.toHaveBeenCalled();
    });

  it("ends only the refunded subscription and reopens later failure without another charge", async () => {
    const { env, charge, refund, cancel, send } = await fixture();
    await handleStripeWebhook(signed(checkout("paid")), env);
    expect(await status(env)).toBe("active");
    await env.DB.prepare(`insert into licenses(id, customer_id, tier, seats, max_activations, status,
      payment_provider, external_customer_id, external_subscription_id, license_key, created_at)
      select 'other',customer_id,tier,seats,max_activations,status,payment_provider,external_customer_id,
      'other','other-key',created_at from licenses`).run();
    charge.refunded = true;
    charge.amount_refunded = refund.amount;
    expect((await send("full", "refund.created")).status).toBe(200);
    await send("full", "refund.created");
    expect(cancel).toHaveBeenCalledExactlyOnceWith("sub_1", { invoice_now: false, prorate: false });
    refund.status = "failed";
    charge.refunded = false;
    charge.amount_refunded = 0;
    await send("late", "refund.failed");
    await handleStripeWebhook(signed(checkout("stale")), env);
    expect((await env.DB.prepare("select status,hold_reason from licenses order by external_subscription_id").all()).results)
      .toEqual([{ status: "active", hold_reason: null }, { status: "revoked", hold_reason: "refund" }]);
    expect(await env.DB.prepare("select reason from membership_reviews").first()).toEqual({ reason: "failed refund" });
    expect(cancel).toHaveBeenCalledTimes(1);
  });

  it.each(["partial", "pending", "dispute"])("routes %s to review without revocation", async (kind) => {
    const { env, charge, refund, send, cancel } = await fixture();
    await handleStripeWebhook(signed(checkout("paid")), env);
    if (kind === "partial") charge.amount_refunded = refund.amount = 500;
    if (kind === "pending") refund.status = "pending";
    if (kind === "dispute") charge.disputed = true;
    await send("review", kind === "dispute" ? "charge.dispute.created" : "refund.updated");
    expect(await status(env)).toBe("active");
    expect(await count(env, "membership_reviews")).toBe(1);
    expect(cancel).not.toHaveBeenCalled();
  });
});
