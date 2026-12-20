/**
 * Storefront + checkout tests — the one rendered surface and its one
 * payment path. The page must reproduce the pricing reference verbatim
 * (the storefront never invents prices), carry exactly ONE subscribe CTA
 * to /checkout/family-annual (never a processor picker), and handle the
 * ?welcome=1 banner. The checkout route is tested against a mocked Stripe
 * SDK class: unconfigured price → 503 (never call Stripe with an empty
 * price), configured → 303 to the hosted session, Stripe failure → 502,
 * per-IP limits trip.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import {
  ANNUAL_PRICE_USD,
  ANNUAL_SAVING_USD,
  FOOTER,
  MONTHLY_PRICE_USD,
  PRINTED_PRICES,
  dollars,
  NAV,
  SITE,
  SITE_STYLESHEETS,
  TRIAL_MESSAGES,
  checkoutAvailable,
  checkoutUnavailablePage,
  handleFamilyAnnualCheckout,
  handleSchools,
  handleStorefront,
  schoolsPage,
  storefrontPage,
} from "../../src/routes/storefront";
import { createSlidingWindowLimiter } from "../../src/ratelimit";
import { familyAnnualEntitlement } from "../../src/config";
import { TRIAL_DAYS } from "../../src/license/issue";
import type { Env } from "../../src/types";

const { createSessionSpy } = vi.hoisted(() => ({ createSessionSpy: vi.fn<() => Promise<{ url: string | null }>>() }));

vi.mock("../../src/config", () => ({
  familyAnnualEntitlement: vi.fn<typeof familyAnnualEntitlement>(),
}));

// The Stripe SDK is mocked at the module boundary: the checkout route's
// contract is "create a subscription-mode session and 303 to its URL" —
// the SDK's HTTP behavior is Stripe's problem, the call SHAPE is ours.
vi.mock("stripe", () => {
  class FakeStripe {
    static createFetchHttpClient = () => ({});
    checkout = { sessions: { create: createSessionSpy } };
    constructor(
      public key: string,
      public options: Record<string, unknown>,
    ) {}
  }
  return { default: FakeStripe };
});

import Stripe from "stripe";

const CONFIGURED = {
  priceId: "price_test_family",
  tier: "core" as const,
  seats: 6,
  maxActivations: 2,
  cadence: "annual" as const,
  termDays: 365,
  planName: "Bede Annual Family Membership",
};

function makeEnv(): Env {
  return { STRIPE_SECRET_KEY: "sk_test_x" } as Env;
}

function checkoutRequest(): Request {
  return new Request("https://license.example.com/checkout/family-annual", {
    method: "GET",
    headers: { "cf-connecting-ip": "203.0.113.11" },
  });
}

beforeEach(() => {
  createSessionSpy.mockReset();
  vi.mocked(familyAnnualEntitlement).mockReturnValue(CONFIGURED);
});

describe("GET / — the storefront page", () => {
  /**
   * The marketing launch page is now inquiry-only. Read figures from the
   * existing customer pricing reference, not from that public page.
   * Restating them made this a second copy of the same four numbers: a decision to move the
   * annual price would leave the storefront charging the old one with this
   * test still green, and moving all three together would leave the pricing
   * reference stale with nothing erroring either way. The drifting fact is a PRICE,
   * which is the most consequential thing in this component to get wrong, and
   * docs/LICENSE_SERVER_SETUP.md §5 already states the obligation in prose
   * ("stop and fix the page before selling anything"). Each figure must be
   * unique in that reference, so an ambiguous match fails loudly instead of
   * silently pinning whichever one matched first.
   *
   * demo/** is already in frontend-tests.yml's change filter (the demo's own
   * suites need it), so a launch.html edit reaches this guard.
   */
  const PRICING_REFERENCE = readFileSync(
    join(import.meta.dirname, "..", "..", "..", "docs", "marketing", "membership-pricing.html"),
    "utf8",
  );
  const LAUNCH = readFileSync(
    join(import.meta.dirname, "..", "..", "..", "demo", "public", "launch.html"),
    "utf8",
  );

  /** Reads ONE figure from the pricing reference. `expect` is what the storefront
   * must then contain — some figures are published as contiguous text and some
   * are split by markup (`$199<span class="per">/month</span>`), so the
   * expected string is built from the capture group where there is one. */
  function publishedFigure(label: string, pattern: RegExp, build: (m: RegExpMatchArray) => string): string {
    const matches = [...PRICING_REFERENCE.matchAll(pattern)];
    const found = new Set(matches.map(build));
    expect(found.size, `${label}: expected exactly one in the pricing reference, saw ${[...found]}`).toBe(1);
    return [...found][0] as string;
  }

  const identity = (m: RegExpMatchArray) => m[0];

  it("shows the pricing reference's figures whether or not checkout is open", () => {
    for (const canPay of [true, false]) {
    // Compared as visible text: the page sets "/month" in its own span.
    const page = storefrontPage({ checkoutAvailable: canPay }).replace(/<[^>]+>/g, "").toLowerCase();
    for (const [label, pattern, build] of [
      ["annual price", /\$[\d,]+\/year/g, identity],
      // Anchored on exactly ">/month<" so the Co-op card's own
      // "/family/month" is a different figure, not a second match of this one.
      ["monthly price", /\$([\d,]+)<span class="per">\/month<\/span>/g, (m: RegExpMatchArray) => `$${m[1]}/month`],
      ["annual saving", /save \$\d+/g, identity],
      ["child cap", /Up to \w+ children/g, identity],
    ] as const) {
      expect(page).toContain(publishedFigure(label, pattern, build).toLowerCase());
    }
    expect(page).toContain("no card required");
    }
  });

  it("makes paying yearly the discount: $1,999 a year against $199 a month (entry 67)", () => {
    expect(ANNUAL_PRICE_USD).toBe(1999);
    expect(MONTHLY_PRICE_USD).toBe(199);
    expect(ANNUAL_SAVING_USD).toBe(MONTHLY_PRICE_USD * 12 - ANNUAL_PRICE_USD);
    expect(ANNUAL_SAVING_USD).toBe(389);
    expect(ANNUAL_SAVING_USD).toBeGreaterThan(0);
    expect(PRINTED_PRICES).toEqual({
      annual: dollars(ANNUAL_PRICE_USD),
      monthly: dollars(MONTHLY_PRICE_USD),
      saving: dollars(ANNUAL_SAVING_USD),
    });
    const page = storefrontPage({ checkoutAvailable: false });
    expect(page).toContain("$1,999<span class=\"per\">/year</span>");
    expect(page).toContain("$199<span class=\"per\">/month</span>");
    expect(page).toContain("Save $389 a year");
    expect(page).toContain("$2,388 over a year");
  });

  /**
   * TRIAL_DAYS remains the signed license contract. Preserve the storefront's
   * trial check without requiring the inquiry-only launch page to advertise
   * a trial or rate. This marketing change does not change billing behavior.
   */
  it("renders the trial term from TRIAL_DAYS without advertising it on the inquiry page", () => {
    const page = storefrontPage();
    expect(page).toContain(`${TRIAL_DAYS}-day free trial`);

    expect(LAUNCH).not.toMatch(/\d+-day free trial|\$\s*\d/);
    expect(LAUNCH).toContain('/inquire/?audience=homeschool');
  });

  it("carries exactly ONE subscribe CTA — /checkout/family-annual — and no processor picker", () => {
    const page = storefrontPage();
    expect(page.match(/\/checkout\/family-annual/g)).toHaveLength(1);
    expect(page).toContain('id="subscribe"');
    // One configured rail; naming another processor would be a picker.
    expect(page.toLowerCase()).not.toContain("square");
    expect(page.toLowerCase()).not.toContain("paypal");
  });

  it("offers no Subscribe button where this deployment cannot take a payment", () => {
    const page = storefrontPage({ checkoutAvailable: false });
    expect(page).not.toContain('id="subscribe"');
    expect(page).not.toContain("/checkout/family-annual");
    expect(page).toContain("Paid membership is not open yet");
    expect(page).toContain('id="trial-form"');
  });

  it("shows Subscribe only with both a configured price and a Stripe key", async () => {
    const page = (key: string) =>
      handleStorefront(new Request("https://license.example.com/"), { STRIPE_SECRET_KEY: key }).text();
    expect(await page("sk_test_sample")).toContain('id="subscribe"');
    expect(await page("")).not.toContain('id="subscribe"'); // a trial-only deployment
    vi.mocked(familyAnnualEntitlement).mockReturnValue(null);
    expect(await page("sk_test_sample")).not.toContain('id="subscribe"');
  });

  it("tells a family to download and install Bede, never to run a command", () => {
    for (const canPay of [true, false]) {
      const page = storefrontPage({ checkoutAvailable: canPay });
      expect(page).not.toContain("make setup");
      expect(page).not.toContain("Parent Setup");
      expect(page).toContain("Download and install Bede");
    }
  });

  it("posts the trial form to /v1/trial — an email field, never a card field", () => {
    const page = storefrontPage();
    expect(page).toContain('id="trial-form"');
    expect(page).toContain("/v1/trial");
    expect(page).toContain('type="email"');
    expect(page.toLowerCase()).not.toContain('type="password"');
    expect(page.toLowerCase()).not.toContain("card number");
  });

  it("welcomes a successful checkout back at /?welcome=1, and only where checkout is open", () => {
    expect(storefrontPage()).toContain('id="welcome"');
    const closed = storefrontPage({ checkoutAvailable: false });
    expect(closed).not.toContain('id="welcome"');
    expect(closed).not.toContain("membership is active");
  });

  it("says paid membership is not open, and offers no checkout, while it cannot take a payment", () => {
    const closed = storefrontPage({ checkoutAvailable: false });
    expect(closed).toContain('id="membership-not-open"');
    expect(closed).not.toContain("Subscribe");
    expect(storefrontPage({ checkoutAvailable: true })).not.toContain('id="membership-not-open"');
  });

  it("states the trial's terms from the signed contract", () => {
    for (const canPay of [true, false]) {
      const page = storefrontPage({ checkoutAvailable: canPay });
      expect(page).toContain(`${TRIAL_DAYS}-day free trial`);
      expect(page).toContain("up to six children");
      expect(page).toContain("no card required");
    }
  });

  it("serves security headers with the page", () => {
    const response = handleStorefront(new Request("https://license.example.com/"), { STRIPE_SECRET_KEY: "" });
    expect(response.status).toBe(200);
    expect(response.headers.get("content-security-policy")).toContain("default-src 'none'");
    expect(response.headers.get("x-content-type-options")).toBe("nosniff");
    expect(response.headers.get("content-type")).toContain("text/html");
  });
});

describe("GET /checkout/family-annual", () => {
  it("answers 503 checkout_not_configured while no price id is configured — never a Stripe call with an empty price", async () => {
    vi.mocked(familyAnnualEntitlement).mockReturnValue(null);
    const env = makeEnv();
    const response = await handleFamilyAnnualCheckout(checkoutRequest(), env, createSlidingWindowLimiter());
    expect(response.status).toBe(503);
    expect(await response.json()).toEqual({ error: "checkout_not_configured" });
    expect(createSessionSpy).not.toHaveBeenCalled();
  });

  it("refuses checkout, and never calls Stripe, when the key is in the other mode from the deployment", async () => {
    for (const env of [
      { STRIPE_SECRET_KEY: "sk_test_x", BEDE_ENVIRONMENT: "production" },
      { STRIPE_SECRET_KEY: "sk_live_x", BEDE_ENVIRONMENT: "staging" },
    ] as Env[]) {
      const response = await handleFamilyAnnualCheckout(checkoutRequest(), env, createSlidingWindowLimiter());
      expect(response.status).toBe(503);
      expect(await response.json()).toEqual({ error: "checkout_not_configured" });
      expect(checkoutAvailable(env)).toBe(false);
    }
    expect(createSessionSpy).not.toHaveBeenCalled();
    expect(checkoutAvailable({ STRIPE_SECRET_KEY: "sk_live_x", BEDE_ENVIRONMENT: "production" } as Env)).toBe(true);
  });

  it("answers a BROWSER with a page, not JSON, while unconfigured — the agnusdei.ai chooser links here", async () => {
    vi.mocked(familyAnnualEntitlement).mockReturnValue(null);
    const req = new Request("https://license.example.com/checkout/family-annual", { headers: { accept: "text/html,application/xhtml+xml" } });
    const response = await handleFamilyAnnualCheckout(req, makeEnv(), createSlidingWindowLimiter());
    expect(response.status).toBe(503);
    expect(response.headers.get("content-type")).toContain("text/html");
    expect(response.headers.get("content-security-policy")).toContain("default-src 'none'");
    const body = await response.text();
    expect(body).toContain("Nothing was charged");
    expect(body).toContain('href="/#trial-form"');
    expect(createSessionSpy).not.toHaveBeenCalled();
  });

  it("answers a BROWSER with a page when Stripe fails or the visitor is rate-limited, never raw JSON", async () => {
    const html = { accept: "text/html", "cf-connecting-ip": "203.0.113.12" };
    createSessionSpy.mockRejectedValue(new Error("stripe down"));
    const failed = await handleFamilyAnnualCheckout(
      new Request("https://license.example.com/checkout/family-annual", { headers: html }), makeEnv(), createSlidingWindowLimiter());
    expect(failed.status).toBe(502);
    expect(failed.headers.get("content-type")).toContain("text/html");
    expect(await failed.text()).toContain("Checkout could not be started");

    const limiter = createSlidingWindowLimiter();
    let last: Response | undefined;
    for (let i = 0; i < 12; i++) {
      last = await handleFamilyAnnualCheckout(
        new Request("https://license.example.com/checkout/family-annual", { headers: { ...html, "cf-connecting-ip": "203.0.113.13" } }), makeEnv(), limiter);
    }
    expect(last!.status).toBe(429);
    expect(last!.headers.get("content-type")).toContain("text/html");
    expect(await last!.text()).toContain("Too many attempts");
  });

  it("keeps answering JSON to a non-browser caller on a Stripe failure", async () => {
    createSessionSpy.mockRejectedValue(new Error("stripe down"));
    const response = await handleFamilyAnnualCheckout(checkoutRequest(), makeEnv(), createSlidingWindowLimiter());
    expect(response.status).toBe(502);
    expect(await response.json()).toEqual({ error: "checkout_session_failed" });
  });

  it("creates a subscription-mode Checkout Session for the ONE configured price and 303s to it", async () => {
    const env = makeEnv();
    createSessionSpy.mockResolvedValue({ url: "https://checkout.stripe.com/c/pay/test_session" });

    const response = await handleFamilyAnnualCheckout(checkoutRequest(), env, createSlidingWindowLimiter());
    expect(response.status).toBe(303);
    expect(response.headers.get("location")).toBe("https://checkout.stripe.com/c/pay/test_session");

    expect(createSessionSpy).toHaveBeenCalledTimes(1);
    const [params] = createSessionSpy.mock.calls[0] as unknown as [
      {
        mode: string;
        line_items: { price: string; quantity: number }[];
        metadata: { price_id: string };
        success_url: string;
        cancel_url: string;
      },
    ];
    expect(params.mode).toBe("subscription");
    expect(params.line_items).toEqual([{ price: "price_test_family", quantity: 1 }]);
    // bede_checkout marks the session as ours (src/adapters/stripe.ts).
    expect(params.metadata).toEqual({ price_id: "price_test_family", bede_checkout: "family" });
    expect(params.success_url).toBe("https://license.example.com/?welcome=1");
    expect(params.cancel_url).toBe("https://license.example.com/");
    expect(Stripe.createFetchHttpClient).toBeTruthy(); // Workers' fetch client is the lock
  });

  it("answers 502 when Stripe fails — the browser learns nothing attackable", async () => {
    const env = makeEnv();
    createSessionSpy.mockRejectedValue(new Error("stripe is down"));
    const response = await handleFamilyAnnualCheckout(checkoutRequest(), env, createSlidingWindowLimiter());
    expect(response.status).toBe(502);
    expect(await response.json()).toEqual({ error: "checkout_session_failed" });
  });

  it("trips its per-IP limit (10/hour) without creating sessions", async () => {
    const env = makeEnv();
    createSessionSpy.mockResolvedValue({ url: "https://checkout.stripe.com/c/pay/test_session" });
    let now = 1_700_000_000_000;
    const limiter = createSlidingWindowLimiter(() => now);

    for (let i = 0; i < 10; i++) {
      const ok = await handleFamilyAnnualCheckout(checkoutRequest(), env, limiter);
      expect(ok.status).toBe(303);
    }
    const blocked = await handleFamilyAnnualCheckout(checkoutRequest(), env, limiter);
    expect(blocked.status).toBe(429);
    expect(createSessionSpy).toHaveBeenCalledTimes(10); // the 11th never reached Stripe
    now += 3_600_000 + 1;
    const freed = await handleFamilyAnnualCheckout(checkoutRequest(), env, limiter);
    expect(freed.status).toBe(303);
  });
});

/** The visible copy we write: what is inside <main>, with every tag a line
 * break (so a heading and the sentence after it are not read as one), and
 * entities decoded. The header and footer are agnusdei.ai's own. */
function visibleText(html: string): string {
  const main = html.match(/<main[^>]*>([\s\S]*?)<\/main>/)?.[1] ?? html;
  return main
    .replace(/<(script|style)[\s\S]*?<\/\1>/g, "\n")
    .replace(/<[^>]+>/g, "\n")
    .replace(/&rarr;/g, "")
    .replace(/&amp;/g, "&")
    .replace(/&copy;/g, "(c)")
    .replace(/[ \t]+/g, " ")
    .trim();
}

const PAGES: readonly (readonly [string, string])[] = [
  ["families, checkout closed", storefrontPage({ checkoutAvailable: false })],
  ["families, checkout open", storefrontPage({ checkoutAvailable: true })],
  ["schools", schoolsPage()],
  ["checkout not open", checkoutUnavailablePage("unconfigured")],
  ["checkout busy", checkoutUnavailablePage("busy")],
  ["checkout failed", checkoutUnavailablePage("failed")],
];

describe("copy rules (owner direction 2026-12-16: plain, not AI-verbose)", () => {
  const FILLER = [
    "seamless", "unlock", "empower", "elevate", "journey", "leverage", "cutting-edge", "robust",
    "effortless", "delve", "revolutionize", "transform", "game-changer", "harness", "tailored",
    "unleash", "supercharge", "world-class", "best-in-class", "simply", "just ", "excited",
    "the ai tutor", "never the child",
  ];
  const texts: readonly (readonly [string, string])[] = [
    ...PAGES.map(([name, html]) => [name, visibleText(html)] as const),
    ...Object.entries(TRIAL_MESSAGES).map(([name, text]) => [`trial message ${name}`, `${text}2027-01-15.`] as const),
  ];

  it.each(texts)("%s: no em dash, no exclamation mark, no filler words", (_name, text) => {
    expect(text).not.toContain("\u2014");
    expect(text).not.toMatch(/ \u2013 /);
    expect(text).not.toContain("!");
    for (const word of FILLER) expect(text.toLowerCase()).not.toContain(word);
  });

  it.each(texts)("%s: no sentence over 25 words", (_name, text) => {
    for (const sentence of text.split(/(?<=[.?])\s+|\n+/)) {
      expect(sentence.split(/\s+/).filter(Boolean).length, sentence).toBeLessThanOrEqual(25);
    }
  });
});

describe("the two paths from agnusdei.ai", () => {
  it("serves the schools page with no self-service license on it", async () => {
    const response = handleSchools();
    expect(response.status).toBe(200);
    expect(response.headers.get("content-security-policy")).toContain("default-src 'none'");
    const page = await response.text();
    expect(page).not.toContain("trial-form");
    expect(page).not.toContain("/v1/trial");
    expect(page).not.toContain("/checkout/");
    expect(page).toContain(`${SITE}/inquire/?audience=charter_school`);
    expect(page).toContain("Each campus needs its own license");
  });

  it("sends a co-op to the co-op inquiry and a family to the trial", () => {
    const page = storefrontPage({ checkoutAvailable: false });
    expect(page).toContain(`${SITE}/inquire/?audience=coop`);
    expect(page).toContain('id="trial-form"');
  });

  it("marks which path is current and links the other", () => {
    expect(storefrontPage()).toMatch(/<a href="\/" aria-current="page">Families and co-ops<\/a>/);
    expect(storefrontPage()).toContain('<a href="/schools">Private and charter schools</a>');
    expect(schoolsPage()).toMatch(/<a href="\/schools" aria-current="page">Private and charter schools<\/a>/);
  });

  it("uses only inquiry types the agnusdei.ai form accepts", () => {
    const form = readFileSync(join(import.meta.dirname, "..", "..", "..", "site", "inquire", "index.html"), "utf8");
    for (const html of [storefrontPage(), schoolsPage()]) {
      for (const [, audience] of html.matchAll(/inquire\/\?audience=([a-z_]+)/g)) {
        expect(form).toContain(`<option value="${audience}">`);
      }
    }
  });
});

describe("the same look as agnusdei.ai", () => {
  const SITE_ROOT = join(import.meta.dirname, "..", "..", "..", "site");
  const home = readFileSync(join(SITE_ROOT, "index.html"), "utf8");
  const hrefs = (html: string, selector: RegExp) =>
    [...(html.match(selector)?.[1] ?? "").matchAll(/href="([^"]+)"/g)].map((m) => m[1]);

  it("loads agnusdei.ai's own stylesheets, every one of which exists, in the site's order", () => {
    const homeSheets = [...home.matchAll(/<link rel="stylesheet" href="([^"]+)"/g)].map((m) => m[1]);
    const page = storefrontPage();
    let last = -1;
    for (const sheet of SITE_STYLESHEETS) {
      expect(readFileSync(join(SITE_ROOT, sheet), "utf8").length).toBeGreaterThan(0);
      expect(page).toContain(`<link rel="stylesheet" href="${SITE}${sheet}">`);
      const at = homeSheets.indexOf(sheet);
      expect(at, sheet).toBeGreaterThan(last);
      last = at;
    }
    expect(page).toContain('<body class="classical-offers bede-theme">');
  });

  it("has agnusdei.ai's header and footer links, in its order", () => {
    expect(NAV.map(([href]) => href)).toEqual(hrefs(home, /<nav class="classical-nav"[\s\S]*?>([\s\S]*?)<\/nav>/));
    expect(FOOTER.map(([href]) => href)).toEqual(hrefs(home, /<nav class="footer-links"[\s\S]*?>([\s\S]*?)<\/nav>/));
    const page = schoolsPage();
    for (const [href] of [...NAV, ...FOOTER]) expect(page).toContain(`href="${SITE}${href}"`);
  });

  it("allows only agnusdei.ai for styles and images, and nothing else from outside", () => {
    const csp = handleSchools().headers.get("content-security-policy")!;
    expect(csp).toContain(`style-src 'unsafe-inline' ${SITE}`);
    expect(csp).toContain(`img-src ${SITE}`);
    expect(csp).toContain("connect-src 'self'");
    for (const html of [storefrontPage(), schoolsPage()]) {
      for (const [, url] of html.matchAll(/(?:src|href)="(https?:\/\/[^"/]+)/g)) expect(url).toBe(SITE);
    }
  });
});
