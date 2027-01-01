/**
 * A family's whole membership through the Worker's own routes: buy, key,
 * install, renew, fail a payment, change a card, lose a key, cancel, and come
 * back (decision 74). Stripe is test/helpers/stripe_world.ts and mail is
 * caught at fetch, so the real email client runs. Sample data only.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import worker from "../src/index";
import { decodeLicensePayload } from "../src/license/encode";
import type { Env } from "../src/types";
import { createTestD1 } from "./helpers/d1sqlite";
import { SAMPLE_TAX_CODE } from "./helpers/stripe_fake";
import { StripeWorld } from "./helpers/stripe_world";
import { VECTOR } from "./vectors/cross-language";

const ORIGIN = "https://licensing.agnusdei.ai";
const PARENT = "parent@family-sample.net";
const OWNER = "ops@agnusdei.ai";
const DAY = 86_400_000;
const START = Date.parse("2027-02-01T15:00:00Z");
const CHECKOUT = "/checkout/family-annual";

let stripe: StripeWorld;
let mail: Array<{ to: string; subject: string; html: string }>;
let mailWorks: boolean;
let ip = 0;

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: START });
  stripe = new StripeWorld().install();
  mail = [];
  mailWorks = true;
  vi.stubGlobal("fetch", async (url: string, init: { body: string }) => {
    if (!String(url).startsWith("https://api.resend.com/")) throw Error("unexpected request");
    if (!mailWorks) return new Response("{}", { status: 500 });
    mail.push(JSON.parse(init.body));
    return Response.json({ id: `msg_${mail.length}` });
  });
});
afterEach(() => vi.useRealTimers());

const later = (ms: number) => vi.setSystemTime(Date.now() + ms);

function open(overrides: Partial<Env> = {}): Env {
  return { DB: createTestD1(), PUBLIC_BASE_URL: ORIGIN, STRIPE_SECRET_KEY: "sk_test_fake", STRIPE_WEBHOOK_SECRET: stripe.secret,
    STRIPE_CHECKOUT_LOOKUP_KEYS: "bede_family_annual", STRIPE_PRODUCT_TAX_CODE: SAMPLE_TAX_CODE, STRIPE_PORTAL_CONFIGURATION: "bpc_test",
    RESEND_API_KEY: "re_test", RESEND_FROM_ADDRESS: "Bede <licenses@agnusdei.ai>", OPERATOR_ALERT_EMAIL: OWNER,
    ED25519_PRIVATE_KEY: VECTOR.private_key_pem, ...overrides } as Env;
}

/** One browser: it keeps cookies and sends forms as a browser does. */
class Browser {
  readonly cookies = new Map<string, string>();
  constructor(readonly env: Env) {}
  async go(path: string, form?: Record<string, string>, headers: Record<string, string> = {}): Promise<{ status: number; html: string; location: string | null; headers: Headers }> {
    const res = await worker.fetch!(new Request(new URL(path, ORIGIN), {
      method: form ? "POST" : "GET",
      headers: { accept: "text/html", "cf-connecting-ip": `198.51.100.${++ip % 250}`, "sec-fetch-site": form ? "same-origin" : "none",
        cookie: [...this.cookies].map(([k, v]) => `${k}=${v}`).join("; "),
        ...(form ? { "content-type": "application/x-www-form-urlencoded" } : {}), ...headers },
      ...(form ? { body: new URLSearchParams(form).toString() } : {}),
    }) as never, this.env);
    for (const line of res.headers.getSetCookie()) {
      expect(line).toMatch(/; Path=\/; Secure; HttpOnly; SameSite=Lax; Max-Age=\d+$/);
      const [name, value] = line.split(";")[0]!.split("=") as [string, string];
      if (value) this.cookies.set(name, value); else this.cookies.delete(name);
    }
    return { status: res.status, html: await res.text(), location: res.headers.get("location"), headers: res.headers };
  }
  async signIn(next = "buy", email = PARENT) {
    const asked = await this.go("/account/code", { next, email });
    expect(asked.status).toBe(200);
    return this.go("/account/verify", { next, email, code: lastCode(email) });
  }
}

const to = (address: string, subject?: RegExp) => mail.filter((m) => m.to === address && (!subject || subject.test(m.subject)));
const lastCode = (email = PARENT) => to(email, /sign-in code/).at(-1)!.html.replace(/<style[\s\S]*?<\/style>/g, "").replace(/<[^>]+>/g, " ").match(/\b\d{8}\b/)![0];
const ADDRESS = { line1: "1 Sample Street", city: "Austin", state: "TX", postal_code: "78701", adult: "yes" };
const cron = (env: Env, minute = 0) => worker.scheduled!({ cron: "*/15 * * * *", scheduledTime: Date.UTC(2027, 1, 1, 0, minute) } as never, env);
const count = async (env: Env, table: string) => (await env.DB.prepare(`select count(*) as n from ${table}`).first<{ n: number }>())!.n;
const license = (env: Env) => env.DB.prepare("select * from licenses order by created_at desc").first<Record<string, any>>();
const api = async (env: Env, path: string, body: object) => {
  const res = await worker.fetch!(new Request(ORIGIN + path, { method: "POST", headers: { "content-type": "application/json", "cf-connecting-ip": `203.0.113.${++ip % 250}` },
    body: JSON.stringify(body) }) as never, env);
  return { status: res.status, body: await res.json() as Record<string, any> };
};
const notify = (env: Env, type: string, object: object) => worker.fetch!(stripe.notice(ORIGIN, type, object) as never, env);
const session = () => [...stripe.sessions.values()].at(-1)!;
const refundNotice = (env: Env, id: string) => notify(env, "refund.updated", { object: "refund", id, charge: stripe.refunds.get(id)!.charge });

/** From nothing to an installed, paid membership. */
async function buy(env: Env) {
  const parent = new Browser(env);
  expect((await parent.signIn()).location).toBe(CHECKOUT);
  expect((await parent.go(CHECKOUT, ADDRESS)).status).toBe(200);
  const sub = stripe.pay(session().id);
  const account = await parent.go("/account?paid=1");
  return { parent, sub, account };
}

/** No page a family sees may break the copy rules. */
function plain(html: string) {
  const text = html.replace(/<(style|script)[\s\S]*?<\/\1>/g, " ").replace(/<[^>]+>/g, " ");
  expect(text).not.toMatch(/—|licence|undefined|null|NaN|\[object/);
}

describe("buying", () => {
  it("goes from the price to a working key with no one at Bede involved", async () => {
    const env = open();
    const parent = new Browser(env);

    const home = await parent.go("/");
    expect(home.html).toContain("$4,849.20 a year");
    expect(home.html, "the closed founding price is not shown beside it").not.toContain("Founding families");
    expect(home.html).toContain(`href="${CHECKOUT}"`);
    expect(home.html).toContain("Renews each year. Full refund in the first 30 days.");

    const first = await parent.go(CHECKOUT);
    expect(first.html).toContain("$4,849.20 a year for up to six children, before tax.");
    expect(first.html).toContain('action="/account/code"');

    const asked = await parent.go("/account/code", { next: "buy", email: " Parent@Family-Sample.net " });
    expect(asked.html).toContain("Enter your code");
    expect(asked.html, "the code is only in the email").not.toContain(lastCode());
    const signedIn = await parent.go("/account/verify", { next: "buy", code: lastCode() });
    expect([signedIn.status, signedIn.location]).toEqual([303, CHECKOUT]);

    const form = await parent.go(CHECKOUT);
    expect(form.html).toContain(PARENT);
    // The terms on record are the ones above the box, not first seen after it.
    const terms = form.html.indexOf("renews each year at $4,849.20 plus tax");
    expect(terms).toBeGreaterThan(0);
    expect(terms).toBeLessThan(form.html.indexOf('id="adult"'));
    expect(form.html).toContain("I am an adult, and the parent or guardian of the children who will use Bede.");

    const total = await parent.go(CHECKOUT, ADDRESS);
    expect(total.html).toContain('<span id="subtotal">$4,849.20</span>');
    expect(total.html).toContain('<span id="tax-line">$290.95</span>');
    expect(total.html).toContain('<span id="total">$5,140.15</span>');
    expect(total.html).toContain("renews each year at $4,849.20 plus tax");
    expect(total.html).toContain("first 30 days and get a full refund, tax included");
    expect(total.html).toContain(session().url);
    expect(session().params).toMatchObject({ mode: "subscription", allowed_payment_method_types: ["card"],
      automatic_tax: { enabled: true }, success_url: `${ORIGIN}/account?paid=1`, cancel_url: ORIGIN + CHECKOUT,
      line_items: [{ price: "price_live_annual", quantity: 1 }] });
    expect(await env.DB.prepare("select statement,terms from buyer_confirmations where operation=?")
      .bind(session().metadata.bede_operation).first()).toMatchObject({
      statement: "I am an adult, and the parent or guardian of the children who will use Bede.",
      terms: expect.stringContaining("$4,849.20") });

    const sub = stripe.pay(session().id);
    // Stripe's notice has not arrived. The page does not wait for it.
    const account = await parent.go("/account?paid=1");
    const row = (await license(env))!;
    expect(row).toMatchObject({ status: "active", tier: "core", seats: 6, external_subscription_id: sub, valid_until: "2028-02-01T15:00:00.000Z" });
    expect(account.html).toContain(row.license_key);
    expect(account.html).toContain("You have paid for Bede until <strong>February 1, 2028");
    expect(account.html).toContain("It renews on that date at $4,849.20 plus tax.");
    expect(to(PARENT, /Your Bede license/)).toHaveLength(1);
    expect(to(PARENT, /Your Bede license/)[0]!.html).toContain(row.license_key);
    expect(to(PARENT, /Your Bede license/)[0]!.html).toContain(`${ORIGIN}/account`);
    expect(to(OWNER)).toEqual([]);
    for (const p of [home, first, asked, form, total, account]) plain(p.html);

    // The late notice changes nothing.
    expect((await notify(env, "customer.subscription.created", stripe.subs.get(sub)!)).status).toBe(200);
    expect(await count(env, "licenses")).toBe(1);
    expect(to(PARENT, /Your Bede license/)).toHaveLength(1);

    // The installation: two computers, not three.
    const activate = (install: string) => api(env, "/v1/activate", { license_key: row.license_key, install_id: install });
    expect((await activate("a")).body.status).toBe("active");
    expect((await activate("b")).status).toBe(200);
    expect((await activate("c")).status).toBe(409);
    // The key itself ends 7 days after the paid year, for a home that never connects.
    expect(decodeLicensePayload(row.license_key)).toMatchObject({ tier: "core", seats: 6, expires: "2028-02-08" });
  });

  it("delivers the key when the family closes the page and only Stripe's notice arrives", async () => {
    const env = open(); const parent = new Browser(env);
    await parent.signIn(); await parent.go(CHECKOUT, ADDRESS);
    const sub = stripe.pay(session().id);
    expect((await notify(env, "checkout.session.completed", { ...session(), subscription: sub })).status).toBe(200);
    expect(to(PARENT, /Your Bede license/)).toHaveLength(1);
  });

  it("delivers the key by the hourly check when neither happens", async () => {
    const env = open(); const parent = new Browser(env);
    await parent.signIn(); await parent.go(CHECKOUT, ADDRESS); stripe.pay(session().id);
    await cron(env);
    expect(to(PARENT, /Your Bede license/)).toHaveLength(1);
  });

  it("shows the key on the page while email is down, and sends it later", async () => {
    const env = open(); const parent = new Browser(env);
    await parent.signIn(); await parent.go(CHECKOUT, ADDRESS); stripe.pay(session().id);
    mailWorks = false;
    expect((await parent.go("/account?paid=1")).html).toContain((await license(env))!.license_key);
    mailWorks = true; later(6 * 60_000);
    await cron(env, 15);
    expect(to(PARENT, /Your Bede license/)).toHaveLength(1);
  });

  it("asks for the box, a real address and a sellable state before Stripe is asked for a checkout", async () => {
    const env = open(); const parent = new Browser(env); await parent.signIn();
    const { adult: _, ...unticked } = ADDRESS;
    const missing = await parent.go(CHECKOUT, unticked);
    expect(missing.status).toBe(400);
    expect(missing.html).toContain("check the box");
    expect((await parent.go(CHECKOUT, { ...ADDRESS, postal_code: "x" })).status).toBe(400);
    stripe.taxReason = "not_supported";
    const blocked = await parent.go(CHECKOUT, ADDRESS);
    expect(blocked.status).toBe(409);
    expect(blocked.html).toContain("Change my address");
    expect(stripe.sessions.size).toBe(0);
    expect(await count(env, "buyer_confirmations")).toBe(0);
    stripe.taxReason = "standard_rated";
    expect((await parent.go(CHECKOUT, ADDRESS)).status).toBe(200);
  });

  it("lets a family who left Stripe's page continue, or change the address, without help", async () => {
    const env = open(); const parent = new Browser(env); await parent.signIn(); await parent.go(CHECKOUT, ADDRESS);
    const first = session();
    const back = await parent.go(CHECKOUT);
    expect(back.html).toContain("You have not paid yet. Your total with tax is $5,140.15.");
    expect(back.html).toContain(first.url);
    plain(back.html);
    expect((await parent.go("/account")).html).toContain("Finish your payment");
    expect((await parent.go(CHECKOUT, { start_over: "yes" })).location).toBe(CHECKOUT);
    expect(first.status).toBe("expired");
    expect((await parent.go(CHECKOUT)).html).toContain('id="address-form"');
    expect((await parent.go(CHECKOUT, { ...ADDRESS, city: "Dallas" })).status).toBe(200);
    expect(stripe.sessions.size).toBe(2);
    // And a checkout left for days simply starts again.
    later(3 * DAY); await parent.signIn();
    expect((await parent.go(CHECKOUT)).html).toContain('id="address-form"');
  });

  it("does not start over on a checkout that was just paid", async () => {
    const env = open(); const parent = new Browser(env); await parent.signIn(); await parent.go(CHECKOUT, ADDRESS);
    stripe.pay(session().id);
    expect((await parent.go(CHECKOUT, { start_over: "yes" })).location).toBe("/account");
    expect((await parent.go("/account")).html).toContain((await license(env))!.license_key);
  });

  it("makes one payable checkout from two presses at once, and never sells a second membership", async () => {
    const env = open(); const parent = new Browser(env); await parent.signIn();
    const both = await Promise.all([parent.go(CHECKOUT, ADDRESS), parent.go(CHECKOUT, ADDRESS)]);
    expect([...stripe.sessions.values()].filter((s) => s.status === "open")).toHaveLength(1);
    const payable = [...stripe.sessions.values()].find((s) => s.status === "open")!;
    for (const page of both) expect(page.html).toContain(payable.url);
    stripe.pay(payable.id);
    await parent.go("/account");
    const made = stripe.sessions.size;
    // Same person, another browser, another household cookie: still a member.
    const other = new Browser(env); later(2 * 60_000); await other.signIn();
    for (const b of [parent, other]) expect((await b.go(CHECKOUT, ADDRESS)).location).toBe("/account");
    expect(stripe.sessions.size).toBe(made);
  });

  it("refuses to issue on a payment that is not what was sold, and lets the family take it back", async () => {
    const env = open(); const parent = new Browser(env); await parent.signIn(); await parent.go(CHECKOUT, ADDRESS);
    const sub = stripe.pay(session().id, 100);
    const waiting = await parent.go("/account?paid=1");
    expect(waiting.html).toContain("We are checking your payment");
    expect(waiting.html).toContain("do not pay again");
    expect((await parent.go("/account/refund", {})).status, "not before it has had time to settle").toBe(409);
    later(11 * 60_000);
    const stuck = await parent.go("/account");
    expect(stuck.html).toContain("Refund my payment");
    plain(stuck.html);
    expect(await count(env, "licenses")).toBe(0);
    expect(to(OWNER), "one alert, however often the page is opened").toHaveLength(1);

    await Promise.all([parent.go("/account/refund", {}), parent.go("/account/refund", {})]);
    expect(stripe.refunds.size).toBe(1);
    expect([...stripe.refunds.values()][0]).toMatchObject({ amount: 100 });
    expect(stripe.subs.get(sub)!.status).toBe("canceled");
    const after = await parent.go("/account");
    expect(after.html).toContain("refund has started");
    expect(after.html, "nothing to wait for before buying again").toContain("Buy Bede");
    const id = [...stripe.refunds.keys()][0]!;
    expect((await refundNotice(env, id)).status).toBe(200);
    stripe.settleRefund();
    expect((await refundNotice(env, id)).status).toBe(200);
    expect(to(OWNER)).toHaveLength(1);
    const done = await parent.go("/account");
    expect(done.html).toContain("refund is complete");
    expect(done.html).not.toContain("has started");
    // Nothing late can issue it, and the family can buy again.
    await cron(env);
    expect(await count(env, "licenses")).toBe(0);
    expect((await parent.go(CHECKOUT, ADDRESS)).status).toBe(200);
  });

  it("finishes that refund by itself when Stripe was down", async () => {
    const env = open(); const parent = new Browser(env); await parent.signIn(); await parent.go(CHECKOUT, ADDRESS);
    stripe.pay(session().id, 100); later(11 * 60_000);
    await parent.go("/account");
    // Down between the request and the refund.
    const real = stripe.subs.get.bind(stripe.subs);
    let reads = 0;
    stripe.subs.get = ((id: string) => { if (++reads > 1) throw Error("down"); return real(id); }) as never;
    await parent.go("/account/refund", {});
    stripe.subs.get = real as never;
    expect(stripe.refunds.size).toBe(0);
    expect((await parent.go("/account")).html).toContain("We have your refund request");
    await cron(env, 15);
    expect(stripe.refunds.size).toBe(1);
  });

  it("says something useful when Stripe is down, and changes nothing", async () => {
    const env = open(); const parent = new Browser(env); await parent.signIn();
    stripe.down = true;
    const failed = await parent.go(CHECKOUT, ADDRESS);
    expect(failed.status).toBe(502);
    expect(failed.html).toContain("Nothing was charged");
    expect(failed.html).toContain(`href="${CHECKOUT}">Try again</a>`);
    expect(failed.html).not.toContain("Contact us");
    expect(await count(env, "membership_orders")).toBe(0);
  });
});

describe("the membership year", () => {
  it("tells the family 30 days ahead, renews, and sends and shows a key for the new year", async () => {
    const env = open(); const { parent, sub } = await buy(env);
    const old = (await license(env))!.license_key as string;
    later(300 * DAY); await cron(env); expect(to(PARENT, /renews soon/)).toHaveLength(0);
    later(40 * DAY); await cron(env); await cron(env, 15);
    expect(to(PARENT, /renews soon/)).toHaveLength(1);
    expect(to(PARENT, /renews soon/)[0]!.html).toContain("February 1, 2028");
    expect(to(PARENT, /renews soon/)[0]!.html).toContain("$4,849.20 plus tax");

    later(25 * DAY + 20 * 60_000);
    // The renewal has not been charged yet. Lessons do not stop for that hour.
    const during = await api(env, "/v1/validate", { license_key: old, install_id: "a" });
    expect(Date.parse(during.body.valid_until)).toBeGreaterThan(Date.now());

    stripe.renew(sub);
    expect((await notify(env, "invoice.paid", stripe.invoices.get(stripe.subs.get(sub)!.latest_invoice)!)).status).toBe(200);
    const row = (await license(env))!;
    expect(row.valid_until).toBe("2029-01-31T15:00:00.000Z");
    expect(row.license_key).not.toBe(old);
    expect(decodeLicensePayload(row.license_key)).toMatchObject({ id: row.id, expires: "2029-02-07" });
    await cron(env, 15); await cron(env, 30);
    expect(to(PARENT, /is renewed/)).toHaveLength(1);
    expect(to(PARENT, /is renewed/)[0]!.html).toContain(row.license_key);
    expect(to(PARENT, /is renewed/)[0]!.html).toContain("press Apply");
    // Either key names the membership, so a connected home does nothing.
    for (const key of [old, row.license_key]) {
      expect((await api(env, "/v1/validate", { license_key: key, install_id: "a" })).body).toMatchObject({ status: "active" });
    }
    await parent.signIn("membership");
    expect((await parent.go("/account")).html).toContain(row.license_key);
    expect(to(OWNER)).toEqual([]);
  });

  it("keeps lessons 7 days after a failed renewal, and paying brings them back", async () => {
    const env = open(); const { parent, sub } = await buy(env); const key = (await license(env))!.license_key as string;
    const check = async () => (await api(env, "/v1/validate", { license_key: key, install_id: "a" })).body.status;
    later(365 * DAY + 3_600_000);
    stripe.renew(sub, false);
    await notify(env, "invoice.payment_failed", stripe.invoices.get(stripe.subs.get(sub)!.latest_invoice)!);
    await cron(env, 15); await cron(env, 30);
    expect(to(PARENT, /did not go through/)).toHaveLength(1);
    expect(to(PARENT, /did not go through/)[0]!.html).toContain("February 8, 2028");
    expect(await check()).toBe("active");

    await parent.signIn("membership");
    const page = await parent.go("/account");
    expect(page.html).toContain("Your renewal payment did not go through.");
    // What to do about the bill comes before the key they already have.
    expect(page.html.indexOf("Change my card")).toBeGreaterThan(0);
    expect(page.html.indexOf("Change my card")).toBeLessThan(page.html.indexOf("Copy key"));
    expect(page.html).toContain('href="https://invoice.stripe.com/i/sample"');
    expect(page.html).toContain("Change my card");
    plain(page.html);
    const portal = await parent.go("/account/billing", { license: (await license(env))!.id });
    expect(portal.location).toBe(`https://billing.stripe.com/p/session/${stripe.subs.get(sub)!.customer}`);

    later(8 * DAY);
    expect(await check()).toBe("revoked");
    await parent.signIn("membership");
    expect((await parent.go("/account")).html).toContain("Lessons have stopped. You can still view and export");
    stripe.payOverdue(sub);
    await notify(env, "invoice.paid", stripe.invoices.get(stripe.subs.get(sub)!.latest_invoice)!);
    expect(await check()).toBe("active");
    expect(to(OWNER)).toEqual([]);
  });

  it("ends an overdue membership when the family says so, and voids the bill", async () => {
    const env = open(); const { parent, sub } = await buy(env);
    const id = (await license(env))!.id;
    expect((await parent.go("/account/end", { license: id })).status, "a paid membership is not ended early").toBe(409);
    later(365 * DAY + 3_600_000); stripe.renew(sub, false); await cron(env);
    await parent.signIn("membership");
    expect((await parent.go("/account/end", { license: id })).location).toBe("/account");
    expect(stripe.subs.get(sub)!.status).toBe("canceled");
    expect(stripe.invoices.get(stripe.subs.get(sub)!.latest_invoice)!.status).toBe("void");
    const page = await parent.go("/account");
    expect(page.html).toContain("This membership has ended.");
    expect(page.html).toContain("Buy Bede");
    expect((await parent.go(CHECKOUT, ADDRESS)).status, "they can come back").toBe(200);
  });

  it.each([false, true])("keeps the 7 days when Stripe itself gives up on the payment (seen overdue first: %s)", async (seen) => {
    const env = open(); const { sub } = await buy(env); const key = (await license(env))!.license_key;
    const check = async () => (await api(env, "/v1/validate", { license_key: key, install_id: "a" })).body.status;
    later(365 * DAY + 3_600_000); stripe.renew(sub, false);
    if (seen) { await cron(env); later(DAY); }
    Object.assign(stripe.subs.get(sub)!, { status: "canceled", cancellation_details: { reason: "payment_failed" } });
    if (seen) await notify(env, "customer.subscription.deleted", stripe.subs.get(sub)!);
    // The bill is void after the first of these, and the days still count.
    for (let day = seen ? 1 : 0; day < 6; day++) {
      for (const minute of [0, 15, 0]) { await cron(env, minute); later(3_600_000); }
      expect(stripe.latestBill(sub).status).toBe("void");
      expect(await check(), `day ${day}`).toBe("active");
      later(DAY - 3 * 3_600_000);
    }
    expect(to(PARENT, /did not go through/)).toHaveLength(1);
    later(2 * DAY); await cron(env);
    expect(await check()).toBe("revoked");
    expect((await license(env))!.status).toBe("revoked");
  });

  it("gives a lost key back to whoever proves the address, and to no one else", async () => {
    const env = open(); await buy(env); const key = (await license(env))!.license_key;
    later(20 * DAY);
    const again = new Browser(env);
    expect((await again.signIn("membership")).location).toBe("/account");
    expect((await again.go("/account")).html).toContain(key);
    const stranger = new Browser(env); await stranger.signIn("membership", "other@family-sample.net");
    const page = await stranger.go("/account");
    expect(page.html).toContain("There is no membership for");
    expect(page.html).not.toContain(key);
    const id = (await license(env))!.id;
    for (const path of ["/account/billing", "/account/end"]) expect((await stranger.go(path, { license: id })).status).toBe(404);
    expect((await stranger.go("/account/refund", {})).status).toBe(409);
    expect(stripe.calls).not.toContain("portal");
  });
});

describe("leaving", () => {
  it("cancels in the first 30 days with a full refund, tax included, and can buy again", async () => {
    const env = open(); const { parent, account } = await buy(env); const key = (await license(env))!.license_key as string;
    expect(account.html).toContain('action="/cancel/view"');
    later(10 * DAY);
    const form = await parent.go("/cancel/view", { license_key: key });
    expect(form.html).toContain("$5,140.15");
    const done = await parent.go("/cancel/contract", { license_key: key, agree: "yes", signed_name: "Sample Parent" });
    expect(done.html).toContain("refund has started");
    await parent.signIn("membership");
    expect((await parent.go("/account")).html).toContain("See my cancellation");
    expect((await refundNotice(env, stripe.settleRefund())).status).toBe(200);
    expect((await api(env, "/v1/validate", { license_key: key, install_id: "a" })).body.status).toBe("revoked");
    expect([...stripe.subs.values()][0]!.status, "nothing is left live at Stripe").toBe("canceled");
    const after = await parent.go("/account");
    expect(after.html).toContain("We refunded this membership, and it has ended.");
    expect(after.html).not.toContain(key);
    expect((await parent.go("/cancel/view", { license_key: key })).html).toContain("Lessons have stopped. You can still view and export");
    expect(to(OWNER)).toEqual([]);
    expect((await parent.go(CHECKOUT, ADDRESS)).status).toBe(200);
  });

  it("turns off renewal after 30 days, keeps the paid year, and is never charged or nagged again", async () => {
    const env = open(); const { parent, sub } = await buy(env); const key = (await license(env))!.license_key as string;
    await api(env, "/v1/activate", { license_key: key, install_id: "a" });
    later(60 * DAY);
    const view = await parent.go("/cancel/view", { license_key: key });
    expect(view.html).toContain("Your 30-day refund period ended");
    expect(view.html).toContain('Nothing was changed. <a href="/account">Go to my membership</a>');
    expect((await parent.go("/cancel/confirm", { license_key: key })).html).toContain("Your subscription will not renew.");
    expect(stripe.subs.get(sub)!.cancel_at_period_end).toBe(true);
    expect(stripe.refunds.size).toBe(0);
    await parent.signIn("membership");
    expect((await parent.go("/account")).html).toContain("It will not renew.");
    later(290 * DAY); await cron(env);
    expect(to(PARENT, /renews soon/)).toHaveLength(0);
    const check = await api(env, "/v1/validate", { license_key: key, install_id: "a" });
    expect(check.body.valid_until, "exactly the time they paid for").toBe("2028-02-01T15:00:00.000Z");
    later(16 * DAY);
    Object.assign(stripe.subs.get(sub)!, { status: "canceled", cancellation_details: { reason: "cancellation_requested" } });
    await notify(env, "customer.subscription.deleted", stripe.subs.get(sub)!);
    expect((await license(env))!.status).toBe("revoked");
    expect(to(OWNER)).toEqual([]);
  });

  it("still cancels with a key from before a renewal", async () => {
    const env = open(); const { parent, sub } = await buy(env); const old = (await license(env))!.license_key as string;
    later(365 * DAY + 3_600_000); stripe.renew(sub); await cron(env);
    expect((await parent.go("/cancel/confirm", { license_key: old })).html).toContain("Your subscription will not renew.");
  });
});

describe("when something goes wrong", () => {
  /** Makes the next writes to a table fail, as a lost database would. */
  const breakTable = (env: Env, table: string, what = "insert") =>
    env.DB.prepare(`create trigger broken before ${what} on ${table} begin select raise(abort,'down'); end`).run();
  const mend = (env: Env) => env.DB.prepare("drop trigger broken").run();
  async function mismatched(env: Env) {
    const parent = new Browser(env); await parent.signIn(); await parent.go(CHECKOUT, ADDRESS);
    const sub = stripe.pay(session().id, 100); later(11 * 60_000); await parent.go("/account");
    return { parent, sub };
  }
  async function renewed(env: Env, ms = 365 * DAY + 1_200_000) {
    const { parent, sub } = await buy(env); const key = (await license(env))!.license_key as string;
    later(ms); await parent.signIn("membership");
    return { parent, sub, key };
  }

  it.each(["unmatched_refunds", "unpaid_checkout_releases"])("a refund request that cannot be saved in %s can be asked for again", async (table) => {
    const env = open(); const { parent, sub } = await mismatched(env);
    await breakTable(env, table);
    expect((await parent.go("/account/refund", {})).status).toBe(503);
    expect([await count(env, "unmatched_refunds"), await count(env, "unpaid_checkout_releases")]).toEqual([0, 0]);
    await mend(env);
    expect((await parent.go("/account")).html).toContain("Refund my payment");
    expect((await parent.go("/account/refund", {})).location).toBe("/account");
    expect(stripe.refunds.size).toBe(1);
    expect(stripe.subs.get(sub)!.status).toBe("canceled");
  });

  it("a payment refunded in the dashboard frees the family to buy again", async () => {
    const env = open(); const { parent, sub } = await mismatched(env);
    expect((await refundNotice(env, stripe.dashboardRefund())).status).toBe(200);
    expect(stripe.subs.get(sub)!.status).toBe("canceled");
    const page = await parent.go("/account");
    expect(page.html).toContain("refund is complete");
    expect(page.html).not.toContain("checking your payment");
    expect(page.html).toContain("Buy Bede");
    expect((await parent.go(CHECKOUT, ADDRESS)).status).toBe(200);
  });

  it("and so it does when Stripe's notice about it is lost", async () => {
    const env = open(); const { parent, sub } = await mismatched(env); stripe.dashboardRefund();
    const page = await parent.go("/account");
    expect(page.html).toContain("refund is complete");
    expect(stripe.subs.get(sub)!.status).toBe("canceled");
    expect((await parent.go(CHECKOUT, ADDRESS)).status).toBe(200);
  });

  it("refunds what is left after a partial refund, and closes a disputed payment", async () => {
    const env = open(); const { parent } = await mismatched(env); stripe.dashboardRefund(40);
    expect((await parent.go("/account")).html).toContain("$0.60");
    await parent.go("/account/refund", {});
    expect([...stripe.refunds.values()].map((r) => r.amount)).toEqual([40, 60]);
    expect((await refundNotice(env, stripe.settleRefund())).status).toBe(200);
    expect((await parent.go("/account")).html).toContain("refund is complete");

    const other = open(); const second = await mismatched(other); [...stripe.charges.values()].at(-1)!.disputed = true;
    const page = await second.parent.go("/account");
    expect(page.html).toContain("your bank decides who gets the money");
    expect(page.html).toContain("Buy Bede");
    expect(stripe.subs.get(second.sub)!.status, "never billed again").toBe("canceled");
    expect(stripe.refunds.size).toBe(2);
  });

  it("says a payment it cannot find is being checked, and tells the operator once", async () => {
    const env = open(); const { parent } = await mismatched(env); [...stripe.charges.values()][0]!.customer = "cus_other";
    for (let i = 0; i < 2; i++) expect((await parent.go("/account")).html).toContain("We could not find your payment");
    expect(to(OWNER, /could not be found/)).toHaveLength(1);
  });

  it("says when a refund did not go through, and lets the family try again", async () => {
    const env = open(); const { parent } = await mismatched(env);
    await parent.go("/account/refund", {});
    stripe.settleRefund("failed");
    await cron(env, 15); // Stripe's notice was lost
    const page = await parent.go("/account");
    expect(page.html).toContain("refund did not go through");
    expect(to(OWNER).at(-1)!.html, "the page says we have been told").toMatch(/refund/i);
    expect(to(OWNER)).toHaveLength(2);
    expect(page.html).toContain("Buy Bede");
    const charge = [...stripe.charges.keys()][0]!;
    const stranger = new Browser(env); await stranger.signIn("membership", "other@family-sample.net");
    expect((await stranger.go("/account/refund", { charge })).status).toBe(409);
    expect((await parent.go("/account/refund", { charge })).location).toBe("/account");
    expect(stripe.refunds.size).toBe(2);
    expect((await refundNotice(env, [...stripe.refunds.keys()][1]!)).status).toBe(200);
    expect((await parent.go("/account")).html).toContain("refund has started");
    stripe.settleRefund(); await cron(env, 15);
    expect((await parent.go("/account")).html).toContain("refund is complete");
  });

  it("voids the bill when Stripe ends an unpaid membership, even if Stripe was down at first", async () => {
    const env = open(); const { sub } = await renewed(env); stripe.renew(sub, false); await cron(env);
    Object.assign(stripe.subs.get(sub)!, { status: "canceled", cancellation_details: { reason: "payment_failed" } });
    const bill = stripe.latestBill(sub);
    const values = stripe.invoices.values.bind(stripe.invoices);
    stripe.invoices.values = () => { throw Error("down"); };
    expect((await notify(env, "customer.subscription.deleted", stripe.subs.get(sub)!)).status).toBe(200);
    expect(bill.status).toBe("open");
    stripe.invoices.values = values;
    await cron(env, 15);
    expect(bill.status).toBe("void");
    expect(await env.DB.prepare("select finished_at from membership_endings").first()).toMatchObject({ finished_at: expect.any(String) });
  });

  it("returns a renewal paid after the membership ended, without being asked", async () => {
    const env = open(); const { parent, sub } = await renewed(env); stripe.renew(sub, false); await cron(env);
    // Paid from an open link in the moment before Bede could void the bill.
    Object.assign(stripe.subs.get(sub)!, { status: "canceled", cancellation_details: { reason: "payment_failed" } });
    stripe.payOverdue(sub);
    expect((await notify(env, "invoice.paid", stripe.latestBill(sub))).status).toBe(200);
    await cron(env); await cron(env, 15);
    expect([...stripe.refunds.values()].map((r) => r.amount)).toEqual([514015]);
    expect((await parent.go("/account")).html).toContain("refund has started");
    stripe.settleRefund(); await cron(env, 15);
    const page = await parent.go("/account");
    expect(page.html).toContain("refund is complete");
    expect(page.html).toContain("Buy Bede");
    expect(to(OWNER)).toEqual([]);
  });

  it.each([[1_000, "part"], [514015, "all"]])("renews when account credit of %s cents pays %s of it", async (credit) => {
    const env = open(); const { sub } = await renewed(env); stripe.renew(sub, true, credit);
    await notify(env, "invoice.paid", stripe.latestBill(sub));
    expect((await license(env))!.valid_until).toBe("2029-01-31T15:00:00.000Z");
    expect(to(OWNER)).toEqual([]);
  });

  it("tells a family whose renewal payment does not match, and lets them take it back", async () => {
    const env = open(); const { parent, sub } = await renewed(env);
    stripe.renew(sub); stripe.latestBill(sub).lines.data[0].pricing.price_details.price = "price_moved";
    await notify(env, "invoice.paid", stripe.latestBill(sub)); await cron(env);
    expect(to(OWNER, /does not match/)).toHaveLength(1);
    expect((await parent.go("/account")).html).toContain("We are checking your renewal payment");
    later(11 * 60_000);
    const page = await parent.go("/account");
    expect(page.html).toContain("Refund my renewal");
    expect(page.html).not.toContain("We are renewing your membership now");
    plain(page.html);
    const id = (await license(env))!.id;
    expect((await parent.go("/account/refund", { license: id })).location).toBe("/account");
    expect([...stripe.refunds.values()].map((r) => r.amount)).toEqual([514015]);
    expect(stripe.subs.get(sub)!.status).toBe("canceled");
    expect((await refundNotice(env, stripe.settleRefund())).status).toBe(200);
    expect((await parent.go("/account")).html).toContain("refund is complete");
    expect((await parent.go(CHECKOUT, ADDRESS)).status).toBe(200);
    expect(to(OWNER)).toHaveLength(1);
  });

  it("asks again for the mismatch alert until it goes out", async () => {
    const env = open(); const parent = new Browser(env); await parent.signIn(); await parent.go(CHECKOUT, ADDRESS);
    stripe.pay(session().id, 100); mailWorks = false; await cron(env);
    mailWorks = true; await cron(env); await cron(env);
    expect(to(OWNER)).toHaveLength(1);
  });

  it("turning off renewal in the hour before the charge ends the membership and stops the charge", async () => {
    const env = open(); const { parent, sub, key } = await renewed(env); stripe.startRenewal(sub);
    expect((await parent.go("/account")).html).toContain("We are renewing your membership now");
    const view = await parent.go("/cancel/view", { license_key: key });
    expect(view.html).toContain("Your paid year has just ended.");
    plain(view.html);
    const done = await parent.go("/cancel/confirm", { license_key: key, renewal_due: "yes" });
    expect(done.html).toContain("Your membership has ended");
    expect(done.html).not.toContain("2029");
    expect([stripe.subs.get(sub)!.status, stripe.latestBill(sub).status]).toEqual(["canceled", "void"]);
    expect(to(PARENT, /renewal is canceled/)[0]!.html).not.toContain("2029");
    expect((await license(env))!.valid_until).toBe("2028-02-01T15:00:00.000Z");
    expect((await parent.go("/account")).html).toContain("This membership has ended.");
  });

  it("the same when it is turned off on Stripe's own page", async () => {
    const env = open(); const { sub } = await renewed(env); stripe.startRenewal(sub);
    stripe.subs.get(sub)!.cancel_at_period_end = true;
    expect((await notify(env, "customer.subscription.updated", stripe.subs.get(sub)!)).status).toBe(200);
    expect([stripe.subs.get(sub)!.status, stripe.latestBill(sub).status]).toEqual(["canceled", "void"]);
  });

  it("does not promise no charge when the renewal was paid a moment earlier", async () => {
    const env = open(); const { parent, sub, key } = await renewed(env); stripe.renew(sub);
    const done = await parent.go("/cancel/confirm", { license_key: key, renewal_due: "yes" });
    expect(done.html).toContain("payment went through before you turned it off");
    expect(done.html).toContain("January 31, 2029");
    expect((await license(env))!.valid_until).toBe("2029-01-31T15:00:00.000Z");
  });

  it("never shows a year as paid when its payment did not match", async () => {
    const env = open(); const { parent, sub, key } = await renewed(env);
    stripe.renew(sub); stripe.latestBill(sub).lines.data[0].pricing.price_details.price = "price_moved";
    const done = await parent.go("/cancel/confirm", { license_key: key });
    expect(done.html).toContain("Get my money back");
    expect(done.html).not.toContain("2029");
  });

  it.each([true, false])("an overdue family that opens /cancel can pay or end it (activated: %s)", async (activated) => {
    const env = open(); const { sub } = await buy(env); const key = (await license(env))!.license_key as string;
    if (activated) await api(env, "/v1/activate", { license_key: key, install_id: "a" });
    later(365 * DAY + 3_600_000); stripe.renew(sub, false); await cron(env);
    const parent = new Browser(env);
    const page = await parent.go("/cancel/view", { license_key: key });
    expect(page.html).toContain("Your renewal payment did not go through");
    expect(page.html).toContain('href="/account">Go to my membership');
    expect(page.html).not.toMatch(/refund|Send a request/);
    plain(page.html);
    // Ending it needs only the key, so a family without its email is not stuck.
    expect((await parent.go("/cancel/confirm", { license_key: key })).html).toContain("Your membership has ended");
    expect(stripe.latestBill(sub).status).toBe("void");
    // An old page pressed again asks nobody for anything.
    for (const path of ["/cancel/confirm", "/cancel/view"]) {
      const again = await parent.go(path, { license_key: key });
      expect(again.html).toContain("This membership has already ended");
      expect(again.html).not.toContain("Send cancellation request");
    }
    expect(to(OWNER)).toEqual([]);
  });

  it("offers no 30-day refund on day 200 or after a renewal, with no installation on record", async () => {
    const env = open(); const { parent, sub } = await buy(env); const key = (await license(env))!.license_key as string;
    const check = async () => {
      const view = await parent.go("/cancel/view", { license_key: key });
      expect(view.html).toContain("Your 30-day refund period ended");
      expect(view.html).not.toContain("Send a request");
      expect((await parent.go("/cancel/contract", { license_key: key, agree: "yes", signed_name: "Sample Parent" })).status).toBe(409);
    };
    later(200 * DAY); await check();
    later(166 * DAY); stripe.renew(sub); await cron(env); await check();
    // Even when Bede was first installed a day before the renewal.
    await api(env, "/v1/activate", { license_key: key, install_id: "a" }); await check();
    expect(to(OWNER)).toEqual([]);
  });

  it("sends the renewed key once mail is back, however long it was down, and tells the operator once", async () => {
    const env = open(); const { sub } = await renewed(env); stripe.renew(sub);
    mailWorks = false; await cron(env);
    for (let i = 0; i < 24 * 4; i++) { later(900_000); await cron(env, 15); }
    const tries = (await env.DB.prepare("select attempts from membership_notices where kind='renewed'").first<{ attempts: number }>())!.attempts;
    expect(tries).toBeGreaterThan(20);
    expect(tries, "backed off").toBeLessThan(35);
    mailWorks = true; later(DAY); await cron(env, 15); await cron(env, 30);
    expect(to(PARENT, /is renewed/)).toHaveLength(1);
    expect(to(PARENT, /is renewed/)[0]!.html).toContain((await license(env))!.license_key);
  });

  it("tells the operator once when one family's email keeps failing", async () => {
    const env = open(); const { sub } = await renewed(env); stripe.renew(sub);
    const send = globalThis.fetch;
    vi.stubGlobal("fetch", async (url: string, init: { body: string }) =>
      JSON.parse(init.body).to === PARENT ? new Response("{}", { status: 500 }) : send(url, init as never));
    await cron(env);
    for (let i = 0; i < 30; i++) { later(3_600_000); await cron(env, 15); }
    expect(to(OWNER, /not going out/)).toHaveLength(1);
  });

  it("changes the key and queues its email together, or neither", async () => {
    const env = open(); const { sub, key } = await renewed(env); stripe.renew(sub);
    await breakTable(env, "membership_notices");
    await cron(env);
    expect((await license(env))!.license_key).toBe(key);
    await mend(env); await cron(env); await cron(env, 15);
    expect((await license(env))!.license_key).not.toBe(key);
    expect(to(PARENT, /is renewed/)).toHaveLength(1);
  });

  it("a stranger asking for codes does not lock the family out, and each is told what is true", async () => {
    const env = open(); const stranger = new Browser(env); const net = { "cf-connecting-ip": "192.0.2.7" };
    for (let hour = 0; hour < 2; hour++) {
      for (let i = 0; i < 6; i++) { await stranger.go("/account/code", { email: PARENT }, net); later(61_000); }
      later(3_600_000);
    }
    expect(to(PARENT, /sign-in code/)).toHaveLength(10);
    const spent = await stranger.go("/account/code", { email: PARENT }, net);
    expect(spent.status).toBe(429);
    expect(spent.html).toMatch(/Try again in about \d+ hours/);
    expect((await new Browser(env).signIn()).location, "the member, on another network").toBe(CHECKOUT);

    // At home: a phone, then a computer within the minute.
    const home = { "cf-connecting-ip": "198.18.0.1" }; later(DAY); const phone = new Browser(env); const computer = new Browser(env);
    await phone.go("/account/code", { email: PARENT }, home);
    expect((await phone.go("/account/code", { email: PARENT }, home)).html).toContain("Use the code we already emailed you");
    const refused = await computer.go("/account/code", { email: PARENT }, home);
    expect(refused.html).toContain("Try again in 1 minute.");
    expect(refused.html).not.toContain("already emailed");
    plain(refused.html);
  });
});

describe("changing your mind, and ending while Stripe is down", () => {
  /** Stripe answers everything except a cancellation. */
  const cancelFails = () => {
    const push = stripe.calls.push.bind(stripe.calls);
    stripe.calls.push = (name: string) => { if (name === "subscriptions.cancel") throw Error("down"); return push(name); };
    return () => { stripe.calls.push = push; };
  };
  async function overdue(env: Env) {
    const { parent, sub } = await buy(env); const row = (await license(env))!;
    later(365 * DAY + 3_600_000); stripe.renew(sub, false); await cron(env); await parent.signIn("membership");
    return { parent, sub, id: row.id as string, key: row.license_key as string };
  }

  it.each(["notice", "cron"])("does not end a membership whose renewal was turned back on (first seen by the %s)", async (how) => {
    const env = open(); const { parent, sub } = await buy(env);
    later(365 * DAY + 1_200_000); stripe.startRenewal(sub);
    stripe.subs.get(sub)!.cancel_at_period_end = true;
    const mend = cancelFails();
    await notify(env, "customer.subscription.updated", stripe.subs.get(sub)!);
    expect(await env.DB.prepare("select reason,finished_at from membership_endings").first()).toEqual({ reason: "renewal_off", finished_at: null });
    mend();
    stripe.subs.get(sub)!.cancel_at_period_end = false;
    if (how === "notice") {
      await notify(env, "customer.subscription.updated", stripe.subs.get(sub)!);
      expect(await count(env, "membership_endings")).toBe(0);
    }
    await cron(env, 15);
    expect([stripe.subs.get(sub)!.status, stripe.latestBill(sub).status, (await license(env))!.status]).toEqual(["active", "draft", "active"]);
    expect(await count(env, "membership_endings")).toBe(0);
    await parent.signIn("membership");
    expect((await parent.go("/account")).html).toContain("We are renewing your membership now at $4,849.20 plus tax.");
  });

  it("keeps a request to end the membership that Stripe could not take, says so, and finishes it", async () => {
    const env = open(); const { parent, sub, id } = await overdue(env);
    const mend = cancelFails();
    expect((await parent.go("/account/end", { license: id })).location).toBe("/account");
    const page = await parent.go("/account");
    expect(page.html).toContain("We are ending this membership.");
    expect(page.html).not.toMatch(/Pay now|Change my card|End my membership|Nothing was changed/);
    plain(page.html);
    // Renewal was never off, and a notice saying so does not undo the request.
    await notify(env, "customer.subscription.updated", stripe.subs.get(sub)!);
    mend(); await cron(env, 15);
    expect([stripe.subs.get(sub)!.status, stripe.latestBill(sub).status]).toEqual(["canceled", "void"]);
    expect((await parent.go("/account")).html).toContain("This membership has ended.");
    expect(to(OWNER)).toEqual([]);
  });

  it("the same from /cancel, without asking anyone at Bede", async () => {
    const env = open(); const { parent, sub, key } = await overdue(env);
    const mend = cancelFails();
    const page = await parent.go("/cancel/confirm", { license_key: key });
    expect([page.status, page.html.includes("We are ending your membership")]).toEqual([202, true]);
    plain(page.html);
    mend(); await cron(env, 15);
    expect(stripe.subs.get(sub)!.status).toBe("canceled");
    expect(to(OWNER)).toEqual([]);
  });

  it("says nothing was changed when nothing was", async () => {
    const env = open(); const { parent, id } = await overdue(env); stripe.down = true;
    expect((await parent.go("/account/end", { license: id })).html).toContain("Nothing was changed.");
    stripe.down = false;
    expect(await count(env, "membership_endings")).toBe(0);
  });

  it.each(["cancel_at_period_end", "cancel_at"])("turns renewal back on while the paid year runs (off by %s)", async (field) => {
    const env = open(); const { parent, sub } = await buy(env); const { id, license_key: key } = (await license(env))!;
    later(60 * DAY);
    const item = stripe.subs.get(sub)!.items.data[0];
    if (field === "cancel_at") stripe.subs.get(sub)!.cancel_at = item.current_period_end;
    else expect((await parent.go("/cancel/confirm", { license_key: key })).html).toContain("turn renewal back on");
    expect((await parent.go("/cancel/view", { license_key: key })).html).toContain('href="/account">Go to my membership');
    await parent.signIn("membership");
    const off = await parent.go("/account");
    expect(off.html).toContain("It will not renew.");
    expect(off.html).toContain("it renews on <strong>February 1, 2028 at 9:00 AM Central time</strong> at $4,849.20 plus tax.");
    const stranger = new Browser(env); await stranger.signIn("membership", "other@family-sample.net");
    expect((await stranger.go("/account/renew", { license: id })).status).toBe(404);
    expect((await parent.go("/account/renew", { license: id })).location).toBe("/account");
    const on = await parent.go("/account");
    expect(on.html).toContain("It renews on that date at $4,849.20 plus tax.");
    expect(on.html).not.toContain("Turn renewal back on");
    expect(await env.DB.prepare("select stopped from membership_renewal").first()).toEqual({ stopped: 0 });
    expect(await env.DB.prepare("select count(*) as n from billing_events where action='renewal_resumed'").first()).toEqual({ n: 1 });
  });

  it("does not turn renewal back on after the 30-day form, or once the paid year is over", async () => {
    const env = open(); const { parent, sub } = await buy(env); const { id, license_key: key } = (await license(env))!;
    await parent.go("/cancel/contract", { license_key: key, agree: "yes", signed_name: "Sample Parent" });
    const page = await parent.go("/account");
    expect(page.html).toContain("You canceled this membership. Lessons keep working until your refund is complete.");
    expect(page.html).not.toMatch(/You have paid for Bede until|Turn renewal back on/);
    expect((await parent.go("/account/renew", { license: id })).status).toBe(409);
    expect(stripe.subs.get(sub)!.cancel_at_period_end).toBe(true);

    const other = open(); const second = await buy(other); stripe.subs.get(second.sub)!.cancel_at_period_end = true;
    later(365 * DAY + 60_000); await second.parent.signIn("membership");
    const over = await second.parent.go("/account");
    expect(over.html).toContain("Your paid year has ended. It will not renew.");
    expect(over.html).not.toMatch(/We are renewing|Turn renewal back on/);
    expect((await second.parent.go("/account/renew", { license: (await license(other))!.id })).status).toBe(409);
  });
});

describe("pages that say what is true", () => {
  it("offers no way to buy over a membership that was turned off", async () => {
    const env = open(); const { parent } = await buy(env);
    await env.DB.prepare("update licenses set status='revoked',revoked_by='operator'").run();
    const page = await parent.go("/account");
    expect(page.html).toContain("This membership is turned off.");
    expect(page.html).not.toContain("Buy Bede");
  });

  it("tells a mistyped key and a Stripe outage apart", async () => {
    const env = open(); await buy(env); const parent = new Browser(env); const key = (await license(env))!.license_key as string;
    const wrong = await parent.go("/cancel/view", { license_key: "nope" });
    expect(wrong.status).toBe(404);
    expect(wrong.html).toContain("We could not find that key or link");
    stripe.down = true;
    const down = await parent.go("/cancel/view", { license_key: key });
    expect(down.status).toBe(503);
    expect(down.html).toContain("Please try again in a few minutes.");
    for (const page of [wrong, down]) { expect(page.html).not.toContain("couldn’t confirm your subscription"); plain(page.html); }
  });

  it.each(["/cancel/view", "/cancel/confirm", "/cancel/request", "/cancel/email-link", "/cancel/contract"])("%s says to wait at its limit", async (path) => {
    const env = open(); const parent = new Browser(env); const net = { "cf-connecting-ip": `192.0.2.${100 + path.length}` };
    let page = await parent.go(path, { account_email: PARENT }, net);
    for (let i = 0; i < 95 && page.status !== 429; i++) page = await parent.go(path, { account_email: PARENT }, net);
    expect(page.status).toBe(429);
    expect(page.html).toContain("Wait a minute, then try again.");
    expect(page.html).not.toMatch(/check the account email|rate_limited/);
    expect(Number(page.headers.get("retry-after"))).toBeGreaterThan(0);
  });

  it("stops looking for a payment after two minutes, says so, and starts again on a refresh", async () => {
    const env = open(); const parent = new Browser(env); await parent.signIn(); await parent.go(CHECKOUT, ADDRESS); stripe.pay(session().id, 100);
    const html = (await parent.go("/account?paid=1")).html;
    expect(html).toContain("refresh this page in a few minutes. We will also email your key.");
    const store = new Map<string, unknown>(); const note = { textContent: "" }; let reloads = 0;
    const load = () => new Function("sessionStorage", "document", "location", "setTimeout", html.match(/<script>([\s\S]*?)<\/script>/)![1]!)(
      { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: unknown) => store.set(k, v), removeItem: (k: string) => store.delete(k) },
      { getElementById: () => note }, {}, () => { reloads++; });
    for (let i = 0; i < 24; i++) load();
    expect([reloads, note.textContent]).toEqual([24, ""]);
    load();
    expect(reloads).toBe(24);
    expect(note.textContent).toContain("This is taking longer than usual.");
    load();
    expect(reloads).toBe(25);
  });
});

describe("misuse", () => {
  it("one network cannot make Bede write to a list of strangers, whatever addresses it uses", async () => {
    const env = open(); const thief = new Browser(env);
    const ask = (i: number) => thief.go("/account/code", { email: `stranger${i}@family-sample.net` }, { "cf-connecting-ip": `2001:db8:77:${i.toString(16)}::${i}` });
    for (let i = 0; i < 40; i++) { await ask(i); later(10_000); }
    expect(mail).toHaveLength(30);
    const refused = await ask(41);
    expect(refused.status).toBe(429);
    expect(refused.html).toMatch(/We cannot send another code yet\. Try again in \d+ minutes/);
    for (let hour = 0; hour < 5; hour++) { later(3_600_000); for (let i = 0; i < 40; i++) { await ask(100 * hour + i); later(10_000); } }
    expect(mail, "a hundred a day").toHaveLength(100);
    expect((await new Browser(env).signIn()).status, "everyone else").toBe(303);
  });

  it("a code works once, in the browser that asked, for ten minutes and five tries", async () => {
    const env = open(); const parent = new Browser(env);
    await parent.go("/account/code", { next: "buy", email: PARENT });
    const code = lastCode();
    const thief = new Browser(env);
    expect((await thief.go("/account/verify", { next: "buy", code })).status).toBe(400);
    const wrong = code === "00000000" ? "11111111" : "00000000";
    for (let i = 0; i < 4; i++) expect((await parent.go("/account/verify", { next: "buy", code: wrong })).status).toBe(400);
    expect((await parent.go("/account/verify", { next: "buy", code })).status, "the fifth try").toBe(303);
    const replay = new Browser(env); for (const [k, v] of parent.cookies) replay.cookies.set(k, v);
    expect((await replay.go("/account/verify", { next: "buy", code })).status).toBe(400);

    later(2 * 60_000); const slow = new Browser(env); await slow.go("/account/code", { email: PARENT }); const second = lastCode();
    for (let i = 0; i < 5; i++) await slow.go("/account/verify", { code: wrong });
    expect((await slow.go("/account/verify", { code: second })).status, "a sixth try").toBe(400);
    later(2 * 60_000); await slow.go("/account/code", { email: PARENT }); const third = lastCode();
    later(11 * 60_000);
    expect((await slow.go("/account/verify", { code: third })).status, "too late").toBe(400);
  });

  it("counts guesses made at the same moment", async () => {
    const env = open(); const parent = new Browser(env); await parent.go("/account/code", { email: PARENT });
    const code = lastCode(); const wrong = code === "00000000" ? "11111111" : "00000000";
    await Promise.all(Array.from({ length: 12 }, () => parent.go("/account/verify", { code: wrong })));
    expect((await parent.go("/account/verify", { code })).status).toBe(400);
  });

  it("limits codes for one address from one network and from all of them, and stores no code, cookie or session in the clear", async () => {
    const env = open(); const b0 = new Browser(env);
    const ask = (network: string) => b0.go("/account/code", { email: PARENT }, { "cf-connecting-ip": network });
    await Promise.all(Array.from({ length: 4 }, () => ask("192.0.2.1")));
    expect(to(PARENT, /sign-in code/), "one network, one a minute").toHaveLength(1);
    for (let i = 0; i < 12; i++) { later(61_000); await ask("192.0.2.1"); }
    expect(to(PARENT, /sign-in code/), "and five an hour").toHaveLength(5);
    for (let i = 0; i < 30; i++) await ask(`192.0.2.${10 + i}`);
    expect(to(PARENT, /sign-in code/), "twenty an hour from everywhere").toHaveLength(20);
    later(3_600_000); const b = new Browser(env); await b.signIn();
    const stored = JSON.stringify([await env.DB.prepare("select * from buyer_codes").all(), await env.DB.prepare("select * from buyer_sessions").all()]);
    for (const secret of [lastCode(), ...b.cookies.values()]) expect(stored).not.toContain(secret);
    later(2 * DAY); await cron(env, 15);
    expect([await count(env, "buyer_codes"), await count(env, "buyer_sessions")]).toEqual([0, 0]);
  });

  it("answers a member's address and a stranger's the same way", async () => {
    const env = open(); await buy(env); later(2 * 60_000);
    const ask = async (email: string) => { const r = await new Browser(env).go("/account/code", { email }); return [r.status, r.html.replaceAll(email, "X")]; };
    expect(await ask(PARENT)).toEqual(await ask("nobody@family-sample.net"));
  });

  it("does not count a code that could not be sent", async () => {
    const env = open(); const parent = new Browser(env); mailWorks = false;
    expect((await parent.go("/account/code", { email: PARENT })).status).toBe(502);
    mailWorks = true;
    expect((await parent.signIn()).status).toBe(303);
  });

  it("sells only to the proved address, ignoring one typed into the form", async () => {
    const env = open(); const parent = new Browser(env); await parent.signIn();
    await parent.go(CHECKOUT, { ...ADDRESS, email: "victim@family-sample.net", household: "forged", price: "1" });
    expect([...stripe.customers.values()].map((c) => c.email)).toEqual([PARENT]);
  });

  it("refuses posts from another site, and a next that is not one of ours", async () => {
    const env = open(); const parent = new Browser(env); await parent.signIn(); const before = stripe.calls.length;
    for (const path of [CHECKOUT, "/account/code", "/account/verify", "/account/billing", "/account/end", "/account/refund", "/account/renew", "/account/sign-out"]) {
      expect((await parent.go(path, ADDRESS, { "sec-fetch-site": "cross-site", origin: "https://elsewhere.example" })).status, path).toBe(403);
    }
    expect(stripe.calls).toHaveLength(before);
    later(2 * 60_000);
    expect((await new Browser(env).signIn("https://elsewhere.example")).location).toBe("/account");
    expect((await parent.go("/account/sign-in?next=//elsewhere.example")).html).not.toContain("elsewhere");
  });

  it("ends a session on sign-out and after an hour", async () => {
    const env = open(); const parent = new Browser(env); await parent.signIn();
    const kept = new Map(parent.cookies);
    await parent.go("/account/sign-out", {});
    for (const [k, v] of kept) parent.cookies.set(k, v);
    expect((await parent.go(CHECKOUT, ADDRESS)).status).toBe(401);
    later(2 * 60_000); await parent.signIn(); later(61 * 60_000);
    expect((await parent.go("/account")).html).toContain("Email me a code");
  });

  it("does not issue on an unsigned notice, or for a subscription checkout did not sell", async () => {
    const env = open(); const parent = new Browser(env); await parent.signIn(); await parent.go(CHECKOUT, ADDRESS);
    const sub = stripe.pay(session().id);
    expect((await worker.fetch!(stripe.notice(ORIGIN, "customer.subscription.created", stripe.subs.get(sub)!, "whsec_wrong") as never, env, undefined as never)).status).toBe(400);
    expect(await count(env, "licenses")).toBe(0);
    stripe.subs.get(sub)!.metadata = { bede_plan: "family_annual" };
    await notify(env, "customer.subscription.created", stripe.subs.get(sub)!);
    expect(await count(env, "licenses")).toBe(0);
  });

  it("puts no key or code in a log or a link", async () => {
    const lines: string[] = [];
    for (const level of ["log", "error", "warn"] as const) vi.spyOn(console, level).mockImplementation((...a) => { lines.push(a.map(String).join(" ")); });
    const env = open(); const { account } = await buy(env); const key = (await license(env))!.license_key as string;
    mailWorks = false; await cron(env);
    vi.restoreAllMocks();
    expect(lines.join("\n")).not.toContain(key);
    expect(lines.join("\n")).not.toContain(lastCode());
    expect(lines.join("\n")).not.toContain(PARENT);
    expect(account.html).not.toMatch(new RegExp(`(href|action)="[^"]*${key.slice(0, 20)}`));
    expect(account.headers.get("cache-control")).toBe("private, no-store");
  });
});

describe("closed", () => {
  // wrangler.jsonc's production values (test/wrangler-environments.test.ts).
  const production = () => open({ BEDE_ENVIRONMENT: "production", STRIPE_SECRET_KEY: "sk_live_fake", STRIPE_CHECKOUT_LOOKUP_KEYS: "", STRIPE_PRODUCT_TAX_CODE: "", FAMILY_TRIALS: "" });

  it("sells nothing, signs no one in and sends nothing with today's production settings", async () => {
    const env = production(); const visitor = new Browser(env);
    expect((await visitor.go(CHECKOUT)).status).toBe(503);
    expect((await visitor.go(CHECKOUT, ADDRESS)).status).toBe(503);
    expect((await visitor.go("/account")).status).toBe(503);
    const asked = await visitor.go("/account/code", { next: "buy", email: PARENT });
    expect(asked.status).toBe(503);
    expect(asked.headers.getSetCookie()).toEqual([]);
    expect((await api(env, "/v1/trial", { email: PARENT })).status).toBeGreaterThanOrEqual(400);
    expect(mail).toEqual([]);
    expect(stripe.calls).toEqual([]);
    for (const table of ["buyer_codes", "buyer_accounts", "buyer_sessions", "customers", "licenses"]) expect(await count(env, table), table).toBe(0);
    expect((await visitor.go("/")).html).toContain("Paid membership is not open yet");
  });

  it("keeps the founding price and its deposit closed when their keys are set", async () => {
    const env = open({ STRIPE_CHECKOUT_LOOKUP_KEYS: "bede_family_founding_annual", FAMILY_DEPOSIT_CHECKOUT: "enabled" } as Partial<Env>);
    const parent = new Browser(env); await parent.signIn();
    expect((await parent.go(CHECKOUT, ADDRESS)).status).toBe(503);
    expect((await parent.go("/checkout/family-deposit")).status).toBe(503);
    expect(stripe.sessions.size).toBe(0);
  });

  it("closing sales never shuts a member out", async () => {
    const env = open(); await buy(env); later(2 * 60_000);
    const closed = { ...env, STRIPE_CHECKOUT_LOOKUP_KEYS: "" }; const parent = new Browser(closed);
    await parent.signIn("membership");
    expect((await parent.go("/account")).html).toContain((await license(env))!.license_key);
    expect((await parent.go(CHECKOUT)).status).toBe(503);
  });
});
