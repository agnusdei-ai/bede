/**
 * The test database enforces foreign keys, as real D1 does. Without it a
 * delete order D1 would refuse (a customer before its licences, a licence
 * before its deliveries) passes every test and fails in production, which is
 * exactly the purge path src/staging_purge.ts runs. better-sqlite3 already
 * defaults to enforcement; these pin it so a library or helper change cannot
 * turn it off unnoticed.
 */

import { describe, expect, it } from "vitest";
import { createTestD1 } from "./helpers/d1sqlite";

async function seed(db: D1Database): Promise<void> {
  await db.prepare("insert into customers (id, email, created_at) values ('c1', 'a@agnusdei.ai', '2000-01-01T00:00:00.000Z')").run();
  await db
    .prepare(
      `insert into licenses (id, customer_id, tier, seats, max_activations, status, payment_provider, license_key, created_at)
       values ('l1', 'c1', 'core', 6, 2, 'active', 'stripe', 'KEY.SIG', '2000-01-01T00:00:00.000Z')`,
    )
    .run();
}

describe("the test D1", () => {
  it("refuses to delete a customer that a licence still references", async () => {
    const db = createTestD1();
    await seed(db);
    expect(() => db.prepare("delete from customers where id = 'c1'").run()).toThrow(/FOREIGN KEY/);
  });

  it("refuses a licence for a customer that does not exist", async () => {
    const db = createTestD1();
    expect(() =>
      db
        .prepare(
          `insert into licenses (id, customer_id, tier, seats, max_activations, status, payment_provider, license_key, created_at)
           values ('l1', 'nobody', 'core', 6, 2, 'active', 'stripe', 'KEY.SIG', 'now')`,
        )
        .run(),
    ).toThrow(/FOREIGN KEY/);
  });
});
