import { createTestD1 } from "../helpers/d1sqlite";
import { householdFixture } from "../helpers/household";
/**
 * Storefront + checkout tests: the one rendered surface and its payment path.
 * The page prints the figures in src/pricing.json, which must match the
 * pricing reference (docs/marketing/membership-pricing.html); it carries
 * exactly ONE subscribe CTA to /checkout/family-annual; and checkout finds the
 * Stripe price by lookup key and tags the subscription with its plan. The
 * checkout runs against the Stripe stand-in (test/helpers/stripe_fake.ts).
 */

import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import {
  ANNUAL_PRICE_CENTS,
  BALANCE_CENTS,
  DEPOSIT_CENTS,
  FOUNDING_PRICE_CENTS,
  FOOTER,
  dollars,
  NAV,
  SITE,
  SITE_STYLESHEETS,
  TRIAL_MESSAGES,
  checkoutAvailable,
  addressFormPage,
  checkoutUnavailablePage,
  handleFamilyAnnualCheckout,
  totalPage,
  handleSchools,
  handleStorefront,
  schoolsPage,
  storefrontPage,
} from "../../src/routes/storefront";
import { createSlidingWindowLimiter } from "../../src/ratelimit";
import { TRIAL_DAYS } from "../../src/license/issue";
import { assumeOfferRestrictionsEnforcedForTests, foundingPlan, standardPlan } from "../../src/pricing";
import type { Env } from "../../src/types";
import { SAMPLE_TAX_CODE, StripeFake, annualFakePrice, foundingFakePrice } from "../helpers/stripe_fake";

function makeEnv(overrides: Partial<Env> = {}): Env {
  return {
    HOUSEHOLDS: householdFixture,
    DB: createTestD1(),
    STRIPE_SECRET_KEY: "sk_test_x",
    // The founding plan, opened alone. Which plan a real deployment opens is
    // not decided (entry 70); the code sells whichever single one is open.
    STRIPE_CHECKOUT_LOOKUP_KEYS: "bede_family_founding_annual",
    STRIPE_PRODUCT_TAX_CODE: SAMPLE_TAX_CODE,
    ...overrides,
  } as Env;
}

/** A sample billing address, as the checkout form posts it. */
const SAMPLE_ADDRESS = { email: "family@example.com", line1: "1 Sample Street", city: "Sample City", state: "TX", postal_code: "78701" };

function checkoutRequest(fields: Record<string, string> = SAMPLE_ADDRESS, headers: Record<string, string> = {}): Request {
  return new Request("https://license.example.com/checkout/family-annual", {
    method: "POST",
    headers: { cookie: "__Host-bede=fixture", "cf-connecting-ip": "203.0.113.11", ...headers },
    body: new URLSearchParams(fields),
  });
}

let stripe: StripeFake;
beforeEach(() => {
  // The purchase flow is exercised as if enforcement existed; the tests
  // that it does not exist yet turn this off.
  assumeOfferRestrictionsEnforcedForTests(true);
  stripe = new StripeFake().install();
  stripe.prices = [foundingFakePrice(), annualFakePrice()];
});
afterEach(() => assumeOfferRestrictionsEnforcedForTests(false));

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
    const visible = PRICING_REFERENCE.replace(/<[^>]+>/g, "").replace(/\s+/g, " ");
    const matches = [...visible.matchAll(pattern)];
    const found = new Set(matches.map(build));
    expect(found.size, `${label}: expected exactly one in the pricing reference, saw ${[...found]}`).toBe(1);
    return [...found][0] as string;
  }

  const identity = (m: RegExpMatchArray) => m[0];

  it("shows the pricing reference's figures whether or not checkout is open", () => {
    // The reference states both yearly prices as sentences; the storefront
    // must state the same two, word for word, and neither may carry the
    // withdrawn monthly Family figure or a first-year saving (entries 69, 70).
    const reference = PRICING_REFERENCE.replace(/<[^>]+>/g, "").replace(/\s+/g, " ");
    const founding = publishedFigure("founding price", /Founding families: \$[\d,]+ a year, kept while you renew\./g, identity);
    const regular = publishedFigure("price after the first 100", /After the first 100: \$[\d,]+ a year\./g, identity);
    expect(founding).toBe(`Founding families: ${dollars(FOUNDING_PRICE_CENTS)} a year, kept while you renew.`);
    expect(regular).toBe(`After the first 100: ${dollars(ANNUAL_PRICE_CENTS)} a year.`);
    for (const text of [reference]) {
      expect(text).not.toMatch(/save \$/i);
      expect(text).not.toMatch(/the first year/i);
      // The co-op tier's own "/family/month" is a different offer; the
      // Family Membership has no monthly price anywhere.
      expect(text.replace(/\/family\/month/g, "")).not.toMatch(/\/month|a month/i);
    }
    for (const canPay of [true, false]) {
      const page = storefrontPage({ checkoutAvailable: canPay, trialsOpen: true }).replace(/<[^>]+>/g, "").replace(/\s+/g, " ");
      expect(page).toContain(founding);
      expect(page).toContain(regular);
      expect(page.toLowerCase()).toContain(publishedFigure("child cap", /Up to \w+ children/g, identity).toLowerCase());
      expect(page).not.toMatch(/save \$|\/month|a month|monthly/i);
      expect(page).toContain("no card required");
    }
  });

  it("shows the founding price and the price after the first 100, before tax, and no monthly offer (entries 69, 70)", () => {
    expect(FOUNDING_PRICE_CENTS).toBe(199_900);
    expect(ANNUAL_PRICE_CENTS).toBe(259_900);
    for (const canPay of [true, false]) {
      const page = storefrontPage({ checkoutAvailable: canPay });
      const text = page.replace(/<[^>]+>/g, "").replace(/\s+/g, " ");
      expect(text).toContain("Founding families: $1,999 a year, kept while you renew.");
      expect(text).toContain("After the first 100: $2,599 a year.");
      expect(page).not.toMatch(/\/month|a month|monthly/i);
      expect(page).not.toContain("$199");
      expect(page).not.toMatch(/Save \$/);
      expect(page).not.toContain("first year");
      expect(page).toContain("Prices are before tax");
    }
  });

  it("names the deposit and its balance in plain words only where a deposit can be paid, which is nowhere yet", () => {
    expect(DEPOSIT_CENTS).toBe(99_900);
    expect(BALANCE_CENTS).toBe(100_000);
    expect(storefrontPage()).not.toContain('id="deposit-option"');
    expect(storefrontPage({ checkoutAvailable: true })).not.toContain("deposit");
    const opened = storefrontPage({ checkoutAvailable: true, depositAvailable: true });
    expect(opened).toContain("You can start with a $999 deposit. The $1,000 balance is due seven days before your onboarding date.");
  });

  /**
   * TRIAL_DAYS remains the signed license contract. Preserve the storefront's
   * trial check without requiring the inquiry-only launch page to advertise
   * a trial or rate. This marketing change does not change billing behavior.
   */
  it("renders the trial term from TRIAL_DAYS without advertising it on the inquiry page", () => {
    const page = storefrontPage({ trialsOpen: true });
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
    // The deploy workflow's live check looks for this sentence.
    expect(page).toContain("Paid membership is not open yet");
  });

  it("with trials and checkout both closed, offers neither and links to the inquiry form", async () => {
    const page = await handleStorefront(new Request("https://license.example.com/"), makeEnv({ STRIPE_CHECKOUT_LOOKUP_KEYS: "" })).text();
    expect(page).toContain("Bede is not open for sign-up yet");
    expect(page).toContain(`href="${SITE}/inquire/?audience=homeschool">Contact us about Bede`);
    expect(page).toContain("These are the prices we plan to charge when sign-up opens.");
    expect(page).not.toMatch(/trial-form|\/v1\/trial|<script|start free trial|no card|license key/i);
    // Nothing but the exact setting opens the trial.
    for (const [value, open] of [["enabled", true], ["", false], ["true", false], [undefined, false]] as const) {
      const html = await handleStorefront(new Request("https://license.example.com/"), makeEnv({ FAMILY_TRIALS: value })).text();
      expect(html.includes('id="trial-form"'), String(value)).toBe(open);
    }
  });

  it("with checkout open and trials closed, sells the membership without saying sign-up is closed", () => {
    const page = storefrontPage({ checkoutAvailable: true });
    expect(page).toContain('id="subscribe"');
    expect(page).toContain('params.get("welcome")');
    expect(page).toContain("Free trials are not open yet.");
    expect(page).not.toMatch(/not open for sign-up|trial-form/);
  });

  it("shows Subscribe only with the plan opened by lookup key and a Stripe key", async () => {
    const page = (env: Partial<Env>) => handleStorefront(new Request("https://license.example.com/"), makeEnv(env)).text();
    expect(await page({})).toContain('id="subscribe"');
    expect(await page({ STRIPE_SECRET_KEY: "" })).not.toContain('id="subscribe"'); // a trial-only deployment
    expect(await page({ STRIPE_CHECKOUT_LOOKUP_KEYS: "" })).not.toContain('id="subscribe"'); // production as it ships
    // A lookup key pricing.json does not sell by checkout opens nothing.
    expect(await page({ STRIPE_CHECKOUT_LOOKUP_KEYS: "bede_family_monthly" })).not.toContain('id="subscribe"');
  });

  it("tells a family to download and install Bede, never to run a command", () => {
    for (const canPay of [true, false]) {
      const page = storefrontPage({ checkoutAvailable: canPay, trialsOpen: true });
      expect(page).not.toContain("make setup");
      expect(page).not.toContain("Parent Setup");
      expect(page).toContain("Download and install Bede");
    }
  });

  it("posts the trial form to /v1/trial — an email field, never a card field", () => {
    const page = storefrontPage({ trialsOpen: true });
    expect(page).toContain('id="trial-form"');
    expect(page).toContain("/v1/trial");
    expect(page).toContain('type="email"');
    expect(page.toLowerCase()).not.toContain('type="password"');
    expect(page.toLowerCase()).not.toContain("card number");
  });

  it("welcomes a successful checkout back at /?welcome=1, and only where checkout is open", () => {
    expect(storefrontPage()).toContain('id="welcome"');
    expect(storefrontPage()).toContain("We are checking your payment");
    expect(storefrontPage()).not.toContain("Thank you. Your membership is active.");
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
      const page = storefrontPage({ checkoutAvailable: canPay, trialsOpen: true });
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

describe("/checkout/family-annual", () => {
  it("answers 503 checkout_not_configured while no lookup key is open, and never calls Stripe", async () => {
    const response = await handleFamilyAnnualCheckout(checkoutRequest(), makeEnv({ STRIPE_CHECKOUT_LOOKUP_KEYS: "" }), createSlidingWindowLimiter());
    expect(response.status).toBe(503);
    expect(await response.json()).toEqual({ error: "checkout_not_configured" });
    expect(stripe.calls).toEqual([]);
  });

  it("refuses checkout, and never calls Stripe, when the key is in the other mode from the deployment", async () => {
    for (const env of [
      makeEnv({ STRIPE_SECRET_KEY: "sk_test_x", BEDE_ENVIRONMENT: "production" }),
      makeEnv({ STRIPE_SECRET_KEY: "sk_live_x", BEDE_ENVIRONMENT: "staging" }),
    ]) {
      const response = await handleFamilyAnnualCheckout(checkoutRequest(), env, createSlidingWindowLimiter());
      expect(response.status).toBe(503);
      expect(await response.json()).toEqual({ error: "checkout_not_configured" });
      expect(checkoutAvailable(env)).toBe(false);
    }
    expect(stripe.calls).toEqual([]);
    expect(checkoutAvailable(makeEnv({ STRIPE_SECRET_KEY: "sk_live_x", BEDE_ENVIRONMENT: "production" }))).toBe(true);
  });

  it("refuses while the product tax code is unset or malformed, and never calls Stripe", async () => {
    for (const code of [undefined, "", "  ", "txcd_123", "10000000"]) {
      for (const method of ["GET", "POST"]) {
        const req = method === "GET" ? new Request("https://license.example.com/checkout/family-annual") : checkoutRequest();
        const response = await handleFamilyAnnualCheckout(req, makeEnv({ STRIPE_PRODUCT_TAX_CODE: code }), createSlidingWindowLimiter());
        expect(response.status, `${method} ${code}`).toBe(503);
        expect(await response.json()).toEqual({ error: "tax_not_configured" });
      }
    }
    expect(stripe.calls).toEqual([]);
  });

  it("GET shows the billing-address form, which posts back here and states that prices are before tax", async () => {
    const response = await handleFamilyAnnualCheckout(new Request("https://license.example.com/checkout/family-annual"), makeEnv(), createSlidingWindowLimiter());
    expect(response.status).toBe(200);
    const page = await response.text();
    expect(page).toContain('<form class="lic-card" id="address-form" method="post" action="/checkout/family-annual">');
    for (const name of ["email", "line1", "city", "state", "postal_code"]) expect(page).toContain(`name="${name}"`);
    for (const state of ["AL", "DC", "WY"]) expect(page).toContain(`<option value="${state}">`);
    expect(page).toContain("Prices are before tax");
    expect(stripe.calls).toEqual([]);
  });

  it("refuses an address it cannot use (400) before any Stripe call", async () => {
    for (const fields of [
      { ...SAMPLE_ADDRESS, email: "nope" },
      { ...SAMPLE_ADDRESS, state: "ZZ" },
      { ...SAMPLE_ADDRESS, state: "PR" },
      { ...SAMPLE_ADDRESS, postal_code: "123" },
      { ...SAMPLE_ADDRESS, line1: "" },
    ]) {
      const response = await handleFamilyAnnualCheckout(checkoutRequest(fields), makeEnv(), createSlidingWindowLimiter());
      expect(response.status).toBe(400);
      expect(await response.json()).toEqual({ error: "address_invalid" });
    }
    expect(stripe.calls).toEqual([]);
  });

  it("answers 503 when Stripe has no active price with the plan's lookup key, and creates no session", async () => {
    stripe.prices = [];
    const response = await handleFamilyAnnualCheckout(checkoutRequest(), makeEnv(), createSlidingWindowLimiter());
    expect(response.status).toBe(503);
    expect(stripe.sessions).toEqual([]);
  });

  for (const [what, change] of [
    ["amount", { unit_amount: 259_900 }],
    ["currency", { currency: "eur" }],
    ["interval", { recurring: { interval: "month", interval_count: 1 } }],
    ["tax behaviour", { tax_behavior: "inclusive" }],
    ["product tax code", { tax_code: "txcd_99999999" }],
  ] as const) {
    it(`refuses (503) a price whose ${what} differs from pricing.json, and creates no session`, async () => {
      stripe.prices = [foundingFakePrice(change), annualFakePrice()];
      const response = await handleFamilyAnnualCheckout(checkoutRequest(), makeEnv(), createSlidingWindowLimiter());
      expect(response.status).toBe(503);
      expect(stripe.sessions).toEqual([]);
      expect(stripe.taxCalculations).toEqual([]);
    });
  }

  it("answers a BROWSER with a page, not JSON, while unconfigured", async () => {
    const req = new Request("https://license.example.com/checkout/family-annual", { headers: { accept: "text/html,application/xhtml+xml" } });
    const response = await handleFamilyAnnualCheckout(req, makeEnv({ STRIPE_CHECKOUT_LOOKUP_KEYS: "" }), createSlidingWindowLimiter());
    expect(response.status).toBe(503);
    expect(response.headers.get("content-type")).toContain("text/html");
    expect(response.headers.get("content-security-policy")).toContain("default-src 'none'");
    const body = await response.text();
    expect(body).toContain("Nothing was charged");
    expect(body).toContain(`${SITE}/inquire/?audience=homeschool`);
    expect(body).not.toMatch(/trial/i);
  });

  it("answers a BROWSER with a page when Stripe fails or the visitor is rate-limited, never raw JSON", async () => {
    const html = { accept: "text/html", "cf-connecting-ip": "203.0.113.12" };
    stripe.prices = null as never; // prices.list throws
    const failed = await handleFamilyAnnualCheckout(checkoutRequest(SAMPLE_ADDRESS, html), makeEnv(), createSlidingWindowLimiter());
    expect(failed.status).toBe(502);
    expect(failed.headers.get("content-type")).toContain("text/html");
    expect(await failed.text()).toContain("Checkout could not be started");

    const limiter = createSlidingWindowLimiter();
    let last: Response | undefined;
    for (let i = 0; i < 12; i++) {
      last = await handleFamilyAnnualCheckout(checkoutRequest(SAMPLE_ADDRESS, { ...html, "cf-connecting-ip": "203.0.113.13" }), makeEnv(), limiter);
    }
    expect(last!.status).toBe(429);
    expect(last!.headers.get("content-type")).toContain("text/html");
    expect(await last!.text()).toContain("Too many attempts");
  });

  it("keeps answering JSON to a non-browser caller on a Stripe failure", async () => {
    stripe.prices = null as never;
    const response = await handleFamilyAnnualCheckout(checkoutRequest(), makeEnv(), createSlidingWindowLimiter());
    expect(response.status).toBe(502);
    expect(await response.json()).toEqual({ error: "checkout_session_failed" });
  });

  it("works out tax at the address, then creates a taxed subscription session on the plan's own price with no coupon, tagged with its plan", async () => {
    const response = await handleFamilyAnnualCheckout(checkoutRequest(), makeEnv(), createSlidingWindowLimiter());
    expect(response.status).toBe(200);
    expect(await response.json()).toMatchObject({
      session_url: "https://checkout.stripe.com/c/pay/cs_test_fake",
      subtotal_cents: 199_900,
      tax_cents: 9_995,
      total_cents: 209_895,
      tax_status: "taxed",
      destination: "US-TX",
    });
    expect(stripe.calls).toContain("prices.list bede_family_founding_annual");
    expect(stripe.calls.some((c) => c.startsWith("coupons"))).toBe(false);
    expect(stripe.taxCalculations[0]).toMatchObject({
      currency: "usd",
      line_items: [{ amount: 199_900, tax_code: SAMPLE_TAX_CODE, tax_behavior: "exclusive" }],
      customer_details: { address: { state: "TX", country: "US", postal_code: "78701" }, address_source: "billing" },
    });
    expect(stripe.customers[0]).toMatchObject({ email: "family@example.com", address: { state: "TX", country: "US" } });
    expect(stripe.sessions).toHaveLength(1);
    expect(stripe.sessions[0]).toMatchObject({
      mode: "subscription",
      customer: "cus_new_1",
      customer_update: { address: "never" },
      billing_address_collection: "auto",
      automatic_tax: { enabled: true },
      line_items: [{ price: "price_live_founding", quantity: 1 }],
      subscription_data: { metadata: { bede_plan: "family_founding_annual", bede_tax_status: "taxed", bede_tax_destination: "US-TX" } },
      success_url: "https://license.example.com/?welcome=1",
      cancel_url: "https://license.example.com/",
    });
    expect(stripe.sessions[0]).not.toHaveProperty("discounts");
  });

  it("the address form and the total page use the founding-price wording, never a first-year price", () => {
    const flat = (html: string) => html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
    expect(flat(addressFormPage(foundingPlan()))).toContain("Founding families: $1,999 a year, kept while you renew. Prices are before tax.");
    expect(flat(addressFormPage(standardPlan()))).toContain("After the first 100 families: $2,599 a year. Prices are before tax.");
    const decision = { status: "taxed", destination: "US-TX", taxCents: 0, totalCents: 0, reasons: [], obligation: "required", blockReason: null } as const;
    expect(flat(totalPage(standardPlan(), decision, "https://x/"))).toContain("renews at $2,599 a year plus any tax due then.");
    for (const page of [addressFormPage(foundingPlan()), addressFormPage(standardPlan()), totalPage(foundingPlan(), decision, "https://x/"), totalPage(standardPlan(), decision, "https://x/")]) {
      expect(page).not.toMatch(/first year|then \$2,599/i);
    }
  });

  it("shows a browser the tax line and the total, with a link to Stripe, before anything is paid", async () => {
    const response = await handleFamilyAnnualCheckout(checkoutRequest(SAMPLE_ADDRESS, { accept: "text/html" }), makeEnv(), createSlidingWindowLimiter());
    expect(response.status).toBe(200);
    const page = await response.text();
    expect(page).toContain('<span id="subtotal">$1,999</span>');
    expect(page).toContain('Tax (TX): <span id="tax-line">$99.95</span>');
    expect(page).toContain('Total today: <span id="total">$2,098.95</span>');
    expect(page).toContain("renews at $1,999 a year plus any tax due then, while you keep renewing");
    expect(page).not.toMatch(/first year/i);
    expect(page).toContain('href="https://checkout.stripe.com/c/pay/cs_test_fake"');
  });

  it("trips its per-IP limit (10/hour) without creating sessions", async () => {
    let now = 1_700_000_000_000;
    const limiter = createSlidingWindowLimiter(() => now);
    for (let i = 0; i < 10; i++) {
      expect((await handleFamilyAnnualCheckout(checkoutRequest(), makeEnv(), limiter)).status).toBe(200);
    }
    expect((await handleFamilyAnnualCheckout(checkoutRequest(), makeEnv(), limiter)).status).toBe(429);
    expect(stripe.sessions).toHaveLength(10);
    now += 3_600_000 + 1;
    expect((await handleFamilyAnnualCheckout(checkoutRequest(), makeEnv(), limiter)).status).toBe(200);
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
  ["families, trials open", storefrontPage({ checkoutAvailable: false, trialsOpen: true })],
  ["schools", schoolsPage()],
  ["checkout not open", checkoutUnavailablePage("unconfigured")],
  ["checkout busy", checkoutUnavailablePage("busy")],
  ["checkout failed", checkoutUnavailablePage("failed")],
  ["families, deposit shown", storefrontPage({ checkoutAvailable: true, depositAvailable: true })],
  ["billing address form, founding", addressFormPage(foundingPlan())],
  ["billing address form, standard", addressFormPage(standardPlan())],
  ["total, standard", totalPage(standardPlan(), { status: "taxed", destination: "US-TX", taxCents: 12_345, totalCents: 272_245, reasons: ["standard_rated"], obligation: "required", blockReason: null }, "https://checkout.stripe.com/x")],
  ["total, taxed", totalPage(familyPlanForCopy(), { status: "taxed", destination: "US-TX", taxCents: 12_345, totalCents: 212_245, reasons: ["standard_rated"], obligation: "required", blockReason: null }, "https://checkout.stripe.com/x")],
  ["total, established zero", totalPage(familyPlanForCopy(), { status: "established_zero", destination: "US-OR", taxCents: 0, totalCents: 199_900, reasons: ["not_subject_to_tax"], obligation: "unresolved", blockReason: null }, "https://checkout.stripe.com/x")],
];

function familyPlanForCopy() {
  return foundingPlan();
}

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

  it("sends a co-op to the co-op inquiry and a family to the family inquiry", () => {
    const page = storefrontPage({ checkoutAvailable: false });
    expect(page).toContain(`${SITE}/inquire/?audience=coop`);
    expect(page).toContain(`${SITE}/inquire/?audience=homeschool`);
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
