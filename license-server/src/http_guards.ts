/**
 * Edge guards for the public surface, applied in src/index.ts before any
 * route runs, and the security headers every response carries.
 *
 * 1. Cross-site refusal. The browser-facing POST routes either mint and email
 *    a license (/v1/trial) or email or act on a cancellation (/v1/cancel/*,
 *    /cancel/*). Each reads its body as text, whatever the Content-Type, so
 *    without this a page on any other site could POST a plain-text body (a
 *    "simple" request, no preflight) and make this service email a stranger.
 *    A request a browser marks cross-site (Sec-Fetch-Site) or whose Origin is
 *    another origin is refused. Requests with neither header are server to
 *    server (the family instance, the page routes' own forwarding) and pass.
 * 2. JSON only on the JSON routes. A JSON Content-Type makes a cross-origin
 *    browser request non-simple, so it needs a preflight, and this service
 *    answers none: a second, independent block on the same attack.
 * 3. A global per-network limit on the routes that send email, when the
 *    EMAIL_SEND_LIMITER binding is configured (wrangler.jsonc). The sliding
 *    window in src/ratelimit.ts is per isolate; this one is shared by every
 *    isolate in a Cloudflare location. Cloudflare counts it per location and
 *    approximately (its Rate Limiting docs), so it bounds a sender at each
 *    location, not exactly worldwide.
 */
import type { Env } from "./types";
import { networkOf } from "./ratelimit";
import { busyPage } from "./routes/storefront";

/** POST routes a browser reaches: the storefront's trial card, the billing
 * routes, checkout, the membership pages, the cancel pages. */
const BROWSER_POST_PATHS: ReadonlySet<string> = new Set([
  "/v1/trial",
  "/v1/billing/portal",
  "/v1/key/resend",
  "/v1/cancel/email-link",
  "/v1/cancel/state",
  "/v1/cancel/confirm",
  "/v1/cancel/request",
  "/cancel/view",
  "/cancel/confirm",
  "/cancel/contract",
  "/cancel/request",
  "/cancel/email-link",
  "/checkout/family-annual",
  "/account/code",
  "/account/verify",
  "/account/sign-out",
  "/account/billing",
  "/account/end",
  "/account/refund",
  "/account/renew",
]);

/** Of those, the ones whose body is JSON (the /cancel/* pages post forms). */
const JSON_PATHS: ReadonlySet<string> = new Set([
  "/v1/trial",
  "/v1/billing/portal",
  "/v1/key/resend",
  "/v1/cancel/email-link",
  "/v1/cancel/state",
  "/v1/cancel/confirm",
  "/v1/cancel/request",
]);

/** Routes that send an email to an address the caller supplies. A family sees
 * the ones that are not JSON_PATHS as a page. */
const EMAIL_SENDING_PATHS: ReadonlySet<string> = new Set([
  "/v1/trial",
  "/v1/key/resend",
  "/v1/cancel/email-link",
  "/cancel/email-link",
  "/account/code",
]);

/**
 * Sec-Fetch-Site, when the browser sends it, decides alone. Origin is only the
 * fallback for browsers that predate it. The pages here send
 * `Referrer-Policy: no-referrer`, and under that policy a browser's own
 * same-origin form POST carries `Origin: null` (Fetch, "append a request
 * Origin header"), so an opaque origin can't mean cross-site on its own: on
 * the cancel pages' form routes it is let through when nothing says the
 * request is cross-site, so a customer on an older browser can still cancel.
 * The JSON routes stay strict; a cross-site browser can't send them JSON
 * without a preflight, which this service never answers.
 */
export function isCrossSite(req: Request): boolean {
  const site = req.headers.get("sec-fetch-site");
  if (site !== null) return site !== "same-origin" && site !== "none";
  const origin = req.headers.get("origin");
  if (origin === null) return false;
  if (origin === "null") return JSON_PATHS.has(new URL(req.url).pathname);
  try {
    return new URL(origin).origin !== new URL(req.url).origin;
  } catch {
    return true;
  }
}

function isJson(req: Request): boolean {
  const type = (req.headers.get("content-type") ?? "").split(";")[0]!.trim().toLowerCase();
  return type === "application/json";
}

/** A refusal for a request that must not reach its route, or null to go on. */
export async function guardRequest(req: Request, env: Env): Promise<Response | null> {
  if (req.method !== "POST") return null;
  const path = new URL(req.url).pathname;
  if (!BROWSER_POST_PATHS.has(path)) return null;
  if (isCrossSite(req)) {
    return Response.json({ error: "cross_site_request_refused" }, { status: 403 });
  }
  if (JSON_PATHS.has(path) && !isJson(req)) {
    return Response.json({ error: "unsupported_media_type" }, { status: 415 });
  }
  if (EMAIL_SENDING_PATHS.has(path) && env.EMAIL_SEND_LIMITER !== undefined) {
    const { success } = await env.EMAIL_SEND_LIMITER.limit({ key: `${path}:${networkOf(req)}` });
    if (!success) {
      if (!JSON_PATHS.has(path)) return busyPage(path === "/account/code" ? "/account/sign-in" : "/cancel");
      return Response.json(
        { error: "rate_limited", detail: "Too many requests — please wait before trying again" },
        { status: 429, headers: { "Retry-After": "60" } },
      );
    }
  }
  return null;
}

/** Headers every response carries unless its route set its own. */
const SECURITY_HEADERS: Readonly<Record<string, string>> = {
  "strict-transport-security": "max-age=63072000; includeSubDomains",
  "x-content-type-options": "nosniff",
  "referrer-policy": "no-referrer",
  "x-frame-options": "DENY",
};

/** The JSON API never renders: nothing in it may load or be framed. */
const API_CSP = "default-src 'none'; frame-ancestors 'none'";

/** The Worker's fetch: the guards, then the route, with the headers on both.
 * Kept here, not in src/index.ts, so tests can run it under node types. */
export async function serve(
  req: Request,
  env: Env,
  route: (req: Request, env: Env) => Promise<Response>,
): Promise<Response> {
  const refused = await guardRequest(req, env);
  if (refused !== null) return withSecurityHeaders(refused);
  return withSecurityHeaders(await route(req, env));
}

export function withSecurityHeaders(res: Response): Response {
  const out = new Response(res.body, res);
  for (const [name, value] of Object.entries(SECURITY_HEADERS)) {
    if (!out.headers.has(name)) out.headers.set(name, value);
  }
  if (!out.headers.has("content-security-policy")) out.headers.set("content-security-policy", API_CSP);
  return out;
}
