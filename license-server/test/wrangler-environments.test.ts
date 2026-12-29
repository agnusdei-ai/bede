/**
 * wrangler.jsonc's two environments. `wrangler deploy` with no --env deploys
 * the top-level block (production); `--env staging` deploys env.staging.
 * vars, d1_databases and ratelimits are NOT inherited by an environment, so
 * staging declares its own. routes, triggers and workers_dev ARE inherited
 * (wrangler 4's validateRoutes: inheritance is skipped only when the
 * environment sets the key), so staging must set each of them explicitly: an
 * omitted "routes" would attach licensing.agnusdei.ai to the staging Worker
 * and take it away from production on the first staging deploy.
 */

import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

interface Block {
  name?: string;
  workers_dev?: boolean;
  routes?: { pattern: string; custom_domain?: boolean }[];
  vars?: Record<string, string>;
  triggers?: { crons: string[] };
  ratelimits?: { name: string; namespace_id: string }[];
  d1_databases?: { binding: string; database_name: string; database_id: string; migrations_dir?: string }[];
  env?: Record<string, Block>;
}

const config: Block = JSON.parse(
  readFileSync(new URL("../wrangler.jsonc", import.meta.url), "utf8")
    .split("\n")
    .map((line) => line.replace(/(^|\s)\/\/.*$/, ""))
    .join("\n"),
);
const staging = config.env?.["staging"];

describe("wrangler environments", () => {
  it("staging exists with its own name, an explicitly empty routes list, and a workers.dev address", () => {
    expect(staging).toBeDefined();
    expect(staging!.name).toBe("bede-license-server-staging");
    expect(staging!.name).not.toBe(config.name);
    // Explicitly empty, never absent: an absent key inherits production's
    // custom domain.
    expect(staging!.routes).toEqual([]);
    expect(staging!.workers_dev).toBe(true);
  });

  it("staging sets every key an environment would otherwise inherit from production", () => {
    for (const key of ["routes", "triggers", "workers_dev"] as const) {
      expect(staging, key).toHaveProperty(key);
    }
  });

  it("staging has its own database", () => {
    const prod = config.d1_databases![0]!;
    const stg = staging!.d1_databases![0]!;
    expect(stg.binding).toBe("DB");
    expect(stg.database_id).not.toBe(prod.database_id);
    expect(stg.database_name).not.toBe(prod.database_name);
    expect(stg.migrations_dir).toBe(prod.migrations_dir);
  });

  it("production keeps exactly today's bindings, and staging has its own rate-limit counters", () => {
    expect(config.name).toBe("bede-license-server");
    expect(config.d1_databases![0]).toMatchObject({ database_name: "bede-licenses", database_id: "ae4cbe77-52cf-4c03-8d32-82310b7e8109" });
    expect(config.routes).toEqual([{ pattern: "licensing.agnusdei.ai", custom_domain: true }]);
    expect(config.ratelimits![0]!.namespace_id).toBe("20261217");
    expect(staging!.ratelimits![0]!.name).toBe("EMAIL_SEND_LIMITER");
    expect(staging!.ratelimits![0]!.namespace_id).not.toBe("20261217");
    expect(config.triggers).toEqual({ crons: ["0 14 * * *", "*/15 * * * *"] });
  });

  it("production starts no free trial; staging can, so the trial stays testable", () => {
    expect(config.vars!["FAMILY_TRIALS"]).toBe("");
    expect(staging!.vars!["FAMILY_TRIALS"]).toBe("enabled");
  });

  it("both blocks declare every var either block uses (bar the staging-only switch), so a deploy never wipes one", () => {
    const names = new Set([...Object.keys(config.vars ?? {}), ...Object.keys(staging!.vars ?? {})]);
    names.delete("STRIPE_TEST_CLOCK_CHECKOUT");
    expect([...names].sort()).toEqual([
      "BEDE_ENVIRONMENT",
      "EMAIL_RECIPIENT_ALLOWLIST",
      "FAMILY_DEPOSIT_CHECKOUT",
      "FAMILY_TRIALS",
      "OPERATOR_ALERT_EMAIL",
      "PUBLIC_BASE_URL",
      "STRIPE_CHECKOUT_LOOKUP_KEYS",
      "STRIPE_PORTAL_CONFIGURATION",
      "STRIPE_PRODUCT_TAX_CODE",
      "TAX_COLLECTION_REQUIRED_STATES",
      "TAX_NO_OBLIGATION_STATES",
    ]);
    for (const block of [config, staging!]) {
      for (const name of names) {
        expect(block.vars, name).toHaveProperty(name);
      }
    }
    expect(staging!.vars!["PUBLIC_BASE_URL"]).not.toBe(config.vars!["PUBLIC_BASE_URL"]);
  });

  it("staging writes only to its allowlist, and nothing commits a personal address", () => {
    expect(staging!.vars!["EMAIL_RECIPIENT_ALLOWLIST"]!.trim().length).toBeGreaterThan(0);
    for (const block of [config, staging!]) {
      for (const value of Object.values(block.vars ?? {})) {
        for (const address of value.match(/[^\s,@]+@[^\s,]+/g) ?? []) {
          expect(address, address).toMatch(/@(example\.invalid|agnusdei\.ai)$/);
        }
      }
    }
  });

  it("staging says it is staging, and production never does", () => {
    // Staging refuses production's signing key and purges its data; a
    // production block saying "staging" would purge real customers.
    expect(staging!.vars!["BEDE_ENVIRONMENT"]).toBe("staging");
    expect(config.vars!["BEDE_ENVIRONMENT"]).toBe("production");
  });

  it("the test-clock route can never be switched on in production", () => {
    expect(config.vars).not.toHaveProperty("STRIPE_TEST_CLOCK_CHECKOUT");
    expect(staging!.vars!["STRIPE_TEST_CLOCK_CHECKOUT"]).toBe("enabled");
  });
});
