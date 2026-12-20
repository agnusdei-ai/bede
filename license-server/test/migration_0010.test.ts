/**
 * Migration 0010 applies cleanly over 0001-0009 holding real-shaped rows, and
 * applying it twice changes nothing. It keeps the old fulfilments table and
 * its rows. /v1/health requires its tables.
 */

import Database from "better-sqlite3";
import { readFileSync, readdirSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { handleHealth } from "../src/routes/health";
import type { Env } from "../src/types";
import { VECTOR } from "./vectors/cross-language";

const DIR = new URL("../migrations/", import.meta.url);
const files = readdirSync(DIR).filter((f) => f.endsWith(".sql")).sort();
const sql = (f: string) => readFileSync(new URL(f, DIR), "utf8");

function d1(sqlite: Database.Database): D1Database {
  return {
    prepare: (q: string) => {
      const stmt = sqlite.prepare(q);
      const m = (p: unknown[]) => ({
        run: () => ({ meta: { changes: stmt.run(...(p as never[])).changes } }),
        first: () => stmt.get(...(p as never[])) ?? null,
        all: () => ({ results: stmt.all(...(p as never[])) }),
      });
      return { bind: (...p: unknown[]) => m(p), ...m([]) };
    },
  } as unknown as D1Database;
}

function before0010(): Database.Database {
  const db = new Database(":memory:");
  db.pragma("foreign_keys = ON");
  for (const f of files.filter((f) => f < "0010")) db.exec(sql(f));
  db.exec(`
    insert into customers (id, email, created_at) values ('c1', 'family@example.com', '2026-10-01T00:00:00Z');
    insert into licenses (id, customer_id, tier, seats, max_activations, status, valid_until, payment_provider,
      external_customer_id, external_subscription_id, license_key, created_at, revoked_by)
      values ('l1', 'c1', 'core', 6, 2, 'active', '2027-10-01T00:00:00Z', 'stripe', 'cus_1', 'sub_1', 'KEY', '2026-10-01T00:00:00Z', null);
    insert into license_deliveries (license_id, status, plan_name, attempts, first_attempt_at, last_attempt_at, operation_id)
      values ('l1', 'sent', 'Bede Annual Family Membership', 1, '2026-10-01T00:00:00Z', '2026-10-01T00:00:00Z', 'op_1');
    insert into fulfilments (operation_id, payment_provider, kind, source, external_subscription_id, state, license_id,
      attempts, created_at, updated_at) values ('op_1', 'stripe', 'issue', 'webhook', 'sub_1', 'delivered', 'l1', 1,
      '2026-10-01T00:00:00Z', '2026-10-01T00:00:00Z');
    insert into reconciliation_runs (id, ran_at, scope, outcome, checked, stranded, retried)
      values ('r1', '2026-10-01T00:00:00Z', 'stripe', 'ok', 1, 0, 0);
  `);
  return db;
}

const env = (db: D1Database) =>
  ({ DB: db, ED25519_PRIVATE_KEY: VECTOR.private_key_pem, RESEND_API_KEY: "re_x", RESEND_FROM_ADDRESS: "Bede <bede@agnusdei.ai>" }) as Env;

describe("migration 0010", () => {
  it("applies over real-shaped rows, twice, and keeps the fulfilments table and its rows", () => {
    const db = before0010();
    const latest = files.filter((f) => f >= "0010");
    for (let i = 0; i < 2; i++) for (const f of latest) db.exec(sql(f));
    expect(db.prepare("select count(*) as n from fulfilments").get()).toEqual({ n: 1 });
    expect(db.prepare("select count(*) as n from licenses").get()).toEqual({ n: 1 });
    expect(db.prepare("select count(*) as n from license_deliveries").get()).toEqual({ n: 1 });
    expect(db.prepare("select count(*) as n from ended_subscriptions").get()).toEqual({ n: 0 });
    expect(db.prepare("select count(*) as n from key_resends").get()).toEqual({ n: 0 });
    const indexes = db
      .prepare("select name from sqlite_master where type = 'index' and tbl_name = 'fulfilments' and name like 'fulfilments_%' order by name")
      .all()
      .map((r) => (r as { name: string }).name);
    expect(indexes).toEqual(["fulfilments_issue_once", "fulfilments_renew_once", "fulfilments_state"]);
  });

  it("drops nothing", () => {
    for (const f of files.filter((f) => f >= "0010")) {
      const code = sql(f).replace(/--.*$/gm, "");
      expect(code, f).not.toMatch(/\bdrop\s+(table|index)\b/i);
    }
  });

  it("/v1/health fails schema_0010 until 0010 is applied, and passes after", async () => {
    const db = before0010();
    const res = await handleHealth(env(d1(db)));
    expect(res.status).toBe(503);
    expect(((await res.json()) as { checks: Record<string, boolean> }).checks.schema_0010).toBe(false);
    for (const f of files.filter((f) => f >= "0010")) db.exec(sql(f));
    const after = await handleHealth(env(d1(db)));
    expect(after.status).toBe(200);
  });
});
