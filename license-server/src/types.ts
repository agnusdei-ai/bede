/**
 * Worker environment — the values `wrangler secret put` provisions at deploy
 * time (never in the repo), plus the D1 binding from wrangler.jsonc.
 */
export interface Env {
  readonly STAGING_ADULT_INBOX?: string;
  readonly SANDBOX_SESSIONS?: boolean;
  readonly HOUSEHOLDS?: import("./household").HouseholdIdentity;
  /** D1 binding — the license server's own database (see migrations/). */
  readonly DB: D1Database;

  /** Stripe secret key: live on production, test on staging. Every call goes
   * through src/stripe_client.ts, which refuses a key in the other mode. */
  readonly STRIPE_SECRET_KEY: string;
  /** Signing secret of the /v1/webhooks/stripe endpoint configuration. */
  readonly STRIPE_WEBHOOK_SECRET: string;

  /**
   * The Ed25519 PRIVATE key, PEM-encoded — the signing half of the public key
   * embedded in homeschool-api/core/licensing.py (PUBLIC_KEY_PEM). Custody
   * moving from the operator's laptop to this Worker is the design's
   * deliberate trade (LICENSE_SERVER_DESIGN.md §1/§8).
   */
  readonly ED25519_PRIVATE_KEY: string;

  /** Resend API key — license delivery email (the email_service.py vendor). */
  readonly RESEND_API_KEY: string;
  /** Verified Resend sender, e.g. "Bede <sales@agnusdei.ai>". */
  readonly RESEND_FROM_ADDRESS: string;

  /**
   * This deployment's own public origin, e.g. "https://licensing.agnusdei.ai".
   * NOT a secret — a `vars` entry in wrangler.jsonc. Needed because emails
   * sent from the CRON have no inbound request to read an origin from, and a
   * billing email must point at the real storefront: a dead link at the one
   * moment a family is deciding whether to stay is worse than no link.
   * Optional so an unconfigured deployment still sends — see
   * `storefrontUrl()` for what it falls back to and why.
   */
  readonly PUBLIC_BASE_URL?: string;

  /**
   * The Stripe price lookup keys this deployment opens for checkout, comma
   * separated (for example "bede_family_annual"). NOT a secret: a `vars` entry
   * per environment block in wrangler.jsonc, never the Cloudflare dashboard,
   * which the next deploy overwrites. Each must be a plan in src/pricing.json
   * that allows checkout. Empty or unset means no checkout: the storefront
   * offers only the trial and /checkout answers 503.
   */
  readonly STRIPE_CHECKOUT_LOOKUP_KEYS?: string;

  /**
   * The Stripe Customer Portal configuration (`bpc_...`) that
   * POST /v1/billing/portal opens: cancel at period end, no proration
   * refunds, plan switching off (docs/LICENSE_SERVER_SETUP.md). NOT a secret:
   * a `vars` entry per environment. Empty uses the account's default portal.
   */
  readonly STRIPE_PORTAL_CONFIGURATION?: string;

  /**
   * The Stripe product tax code (txcd_ and eight digits) for the Family
   * Membership. NOT a secret: a `vars` entry. Unset until the owner records
   * the product's classification (docs/LICENSE_SERVER_SETUP.md, "Tax at
   * checkout"); while it is unset checkout refuses and /v1/health fails.
   */
  readonly STRIPE_PRODUCT_TAX_CODE?: string;

  /** Comma-separated state codes where the owner has recorded that Bede must
   * collect tax. A zero there because Stripe is not collecting blocks the sale
   * (registration missing). Not a secret. */
  readonly TAX_COLLECTION_REQUIRED_STATES?: string;

  /** Comma-separated state codes where the owner has recorded that Bede has no
   * collection obligation. Only there may "not collecting" settle a zero. A
   * state in neither list is unresolved, and its sale blocks. Not a secret. */
  readonly TAX_NO_OBLIGATION_STATES?: string;

  /** "enabled" lets a family start a free trial. Anything else refuses new
   * trials; one already issued keeps working. Not a secret. */
  readonly FAMILY_TRIALS?: string;

  /** "enabled" asks for the deposit checkout. It stays closed regardless
   * while DEPOSIT_PURCHASE_OPEN is false (src/pricing.ts). Not a secret. */
  readonly FAMILY_DEPOSIT_CHECKOUT?: string;

  /**
   * Where operator alerts go (src/alerts.ts): an hourly Stripe check that
   * could not run or a subscription that could not be synced, a refund or
   * dispute hold, and a subscription paid for a revoked licence. NOT a secret: a `vars`
   * entry per environment in wrangler.jsonc. Unset means alerts are logged
   * with a clear error and not sent, and /v1/health fails once a Stripe key
   * is configured.
   */
  readonly OPERATOR_ALERT_EMAIL?: string;

  /**
   * Comma-separated exact addresses this deployment may email. Empty or
   * unset means no restriction (production). A staging Worker sets it to the
   * owner's address so a public test page and its crons can never write to a
   * stranger from the production sending domain. Enforced in the one place
   * every email passes (src/email/resend.ts). Not a secret.
   */
  readonly EMAIL_RECIPIENT_ALLOWLIST?: string;

  /**
   * "enabled" turns on POST /operator/test-clock-checkout, the staging-only
   * route that starts a checkout for a Stripe test-clock customer. Set only in
   * wrangler.jsonc's staging block; the route also refuses a live Stripe key.
   */
  readonly STRIPE_TEST_CLOCK_CHECKOUT?: string;

  /**
   * "staging" on the staging Worker (wrangler.jsonc's env.staging vars),
   * unset in production. On staging, signing refuses production's private key
   * (src/license/sign.ts) and the daily cron purges data older than
   * STAGING_RETENTION_DAYS (src/staging_purge.ts). Not a secret.
   */
  readonly BEDE_ENVIRONMENT?: string;

  /** Bearer token for the operator API. Optional at runtime: when the
   * secret has not been put, the whole operator API answers 503 — disabled,
   * never open. */
  readonly OPERATOR_TOKEN?: string;
  /** Cloudflare's Rate Limiting binding (wrangler.jsonc "ratelimits"): a
   * per-address limit on the routes that send email, shared by every isolate
   * in a Cloudflare location (counted per location, approximately). Optional:
   * without it, only the per-isolate window applies. */
  readonly EMAIL_SEND_LIMITER?: { limit(options: { key: string }): Promise<{ success: boolean }> };
}
