import { readFileSync } from "node:fs";
import { randomBytes, randomUUID } from "node:crypto";
import { expect, it, vi } from "vitest";
import { digest, pair } from "../src/pairing";
import type { Env } from "../src/types";
import { createTestD1 } from "./helpers/d1sqlite";

const inbox = "staging-fixture@agnusdei.ai";
const sender = "Bede · Agnus Dei Technologies <bede@agnusdei.ai>";

async function fixture(ip: string) {
  const DB = createTestD1();
  const schema = readFileSync(new URL("../scripts/staging-access.sql", import.meta.url), "utf8");
  for (const sql of schema.replace(/^--.*$/gm, "").split(";")) {
    if (sql.trim()) await DB.prepare(sql).run();
  }
  await DB.prepare("insert into sandbox_pairing(inbox_hash, household, approved_until) values (?, 'fixture', unixepoch()+600)")
    .bind(await digest(inbox)).run();
  const env = { DB, STAGING_ADULT_INBOX: inbox, EMAIL_RECIPIENT_ALLOWLIST: inbox,
    RESEND_FROM_ADDRESS: sender, RESEND_API_KEY: "fixture", BEDE_ENVIRONMENT: "staging" } as Env;
  let code = "";
  const send = vi.fn(async (_url: string, options: RequestInit) => {
    const mail = JSON.parse(String(options.body));
    if (mail.from !== sender || mail.to !== inbox || mail.html.includes("href")) throw Error("Unexpected mail");
    code = mail.text.match(/\b[0-9]{8}\b/)[0];
    return Response.json({ id: "local" });
  });
  vi.stubGlobal("fetch", send);
  const session = { request: randomBytes(32).toString("hex"), device: randomUUID() };
  const post = async (path: string, fields: object) => {
    const body = JSON.stringify({ ...session, ...fields });
    const headers = { "content-type": "application/json", "content-length": String(body.length), "cf-connecting-ip": ip };
    return (await pair(new Request("https://fixture.invalid/v1/pair/" + path, { method: "POST", body, headers }), env)).status;
  };
  return { DB, post, send, code: () => code };
}

it("preserves a pending challenge and accepts its code once on the same device", async () => {
  const f = await fixture("192.0.2.241");
  expect(await f.post("start", { email: "other@example.invalid" })).toBe(429);
  expect(f.send).not.toHaveBeenCalled();
  expect(await f.post("start", { email: inbox })).toBe(202);
  expect(await f.post("start", { email: inbox })).toBe(429);
  expect(f.send.mock.calls.length).toBe(1);
  const code = f.code();
  expect(await f.post("confirm", { code, device: randomUUID() })).toBe(403);
  expect(await f.post("confirm", { code, request: randomBytes(32).toString("hex") })).toBe(403);
  expect(await f.post("confirm", { code })).toBe(200);
  expect(await f.post("confirm", { code })).toBe(403);
});

it("expires the request at five minutes", async () => {
  const f = await fixture("192.0.2.242");
  expect(await f.post("start", { email: inbox })).toBe(202);
  await f.DB.prepare("update sandbox_pairing set sent=unixepoch()-300").run();
  expect(await f.post("confirm", { code: f.code() })).toBe(403);
});

it("stops after five failed attempts", async () => {
  const f = await fixture("192.0.2.243");
  expect(await f.post("start", { email: inbox })).toBe(202);
  const code = f.code() === "00000000" ? "11111111" : "00000000";
  for (let n = 0; n < 5; n++) expect(await f.post("confirm", { code })).toBe(403);
  expect(await f.post("confirm", { code: f.code() })).toBe(403);
});
