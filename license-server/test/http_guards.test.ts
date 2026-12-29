/**
 * src/http_guards.ts: the cross-site refusal, the JSON-only rule and the
 * global email limit on the browser-facing POST routes, and the security
 * headers on every response. Every refusal here happens before a route runs,
 * so none of these needs a database.
 */
import { describe, expect, it, vi } from "vitest";
import { guardRequest, isCrossSite, serve, withSecurityHeaders } from "../src/http_guards";
import type { Env } from "../src/types";

const BASE = "https://licensing.example.com";
const env = {} as Env;
// Stands in for src/index.ts's router: the guards must refuse before it runs.
const reached = vi.fn(async () => Response.json({ ok: true }));
const worker = { fetch: (req: Request, e: Env) => serve(req, e, reached) };

function post(path: string, headers: Record<string, string>, body = '{"email":"someone@example.com"}'): Request {
  return new Request(BASE + path, { method: "POST", headers: { "cf-connecting-ip": "203.0.113.9", ...headers }, body });
}

describe("cross-site refusal", () => {
  it("refuses a trial request a browser marks cross-site, before it can email anyone", async () => {
    const res = await worker.fetch(post("/v1/trial", { "content-type": "application/json", "sec-fetch-site": "cross-site" }), env);
    expect(res.status).toBe(403);
    expect(await res.json()).toEqual({ error: "cross_site_request_refused" });
  });

  it("refuses same-site but not same-origin (another subdomain) too", () => {
    expect(isCrossSite(post("/v1/trial", { "sec-fetch-site": "same-site" }))).toBe(true);
  });

  it("refuses a foreign or opaque Origin when the browser sends no Sec-Fetch-Site", () => {
    expect(isCrossSite(post("/v1/trial", { origin: "https://evil.example" }))).toBe(true);
    expect(isCrossSite(post("/v1/trial", { origin: "null" }))).toBe(true);
  });

  it("lets the cancel pages' own form posts through: same-origin, with the Origin: null no-referrer pages send", async () => {
    // A same-origin form POST under Referrer-Policy: no-referrer carries Origin: null.
    expect(isCrossSite(post("/cancel/email-link", { origin: "null", "sec-fetch-site": "same-origin" }))).toBe(false);
    // An older browser with no Sec-Fetch-Site: the form page still works.
    expect(isCrossSite(post("/cancel/confirm", { origin: "null" }))).toBe(false);
    for (const path of ["/cancel/view", "/cancel/confirm", "/cancel/request", "/cancel/email-link"]) {
      const res = await guardRequest(post(path, { origin: "null", "sec-fetch-site": "same-origin",
        "content-type": "application/x-www-form-urlencoded" }, "email=someone%40example.com"), env);
      expect(res, path).toBeNull();
    }
  });

  it("still refuses an opaque or foreign origin the browser marks cross-site, on the form routes too", () => {
    expect(isCrossSite(post("/cancel/email-link", { origin: "null", "sec-fetch-site": "cross-site" }))).toBe(true);
    expect(isCrossSite(post("/cancel/email-link", { origin: "https://evil.example" }))).toBe(true);
  });

  it("lets the storefront's own page and server-to-server callers through", () => {
    expect(isCrossSite(post("/v1/trial", { origin: BASE, "sec-fetch-site": "same-origin" }))).toBe(false);
    expect(isCrossSite(post("/v1/trial", {}))).toBe(false);
  });

  it("guards the cancel pages and the cancel API as well", async () => {
    for (const path of ["/cancel/email-link", "/cancel/confirm", "/v1/cancel/email-link", "/v1/cancel/confirm"]) {
      const res = await worker.fetch(post(path, { "content-type": "application/json", origin: "https://evil.example" }), env);
      expect(res.status, path).toBe(403);
    }
  });

  it("leaves the runtime heartbeat and the Stripe webhook alone", async () => {
    for (const path of ["/v1/validate", "/v1/activate", "/v1/webhooks/stripe"]) {
      expect(await guardRequest(post(path, { origin: "https://evil.example" }), env), path).toBeNull();
    }
  });
});

describe("serve", () => {
  it("never runs the route for a refused request, and runs it for an allowed one", async () => {
    reached.mockClear();
    await worker.fetch(post("/v1/trial", { "content-type": "application/json", "sec-fetch-site": "cross-site" }), env);
    expect(reached).not.toHaveBeenCalled();
    const res = await worker.fetch(post("/v1/trial", { "content-type": "application/json", "sec-fetch-site": "same-origin" }), env);
    expect(reached).toHaveBeenCalledTimes(1);
    expect(res.headers.get("strict-transport-security")).not.toBeNull();
  });
});

describe("JSON only on the JSON routes", () => {
  it("refuses a plain-text trial body, the no-preflight form of the attack", async () => {
    const res = await worker.fetch(post("/v1/trial", { "content-type": "text/plain" }), env);
    expect(res.status).toBe(415);
  });

  it("accepts application/json with a charset", async () => {
    expect(await guardRequest(post("/v1/trial", { "content-type": "application/json; charset=utf-8" }), env)).toBeNull();
  });

  it("lets the cancel pages post their forms", async () => {
    const form = post("/cancel/email-link", { "content-type": "application/x-www-form-urlencoded", origin: BASE }, "account_email=a%40b.example");
    expect(await guardRequest(form, env)).toBeNull();
  });
});

describe("global email limit", () => {
  it("answers 429 when the binding says no, keyed by route and address", async () => {
    const limit = vi.fn(async () => ({ success: false }));
    const res = await guardRequest(post("/v1/trial", { "content-type": "application/json" }), { EMAIL_SEND_LIMITER: { limit } } as unknown as Env);
    expect(res?.status).toBe(429);
    expect(res?.headers.get("retry-after")).toBe("60");
    expect(limit).toHaveBeenCalledWith({ key: "/v1/trial:203.0.113.9" });
  });

  it("counts a whole IPv6 network together, and shows a family a page", async () => {
    const limit = vi.fn(async () => ({ success: false }));
    for (const [path, back] of [["/account/code", "/account/sign-in"], ["/cancel/email-link", "/cancel"]] as const) {
      const res = await guardRequest(post(path, { "cf-connecting-ip": "2001:db8:1:2::7" }, "email=a%40b.example"), { EMAIL_SEND_LIMITER: { limit } } as unknown as Env);
      expect(limit).toHaveBeenLastCalledWith({ key: `${path}:2001:db8:1` });
      expect([res?.status, res?.headers.get("retry-after")]).toEqual([429, "60"]);
      expect(res?.headers.get("content-type")).toContain("text/html");
      const html = await res!.text();
      expect(html).toContain("Please wait a minute");
      expect(html).toContain(`href="${back}"`);
    }
  });

  it("is not consulted for routes that send no email", async () => {
    const limit = vi.fn(async () => ({ success: false }));
    expect(await guardRequest(post("/v1/cancel/confirm", { "content-type": "application/json" }), { EMAIL_SEND_LIMITER: { limit } } as unknown as Env)).toBeNull();
    expect(limit).not.toHaveBeenCalled();
  });
});

describe("security headers", () => {
  it("are on every response, a 404 included", async () => {
    const notFound = async () => Response.json({ error: "not found" }, { status: 404 });
    const res = await serve(new Request(BASE + "/nope"), env, notFound);
    expect(res.status).toBe(404);
    expect(res.headers.get("strict-transport-security")).toBe("max-age=63072000; includeSubDomains");
    expect(res.headers.get("x-content-type-options")).toBe("nosniff");
    expect(res.headers.get("x-frame-options")).toBe("DENY");
    expect(res.headers.get("referrer-policy")).toBe("no-referrer");
    expect(res.headers.get("content-security-policy")).toBe("default-src 'none'; frame-ancestors 'none'");
  });

  it("keep a route's own CSP and status", async () => {
    const page = new Response("<p>x</p>", { status: 202, headers: { "content-security-policy": "default-src 'self'" } });
    const res = withSecurityHeaders(page);
    expect(res.status).toBe(202);
    expect(res.headers.get("content-security-policy")).toBe("default-src 'self'");
    expect(await res.text()).toBe("<p>x</p>");
  });

  it("survive a redirect", () => {
    const res = withSecurityHeaders(Response.redirect("https://checkout.example/session", 303));
    expect(res.status).toBe(303);
    expect(res.headers.get("location")).toBe("https://checkout.example/session");
    expect(res.headers.get("strict-transport-security")).not.toBeNull();
  });
});
