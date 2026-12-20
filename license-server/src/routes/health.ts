/**
 * GET /v1/health — "is this deployment fully set up?", for the person who just
 * deployed it. Reports only whether each piece is present and usable, never a
 * value: no key, token or address is ever returned. 200 when every check
 * passes, 503 otherwise, so a deploy script or an uptime monitor can use the
 * status code alone.
 *
 * Always required: the database, the delivery ledger, migration 0008 (the
 * reconciliation ledger and the licence columns trial delivery and operator
 * revoke write), migration 0010 (ended_subscriptions, key_resends), the
 * signing key and the mail settings. Required once the
 * deployment has a Stripe key or opens a checkout: the Stripe secret key, the
 * webhook secret and the operator alert address. Required for each checkout
 * the deployment opens: a live Stripe price with that plan's lookup key whose
 * amount, currency and cadence match src/pricing.json. A trial-only
 * deployment with no Stripe secrets stays healthy.
 *
 * `info` is reported and never fails the check: which kind of Stripe key is
 * set (test or live, read from its prefix only), whether email is restricted
 * to an allowlist, whether an address is still a committed placeholder, and
 * how the last Stripe reconciliation went. This endpoint is public, so `info`
 * tells anyone whether a deployment runs a test or live key and is
 * restricted to an allowlist. That is accepted: no value is ever returned,
 * and the operator needs it without a token right after a deploy.
 */

import type { Env } from "../types";
import { importPrivateKeyPem, isProductionSigningKey } from "../license/sign";
import { openCheckoutPlans, stripeInterval, type Plan } from "../pricing";
import { isReservedRecipient, parseAllowlist } from "../email/resend";
import { alertAddress } from "../alerts";
import { expectedStripeLivemode, stripeClient, stripeKeyAllowed, stripeKeyMode } from "../stripe_client";

export interface HealthReport {
  ok: boolean;
  checks: {
    database: boolean;
    delivery_ledger: boolean;
    schema_0008: boolean;
    schema_0009: boolean;
    /** Migration 0010: ended_subscriptions and key_resends. */
    schema_0010: boolean;
    signing_key: boolean;
    email_key: boolean;
    email_sender: boolean;
    stripe_secret_key?: boolean;
    stripe_webhook_secret?: boolean;
    operator_alert_email?: boolean;
    /** Present when BEDE_ENVIRONMENT is production or staging and a Stripe
     * key is set: production must hold a live key, staging a test one. */
    stripe_key_mode_matches?: boolean;
    /** Present on staging only: its recipient allowlist must be set. */
    email_allowlist_restricted?: boolean;
    /** Every open checkout's live Stripe price matches src/pricing.json. */
    stripe_prices?: boolean;
    /** While checkout is open, STRIPE_PORTAL_CONFIGURATION names a bpc_ id. */
    portal_configuration?: boolean;
  };
  info: {
    stripe_key_mode: "test" | "live" | "unknown" | "unset";
    email_allowlist: "none" | "restricted";
    /** The operator alert address or the allowlist still holds a committed
     * placeholder (an address on a reserved domain such as .invalid or
     * example.com, which can receive nothing; the mail client refuses to send
     * to one). Expected on a fresh staging checkout; replace it with a role
     * address on @agnusdei.ai and commit that. */
    placeholder_address: boolean;
    last_stripe_reconciliation: "ok" | "partial" | "unavailable" | "not_configured" | "error" | "never";
    /** Lookup keys whose live price is missing or differs from pricing.json. */
    stripe_price_mismatches: string[];
    /** STRIPE_PORTAL_CONFIGURATION, never its value. */
    portal_configuration: "set" | "unset" | "invalid";
  };
}

function present(value: string | undefined): boolean {
  return typeof value === "string" && value.trim().length > 0;
}

export { stripeKeyMode };

function hasPlaceholderAddress(env: Env): boolean {
  const values = [env.OPERATOR_ALERT_EMAIL ?? "", env.EMAIL_RECIPIENT_ALLOWLIST ?? ""];
  return values.some((value) => value.split(",").some((part) => part.trim().length > 0 && isReservedRecipient(part.trim())));
}

/** A live Stripe price, as the health check compares it. */
export interface LivePrice {
  readonly lookup_key: string;
  readonly unit_amount: number | null;
  readonly currency: string;
  readonly interval: string | null;
  readonly interval_count: number | null;
}

export interface HealthDeps {
  readonly prices?: (lookupKeys: string[]) => Promise<LivePrice[]>;
}

async function livePrices(env: Env, lookupKeys: string[]): Promise<LivePrice[]> {
  const list = await stripeClient(env).prices.list({ lookup_keys: lookupKeys, active: true, limit: 100 });
  return list.data.map((price) => ({
    lookup_key: price.lookup_key ?? "",
    unit_amount: price.unit_amount ?? null,
    currency: price.currency,
    interval: price.recurring?.interval ?? null,
    interval_count: price.recurring?.interval_count ?? null,
  }));
}

/** The lookup keys of open plans whose live price is missing, or differs from
 * pricing.json in amount, currency or cadence. A Stripe error counts every
 * plan as unconfirmed. */
export async function priceMismatches(
  plans: readonly Plan[],
  fetch: (lookupKeys: string[]) => Promise<LivePrice[]>,
): Promise<string[]> {
  const keys = plans.map((plan) => plan.lookup_key).filter((key): key is string => key !== null);
  let live: LivePrice[];
  try {
    live = await fetch(keys);
  } catch {
    return keys;
  }
  return plans
    .filter((plan) => {
      const price = live.find((p) => p.lookup_key === plan.lookup_key);
      return (
        price === undefined ||
        price.unit_amount !== plan.amount_cents ||
        price.currency.toLowerCase() !== plan.currency.toLowerCase() ||
        price.interval !== stripeInterval(plan.cadence) ||
        price.interval_count !== 1
      );
    })
    .map((plan) => plan.lookup_key ?? plan.id);
}

export async function handleHealth(env: Env, deps: HealthDeps = {}): Promise<Response> {
  const checks: HealthReport["checks"] = {
    database: false,
    delivery_ledger: false,
    schema_0008: false,
    schema_0009: false,
    schema_0010: false,
    signing_key: false,
    email_key: false,
    email_sender: false,
  };

  try {
    const row = await env.DB.prepare("select count(*) as n from licenses").first<{ n: number }>();
    checks.database = row !== null;
  } catch {
    checks.database = false;
  }
  try {
    const row = await env.DB
      .prepare("select count(*) as n from license_deliveries")
      .first<{ n: number }>();
    checks.delivery_ledger = row !== null;
  } catch {
    checks.delivery_ledger = false;
  }
  try {
    // The newest migration, checked by what it adds: a deploy that skipped it
    // would fail every trial delivery and every operator revoke.
    const row = await env.DB.prepare("select count(*) as n from fulfilments").first<{ n: number }>();
    await env.DB.prepare("select hold_reason, revoked_by from licenses limit 0").all();
    await env.DB.prepare("select operation_id from license_deliveries limit 0").all();
    checks.schema_0008 = row !== null;
  } catch {
    checks.schema_0008 = false;
  }
  try {
    // Refunds and disputes remembered per customer, so a licence issued later
    // is held (src/billing/holds.ts). Without it every refund webhook fails.
    const row = await env.DB.prepare("select count(*) as n from customer_billing_flags").first<{ n: number }>();
    checks.schema_0009 = row !== null;
  } catch {
    checks.schema_0009 = false;
  }
  try {
    // Without it a cancellation cannot be remembered and a resend cannot be
    // limited: every sync and every resend request fails.
    await env.DB.prepare("select count(*) as n from ended_subscriptions").first();
    await env.DB.prepare("select count(*) as n from key_resends").first();
    checks.schema_0010 = true;
  } catch {
    checks.schema_0010 = false;
  }
  try {
    checks.signing_key =
      typeof env.ED25519_PRIVATE_KEY === "string" &&
      env.ED25519_PRIVATE_KEY.length > 0 &&
      (await importPrivateKeyPem(env.ED25519_PRIVATE_KEY)) !== null &&
      // A staging Worker holding production's key would mint keys that
      // unlock real installs: refused here and when signing.
      !(env.BEDE_ENVIRONMENT === "staging" && (await isProductionSigningKey(env.ED25519_PRIVATE_KEY)));
  } catch {
    checks.signing_key = false;
  }
  checks.email_key = typeof env.RESEND_API_KEY === "string" && env.RESEND_API_KEY.length > 0;
  checks.email_sender = typeof env.RESEND_FROM_ADDRESS === "string" && /@/.test(env.RESEND_FROM_ADDRESS);

  const openPlans = openCheckoutPlans(env);
  if (openPlans.length > 0 || stripeKeyMode(env.STRIPE_SECRET_KEY) !== "unset") {
    // Presence only. A selling deployment without these takes payments it
    // cannot verify, or strands purchases with nobody told.
    checks.stripe_secret_key = present(env.STRIPE_SECRET_KEY);
    checks.stripe_webhook_secret = present(env.STRIPE_WEBHOOK_SECRET);
    checks.operator_alert_email = alertAddress(env) !== null;
  }

  // Stripe mode must match the deployment, the same way the signing key does:
  // a production Worker with a test key minted real licences for test-card
  // checkouts, and a staging Worker with a live key acts on real money. The
  // webhook refuses an event in the wrong mode too (src/adapters/stripe.ts).
  const keyMode = stripeKeyMode(env.STRIPE_SECRET_KEY);
  const expectedLive = env.BEDE_ENVIRONMENT === "production" || env.BEDE_ENVIRONMENT === "staging"
    ? expectedStripeLivemode(env)
    : null;
  if (expectedLive !== null && keyMode !== "unset") {
    checks.stripe_key_mode_matches = keyMode === (expectedLive ? "live" : "test");
  }
  // On staging the allowlist is the one thing between a public workers.dev
  // page (and its crons) and a stranger's inbox. The mail client also refuses
  // to send from staging without one (src/email/resend.ts).
  if (env.BEDE_ENVIRONMENT === "staging") {
    checks.email_allowlist_restricted = parseAllowlist(env.EMAIL_RECIPIENT_ALLOWLIST) !== null;
  }

  let mismatches: string[] = [];
  if (openPlans.length > 0) {
    if (stripeKeyAllowed(env)) {
      mismatches = await priceMismatches(openPlans, deps.prices ?? ((keys) => livePrices(env, keys)));
      checks.stripe_prices = mismatches.length === 0;
    } else {
      // No usable key: the prices cannot be confirmed, and checkout is shut.
      checks.stripe_prices = false;
      mismatches = openPlans.map((plan) => plan.lookup_key ?? plan.id);
    }
  }

  const portalValue = (env.STRIPE_PORTAL_CONFIGURATION ?? "").trim();
  const portal: HealthReport["info"]["portal_configuration"] =
    portalValue.length === 0 ? "unset" : portalValue.startsWith("bpc_") ? "set" : "invalid";
  if (openPlans.length > 0) {
    // A family who buys must be able to manage it in the portal configured
    // for cancel at period end and no proration refunds.
    checks.portal_configuration = portal === "set";
  }

  let lastStripe: HealthReport["info"]["last_stripe_reconciliation"] = "never";
  try {
    const run = await env.DB
      .prepare("select outcome from reconciliation_runs where scope = 'stripe' order by ran_at desc limit 1")
      .first<{ outcome: string }>();
    if (run && ["ok", "partial", "unavailable", "not_configured", "error"].includes(run.outcome)) {
      lastStripe = run.outcome as HealthReport["info"]["last_stripe_reconciliation"];
    }
  } catch {
    lastStripe = "never";
  }

  const ok = Object.values(checks).every(Boolean);
  const body: HealthReport = {
    ok,
    checks,
    info: {
      stripe_key_mode: stripeKeyMode(env.STRIPE_SECRET_KEY),
      email_allowlist: parseAllowlist(env.EMAIL_RECIPIENT_ALLOWLIST) === null ? "none" : "restricted",
      placeholder_address: hasPlaceholderAddress(env),
      last_stripe_reconciliation: lastStripe,
      stripe_price_mismatches: mismatches,
      portal_configuration: portal,
    },
  };
  return Response.json(body, { status: ok ? 200 : 503, headers: { "cache-control": "no-store" } });
}
