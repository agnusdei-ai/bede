/**
 * The first-30-days cancellation, driven through the Worker's own routes with
 * a Stripe stand-in and intercepted email. Sample data only.
 */
import { createHmac } from "node:crypto";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { finishContractCancellations } from "../../src/billing/contract_cancellation";
import worker from "../../src/index";
import { setStripeFactoryForTests } from "../../src/stripe_client";
import type { Env } from "../../src/types";
import { createTestD1 } from "../helpers/d1sqlite";

const { sendSpy } = vi.hoisted(() => ({
  sendSpy: vi.fn(async (_m: { to: string; subject: string; html: string }) => ({ id: "msg_1" })) }));
vi.mock("../../src/email/resend", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../src/email/resend")>()),
  createResendClient: vi.fn(() => ({ send: sendSpy })),
}));

const ORIGIN = "https://licensing.example";
const KEY = "payload.signature";
const DAY = 86_400;
const now = () => Math.floor(Date.now() / 1000);
let ip = 0;

function world(options: { paidDaysAgo?: number; activatedDaysAgo?: number | null } = {}) {
  const paidAt = now() - (options.paidDaysAgo ?? 3) * DAY;
  const base = { customer: "cus_1", livemode: false, currency: "usd" };
  const calls: string[] = [];
  const invoice = { ...base, id: "in_1", status: "paid", total: 275_494, amount_due: 275_494, amount_paid: 275_494,
    billing_reason: "subscription_create", status_transitions: { paid_at: paidAt },
    parent: { subscription_details: { subscription: "sub_1" } } };
  const sub = { ...base, id: "sub_1", status: "active", cancel_at_period_end: false, latest_invoice: "in_1",
    metadata: { bede_plan: "family_annual" },
    items: { has_more: false, data: [{ current_period_end: paidAt + 365 * DAY,
      price: { nickname: null, unit_amount: 259_900, currency: "usd", recurring: { interval: "year" } } }] } };
  const charge = { ...base, id: "ch_1", payment_intent: "pi_1", paid: true, disputed: false, refunded: false,
    amount_captured: 275_494, amount_refunded: 0 };
  const refunds: Array<Record<string, unknown>> = [];
  const state = { calls, invoice, invoices: [invoice] as unknown[], sub, charge, refunds, keys: [] as string[],
    stopWorks: true, refundWorks: true,
    settle(status = "succeeded") {
      refunds[0]!.status = status;
      if (status === "succeeded") Object.assign(charge, { refunded: true, amount_refunded: 275_494 });
    } };
  setStripeFactoryForTests(() => ({
    subscriptions: {
      retrieve: async () => structuredClone(sub),
      update: async (_id: string, change: object) => {
        calls.push("stop");
        if (!state.stopWorks) throw Error("Stripe down");
        return structuredClone(Object.assign(sub, change));
      },
      cancel: async () => { calls.push("cancel"); return { id: "sub_1", status: "canceled" }; },
    },
    invoices: { list: async (q: { status?: string }) => ({ has_more: false, data: q.status === "open" ? [] : state.invoices }),
      retrieve: async () => invoice },
    invoicePayments: { list: async () => ({ has_more: false,
      data: [{ invoice: "in_1", amount_paid: 275_494, payment: { payment_intent: "pi_1" } }] }) },
    paymentIntents: { retrieve: async () => ({ latest_charge: charge }) },
    charges: { retrieve: async () => charge },
    refunds: {
      list: async () => ({ has_more: false, data: refunds }),
      retrieve: async () => refunds[0],
      create: async (p: Record<string, unknown>, o: { idempotencyKey: string }) => {
        calls.push("refund");
        if (!state.refundWorks) throw Error("Stripe down");
        // Stripe answers a repeated key with the first refund.
        if (!state.keys.includes(o.idempotencyKey)) {
          state.keys.push(o.idempotencyKey);
          refunds.push({ id: `re_${refunds.length + 1}`, status: "pending", currency: "usd", ...p });
        }
        return refunds[0];
      },
    },
  }) as never);
  return state;
}

async function seed(options: { activatedDaysAgo?: number | null } = {}): Promise<Env> {
  const env = { DB: createTestD1(), STRIPE_SECRET_KEY: "sk_test_fake", STRIPE_WEBHOOK_SECRET: "whsec_test",
    BEDE_ENVIRONMENT: "staging", PUBLIC_BASE_URL: ORIGIN, RESEND_API_KEY: "re_test", OPERATOR_TOKEN: "op-test",
    RESEND_FROM_ADDRESS: "Bede <licenses@bede.example>", OPERATOR_ALERT_EMAIL: "owner@bede.example" } as Env;
  await env.DB.prepare("insert into customers (id,email,created_at) values ('cust','parent@example.com','2026-12-01')").run();
  await env.DB.prepare(`insert into licenses (id,customer_id,tier,seats,max_activations,status,valid_until,payment_provider,
    external_customer_id,external_subscription_id,license_key,created_at)
    values ('lic','cust','core',6,2,'active','2027-12-01T00:00:00.000Z','stripe','cus_1','sub_1',?,'2026-12-01')`).bind(KEY).run();
  if (options.activatedDaysAgo != null) await env.DB.prepare(`insert into activations
    (id,license_id,install_id,first_seen_at,last_heartbeat_at) values ('a','lic','i',?,?)`)
    .bind(...Array(2).fill(new Date((now() - options.activatedDaysAgo * DAY) * 1000).toISOString())).run();
  return env;
}

const post = (env: Env, path: string, fields: Record<string, string>, headers: Record<string, string> = {}) =>
  worker.fetch!(new Request(ORIGIN + path, { method: "POST",
    headers: { "content-type": "application/x-www-form-urlencoded", "cf-connecting-ip": `198.51.100.${++ip}`, ...headers },
    body: new URLSearchParams(fields).toString() }) as never, env, undefined as never);
const SIGNED = { license_key: KEY, agree: "yes", signed_name: "Sample Parent" };
const row = (env: Env) => env.DB.prepare("select * from contract_cancellations").first<Record<string, unknown>>();
const licenseStatus = async (env: Env) => (await env.DB.prepare("select status from licenses").first<{ status: string }>())!.status;
const family = () => sendSpy.mock.calls.map(([m]) => m).filter((m) => m.to === "parent@example.com");
const owner = () => sendSpy.mock.calls.map(([m]) => m).filter((m) => m.to === "owner@bede.example");

async function refundEvent(env: Env, id: string, type = "refund.updated") {
  const body = JSON.stringify({ id, object: "event", api_version: "2025-09-30.clover", created: now(), livemode: false, type,
    data: { object: { object: "refund", id: "re_1", charge: "ch_1" } } });
  const v1 = createHmac("sha256", "whsec_test").update(`${now()}.${body}`).digest("hex");
  return worker.fetch!(new Request(`${ORIGIN}/v1/webhooks/stripe`, { method: "POST", body,
    headers: { "content-type": "application/json", "stripe-signature": `t=${now()},v1=${v1}` } }) as never, env, undefined as never);
}

beforeEach(() => { sendSpy.mockReset(); sendSpy.mockResolvedValue({ id: "msg_1" }); });

describe("the 30-day form", () => {
  it("shows the refund, the installment and access lines, and changes nothing when opened", async () => {
    const s = world(); const env = await seed();
    const html = await (await post(env, "/cancel/view", { license_key: KEY })).text();
    expect(html).toContain("$2,754.94");
    expect(html).toContain("We will not charge you again.");
    expect(html).toContain("You can use Bede until your refund is complete");
    expect(html).toContain("My family will not be enrolling in Bede");
    expect(html).toContain("Anything you'd like us to know or improve?");
    expect(html).toContain("Cancel my contract</button>");
    // The renewal-only choice stays, though the Stripe price has no nickname.
    expect(html).toContain('action="/cancel/confirm"');
    expect(s.calls).toEqual([]);
    expect(await row(env)).toBeNull();
  });

  it("stops the renewal, refunds once, and says started until Stripe confirms", async () => {
    const s = world(); const env = await seed();
    const res = await post(env, "/cancel/contract", { ...SIGNED, feedback: "Sample note" });
    const html = await res.text();
    expect(res.status).toBe(200);
    expect(s.calls).toEqual(["stop", "refund"]);
    expect(html).toMatch(/<strong>\$2,754\.94<\/strong> refund has started/);
    expect(html).not.toMatch(/<\/strong> refund is complete|no longer use Bede/);
    expect(await licenseStatus(env)).toBe("active");
    expect(await row(env)).toMatchObject({ state: "refund_started", signed_name: "Sample Parent", feedback: "Sample note",
      statement: "I am canceling my Bede contract within the first 30 days. My family will not be enrolling in Bede." });
    expect(family()).toHaveLength(1);
    expect(family()[0]!.html).toContain("has started");

    // Still on its way: no hold, no alarm to the owner.
    await refundEvent(env, "evt_pending");
    expect(await licenseStatus(env)).toBe("active");
    expect(owner()).toHaveLength(0);

    s.settle();
    expect((await refundEvent(env, "evt_done")).status).toBe(200);
    expect(await licenseStatus(env)).toBe("revoked");
    expect((await row(env))!.state).toBe("refunded");
    const again = await (await post(env, "/cancel/contract", SIGNED)).text();
    expect(again).toContain("</strong> refund is complete");
    expect((await (await post(env, "/cancel/view", { license_key: KEY })).text())).not.toContain('action="/cancel/confirm"');
    expect(s.refunds).toHaveLength(1);
    expect(family()).toHaveLength(1);
  });

  it("two presses at once make one refund and one email", async () => {
    const s = world(); const env = await seed();
    await Promise.all([post(env, "/cancel/contract", SIGNED), post(env, "/cancel/contract", SIGNED)]);
    expect(s.refunds).toHaveLength(1);
    expect(family()).toHaveLength(1);
  });

  it("does not refund while the renewal stop is unconfirmed, then the scheduled job finishes it", async () => {
    const s = world(); const env = await seed(); s.stopWorks = false;
    const res = await post(env, "/cancel/contract", SIGNED);
    expect(res.status).toBe(202);
    expect(await res.text()).toContain("not been able to turn off your renewal yet");
    expect(s.calls).not.toContain("refund");
    expect(family()).toHaveLength(0);
    s.stopWorks = true;
    await finishContractCancellations(env);
    expect(s.refunds).toHaveLength(1);
    expect(family()).toHaveLength(1);
    // A lost notice from Stripe is recovered the same way.
    s.settle();
    await finishContractCancellations(env);
    expect((await row(env))!.state).toBe("refunded");
    expect(await licenseStatus(env)).toBe("revoked");
  });

  it("a refund Stripe refuses is never called done, and the owner is told once", async () => {
    const s = world(); const env = await seed();
    await post(env, "/cancel/contract", SIGNED);
    s.settle("failed");
    await finishContractCancellations(env);
    await finishContractCancellations(env);
    expect((await row(env))!.state).toBe("refund_failed");
    expect(await licenseStatus(env)).toBe("active");
    expect(owner().filter((m) => m.subject.includes("30-day"))).toHaveLength(1);
    expect(await (await post(env, "/cancel/contract", SIGNED)).text()).toContain("refund did not go through");
  });

  it("a refund already made by hand is not made again", async () => {
    const s = world(); const env = await seed(); s.stopWorks = false;
    await post(env, "/cancel/contract", SIGNED);
    s.stopWorks = true;
    s.refunds.push({ id: "re_hand", status: "succeeded", charge: "ch_1", amount: 275_494, currency: "usd" });
    await finishContractCancellations(env);
    expect(s.calls).not.toContain("refund");
    expect((await row(env))!.state).toBe("review");
  });

  it("an email that fails is sent again later", async () => {
    world(); const env = await seed();
    sendSpy.mockRejectedValueOnce(new Error("mail down"));
    expect(await (await post(env, "/cancel/contract", SIGNED)).text()).toContain("Keep this page as your record");
    await finishContractCancellations(env);
    await finishContractCancellations(env);
    expect(family()).toHaveLength(2); // one refused, one sent
    expect((await row(env))!.email_sent_at).not.toBeNull();
  });
});

describe("who may use it, and when", () => {
  it.each([[31, 31, "ended"], [40, 29, "open"], [40, null, "check"], [29, null, "open"]] as const)(
    "paid %s days ago, activated %s days ago: %s", async (paidDaysAgo, activatedDaysAgo, expected) => {
      const s = world({ paidDaysAgo }); const env = await seed({ activatedDaysAgo });
      const html = await (await post(env, "/cancel/view", { license_key: KEY })).text();
      expect(html.includes("Cancel my contract</button>")).toBe(expected === "open");
      expect(html.includes("Your 30-day refund period ended")).toBe(expected === "ended");
      expect(html).toContain('action="/cancel/confirm"');
      const res = await post(env, "/cancel/contract", SIGNED);
      expect(res.status).toBe({ open: 200, ended: 409, check: 202 }[expected]);
      expect(s.refunds).toHaveLength(expected === "open" ? 1 : 0);
      // One that needs a person reaches the owner, and is listed for them.
      expect(owner()).toHaveLength(expected === "check" ? 1 : 0);
    });

  it.each([
    ["a dispute", (s: ReturnType<typeof world>) => { s.charge.disputed = true; }],
    ["an earlier refund", (s: ReturnType<typeof world>) => { s.charge.amount_refunded = 100; }],
    ["a second invoice", (s: ReturnType<typeof world>) => { s.invoices = [{ ...s.invoice, id: "in_2" }, s.invoice]; }],
    ["another customer's payment", (s: ReturnType<typeof world>) => { s.invoice.customer = "cus_2"; }],
  ])("%s is left to the owner, not refunded", async (_name, change) => {
    const s = world(); const env = await seed(); change(s);
    expect((await post(env, "/cancel/contract", SIGNED)).status).toBe(202);
    expect(s.calls).toEqual([]);
    expect(owner()).toHaveLength(1);
  });

  it("refuses an unsigned form, an unknown key and another site's post", async () => {
    const s = world(); const env = await seed();
    expect((await post(env, "/cancel/contract", { license_key: KEY, signed_name: "Sample Parent" })).status).toBe(400);
    expect((await post(env, "/cancel/contract", { license_key: KEY, agree: "yes" })).status).toBe(400);
    expect((await post(env, "/cancel/contract", { ...SIGNED, license_key: "other" })).status).toBe(404);
    expect((await post(env, "/cancel/contract", SIGNED, { "sec-fetch-site": "cross-site" })).status).toBe(403);
    expect(s.calls).toEqual([]);
    expect(await row(env)).toBeNull();
  });

  it("escapes what the adult typed", async () => {
    world(); const env = await seed();
    const html = await (await post(env, "/cancel/contract", { ...SIGNED, signed_name: "<img src=x>" })).text();
    expect(html).not.toContain("<img src=x>");
    expect(family()[0]!.html).not.toContain("<img src=x>");
  });
});

describe("the emailed link", () => {
  async function link(env: Env) {
    await post(env, "/cancel/email-link", { account_email: "parent@example.com" });
    return family()[0]!.html.match(/https:\/\/licensing\.example\/cancel\/link#([A-Za-z0-9_-]+)/)!;
  }

  it("is really sent, opens a page that changes nothing, and is good for one cancellation", async () => {
    const s = world(); const env = await seed();
    const [url, token] = await link(env);
    const landing = await worker.fetch!(new Request(url!) as never, env, undefined as never);
    expect(landing.status).toBe(200);
    expect(await landing.text()).toContain('action="/cancel/view"');
    expect(await (await post(env, "/cancel/view", { token: token! })).text()).toContain("Cancel my contract</button>");
    expect(s.calls).toEqual([]);
    const signed = { token: token!, agree: "yes", signed_name: "Sample Parent" };
    // An incomplete form does not use the link up.
    expect((await post(env, "/cancel/contract", { token: token! })).status).toBe(400);
    expect((await post(env, "/cancel/contract", signed)).status).toBe(200);
    expect(await (await post(env, "/cancel/contract", signed)).text()).toContain("has started");
    expect(s.refunds).toHaveLength(1);
  });

  it("says the same to a stranger's address, and sends nothing", async () => {
    world(); const env = await seed();
    const known = await (await post(env, "/cancel/email-link", { account_email: "parent@example.com" })).text();
    const unknown = await (await post(env, "/cancel/email-link", { account_email: "nobody@example.com" })).text();
    expect(unknown).toBe(known);
    expect(sendSpy).toHaveBeenCalledTimes(1);
  });
});

it("tells the owner about a request from someone with no key and no email, and lists it", async () => {
  world(); const env = await seed();
  await post(env, "/cancel/request", { account_email: "old@example.com", name: "Sample Parent" });
  expect(owner()).toHaveLength(1);
  const list = await worker.fetch!(new Request(`${ORIGIN}/operator/cancellations`,
    { headers: { authorization: "Bearer op-test" } }) as never, env, undefined as never);
  expect(await list.json()).toMatchObject({ requests: [{ account_email: "old@example.com", status: "received" }], contracts: [] });
});
