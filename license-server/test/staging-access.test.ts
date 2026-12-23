import { createHash, randomBytes } from "node:crypto";
import { readFileSync } from "node:fs";
import { expect, it } from "vitest";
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
    STRIPE_SECRET_KEY: "rk_test_fixture", STRIPE_CHECKOUT_LOOKUP_KEYS: "bede_family_annual" } as Env;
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
