/**
 * Every Stripe call goes through src/stripe_client.ts, which refuses a key in
 * the other mode from BEDE_ENVIRONMENT before a client exists. The source scan
 * is the guard that nothing else constructs one.
 */

import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { StripeKeyModeError, StripeUnconfiguredError, stripeClient, stripeKeyAllowed } from "../src/stripe_client";
import { StripeFake } from "./helpers/stripe_fake";
import type { Env } from "../src/types";

const SRC = join(import.meta.dirname, "..", "src");

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory() ? sourceFiles(path) : path.endsWith(".ts") ? [path] : [];
  });
}

/** Code only: comments may name what they forbid. */
function codeOf(path: string): string {
  return readFileSync(path, "utf8").replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
}

const env = (key: string, environment?: string) =>
  ({ STRIPE_SECRET_KEY: key, BEDE_ENVIRONMENT: environment }) as Pick<Env, "STRIPE_SECRET_KEY" | "BEDE_ENVIRONMENT">;

describe("the mode check", () => {
  it("production takes only a live key, staging only a test key", () => {
    const fake = new StripeFake().install();
    expect(() => stripeClient(env("sk_test_x", "production"))).toThrow(StripeKeyModeError);
    expect(() => stripeClient(env("rk_test_x", "production"))).toThrow(StripeKeyModeError);
    expect(() => stripeClient(env("sk_live_x", "staging"))).toThrow(StripeKeyModeError);
    expect(() => stripeClient(env("pk_live_x", "production"))).toThrow(StripeKeyModeError);
    expect(fake.keysSeen).toEqual([]);
    stripeClient(env("sk_live_x", "production"));
    stripeClient(env("rk_test_x", "staging"));
    expect(fake.keysSeen).toEqual(["sk_live_x", "rk_test_x"]);
  });

  it("no key is its own error, and an unrecognisable key is refused everywhere", () => {
    new StripeFake().install();
    expect(() => stripeClient(env(""))).toThrow(StripeUnconfiguredError);
    expect(stripeKeyAllowed(env("whsec_x"))).toBe(false);
    expect(stripeKeyAllowed(env("sk_test_x"))).toBe(true);
  });
});

describe("nothing else constructs a Stripe client", () => {
  const files = sourceFiles(SRC).filter((path) => !path.endsWith("stripe_client.ts"));

  it("no file but src/stripe_client.ts calls new Stripe( or builds its HTTP client", () => {
    expect(files.length).toBeGreaterThan(20);
    for (const path of files) {
      const code = codeOf(path);
      expect(code, path).not.toMatch(/new\s+Stripe\s*\(/);
      expect(code, path).not.toMatch(/createFetchHttpClient/);
    }
  });

  it("no file but src/stripe_client.ts imports the Stripe SDK as a value", () => {
    for (const path of files) {
      const code = codeOf(path);
      // A type import is fine; the webhook adapter needs the static
      // webhooks.constructEventAsync, which makes no client and no request.
      const valueImports = [...code.matchAll(/^import\s+(?!type\b)([^;]+?)\s+from\s+"stripe"/gm)];
      if (path.endsWith(join("adapters", "stripe.ts"))) {
        const uses = new Set([...code.matchAll(/\bStripe\.([a-z]\w*)/g)].map((m) => m[1]));
        expect([...uses].sort()).toEqual(["createSubtleCryptoProvider", "webhooks"]);
        continue;
      }
      expect(valueImports, path).toEqual([]);
    }
  });
});
