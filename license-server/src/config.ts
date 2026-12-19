/**
 * Runtime configuration — the deploy-time values that are NOT secrets (the
 * secrets live in `Env` via `wrangler secret put`). A price id is not
 * sensitive, but it IS deploy-specific: a staging Worker sells against a
 * Stripe test-mode price and production against the live one, so it is a
 * per-environment `vars` value (`STRIPE_PRICE_ID_ANNUAL` in each wrangler.jsonc
 * environment block, never the Cloudflare dashboard, which the next deploy
 * overwrites), never a constant in source that one build would
 * have to share between both.
 */
import type { Env } from "./types";
import type { EntitlementConfig } from "./license/entitlements";
import { ANNUAL_FAMILY_ENTITLEMENT, resolveAnnualEntitlement } from "./license/entitlements";

/** The Stripe price id of the annual Family Membership, read from
 * `STRIPE_PRICE_ID_ANNUAL` and trimmed. Empty when unset.
 *
 * **A value that is not shaped like a Stripe price id is refused**, treated as
 * unconfigured with a logged error. Stripe price ids start with `price_`; a
 * product id (`prod_...`) or a pasted amount is the likely mistake, and taken
 * as configured it would turn the Subscribe button on for a checkout Stripe
 * then rejects, at the moment a family is paying. Unconfigured is honest: the
 * checkout answers 503 and a webhook issues nothing, exactly as before. */
export function annualPriceId(env: Pick<Env, "STRIPE_PRICE_ID_ANNUAL">): string {
  const value = (env.STRIPE_PRICE_ID_ANNUAL ?? "").trim();
  if (value.length === 0) return "";
  if (!value.startsWith("price_")) {
    console.error(
      "STRIPE_PRICE_ID_ANNUAL is set but is not a Stripe price id (it must start with price_); treating the annual price as unconfigured",
    );
    return "";
  }
  return value;
}

export function configuredEntitlements(
  env: Pick<Env, "STRIPE_PRICE_ID_ANNUAL">,
): EntitlementConfig[] {
  // Deploy-time: set STRIPE_PRICE_ID_ANNUAL (in each wrangler.jsonc
  // environment block, not the Cloudflare dashboard) to the Stripe price id of the annual Family product
  // — a test-mode price for a staging Worker, the live one for production
  // (docs/LICENSE_SERVER_SETUP.md walks it). Unset or empty maps to NOTHING by
  // design: issuance fails loudly until this is configured.
  return [{ ...ANNUAL_FAMILY_ENTITLEMENT, priceId: annualPriceId(env) }];
}

/** The Family-annual entitlement the storefront and checkout route sell —
 * null while the price id is unconfigured, so `GET /checkout/family-annual`
 * answers 503 ("not configured") instead of calling Stripe with an empty
 * price.
 *
 * **Selected by cadence, never by position.** This used to return
 * `configuredEntitlements()[0]`, which agreed with the storefront's
 * hardcoded "$2,149/year" only because exactly one row existed. Register
 * entry 26 rules monthly IN, so a second row is a live prospect, and index 0
 * is then whichever row someone happened to list first — see
 * `EntitlementConfig.cadence` for what that costs a customer.
 *
 * Ambiguity is refused rather than resolved: two annual rows means nobody has
 * said which one this route sells, so it answers null (503, "not configured")
 * instead of picking. A checkout that charges the wrong price is worse than a
 * checkout that is honestly unavailable. */
export function familyAnnualEntitlement(
  env: Pick<Env, "STRIPE_PRICE_ID_ANNUAL">,
): EntitlementConfig | null {
  return resolveAnnualEntitlement(configuredEntitlements(env));
}

/**
 * Where a family is sent to see the plans and their full terms.
 *
 * Emails must carry an absolute URL, and the ones sent from the cron have no
 * inbound request whose origin they could borrow — hence a configured
 * `vars` value rather than a derived one.
 *
 * **Falls back to the public marketing site rather than to nothing.** An
 * unconfigured deployment still sends its trial emails, and a family who
 * follows a dead link at the moment they are deciding whether to continue
 * has been failed worse than one sent somewhere slightly less specific.
 * `agnusdei.ai` is where the plans are published either way.
 *
 * **The trailing slashes come off without a regex, deliberately.** This was
 * `.replace(/\/+$/, "")`, which CodeQL flagged as a polynomial regular
 * expression on uncontrolled data — an anchored `+` backtracks quadratically
 * over a long run of slashes. The input is an operator's own `vars` value
 * rather than anything a visitor supplies, so the practical risk here was
 * low; it is fixed as written anyway, because the cost is three lines and
 * "that input is trusted" is an argument that stops being true the first
 * time someone reuses the helper. A loop cannot backtrack.
 */
export function storefrontUrl(env: Pick<Env, "PUBLIC_BASE_URL">): string {
  let configured = (env.PUBLIC_BASE_URL ?? "").trim();
  while (configured.endsWith("/")) configured = configured.slice(0, -1);
  return configured.length > 0 ? configured : "https://agnusdei.ai";
}
