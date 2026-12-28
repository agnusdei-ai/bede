/** POST /v1/account-flag: who is told, how often, and that no license changes. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { handleAccountFlag } from "../../src/routes/account_flag";
import { createSlidingWindowLimiter } from "../../src/ratelimit";
import type { Env } from "../../src/types";
import { createTestD1 } from "../helpers/d1sqlite";

const REASON = "safety_contacts_unavailable";

async function setup(mailStatus = 200) {
  const mail = vi.fn(async () => new Response(JSON.stringify({ id: "e1" }), { status: mailStatus }));
  vi.stubGlobal("fetch", mail);
  const env = {
    DB: createTestD1(), RESEND_API_KEY: "re_test", RESEND_FROM_ADDRESS: "Bede <bede@agnusdei.ai>",
    OPERATOR_ALERT_EMAIL: "ops@agnusdei.ai",
  } as Env;
  await env.DB.prepare("insert into customers (id, email, created_at) values ('c1', 'owner@example.com', '2026-12-01')").run();
  await env.DB.prepare(
    `insert into licenses (id, customer_id, tier, seats, max_activations, status, valid_until, payment_provider,
       external_customer_id, external_subscription_id, license_key, created_at)
     values ('lic_1', 'c1', 'core', 6, 2, 'active', '2027-10-10', 'stripe', 'cus_x', 'sub_x', 'the-key', '2026-12-01')`,
  ).run();
  const limiter = createSlidingWindowLimiter();
  const flag = (body: unknown) => handleAccountFlag(new Request("https://license.example.com/v1/account-flag", {
    method: "POST", headers: { "cf-connecting-ip": "203.0.113.9" }, body: JSON.stringify(body),
  }), env, limiter);
  return { env, mail, flag };
}

const good = { license_key: "the-key", install_id: "i1", reason: REASON };

afterEach(() => vi.unstubAllGlobals());

describe("account flag", () => {
  it("tells the operator once, records it, and changes no license", async () => {
    const { env, mail, flag } = await setup();
    expect((await flag(good)).status).toBe(200);
    expect((await flag(good)).status).toBe(200);
    expect(mail).toHaveBeenCalledTimes(1);
    const sent = JSON.stringify(mail.mock.calls[0]);
    expect(sent).not.toContain("the-key");
    expect(sent).not.toContain("owner@example.com");
    expect(await env.DB.prepare("select action, outcome, license_id from billing_events").first())
      .toEqual({ action: "account_flagged", outcome: "pending", license_id: "lic_1" });
    expect(await env.DB.prepare("select status from licenses").first()).toEqual({ status: "active" });
  });

  it("asks the install to try again when the operator could not be told", async () => {
    const errors = vi.spyOn(console, "error").mockImplementation(() => {});
    const { env, flag } = await setup(500);
    expect((await flag(good)).status).toBe(503);
    expect(await env.DB.prepare("select count(*) as n from billing_events").first()).toEqual({ n: 0 });
    errors.mockRestore();
  });

  it("refuses an unknown key and any other reason", async () => {
    const { mail, flag } = await setup();
    expect((await flag({ ...good, license_key: "nope" })).status).toBe(404);
    expect((await flag({ ...good, reason: "what the child said" })).status).toBe(400);
    expect(mail).not.toHaveBeenCalled();
  });
});
