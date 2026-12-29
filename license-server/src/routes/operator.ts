/**
 * The operator API — the seller's support surface (design Phase 4,
 * launch-scoped): token-authenticated, minimal, no dashboard to build.
 *
 *   GET  /operator/licenses?limit&offset   list (newest first, capped)
 *   POST /operator/licenses/:id/revoke     manual revoke (comp/rare cases)
 *   POST /operator/licenses/:id/resend     re-deliver the key email
 *   POST /operator/comp                    {"email"} — mint + email a
 *                                          complimentary annual license
 *   GET  /operator/licenses?hold=1         only licences on a refund/dispute hold
 *   POST /operator/licenses/:id/reinstate  lift an administrative revocation
 *                                          (the only way out of one)
 *   POST /operator/licenses/:id/release-hold  clear a refund or dispute hold
 *   GET  /operator/operations/:id          the ledger rows of one operation
 *                                          (what an alert's operation id names)
 *   POST /operator/subscriptions/:id/sync  set the licence from the Stripe
 *                                          subscription's current state; safe
 *                                          to repeat
 *   POST /operator/test-clock-checkout     {"customer_id"} — staging only:
 *                                          a Checkout Session on a Stripe
 *                                          test-clock customer
 *
 * Auth: `Authorization: Bearer <OPERATOR_TOKEN>` on every route. The check
 * hashes both sides (SHA-256) before comparing — never `===` on secrets —
 * and an unset OPERATOR_TOKEN answers 503 operator_disabled: the API is
 * honest about being unconfigured rather than pretending the token was
 * wrong. The token itself is a `wrangler secret put` value; nothing here
 * reads a repo-sourced secret, ever.
 */

import type { Env } from "../types";
import type { SlidingWindowLimiter } from "../ratelimit";
import { RATE_LIMITS, clientIp, rateLimitedResponse } from "../ratelimit";
import { storefrontUrl } from "../config";
import { ANNUAL_TERM_DAYS, annualFamilyEntitlement } from "../license/entitlements";
import { PLAN_METADATA_KEY, type Plan } from "../pricing";
import { familyCheckoutPlan, priceForPlan } from "./storefront";
import { productTaxCode } from "../tax";
import { syncSubscription, type SyncResult } from "../sync";
import { maskEmail, record as recordBillingEvent } from "../audit/billing_events";
import { OVERRIDABLE_REVOCATIONS_SQL, mintPaidLicenseKey, upsertCustomer } from "../license/issue";
import { licenseDeliveryEmail } from "../email/resend";
import { deliverWithLedger, resendStoredKey } from "../delivery";
import { trialExpiresDate, plausibleEmail } from "./trial";
import { StripeKeyModeError, StripeUnconfiguredError, stripeClient } from "../stripe_client";
import { isStaging } from "../staging_purge";

/** The operator list row — what a support query needs at a glance. */
export interface OperatorLicenseRow {
  id: string;
  email: string;
  tier: string;
  status: string;
  seats: number;
  max_activations: number;
  activations_used: number;
  /** 'pending' | 'sent' | 'failed', or null for a license that predates the ledger. */
  delivery_status: string | null;
  valid_until: string | null;
  created_at: string;
  /** Why it was revoked; null when active or revoked before this was kept. */
  revoked_by: string | null;
  /** 'refund' | 'dispute' while on hold, else null. */
  hold_reason: string | null;
  hold_since: string | null;
}

/** The Stripe calls the test-clock route makes, injectable so tests never
 * touch the network. */
export interface OperatorStripeDeps {
  /** Test seam for POST /operator/subscriptions/:id/sync. */
  sync?: (env: Env, subscriptionId: string) => Promise<SyncResult>;
  retrieveCustomer(customerId: string): Promise<{
    livemode: boolean;
    testClock: string | null;
    email: string | null;
    deleted: boolean;
  } | null>;
  createCheckoutSession(input: {
    customer: string;
    plan: Plan;
    successUrl: string;
    cancelUrl: string;
  }): Promise<{ url: string | null }>;
}

export function stripeOperatorDeps(env: Env): OperatorStripeDeps {
  return {
    async retrieveCustomer(customerId) {
      const customer = await stripeClient(env).customers.retrieve(customerId).catch(() => null);
      if (customer === null) return null;
      if ("deleted" in customer && customer.deleted) {
        return { livemode: false, testClock: null, email: null, deleted: true };
      }
      const c = customer as { livemode: boolean; test_clock?: string | { id: string } | null; email?: string | null };
      const clock = c.test_clock;
      return {
        livemode: c.livemode,
        testClock: typeof clock === "string" ? clock : clock?.id ?? null,
        email: c.email ?? null,
        deleted: false,
      };
    },
    async createCheckoutSession({ customer, plan, successUrl, cancelUrl }) {
      // The same price and tax code rules as the storefront (no coupon:
      // entry 70). This
      // route still makes no tax decision of its own before payment (the
      // test-clock customer's address is collected by Checkout), so it is
      // evidence for renewal and dunning mechanics only, never for the
      // purchase flow (docs/LICENSE_SERVER_SETUP.md, section 3a).
      if (productTaxCode(env) === null) return { url: null };
      const price = await priceForPlan(env, plan);
      if (price === null) return { url: null };
      const session = await stripeClient(env).checkout.sessions.create({
        mode: "subscription",
        customer,
        customer_update: { address: "auto" },
        billing_address_collection: "required",
        automatic_tax: { enabled: true },
        line_items: [{ price: price.id, quantity: 1 }],
        // The licence is issued from this tag, exactly as for the
        // storefront's checkout.
        subscription_data: { metadata: { [PLAN_METADATA_KEY]: plan.id, origin: "test_clock" } },
        metadata: { [PLAN_METADATA_KEY]: plan.id, origin: "test_clock" },
        success_url: successUrl,
        cancel_url: cancelUrl,
      });
      return { url: session.url ?? null };
    },
  };
}

const OPERATOR_PLAN_NAME = "Annual Family Membership"; // the published name, verbatim

/** Constant-time token compare: hash both sides, compare digests. */
async function tokenMatches(provided: string | null, expected: string): Promise<boolean> {
  if (provided === null || provided.length === 0 || expected.length === 0) return false;
  const encoder = new TextEncoder();
  const [givenDigest, wantDigest] = await Promise.all([
    crypto.subtle.digest("SHA-256", encoder.encode(provided)),
    crypto.subtle.digest("SHA-256", encoder.encode(expected)),
  ]);
  const given = new Uint8Array(givenDigest);
  const want = new Uint8Array(wantDigest);
  let diff = 0;
  for (let i = 0; i < want.length; i++) {
    diff |= given[i]! ^ want[i]!;
  }
  return diff === 0;
}

function bearerToken(req: Request): string | null {
  const header = req.headers.get("authorization");
  if (header === null) return null;
  const match = /^Bearer\s+(.+)$/i.exec(header.trim());
  return match?.[1]?.trim() ?? null;
}

export function unauthorized(): Response {
  return Response.json({ error: "unauthorized" }, { status: 401 });
}

/** Entry: auth first (constant-time), then dispatch. The limiter guards
 * brute force on the token itself — the operator API is not a public
 * surface, but it is internet-facing, so it gets a bucket too. */
export async function handleOperator(
  req: Request,
  env: Env,
  limiter: SlidingWindowLimiter,
  deps?: OperatorStripeDeps,
): Promise<Response> {
  const ip = clientIp(req);
  if (!limiter.check(ip, RATE_LIMITS.operator)) {
    return rateLimitedResponse(limiter, ip, RATE_LIMITS.operator);
  }

  if (env.OPERATOR_TOKEN === undefined || env.OPERATOR_TOKEN.length === 0) {
    // Unconfigured secret: the API is DISABLED, never open.
    return Response.json({ error: "operator_disabled" }, { status: 503 });
  }
  if (!(await tokenMatches(bearerToken(req), env.OPERATOR_TOKEN))) {
    return unauthorized();
  }

  const url = new URL(req.url);
  const path = url.pathname;

  if (req.method === "GET" && path === "/operator/licenses") {
    return listLicenses(env, url);
  }
  if (req.method === "GET" && path === "/operator/deliveries") {
    return listDeliveries(env, url);
  }
  if (req.method === "GET" && path === "/operator/cancellations") {
    const requests = await env.DB.prepare(`select id, received_at, account_email, name, license_id, status, provider_detail
      from cancellation_requests order by status='received' desc, received_at desc limit 200`).all();
    const contracts = await env.DB.prepare(`select id, license_id, state, amount, currency, signed_name, signed_at,
      feedback, refund_id, renewal_stopped_at, refunded_at, email_sent_at
      from contract_cancellations order by signed_at desc limit 200`).all();
    return Response.json({ requests: requests.results, contracts: contracts.results });
  }
  if (req.method === "POST" && path === "/operator/comp") {
    return compLicense(req, env);
  }
  const opMatch = /^\/operator\/operations\/(op_[A-Za-z0-9-]+)$/.exec(path);
  if (req.method === "GET" && opMatch) {
    return listOperation(env, opMatch[1]!);
  }
  // Record evidence against one failed invoice only. A fresh provider
  // read at the next sync must still confirm nonpayment before release.
  const review = /^\/operator\/subscriptions\/([^/]+)\/recovery$/.exec(path);
  if (req.method === "POST" && review) {
    const input = await req.json().catch(() => null) as { invoice?: string; noticeSent?: number; faultClear?: boolean } | null;
    const now = Math.floor(Date.now() / 1000);
    if (!input || typeof input.invoice !== "string" || typeof input.faultClear !== "boolean" ||
        typeof input.noticeSent !== "number" || !Number.isSafeInteger(input.noticeSent) || input.noticeSent > now)
      return Response.json({ error: "invalid_evidence" }, { status: 400 });
    const subscriptionId = review[1]!;
    const changed = await env.DB.prepare(`update membership_recovery set notice_sent=?, fault_clear=?
      where subscription=? and invoice=? and due<=? and founding=1 and released=0
        and (notice_sent is not ? or fault_clear<>?) returning due`)
      .bind(input.noticeSent, Number(input.faultClear), subscriptionId, input.invoice, input.noticeSent,
        input.noticeSent, Number(input.faultClear)).first();
    if (!changed) return Response.json({ error: "no_matching_recovery" }, { status: 409 });
    await recordBillingEvent(env.DB, { action: "renewal_reviewed", actorKind: "operator", subscriptionId,
      outcome: "confirmed", providerDetail: input.faultClear ? "notice confirmed, fault cleared" : "notice confirmed, fault unresolved" });
    return Response.json({ recorded: true });
  }
  const syncMatch = /^\/operator\/subscriptions\/([^/]+)\/sync$/.exec(path);
  if (req.method === "POST" && syncMatch) {
    return resyncSubscription(env, decodeURIComponent(syncMatch[1]!), deps?.sync);
  }
  if (req.method === "POST" && path === "/operator/test-clock-checkout") {
    return testClockCheckout(req, env, url, deps);
  }
  const reinstateMatch = /^\/operator\/licenses\/([^/]+)\/reinstate$/.exec(path);
  if (req.method === "POST" && reinstateMatch) {
    return reinstateLicense(env, decodeURIComponent(reinstateMatch[1]!));
  }
  const releaseMatch = /^\/operator\/licenses\/([^/]+)\/release-hold$/.exec(path);
  if (req.method === "POST" && releaseMatch) {
    return releaseHold(env, decodeURIComponent(releaseMatch[1]!));
  }

  const revokeMatch = /^\/operator\/licenses\/([^/]+)\/revoke$/.exec(path);
  if (req.method === "POST" && revokeMatch) {
    return revokeLicense(env, decodeURIComponent(revokeMatch[1]!));
  }
  const resendMatch = /^\/operator\/licenses\/([^/]+)\/resend$/.exec(path);
  if (req.method === "POST" && resendMatch) {
    return resendLicense(env, decodeURIComponent(resendMatch[1]!));
  }

  return Response.json({ error: "not found" }, { status: 404 });
}

async function listLicenses(env: Env, url: URL): Promise<Response> {
  const limit = Math.min(Math.max(Number(url.searchParams.get("limit") ?? 50) || 50, 1), 200);
  const offset = Math.max(Number(url.searchParams.get("offset") ?? 0) || 0, 0);
  const holdOnly = url.searchParams.get("hold") === "1" ? 1 : 0;
  const result = await env.DB
    .prepare(
      `select l.id, c.email, l.tier, l.status, l.seats, l.max_activations,
              l.valid_until, l.created_at, l.revoked_by, l.hold_reason, l.hold_since,
              (select count(*) from activations a where a.license_id = l.id) as activations_used,
              (select d.status from license_deliveries d where d.license_id = l.id) as delivery_status
       from licenses l join customers c on c.id = l.customer_id
       where (? = 0 or l.hold_reason is not null)
       order by l.created_at desc limit ? offset ?`,
    )
    .bind(holdOnly, limit, offset)
    .all<OperatorLicenseRow>();
  return Response.json({ licenses: result.results ?? [], limit, offset });
}

/** Keys that have not reached the customer. Default is everything not yet
 * sent; `?status=failed` narrows it. The emails are masked: this is a work
 * queue, not a customer export. */
async function listDeliveries(env: Env, url: URL): Promise<Response> {
  const wanted = url.searchParams.get("status");
  const status =
    wanted === "failed" || wanted === "pending" || wanted === "sent" || wanted === "refused" ? wanted : null;
  const result = await env.DB
    .prepare(
      `select d.license_id, c.email, l.tier, d.status, d.attempts, d.last_attempt_at,
              d.next_attempt_at, d.sent_at, d.provider_message_id, d.last_error
       from license_deliveries d
         join licenses l on l.id = d.license_id
         join customers c on c.id = l.customer_id
       where (? is null and d.status <> 'sent') or d.status = ?
       order by d.last_attempt_at desc limit 200`,
    )
    .bind(status, status)
    .all<Record<string, unknown> & { email: string }>();
  const deliveries = (result.results ?? []).map((row) => ({ ...row, email: maskEmail(row.email) }));
  return Response.json({ deliveries });
}

async function revokeLicense(env: Env, licenseId: string): Promise<Response> {
  const row = await env.DB
    .prepare("select id, status, revoked_by from licenses where id = ?")
    .bind(licenseId)
    .first<{ id: string; status: string; revoked_by: string | null }>();
  if (!row) {
    return Response.json({ error: "not_found" }, { status: 404 });
  }
  // 'operator' is an administrative revocation: a later paid renewal keeps it
  // revoked, and only POST .../reinstate lifts it. A row already revoked for a
  // failed payment is re-labelled too: left as 'provider_dunning', the family
  // paying the open invoice would reactivate it with no operator action.
  const result = await env.DB
    .prepare(
      `update licenses set status = 'revoked', revoked_by = 'operator'
       where id = ? and (status != 'revoked' or revoked_by in (${OVERRIDABLE_REVOCATIONS_SQL}))`,
    )
    .bind(licenseId)
    .run();
  if ((result.meta?.changes ?? 0) === 1) {
    // Only a real change is recorded. A re-revoke changes nothing, and a
    // ledger row for a no-op would read to an auditor as a second revocation
    // that never happened.
    await recordBillingEvent(env.DB, {
      action: "license_revoked",
      // The authority here is an operator token, not a customer. That
      // distinction is the whole reason the column exists.
      actorKind: "operator",
      licenseId,
      outcome: "confirmed",
      providerDetail:
        row.status === "revoked"
          ? `operator API revoke (replaced ${row.revoked_by ?? "unknown"})`
          : "operator API revoke",
    });
  }
  // Idempotent on re-revoke — the end state, not the transition, is the answer.
  return Response.json({ id: licenseId, status: "revoked" });
}

/** Re-deliver the stored key for the row's tier — the rescue path for
 * "the email never arrived" and for comps minted before an email failure. */
async function resendLicense(env: Env, licenseId: string): Promise<Response> {
  const outcome = await resendStoredKey(env, licenseId);
  if (outcome === null) return Response.json({ error: "not_found" }, { status: 404 });
  if (outcome.status !== "sent") {
    return Response.json({ error: "email_failed", delivery: outcome.status }, { status: 502 });
  }
  return Response.json({ id: licenseId, resent: true });
}

async function compLicense(req: Request, env: Env): Promise<Response> {
  let parsed: unknown;
  try {
    parsed = await req.json();
  } catch {
    return Response.json({ error: "invalid_request" }, { status: 400 });
  }
  const emailRaw =
    parsed !== null && typeof parsed === "object" && !Array.isArray(parsed)
      ? (parsed as Record<string, unknown>)["email"]
      : undefined;
  if (typeof emailRaw !== "string") {
    return Response.json({ error: "invalid_request" }, { status: 400 });
  }
  const email = emailRaw.trim().toLowerCase();
  if (!plausibleEmail(email)) {
    return Response.json({ error: "invalid_request" }, { status: 400 });
  }

  // A family already paying for Bede does not also get a free licence.
  const paid = await env.DB
    .prepare(
      `select 1 as n from licenses l join customers c on c.id = l.customer_id
       where c.email = ? and l.payment_provider = 'stripe' and l.status = 'active' limit 1`,
    )
    .bind(email)
    .first<{ n: number }>();
  if (paid) return Response.json({ error: "has_paid_subscription" }, { status: 409 });

  // The entitlement shape (tier, seats) of the annual Family plan.
  const entitlement = annualFamilyEntitlement();

  const licenseId = crypto.randomUUID();
  const nowIso = new Date().toISOString();
  const licenseKey = await mintPaidLicenseKey({
    privateKeyPem: env.ED25519_PRIVATE_KEY,
    licenseId,
    customerEmail: email,
    entitlement,
    environment: env.BEDE_ENVIRONMENT,
  });
  const validUntil = new Date(Date.now() + ANNUAL_TERM_DAYS * 86_400_000).toISOString();
  const customerId = await upsertCustomer(env.DB, email, nowIso);
  await env.DB
    .prepare(
      `insert into licenses (id, customer_id, tier, seats, max_activations, status,
         valid_until, payment_provider, external_customer_id, external_subscription_id,
         license_key, created_at)
       values (?, ?, ?, ?, ?, 'active', ?, 'none', NULL, NULL, ?, ?)`,
    )
    .bind(licenseId, customerId, entitlement.tier, entitlement.seats, entitlement.maxActivations, validUntil, licenseKey, nowIso)
    .run();

  // Recorded BEFORE the email: the entitlement exists either way, and a comp
  // whose delivery failed is still a licence that was issued. Recording after
  // the send would lose exactly the rows an auditor would ask about.
  await recordBillingEvent(env.DB, {
    action: "license_issued",
    actorKind: "operator",
    actorDetail: maskEmail(email),
    licenseId,
    outcome: "confirmed",
    providerDetail: "complimentary licence, operator API",
  });

  const template = licenseDeliveryEmail({ planName: OPERATOR_PLAN_NAME, licenseKey });
  const outcome = await deliverWithLedger(env, {
    licenseId,
    planName: OPERATOR_PLAN_NAME,
    to: email,
    subject: template.subject,
    html: template.html,
  });
  if (outcome.status !== "sent") {
    // The row exists and the ledger retries it; surface the id.
    return Response.json({ id: licenseId, error: "email_failed" }, { status: 502 });
  }
  return Response.json({ id: licenseId, email, valid_until: validUntil, status: "issued" });
}

/** Lift an administrative revocation. The only way out of one: a paid
 * renewal no longer reactivates a licence an operator, a refund or a dispute
 * revoked. */
async function reinstateLicense(env: Env, licenseId: string): Promise<Response> {
  const row = await env.DB
    .prepare("select id, status, revoked_by from licenses where id = ?")
    .bind(licenseId)
    .first<{ id: string; status: string; revoked_by: string | null }>();
  if (!row) return Response.json({ error: "not_found" }, { status: 404 });
  if (row.status !== "revoked") return Response.json({ error: "not_revoked" }, { status: 409 });
  await env.DB
    .prepare("update licenses set status = 'active', revoked_by = null where id = ? and status = 'revoked'")
    .bind(licenseId)
    .run();
  await recordBillingEvent(env.DB, {
    action: "license_reinstated",
    actorKind: "operator",
    licenseId,
    outcome: "confirmed",
    providerDetail: `operator API reinstate (was revoked by ${row.revoked_by ?? "unknown"})`,
  });
  return Response.json({ id: licenseId, status: "active" });
}

/** Clear a refund or dispute hold. The licence's status is not changed. */
async function releaseHold(env: Env, licenseId: string): Promise<Response> {
  const row = await env.DB
    .prepare("select id, hold_reason, hold_operation_id from licenses where id = ?")
    .bind(licenseId)
    .first<{ id: string; hold_reason: string | null; hold_operation_id: string | null }>();
  if (!row) return Response.json({ error: "not_found" }, { status: 404 });
  if (row.hold_reason === null) return Response.json({ error: "not_on_hold" }, { status: 409 });
  await env.DB
    .prepare("update licenses set hold_reason = null, hold_since = null, hold_operation_id = null where id = ?")
    .bind(licenseId)
    .run();
  await recordBillingEvent(env.DB, {
    action: "license_hold_released",
    actorKind: "operator",
    licenseId,
    outcome: "confirmed",
    providerDetail: `operator API release of a ${row.hold_reason} hold`,
    operationId: row.hold_operation_id,
  });
  return Response.json({ id: licenseId, hold_reason: null });
}

/** The ledger rows an operation wrote: what an alert's operation id names. */
async function listOperation(env: Env, operationId: string): Promise<Response> {
  const result = await env.DB
    .prepare(
      `select occurred_at, action, actor_kind, actor_detail, license_id, subscription_id, outcome, provider_detail
       from billing_events where operation_id = ? order by occurred_at limit 100`,
    )
    .bind(operationId)
    .all<Record<string, unknown>>();
  return Response.json({ operation_id: operationId, events: result.results ?? [] });
}

/** Set a licence from its Stripe subscription's current state. The same
 * step webhooks and the hourly reconciliation take, so repeating it changes
 * nothing once the licence matches. */
async function resyncSubscription(
  env: Env,
  subscriptionId: string,
  sync?: (env: Env, subscriptionId: string) => Promise<SyncResult>,
): Promise<Response> {
  if (!/^sub_[A-Za-z0-9]+$/.test(subscriptionId)) {
    return Response.json({ error: "invalid_subscription_id" }, { status: 400 });
  }
  try {
    const result = await (sync ?? ((e, id) => syncSubscription(e, id, { actor: "operator" })))(env, subscriptionId);
    if (result.outcome === "not_found") return Response.json({ error: "subscription_not_found" }, { status: 404 });
    return Response.json({
      subscription_id: subscriptionId,
      outcome: result.outcome,
      license_id: result.licenseId ?? null,
      operation_id: result.operationId,
    });
  } catch (err) {
    if (err instanceof StripeUnconfiguredError) return Response.json({ error: "stripe_unconfigured" }, { status: 503 });
    if (err instanceof StripeKeyModeError) return Response.json({ error: "stripe_mode_mismatch" }, { status: 503 });
    console.error(`[license-server] operator sync of ${subscriptionId} failed: ${err instanceof Error ? err.name : "error"}`);
    return Response.json({ error: "sync_failed" }, { status: 502 });
  }
}

/**
 * Staging only: start a checkout for a customer created on a Stripe test
 * clock, so a renewal and a declined renewal can be exercised by advancing
 * the clock. The storefront's checkout cannot do this, because a test clock
 * attaches only to a customer created on it and that checkout passes no
 * customer.
 *
 * Guarded four ways, in order: the STRIPE_TEST_CLOCK_CHECKOUT flag (set only
 * in wrangler.jsonc's staging block) AND BEDE_ENVIRONMENT = staging (so a
 * secret of that name put on production enables nothing; without both the
 * route answers 404 as if absent), a test-mode Stripe key (a live key is refused before any Stripe
 * call), and a customer that is in test mode and on a test clock.
 */
async function testClockCheckout(
  req: Request,
  env: Env,
  url: URL,
  deps: OperatorStripeDeps | undefined,
): Promise<Response> {
  if (env.STRIPE_TEST_CLOCK_CHECKOUT !== "enabled" || !isStaging(env)) {
    return Response.json({ error: "not found" }, { status: 404 });
  }
  const key = (env.STRIPE_SECRET_KEY ?? "").trim();
  if (!key.startsWith("sk_test_") && !key.startsWith("rk_test_")) {
    return Response.json({ error: "live_key_refused" }, { status: 403 });
  }
  // Whichever single Family plan staging opened; the code picks none.
  const plan = familyCheckoutPlan(env);
  if (plan === null) return Response.json({ error: "checkout_not_configured" }, { status: 503 });
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return Response.json({ error: "invalid_request" }, { status: 400 });
  }
  const customerId =
    body !== null && typeof body === "object" ? (body as Record<string, unknown>)["customer_id"] : undefined;
  if (typeof customerId !== "string" || !/^cus_[A-Za-z0-9]+$/.test(customerId)) {
    return Response.json({ error: "invalid_request" }, { status: 400 });
  }
  const stripe = deps ?? stripeOperatorDeps(env);
  const customer = await stripe.retrieveCustomer(customerId);
  if (customer === null || customer.deleted) return Response.json({ error: "customer_not_found" }, { status: 422 });
  if (customer.livemode) return Response.json({ error: "customer_not_test_mode" }, { status: 422 });
  if (customer.testClock === null) return Response.json({ error: "customer_not_on_test_clock" }, { status: 422 });
  if (!customer.email) return Response.json({ error: "customer_has_no_email" }, { status: 422 });
  const origin = url.origin;
  try {
    const session = await stripe.createCheckoutSession({
      customer: customerId,
      plan,
      successUrl: `${origin}/?welcome=1`,
      cancelUrl: `${origin}/`,
    });
    if (!session.url) return Response.json({ error: "checkout_session_failed" }, { status: 502 });
    return Response.json({ url: session.url });
  } catch (err) {
    console.error(`[license-server] test-clock checkout failed: ${err instanceof Error ? err.name : "error"}`);
    return Response.json({ error: "checkout_session_failed" }, { status: 502 });
  }
}
