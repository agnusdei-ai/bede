/**
 * Runtime configuration that is not a secret and not a price. Prices live in
 * src/pricing.json; which of them a deployment opens for checkout is
 * STRIPE_CHECKOUT_LOOKUP_KEYS (src/pricing.ts).
 */
import type { Env } from "./types";

/**
 * Where a family is sent to see the plans and their full terms.
 *
 * Emails must carry an absolute URL, and the ones sent from the cron have no
 * inbound request whose origin they could borrow, hence a configured `vars`
 * value. Falls back to the public marketing site rather than to nothing.
 * The trailing slashes come off with a loop, not a regex, so a long run of
 * slashes cannot make it backtrack.
 */
export function storefrontUrl(env: Pick<Env, "PUBLIC_BASE_URL">): string {
  let configured = (env.PUBLIC_BASE_URL ?? "").trim();
  while (configured.endsWith("/")) configured = configured.slice(0, -1);
  return configured.length > 0 ? configured : "https://agnusdei.ai";
}

/** Days lessons continue after a renewal that did not go through (entry 70). */
export const RECOVERY_DAYS = 7;
