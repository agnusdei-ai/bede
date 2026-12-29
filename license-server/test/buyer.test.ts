/**
 * A buyer's sign-in proves an email address and nothing else (decision 74).
 * The routes are exercised in test/family_journey.test.ts; this file keeps
 * the boundary with free trials, which still need the verified adult.
 */
import { readFileSync } from "node:fs";
import { expect, it } from "vitest";
import { buyerFor, normalizeBuyerEmail, redeemBuyerCode } from "../src/identity/buyer";
import { networkOf } from "../src/ratelimit";
import type { Env } from "../src/types";
import { createTestD1 } from "./helpers/d1sqlite";
import { buyerCookie } from "./helpers/buyer";

const source = (path: string) => readFileSync(new URL(`../src/${path}`, import.meta.url), "utf8");
const from = (cookie: string) => new Request("https://x.example", { headers: { cookie } });

it("is not known to the trial or household code, so it can never make anyone eligible for a trial", () => {
  for (const path of ["household.ts", "routes/trial.ts"]) {
    expect(source(path), path).not.toMatch(/buyer|__Host-bede-buyer/i);
  }
  expect(source("identity/buyer.ts")).not.toMatch(/HOUSEHOLDS|household_owner|adultVerified/);
});

it("writes nothing to the household eligibility tables", async () => {
  const env = { DB: createTestD1() } as Env;
  await buyerCookie(env);
  const tables = (await env.DB.prepare("select name from sqlite_master where type='table' and name like '%household%'").all<{ name: string }>()).results;
  for (const { name } of tables) expect(await env.DB.prepare(`select count(*) as n from ${name}`).first(), name).toEqual({ n: 0 });
});

it("reads one address the same way however it is typed, and refuses what is not one", () => {
  expect(normalizeBuyerEmail(" Parent@Family.example ")).toBe("parent@family.example");
  for (const bad of ["", "parent", "a@b", "a b@c.example", "a@b.example\nBcc: x@y.example", `${"a".repeat(260)}@b.example`]) {
    expect(normalizeBuyerEmail(bad), bad.slice(0, 20)).toBeNull();
  }
});

it("refuses a session or code cookie that was never issued", async () => {
  const env = { DB: createTestD1() } as Env;
  for (const value of ["", "x", "0".repeat(64), "' or 1=1 --"]) {
    expect(await buyerFor(from(`__Host-bede-buyer=${value}`), env)).toBeNull();
    expect(await redeemBuyerCode(from(`__Host-bede-code=${value}`), env, "12345678")).toBeNull();
  }
});

it("counts one home's or one stranger's whole IPv6 block as one network", () => {
  const net = (ip: string) => networkOf(new Request("https://x.example", { headers: { "cf-connecting-ip": ip } }));
  expect(net("2001:db8:0001:2::9")).toBe(net("2001:0DB8:1:ffff:1:2:3:4"));
  expect(net("2001:db8::1")).toBe("2001:db8:0");
  expect(net("2001:db8:2::1")).not.toBe(net("2001:db8:1::1"));
  expect(net("192.0.2.1")).toBe("192.0.2.1");
});
