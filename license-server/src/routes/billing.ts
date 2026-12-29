/**
 * A family's own billing routes, beside the three cancellation routes.
 *
 *   POST /v1/billing/portal  {"license_key"}  a Stripe Customer Portal session
 *        for the subscription that key belongs to, where the family can update
 *        a card, see invoices or cancel. A key that matches nothing answers
 *        exactly as the cancellation routes do for a key that matches nothing,
 *        so the route cannot be used to find out which keys exist.
 *   POST /v1/key/resend      {"email"}  email each active licence key on that
 *        address to that address, and only to it, at most once per licence
 *        every KEY_RESEND_COOLDOWN_MINUTES. The answer is the same, and comes
 *        before any lookup, whether or not the address matched anything.
 */

import type { Env } from "../types";
import type { SlidingWindowLimiter } from "../ratelimit";
import { RATE_LIMITS, clientIp, rateLimitedResponse } from "../ratelimit";
import { storefrontUrl } from "../config";
import { LICENSE_FOR_KEY } from "../license/lookup";
import { resendStoredKey } from "../delivery";
import { stripeClient, stripeKeyAllowed } from "../stripe_client";

async function parseJson(req: Request): Promise<Record<string, unknown> | null> {
  try {
    const body = await req.json();
    return typeof body === "object" && body !== null ? (body as Record<string, unknown>) : null;
  } catch {
    return null;
  }
}

function str(body: Record<string, unknown>, key: string): string | null {
  const value = body[key];
  return typeof value === "string" && value.trim().length > 0 ? value.trim() : null;
}

/** The answer for a key that matches no paid subscription: the same body and
 * status as the cancellation routes give for an unknown key. */
function unidentified(): Response {
  return Response.json(
    {
      error: "not_identified",
      alternative_route: "/v1/cancel/request",
      fields: ["account_email", "name", "subscription_reference"],
    },
    { status: 404 },
  );
}

export interface PortalDeps {
  readonly createSession?: (env: Env, customerId: string, returnUrl: string) => Promise<{ url: string | null }>;
}

/** The Customer Portal configuration to open (`bpc_...`), from
 * STRIPE_PORTAL_CONFIGURATION; null uses the account's default portal. */
export function portalConfiguration(env: Pick<Env, "STRIPE_PORTAL_CONFIGURATION">): string | null {
  const value = (env.STRIPE_PORTAL_CONFIGURATION ?? "").trim();
  if (value.length === 0) return null;
  if (!value.startsWith("bpc_")) {
    console.error("STRIPE_PORTAL_CONFIGURATION is not a portal configuration id (it must start with bpc_); the default portal is used");
    return null;
  }
  return value;
}

export async function createPortalSession(env: Env, customerId: string, returnUrl: string): Promise<{ url: string | null }> {
  const configuration = portalConfiguration(env);
  const session = await stripeClient(env).billingPortal.sessions.create({
    customer: customerId,
    return_url: returnUrl,
    ...(configuration === null ? {} : { configuration }),
  });
  return { url: session.url ?? null };
}

export async function handleBillingPortal(
  req: Request,
  env: Env,
  limiter: SlidingWindowLimiter,
  deps: PortalDeps = {},
): Promise<Response> {
  const ip = clientIp(req);
  if (!limiter.check(ip, RATE_LIMITS.cancel)) return rateLimitedResponse(limiter, ip, RATE_LIMITS.cancel);
  const body = await parseJson(req);
  if (body === null) return Response.json({ error: "invalid_request" }, { status: 400 });
  const licenseKey = str(body, "license_key");
  if (licenseKey === null) return unidentified();

  const row = await env.DB
    .prepare(
      `select l.external_customer_id from licenses l
       where l.id = ${LICENSE_FOR_KEY} and payment_provider = 'stripe'
         and external_customer_id is not null and external_customer_id != ''`,
    )
    .bind(licenseKey, licenseKey)
    .first<{ external_customer_id: string }>();
  if (row === null) return unidentified();
  if (!stripeKeyAllowed(env) && deps.createSession === undefined) {
    return Response.json({ error: "provider_unavailable", alternative_route: "/v1/cancel/request" }, { status: 503 });
  }
  try {
    const session = await (deps.createSession ?? createPortalSession)(env, row.external_customer_id, storefrontUrl(env));
    if (!session.url) throw new Error("no portal url");
    return Response.json({ url: session.url });
  } catch (err) {
    console.error(`[license-server] billing portal session failed: ${err instanceof Error ? err.name : "error"}`);
    return Response.json({ error: "provider_unavailable", alternative_route: "/v1/cancel/request" }, { status: 503 });
  }
}

/** One family resend per licence in this window, stored in D1. */
export const KEY_RESEND_COOLDOWN_MINUTES = 15;

/** Claim the licence's resend slot: true when the last family resend was
 * longer ago than the cooldown (or never). One atomic statement, so two
 * requests at once cannot both send. */
async function claimResend(db: D1Database, licenseId: string, nowIso: string): Promise<boolean> {
  const before = new Date(Date.parse(nowIso) - KEY_RESEND_COOLDOWN_MINUTES * 60_000).toISOString();
  const claimed = await db
    .prepare(
      `insert into key_resends (license_id, last_sent_at) values (?, ?)
       on conflict(license_id) do update set last_sent_at = excluded.last_sent_at
       where key_resends.last_sent_at < ?`,
    )
    .bind(licenseId, nowIso, before)
    .run();
  return Number(claimed.meta?.changes ?? 0) > 0;
}

async function resendForAddress(env: Env, email: string): Promise<void> {
  try {
    const rows = await env.DB
      .prepare(
        `select l.id from licenses l join customers c on c.id = l.customer_id
         where lower(c.email) = ? and l.status = 'active' order by l.created_at desc limit 5`,
      )
      .bind(email.toLowerCase())
      .all<{ id: string }>();
    const nowIso = new Date().toISOString();
    for (const row of rows.results ?? []) {
      if (!(await claimResend(env.DB, row.id, nowIso))) continue;
      // Sent to the address on file, never to anything the caller typed.
      await resendStoredKey(env, row.id);
    }
  } catch (err) {
    console.error(`[license-server] key resend failed (${err instanceof Error ? err.name : "error"})`);
  }
}

/** The background-work half of the Workers ExecutionContext. */
export interface BackgroundContext {
  waitUntil(promise: Promise<unknown>): void;
}

export async function handleKeyResend(
  req: Request,
  env: Env,
  limiter: SlidingWindowLimiter,
  ctx?: BackgroundContext,
): Promise<Response> {
  const ip = clientIp(req);
  if (!limiter.check(ip, RATE_LIMITS.cancel)) return rateLimitedResponse(limiter, ip, RATE_LIMITS.cancel);
  const body = await parseJson(req);
  if (body === null) return Response.json({ error: "invalid_request" }, { status: 400 });
  const email = str(body, "email");
  if (email === null) return Response.json({ error: "email_required" }, { status: 400 });

  // The lookup and the email run after the answer, so how long the answer
  // takes says nothing about whether the address matched.
  const work = resendForAddress(env, email);
  if (ctx) ctx.waitUntil(work);
  else await work;
  return Response.json(
    { ok: true, message: "If that address has a licence, its key is on its way to that address." },
    { status: 202 },
  );
}
