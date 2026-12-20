/**
 * A family's own billing routes, beside the three cancellation routes.
 *
 *   POST /v1/billing/portal  {"license_key"}  a Stripe Customer Portal session
 *        for the subscription that key belongs to, where the family can update
 *        a card, see invoices or cancel. A key that matches nothing answers
 *        exactly as the cancellation routes do for a key that matches nothing,
 *        so the route cannot be used to find out which keys exist.
 *   POST /v1/key/resend      {"email"}  email each active licence key on that
 *        address to that address, and only to it. The answer is the same
 *        whether or not the address matched anything.
 */

import type { Env } from "../types";
import type { SlidingWindowLimiter } from "../ratelimit";
import { RATE_LIMITS, clientIp, rateLimitedResponse } from "../ratelimit";
import { storefrontUrl } from "../config";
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

async function createPortalSession(env: Env, customerId: string, returnUrl: string): Promise<{ url: string | null }> {
  const session = await stripeClient(env).billingPortal.sessions.create({ customer: customerId, return_url: returnUrl });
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
      `select external_customer_id from licenses
       where license_key = ? and payment_provider = 'stripe'
         and external_customer_id is not null and external_customer_id != ''`,
    )
    .bind(licenseKey)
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

export async function handleKeyResend(req: Request, env: Env, limiter: SlidingWindowLimiter): Promise<Response> {
  const ip = clientIp(req);
  if (!limiter.check(ip, RATE_LIMITS.cancel)) return rateLimitedResponse(limiter, ip, RATE_LIMITS.cancel);
  const body = await parseJson(req);
  if (body === null) return Response.json({ error: "invalid_request" }, { status: 400 });
  const email = str(body, "email");
  if (email === null) return Response.json({ error: "email_required" }, { status: 400 });

  const rows = await env.DB
    .prepare(
      `select l.id from licenses l join customers c on c.id = l.customer_id
       where lower(c.email) = ? and l.status = 'active' order by l.created_at desc limit 5`,
    )
    .bind(email.toLowerCase())
    .all<{ id: string }>();
  for (const row of rows.results ?? []) {
    // Sent to the address on file, never to anything the caller typed.
    await resendStoredKey(env, row.id);
  }
  return Response.json(
    { ok: true, message: "If that address has a licence, its key is on its way to that address." },
    { status: 202 },
  );
}
