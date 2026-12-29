/**
 * A D1Database test double over REAL SQLite (better-sqlite3), loaded with the
 * real migration file. The license-server's idempotency story rests on
 * SQLite semantics — unique constraints, `on conflict do nothing`, scalar
 * `max()` — so the tests run the same SQL the Worker runs against a real
 * engine, not an emulation of it.
 *
 * Only the surface src/ uses is implemented: prepare → bind → run/first/all.
 * The cast is confined here; production code keeps its honest D1Database
 * type.
 */

import Database from "better-sqlite3";
import { readFileSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";

const MIGRATIONS_DIR = fileURLToPath(new URL("../../migrations/", import.meta.url));

export function createTestD1(): D1Database {
  const sqlite = new Database(":memory:");
  // Real D1 enforces foreign keys. better-sqlite3 is built with them on by
  // default (SQLITE_DEFAULT_FOREIGN_KEYS=1); this states it rather than
  // relying on a library default, and test/d1sqlite-foreign-keys.test.ts
  // fails if enforcement is ever off.
  sqlite.pragma("foreign_keys = ON");
  // Apply every migration in filename order — the same order
  // `wrangler d1 migrations apply` would. New migration files are picked
  // up without touching this helper.
  for (const file of readdirSync(MIGRATIONS_DIR).filter((f) => f.endsWith(".sql")).sort()) {
    sqlite.exec(readFileSync(`${MIGRATIONS_DIR}${file}`, "utf-8"));
  }

  return {
    // One transaction, as D1's is: any failure undoes the whole batch.
    batch: async (statements: Array<{ exec(): unknown }>) => sqlite.transaction(() => statements.map((s) => s.exec()))(),
    prepare: (sql: string) => {
      const stmt = sqlite.prepare(sql);
      // D1 lets a statement run bound or unbound; code under test does both.
      const methods = (params: unknown[]) => ({
        exec: () => ({ meta: { changes: stmt.reader ? 0 : stmt.run(...(params as never[])).changes } }),
        run: () => {
          const info = stmt.run(...(params as never[]));
          return { meta: { changes: info.changes } };
        },
        first: <T>() => (stmt.get(...(params as never[])) as T | undefined) ?? null,
        all: () => ({ results: stmt.all(...(params as never[])) }),
      });
      return { bind: (...params: unknown[]) => methods(params), ...methods([]) };
    },
  } as unknown as D1Database;
}
