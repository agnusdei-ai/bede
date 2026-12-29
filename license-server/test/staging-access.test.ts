import { createHash, randomBytes } from "node:crypto";
import { readFileSync } from "node:fs";
import { expect, it, vi } from "vitest";
import { createTestD1 } from "./helpers/d1sqlite";
import { recipientAllowed } from "../src/email/resend";
import staging, { stagingMail } from "../src/staging";
import type { Env } from "../src/types";

const origin = "https://bede-license-server-staging.example.workers.dev";
const sql = readFileSync(new URL("../scripts/staging-access.sql", import.meta.url), "utf8");

it("isolates test invitations, browser sessions and hosts without opening checkout", async () => {
  const DB = createTestD1();
  await DB.prepare(sql).run();
  const env = { DB, PUBLIC_BASE_URL: origin, BEDE_ENVIRONMENT: "staging",
    STRIPE_SECRET_KEY: "rk_test_fixture", STRIPE_CHECKOUT_LOOKUP_KEYS: "" } as Env;
  const token = randomBytes(32).toString("hex");
  const digest = createHash("sha256").update(token).digest("hex");
  await DB.prepare("insert into sandbox_access values (?, 'invite', 'family', null, unixepoch()+600)").bind(digest).run();
  const signIn = (from = origin) => staging.fetch(new Request(origin + "/membership/sign-in", {
    method: "POST", headers: { origin: from, "content-type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ invite: token }).toString(),
  }), env);
  expect((await signIn("https://other.example")).status).toBe(403);
  const signed = await signIn();
  expect(signed.status).toBe(303);
  expect((await signIn()).status).toBe(403);
  const header = signed.headers.get("set-cookie")!;
  expect(header).toContain("Secure; HttpOnly; SameSite=Lax");
  expect(header).not.toContain(token);
  const cookie = header.split(";")[0]!;
  const visit = () => staging.fetch(new Request(origin + "/membership", { headers: { cookie } }), env);
  expect((await visit()).status).toBe(409);
  const host = await staging.fetch(new Request(origin + "/v1/membership/activate", {
    method: "POST", headers: { authorization: "Bearer " + cookie.split("=")[1] },
  }), env);
  expect(host.status).toBe(403);
  expect((await staging.fetch(new Request(origin + "/membership/sign-out", {
    method: "POST", headers: { origin, cookie },
  }), env)).status).toBe(303);
  expect((await visit()).status).toBe(403);
  expect((await staging.fetch(new Request(origin + "/checkout/family-annual"), env)).status).toBe(503);
  expect((await staging.fetch(new Request(origin + "/account"), env)).status).toBe(503);
  // Its own setting opens the family checkout, so the journey can be tried
  // with test keys. Nothing else opens with it.
  const selling = { ...env, STRIPE_CHECKOUT_LOOKUP_KEYS: "bede_family_annual",
    STRIPE_PRODUCT_TAX_CODE: "txcd_10202001", STRIPE_WEBHOOK_SECRET: "whsec_fixture" };
  const offer = await staging.fetch(new Request(origin + "/checkout/family-annual", { headers: { accept: "text/html" } }), selling);
  expect(offer.status).toBe(200);
  expect(await offer.text()).toContain("Email me a code");
  for (const path of ["/v1/trial", "/checkout/family-deposit", "/checkout/success", "/account/x/y"])
    expect((await staging.fetch(new Request(origin + path), selling)).status, path).toBe(404);
  expect((await staging.fetch(new Request(origin + "/operator/comp"), env)).status).toBe(404);
  for (const change of [{ STRIPE_SECRET_KEY: "sk_test_full" }, { STRIPE_SECRET_KEY: "sk_live_blocked" }, { BEDE_ENVIRONMENT: "production" }])
    expect((await staging.fetch(new Request(origin + "/membership/sign-in"), { ...env, ...change })).status).toBe(404);
});

it("limits staging mail to one configured adult and otherwise refuses delivery", () => {
  const address = "operator@fixture.local";
  const env = { STAGING_ADULT_INBOX: address, RESEND_API_KEY: "fixture", RESEND_FROM_ADDRESS: "sender@fixture.local" } as Env;
  expect(recipientAllowed(stagingMail(env), address)).toBe(true);
  expect(recipientAllowed(stagingMail(env), "other@fixture.local")).toBe(false);
  for (const override of [{ RESEND_API_KEY: "" }, { RESEND_FROM_ADDRESS: "" },
    ...["", "owner@example.invalid", address + ",other@fixture.local", address + "\nBcc: x"].map(STAGING_ADULT_INBOX => ({ STAGING_ADULT_INBOX }))]) {
    const mail = stagingMail({ ...env, ...override });
    expect(mail.RESEND_API_KEY).toBe("");
    expect(recipientAllowed(mail, address)).toBe(false);
  }
});


it("requests a separate expiring management code for the pre-bound fictional paid household only", async () => {
  const DB = createTestD1();
  await DB.prepare(sql).run();
  const ref = "a1234567-1234-4aaa-8abc-123456789123";
  const address = "operator@fixture.local";
  const env = { DB, PUBLIC_BASE_URL: origin, BEDE_ENVIRONMENT: "staging", STRIPE_SECRET_KEY: "rk_test_fixture",
    STAGING_ADULT_INBOX: address, RESEND_API_KEY: "fixture", RESEND_FROM_ADDRESS: "sender@fixture.local" } as Env;
  await DB.prepare("insert into customers (id,email,created_at) values ('customer',?,'now')").bind(address).run();
  await DB.prepare(`insert into licenses (id,customer_id,tier,seats,max_activations,status,valid_until,payment_provider,
    external_customer_id,external_subscription_id,license_key,created_at) values (?, 'customer','core',6,2,'active',
    '2099-01-01','stripe','cus_fixture','sub_fixture','not-a-credential','now')`).bind(ref).run();
  await DB.prepare(`insert into membership_orders (operation,household,customer,plan,price,currency,subtotal,total,session,subscription,expires)
    values ('op_fixture','family','cus_fixture','family_annual','price_fixture','usd',259900,259900,'cs_test_fixture','sub_fixture',unixepoch()+600)`).run();
  const send = vi.fn(async (_url: string, _options: RequestInit) => Response.json({ id: "msg_test" }));
  vi.stubGlobal("fetch", send);
  try {
    const request = (given: string, from = origin) => staging.fetch(new Request(origin + "/membership/request-code", {
      method: "POST", headers: { origin: from, "content-type": "application/x-www-form-urlencoded", "cf-connecting-ip": "203.0.113.123" },
      body: new URLSearchParams({ ref: given, email: "ignored@fixture.local" }).toString(),
    }), env);
    const form = await staging.fetch(new Request(origin + "/membership/sign-in?ref=" + ref), env);
    expect(await form.text()).toContain("Email me a sign-in code");
    expect((await request(ref, "https://other.example")).status).toBe(403);
    expect((await request("b1234567-1234-4aaa-8abc-123456789123")).status).toBe(202);
    expect(send).not.toHaveBeenCalled();
    const [one,two] = await Promise.all([request(ref),request(ref)]);
    expect([one.status,two.status]).toEqual([202,202]);
    expect(send).toHaveBeenCalledTimes(1);
    const mail = JSON.parse(String(send.mock.calls[0]![1].body));
    expect(mail.to).toBe(address);
    expect(mail.subject).toBe("Your Bede membership sign-in code");
    const code = mail.html.match(/\b[a-f0-9]{64}\b/)?.[0];
    expect(code).toBeDefined();
    expect(mail.html).not.toContain("not-a-credential");
    const grant = await DB.prepare("select digest,kind,household,expires-unixepoch() as remaining from sandbox_access").first<{ digest: string; kind: string; household: string; remaining: number }>();
    expect(grant).toMatchObject({ digest: createHash("sha256").update(code!).digest("hex"), kind: "invite", household: "family" });
    expect(grant!.digest).not.toBe(code);
    expect(grant!.remaining).toBeGreaterThan(0);
    expect(grant!.remaining).toBeLessThanOrEqual(600);
    const signIn = () => staging.fetch(new Request(origin + "/membership/sign-in", { method: "POST",
      headers: { origin, "content-type": "application/x-www-form-urlencoded", "cf-connecting-ip": "203.0.113.124" },
      body: new URLSearchParams({ invite: code! }).toString() }), env);
    const signed = await signIn();
    expect(signed.status).toBe(303);
    expect(signed.headers.get("set-cookie")).not.toContain(code);
    expect((await signIn()).status).toBe(403);
    expect((await request(ref)).status).toBe(202);
    expect(send).toHaveBeenCalledTimes(1);
    await DB.prepare("update sandbox_access set expires=unixepoch()-1").run();
    expect((await request(ref)).status).toBe(202);
    expect(send).toHaveBeenCalledTimes(2);
    const secondMail = JSON.parse(String(send.mock.calls[1]![1].body));
    const second = secondMail.html.match(/\b[a-f0-9]{64}\b/)?.[0];
    expect(second).toBeDefined();
    expect(second).not.toBe(code);
    await DB.prepare("update sandbox_access set expires=unixepoch()-1").run();
    const expired = await staging.fetch(new Request(origin + "/membership/sign-in", { method: "POST",
      headers: { origin, "content-type": "application/x-www-form-urlencoded", "cf-connecting-ip": "203.0.113.124" },
      body: new URLSearchParams({ invite: second! }).toString() }), env);
    expect(expired.status).toBe(403);
    await DB.prepare("update customers set email='outside@fixture.local'").run();
    expect((await request(ref)).status).toBe(202);
    expect(send).toHaveBeenCalledTimes(2);
    await DB.prepare("update customers set email=?").bind(address).run();
    send.mockRejectedValueOnce(new Error("mail unavailable"));
    expect((await request(ref)).status).toBe(202);
    expect(await DB.prepare("select count(*) as count from sandbox_access where expires>unixepoch()").first()).toEqual({ count: 0 });
    expect((await request(ref)).status).toBe(202);
    expect(send).toHaveBeenCalledTimes(4);
  } finally { vi.unstubAllGlobals(); }
});
