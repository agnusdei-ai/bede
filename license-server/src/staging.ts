// A separate staging entry point. Never imported by the production Worker.
// A short-lived invitation simulates an already verified fictional owner.
// Pairing confirms only the inbox preapproved for a single test household.
// It grants no trial eligibility, billing session or purchase authority.
import { digest, pair } from "./pairing";
import worker from "./index";
import { isReservedRecipient } from "./email/resend";
import { stripeKeyMode } from "./stripe_client";
import { serve } from "./http_guards";
import { licensingLayout, pageHeaders } from "./routes/storefront";
import { clientIp, globalLimiter, rateLimitedResponse } from "./ratelimit";
import type { Env } from "./types";
import type { HouseholdIdentity } from "./household";

const policy = { bucket: "sandbox-access", limit: 10 };
const privateHeaders = { "cache-control": "private, no-store" };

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
      const row = /^pair_[a-f0-9]{64}$/.test(token)
        ? await db.prepare(`select household, granted_device as install_id from sandbox_pairing
            where grant_hash=? and approved_until>unixepoch() and grant_until>unixepoch()`)
            .bind(await digest(token)).first<{household: string; install_id: string}>()
        : await get(token, "host");
      return row ? { household: row.household, installId: row.install_id, authorized: true } : null;
    },
  };
}

async function signIn(req: Request, env: Env) {
  const url = new URL(req.url);
  const out = url.pathname === "/membership/sign-out";
  if (req.method === "GET" && !out) {
    const body = `<h1>Sandbox family sign-in</h1><p>Fictional households only. Use a one-time test invitation.</p>
      <form method="post" action="/membership/sign-in"><label for="invite">Invitation</label>
      <input id="invite" type="password" name="invite" autocomplete="off" required maxlength="64">
      <button type="submit">View membership</button></form>`;
    return new Response(licensingLayout({ title: "Sandbox | Bede", path: "none", body }),
      { headers: { ...pageHeaders(), ...privateHeaders } });
  }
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
  const invite = new URLSearchParams(await req.text()).get("invite");
  if (!invite || !/^[a-f0-9]{64}$/.test(invite)) return new Response(null, { status: 403 });
  const token = Array.from(crypto.getRandomValues(new Uint8Array(32)), b => b.toString(16).padStart(2, "0")).join("");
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
    if (url.pathname === "/v1/pair/start" || url.pathname === "/v1/pair/confirm")
      return serve(req, { ...env, ...stagingMail(env) }, pair);
    if (url.pathname === "/" && req.method === "GET")
      return new Response(null, { status: 303, headers: { ...privateHeaders, location: "/membership" } });
    if (url.pathname === "/membership/sign-in" || url.pathname === "/membership/sign-out")
      return serve(req, env, signIn);
    if (!["/membership", "/membership/billing", "/membership/request-cancellation", "/v1/membership/activate", "/v1/webhooks/stripe",
      "/v1/validate", "/v1/health", "/checkout/family-annual"].includes(url.pathname)) return new Response(null, { status: 404 });
    return worker.fetch(req, { ...env, SANDBOX_SESSIONS: true, HOUSEHOLDS: identity(env.DB), STRIPE_CHECKOUT_LOOKUP_KEYS: "",
      ...stagingMail(env) }, ctx);
  },
} satisfies ExportedHandler<Env>;
