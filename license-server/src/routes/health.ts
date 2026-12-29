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
 * amount, currency, cadence, tax behaviour and product tax code match
 * src/pricing.json, an active Stripe Tax setup and a set
 * STRIPE_PRODUCT_TAX_CODE. While any Family checkout is open, the founding
 * price is checked too, whichever plan is open: its own recurring yearly
 * Stripe price at the founding amount (entry 70; no coupon is involved). A trial-only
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

import { trialsOpen } from "../license/issue";
import type { Env } from "../types";
import { importPrivateKeyPem, isProductionSigningKey } from "../license/sign";
import type Stripe from "stripe";
import { foundingPlan, openCheckoutPlans, stripeInterval, unenforcedRestrictions, type Plan } from "../pricing";
import { obligationCounts, productTaxCode, productTaxCodeSetting, type TaxCodeSetting } from "../tax";
import { isReservedRecipient, parseAllowlist } from "../email/resend";
import { alertAddress } from "../alerts";
import { expectedStripeLivemode, isStripeNotFound, stripeClient, stripeKeyAllowed, stripeKeyMode } from "../stripe_client";

export interface HealthReport {
  ok: boolean;
  checks: {
    database: boolean;
    delivery_ledger: boolean;
    schema_0008: boolean;
    schema_0009: boolean;
    /** Migration 0010: ended_subscriptions and key_resends. */
    schema_0010: boolean;
    schema_0011: boolean;
    schema_0012: boolean;
    schema_0014: boolean;
    schema_0015: boolean;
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
    /** While checkout is open, STRIPE_PRODUCT_TAX_CODE is set (txcd_...). */
    product_tax_code?: boolean;
    /** While checkout is open, Stripe Tax's settings are active. */
    stripe_tax_active?: boolean;
    /** While the founding checkout is open, its live Stripe price
     * exists and matches pricing.json: amount, currency, yearly, once a year. */
    founding_price?: boolean;
    /** While checkout is open, no approved offer restriction is unenforced. */
    offer_restrictions_enforced?: boolean;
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
    /** STRIPE_PRODUCT_TAX_CODE, never its value. Unset until the owner records
     * the classification; checkout refuses while it is unset. */
    product_tax_code: TaxCodeSetting;
    /** How many of the 50 states and D.C. have a recorded collection
     * obligation. A sale to an unresolved state blocks when Stripe is not
     * collecting there. */
    tax_obligations: { required: number; none: number; unresolved: number };
    /** Whether the deposit checkout is asked for. It stays closed regardless. */
    trials: "open" | "closed";
    deposit_checkout: "requested" | "off";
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
  /** "exclusive": prices are before tax (entry 69). */
  readonly tax_behavior?: string | null;
  /** The price's product tax code, when the product was expanded. */
  readonly tax_code?: string | null;
  /** The price's product id. */
  readonly product_id?: string | null;
}

export interface HealthDeps {
  readonly prices?: (lookupKeys: string[]) => Promise<LivePrice[]>;
  /** Stripe Tax's account settings status ("active" when tax can be calculated). */
  readonly taxSettingsStatus?: () => Promise<string>;
}

/** A Stripe price as checkout and /v1/health compare it. */
export function livePriceOf(price: Stripe.Price): LivePrice {
  const product = price.product;
  return {
    lookup_key: price.lookup_key ?? "",
    unit_amount: price.unit_amount ?? null,
    currency: price.currency,
    interval: price.recurring?.interval ?? null,
    interval_count: price.recurring?.interval_count ?? null,
    tax_behavior: price.tax_behavior ?? null,
    tax_code: product !== null && typeof product === "object" && "tax_code" in product
      ? (typeof product.tax_code === "string" ? product.tax_code : product.tax_code?.id ?? null)
      : null,
    product_id: typeof product === "string" ? product : product?.id ?? null,
  };
}

async function livePrices(env: Env, lookupKeys: string[]): Promise<LivePrice[]> {
  const list = await stripeClient(env).prices.list({ lookup_keys: lookupKeys, active: true, limit: 100, expand: ["data.product"] });
  return list.data.map(livePriceOf);
}

/** The lookup keys of open plans whose live price is missing, or differs from
 * pricing.json in amount, currency or cadence. A Stripe error counts every
 * plan as unconfirmed. */
export async function priceMismatches(
  plans: readonly Plan[],
  fetch: (lookupKeys: string[]) => Promise<LivePrice[]>,
  expectedTaxCode: string | null = null,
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
        price.interval_count !== 1 ||
        // Stored and shown before tax (entry 69).
        price.tax_behavior !== "exclusive" ||
        (expectedTaxCode !== null && price.tax_code !== expectedTaxCode)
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
    schema_0011: false,
    schema_0012: false,
    schema_0014: false,
    schema_0015: false,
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
    await env.DB.prepare(`select t.household, o.operation, r.due, v.reason, c.starts
      from membership_trials t, membership_orders o, membership_recovery r,
      membership_reviews v, membership_cutover c limit 0`).first();
    checks.schema_0011 = true;
  } catch {
    checks.schema_0011 = false;
  }
  try {
    await env.DB.prepare("select operation from reserved_membership_orders limit 0").first();
    checks.schema_0012 = true;
  } catch {
    checks.schema_0012 = false;
  }
  try {
    await env.DB.prepare("select id from contract_cancellations limit 0").first();
    checks.schema_0014 = true;
  } catch {
    checks.schema_0014 = false;
  }
  try {
    await env.DB.prepare(`select a.household, c.network, c.source, s.digest, f.statement, k.license_key, r.stopped,
      n.alerted_at, e.finished_at, e.reason, u.state from buyer_accounts a, buyer_codes c, buyer_sessions s, buyer_confirmations f,
      license_keys k, membership_renewal r, membership_notices n, membership_endings e, unmatched_refunds u limit 0`).first();
    checks.schema_0015 = true;
  } catch {
    checks.schema_0015 = false;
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
  // Only what is sold has to have a Stripe price: the founding price is not
  // needed while checkout sells the standard plan alone (decision 74).
  const founding = foundingPlan();
  const checkedPlans = openPlans;
  if (openPlans.length > 0) {
    if (stripeKeyAllowed(env)) {
      const fetchPrices = deps.prices ?? ((keys: string[]) => livePrices(env, keys));
      let live: LivePrice[] = [];
      try {
        live = await fetchPrices(checkedPlans.map((p) => p.lookup_key).filter((k): k is string => k !== null));
      } catch {
        live = [];
      }
      mismatches = await priceMismatches(checkedPlans, async () => live, productTaxCode(env));
      checks.stripe_prices = mismatches.length === 0;
      if (checkedPlans.includes(founding)) checks.founding_price = !mismatches.includes(founding.lookup_key ?? founding.id);
      try {
        checks.stripe_tax_active = (await (deps.taxSettingsStatus ?? (async () => (await stripeClient(env).tax.settings.retrieve()).status))()) === "active";
      } catch {
        checks.stripe_tax_active = false;
      }
    } else {
      // No usable key: the prices cannot be confirmed, and checkout is shut.
      checks.stripe_prices = false;
      if (checkedPlans.includes(founding)) checks.founding_price = false;
      checks.stripe_tax_active = false;
      mismatches = checkedPlans.map((plan) => plan.lookup_key ?? plan.id);
    }
    // No tax code, no sale: the classification is the owner's to record.
    checks.product_tax_code = productTaxCodeSetting(env) === "set";
    checks.offer_restrictions_enforced = openPlans.every((plan) => unenforcedRestrictions(plan).length === 0);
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
      product_tax_code: productTaxCodeSetting(env),
      tax_obligations: obligationCounts(env),
      trials: trialsOpen(env) ? "open" : "closed",
      deposit_checkout: (env.FAMILY_DEPOSIT_CHECKOUT ?? "").trim() === "enabled" ? "requested" : "off",
    },
  };
  return Response.json(body, { status: ok ? 200 : 503, headers: { "cache-control": "no-store" } });
}
