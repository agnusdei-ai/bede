// A separate staging entry point. Never imported by the production Worker.
// A short-lived invitation simulates an already verified fictional owner.
// No trial eligibility, purchase authority, or real identity verification.
import worker from "./index";
import { createResendClient, isReservedRecipient, membershipSignInCode, recipientAllowed } from "./email/resend";
import { stripeKeyMode } from "./stripe_client";
import { serve } from "./http_guards";
import { licensingLayout, pageHeaders } from "./routes/storefront";
import { clientIp, globalLimiter, rateLimitedResponse } from "./ratelimit";
import type { Env } from "./types";
import type { HouseholdIdentity } from "./household";

const policy = { bucket: "sandbox-access", limit: 10 };
const privateHeaders = { "cache-control": "private, no-store" };
const SIGN_IN_CODE_TTL_SECONDS = 600;
const validReference = (ref: string | null): ref is string => !!ref && /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(ref);
const randomCredential = () => Array.from(crypto.getRandomValues(new Uint8Array(32)), b => b.toString(16).padStart(2, "0")).join("");

function signInPage(ref: string | null, requested = false) {
  const request = validReference(ref) ? `<form method="post" action="/membership/request-code">
    <input type="hidden" name="ref" value="${ref}"><button type="submit">Email me a sign-in code</button></form>` : "";
  const notice = requested ? "<p>If we can confirm your membership, we'll email you a sign-in code. Check your email. The code expires in 10 minutes.</p>" : "";
  const body = `<h1>Sign in to manage your membership</h1><p>This is a test membership. Open the Manage membership link in your confirmation email to request a code.</p>${notice}${request}
    <form method="post" action="/membership/sign-in"><label for="invite">One-time sign-in code</label>
    <input id="invite" type="password" name="invite" autocomplete="one-time-code" required maxlength="64">
    <button type="submit">Sign in</button></form>`;
  return new Response(licensingLayout({ title: "Sandbox | Bede", path: "none", body }),
    { status: requested ? 202 : 200, headers: { ...pageHeaders(), ...privateHeaders } });
}

/** A receipt reference cannot authorize billing. In staging, send a code only
 * for an already-paid test order and only to the configured adult inbox.
 * Production needs its own verified household identity service. */
async function requestSignInCode(req: Request, env: Env, ref: string | null) {
  const answer = () => signInPage(ref, true);
  if (!validReference(ref)) return answer();
  if (env.EMAIL_SEND_LIMITER && !(await env.EMAIL_SEND_LIMITER.limit({ key: `membership-code:${clientIp(req)}` })).success)
    return new Response(null, { status: 429, headers: { ...privateHeaders, "retry-after": "60" } });
  if (!env.RESEND_API_KEY) return answer();
  const row = await env.DB.prepare(`select o.household,c.email from licenses l
    join membership_orders o on o.subscription=l.external_subscription_id and o.customer=l.external_customer_id
    join customers c on c.id=l.customer_id
    where l.id=? and l.payment_provider='stripe' and l.tier='core' and l.status='active'
    and o.plan='family_annual' and not exists (select 1 from ended_subscriptions e
      where e.payment_provider='stripe' and e.external_subscription_id=o.subscription)`)
    .bind(ref).first<{ household: string; email: string }>();
  if (!row || !recipientAllowed(env, row.email)) return answer();
  const code = randomCredential(), hash = await digest(code);
  // Keep one outstanding code or session per household, even on concurrent requests.
  const saved = await env.DB.prepare(`insert into sandbox_access(digest,kind,household,install_id,expires)
    select ?, 'invite', ?, null, unixepoch()+? where not exists (select 1 from sandbox_access
      where household=? and kind in ('invite','session') and expires>unixepoch())`)
    .bind(hash, row.household, SIGN_IN_CODE_TTL_SECONDS, row.household).run();
  if (saved.meta.changes !== 1) return answer();
  try {
    const message = membershipSignInCode(code);
    await createResendClient(env).send({ to: row.email, ...message });
  } catch {
    console.warn("[license-server] staging membership sign-in code delivery failed");
    // Let the caller try again without revealing whether the account exists.
    await env.DB.prepare("delete from sandbox_access where digest=? and kind='invite'").bind(hash).run();
  }
  return answer();
}

async function digest(token: string) {
  const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(token));
  return Array.from(new Uint8Array(bytes), b => b.toString(16).padStart(2, "0")).join("");
}

function identity(db: D1Database): HouseholdIdentity {
  async function get(token: string, kind: "session" | "host") {
    if (!/^[a-f0-9]{64}$/.test(token)) return null;
    return db.prepare("select household, install_id from sandbox_access where digest=? and kind=? and expires>unixepoch()")
      .bind(await digest(token), kind).first<{ household: string; install_id: string }>();
  }
  return {
    resolve: async () => null,
    async billingOwner(cookie) {
      const row = await get(cookie, "session");
      return row ? { household: row.household, role: "household_owner", adultVerified: true } : null;
    },
    async authorizedHost(token) {
      const row = await get(token, "host");
      return row ? { household: row.household, installId: row.install_id, authorized: true } : null;
    },
  };
}

async function signIn(req: Request, env: Env) {
  const url = new URL(req.url);
  const out = url.pathname === "/membership/sign-out";
  if (req.method === "GET" && url.pathname === "/membership/sign-in") return signInPage(url.searchParams.get("ref"));
  if (req.method !== "POST" || (req.headers.get("origin") !== url.origin &&
      !(req.headers.get("origin") === "null" && req.headers.get("sec-fetch-site") === "same-origin")))
    return new Response(null, { status: 403 });
  if (!globalLimiter.check(clientIp(req), policy)) return rateLimitedResponse(globalLimiter, clientIp(req), policy);
  const cookie = (token: string, age: number) => new Response(null, {
    status: 303, headers: { ...privateHeaders, location: out ? "/membership/sign-in" : "/membership",
      "set-cookie": `__Host-bede=${token}; Path=/; Secure; HttpOnly; SameSite=Lax; Max-Age=${age}` },
  });
  if (out) {
    const token = req.headers.get("cookie")?.match(/(?:^|;\s*)__Host-bede=([a-f0-9]{64})(?:;|$)/)?.[1];
    if (token) await env.DB.prepare("delete from sandbox_access where kind='session' and digest=?")
      .bind(await digest(token)).run();
    return cookie("", 0);
  }
  if (req.headers.get("content-type")?.split(";")[0] !== "application/x-www-form-urlencoded" ||
      Number(req.headers.get("content-length")) > 256) return new Response(null, { status: 400 });
  const text = await req.text();
  if (text.length > 256) return new Response(null, { status: 400 });
  const fields = new URLSearchParams(text);
  if (url.pathname === "/membership/request-code") return requestSignInCode(req, env, fields.get("ref"));
  const invite = fields.get("invite");
  if (!invite || !/^[a-f0-9]{64}$/.test(invite)) return new Response(null, { status: 403 });
  const token = randomCredential();
  const used = await env.DB.prepare(`update sandbox_access set digest=?, kind='session',
    expires=min(expires,unixepoch()+900) where kind='invite' and digest=? and expires>unixepoch()`)
    .bind(await digest(token), await digest(invite)).run();
  return used.meta.changes === 1 ? cookie(token, 900) : new Response(null, { status: 403 });
}

// Only an explicitly provisioned, single operator-controlled address.
// A missing sender, credential or recipient leaves every send disabled.
export function stagingMail(env: Env) {
  const address = env.STAGING_ADULT_INBOX ?? "";
  const enabled = address.length <= 254 && /^[a-z0-9._+-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+$/i.test(address)
    && !isReservedRecipient(address) && env.RESEND_API_KEY?.trim() && env.RESEND_FROM_ADDRESS?.trim();
  const inbox = enabled ? address : "owner@example.invalid";
  return { EMAIL_RECIPIENT_ALLOWLIST: inbox, OPERATOR_ALERT_EMAIL: inbox,
    RESEND_API_KEY: enabled ? env.RESEND_API_KEY : "" };
}

export default {
  async fetch(req: Request, env: Env, ctx?: ExecutionContext) {
    const url = new URL(req.url);
    if (env.BEDE_ENVIRONMENT !== "staging" || stripeKeyMode(env.STRIPE_SECRET_KEY) !== "test" ||
        !env.STRIPE_SECRET_KEY.startsWith("rk_test_") ||
        url.protocol !== "https:" || url.origin !== env.PUBLIC_BASE_URL ||
        !url.hostname.startsWith("bede-license-server-staging.") || !url.hostname.endsWith(".workers.dev"))
      return new Response(null, { status: 404 });
    if (url.pathname === "/" && req.method === "GET")
      return new Response(null, { status: 303, headers: { ...privateHeaders, location: "/membership" } });
    if (url.pathname === "/membership/sign-in" || url.pathname === "/membership/sign-out" || url.pathname === "/membership/request-code")
      return serve(req, { ...env, ...stagingMail(env) }, signIn);
    if (!["/membership", "/membership/billing", "/membership/request-cancellation", "/v1/membership/activate", "/v1/webhooks/stripe",
      "/v1/activate", "/v1/validate", "/v1/health", "/checkout/family-annual"].includes(url.pathname) &&
        !/^\/(?:account|cancel)(?:\/[a-z-]+)?$/.test(url.pathname)) return new Response(null, { status: 404 });
    // What staging sells is its own STRIPE_CHECKOUT_LOOKUP_KEYS, empty as shipped.
    return worker.fetch(req, { ...env, SANDBOX_SESSIONS: true, HOUSEHOLDS: identity(env.DB), ...stagingMail(env) }, ctx);
  },
} satisfies ExportedHandler<Env>;
