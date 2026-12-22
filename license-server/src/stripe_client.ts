/**
 * The one place a Stripe client is made.
 *
 * Every Stripe call in this Worker goes through `stripeClient(env)`, which
 * refuses a key in the other mode from BEDE_ENVIRONMENT before anything is
 * sent: production takes only a live key, staging only a test key. A test key
 * on production would issue real licences for test-card checkouts, and a live
 * key on staging would read and act on real customers. With no
 * BEDE_ENVIRONMENT (local development, tests) the key's own mode is used.
 *
 * test/stripe_client.test.ts fails if any other file constructs a client.
 */

import Stripe from "stripe";
import type { Env } from "./types";

export type StripeKeyMode = "test" | "live" | "unknown" | "unset";

/** Read from the prefix only. Anything that is neither a test nor a live
 * prefix is 'unknown', never 'live'. */
export function stripeKeyMode(key: string | undefined): StripeKeyMode {
  const value = (key ?? "").trim();
  if (value.length === 0) return "unset";
  if (value.startsWith("sk_test_") || value.startsWith("rk_test_")) return "test";
  if (value.startsWith("sk_live_") || value.startsWith("rk_live_")) return "live";
  return "unknown";
}

/** Which mode this deployment must be in: true for live, false for test,
 * null when nothing says (no BEDE_ENVIRONMENT and no recognisable key). */
export function expectedStripeLivemode(env: Pick<Env, "BEDE_ENVIRONMENT" | "STRIPE_SECRET_KEY">): boolean | null {
  if (env.BEDE_ENVIRONMENT === "production") return true;
  if (env.BEDE_ENVIRONMENT === "staging") return false;
  const mode = stripeKeyMode(env.STRIPE_SECRET_KEY);
  return mode === "live" ? true : mode === "test" ? false : null;
}

/** Whether a configured key is in this deployment's mode. */
export function stripeKeyAllowed(env: Pick<Env, "BEDE_ENVIRONMENT" | "STRIPE_SECRET_KEY">): boolean {
  const mode = stripeKeyMode(env.STRIPE_SECRET_KEY);
  if (mode === "unset") return false;
  if (env.BEDE_ENVIRONMENT === "production") return mode === "live";
  if (env.BEDE_ENVIRONMENT === "staging") return mode === "test";
  return mode !== "unknown";
}

/** No Stripe key is configured. */
export class StripeUnconfiguredError extends Error {
  constructor() {
    super("no Stripe secret key is configured");
    this.name = "StripeUnconfiguredError";
  }
}

/** The configured key is in the other mode from this deployment. */
export class StripeKeyModeError extends Error {
  constructor(readonly environment: string | undefined, readonly keyMode: StripeKeyMode) {
    super(`a ${keyMode} Stripe key is refused on ${environment ?? "this"} deployment`);
    this.name = "StripeKeyModeError";
  }
}

type Factory = (key: string) => Stripe;

const realFactory: Factory = (key) =>
  new Stripe(key, {
    // Workers' fetch: the Node HTTP client does not run here.
    httpClient: Stripe.createFetchHttpClient(),
  });

let factory: Factory = realFactory;

/** Test seam: replace what a client is built from. The mode check still runs. */
export function setStripeFactoryForTests(next: Factory | null): void {
  factory = next ?? realFactory;
}

export function stripeClient(env: Pick<Env, "BEDE_ENVIRONMENT" | "STRIPE_SECRET_KEY">): Stripe {
  const mode = stripeKeyMode(env.STRIPE_SECRET_KEY);
  if (mode === "unset") throw new StripeUnconfiguredError();
  if (!stripeKeyAllowed(env)) throw new StripeKeyModeError(env.BEDE_ENVIRONMENT, mode);
  return factory(env.STRIPE_SECRET_KEY.trim());
}

/** Whether Stripe answered "no such object". */
export function isStripeNotFound(err: unknown): boolean {
  const e = err as { statusCode?: unknown; code?: unknown } | null;
  return e !== null && typeof e === "object" && (e.statusCode === 404 || e.code === "resource_missing");
}

/** Whether Stripe refused the key's permissions. */
export function isStripePermissionError(err: unknown): boolean {
  const e = err as { statusCode?: unknown } | null;
  return e !== null && typeof e === "object" && (e.statusCode === 401 || e.statusCode === 403);
}
