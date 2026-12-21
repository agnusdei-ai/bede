/**
 * The licensing pages, reached from agnusdei.ai's two paths:
 *
 *   GET /         families and homeschool co-ops (from agnusdei.ai/homeschool/):
 *                 the 30-day free trial, the paid membership card only when
 *                 this deployment can take a payment, and the co-op inquiry.
 *   GET /schools  private and charter schools (from agnusdei.ai/schools/):
 *                 no self-service license; the school inquiry and the pilot's
 *                 current limits, as agnusdei.ai/schools/ states them.
 *   GET /checkout/family-annual  a subscription-mode Stripe Checkout Session,
 *                 303 to it: the ONE subscribe path, never a processor picker.
 *
 * Look: the same as agnusdei.ai. The pages load agnusdei.ai's own stylesheets
 * and use its header, navigation and footer markup, so the two cannot drift.
 * Those are first-party requests to agnusdei.ai only (CSP style-src/img-src);
 * nothing goes to anyone else. If agnusdei.ai is unreachable the inline
 * styles below keep the page readable.
 *
 * Copy rules (owner direction 2026-12-16, "non-AI verbose"; enforced by
 * test/routes/storefront.test.ts over the visible text and the form's
 * messages): short plain sentences, at most 25 words; no em dashes; no
 * exclamation marks; none of the stock filler words listed in that test;
 * every figure comes from code (TRIAL_DAYS, the trial's six children) or the
 * pricing reference, and nothing is offered that does not work today.
 *
 * After paying, Stripe returns the family to /?welcome=1, which shows the
 * "check your email" banner. That banner exists only where checkout is open.
 * The license key itself never appears in a browser, only in the inbox.
 */

import type { Env } from "../types";
import type { SlidingWindowLimiter } from "../ratelimit";
import { RATE_LIMITS, clientIp, rateLimitedResponse } from "../ratelimit";
import { SUPPORT_EMAIL } from "../onboarding";
import { TRIAL_CHILDREN as TRIAL_CHILDREN_COUNT, TRIAL_DAYS } from "../license/issue";
import { annualSavingCents, countWord, dollars, familyPlan, openCheckoutPlans, PLAN_METADATA_KEY, type Plan } from "../pricing";
import { stripeClient, stripeKeyAllowed } from "../stripe_client";
import { priceMismatches } from "./health";

/** agnusdei.ai, where both paths start and whose theme these pages share. */
export const SITE = "https://agnusdei.ai";

/** The stylesheets agnusdei.ai/homeschool/ loads for its header, footer and
 * theme, in the same order. */
export const SITE_STYLESHEETS = [
  "/assets/site.css",
  "/assets/classical-offers.css",
  "/assets/cohesive-theme.css",
  "/assets/streamlined.css",
] as const;

/** The trial's household cap as page copy writes it ("six"): the number
 * src/license/issue.ts signs, from pricing.json's license_terms.trial. */
export const TRIAL_CHILDREN = countWord(TRIAL_CHILDREN_COUNT);

/** Family Membership prices, from src/pricing.json (docs/DECISIONS.md entries
 * 10 and 67). The saving is computed, never typed, and the test checks all
 * three against docs/marketing/membership-pricing.html. */
export const ANNUAL_PRICE_CENTS = familyPlan("annual").amount_cents;
export const MONTHLY_PRICE_CENTS = familyPlan("monthly").amount_cents;
export const ANNUAL_SAVING_CENTS = annualSavingCents();

export { dollars };

/** Security headers for the rendered pages. Typed as Record<string, string>
 * (a member of the HeadersInit union) because the test typecheck compiles
 * this file under node types, where the DOM type NAME does not exist. */
export function pageHeaders(): Record<string, string> {
  return {
    "content-type": "text/html; charset=utf-8",
    "content-security-policy": [
      "default-src 'none'",
      `style-src 'unsafe-inline' ${SITE}`,
      `img-src ${SITE}`,
      "script-src 'unsafe-inline'",
      "connect-src 'self'",
      "base-uri 'none'",
      "form-action 'self'",
      "frame-ancestors 'none'",
    ].join("; "),
    "referrer-policy": "no-referrer",
    "x-content-type-options": "nosniff",
  };
}

/** The checkout this deployment opens for a plan, or null. A plan opens when
 * pricing.json allows checkout, STRIPE_CHECKOUT_LOOKUP_KEYS names its lookup
 * key, and the Stripe key is in this deployment's mode. Otherwise the page
 * offers only what works (the trial). */
export function openCheckout(
  env: Pick<Env, "STRIPE_SECRET_KEY" | "STRIPE_CHECKOUT_LOOKUP_KEYS" | "BEDE_ENVIRONMENT">,
  planId: string,
): Plan | null {
  if (!stripeKeyAllowed(env)) return null;
  return openCheckoutPlans(env).find((plan) => plan.id === planId) ?? null;
}

export function checkoutAvailable(
  env: Pick<Env, "STRIPE_SECRET_KEY" | "STRIPE_CHECKOUT_LOOKUP_KEYS" | "BEDE_ENVIRONMENT">,
): boolean {
  return openCheckout(env, "family_annual") !== null;
}

export type LicensingPath = "families" | "schools" | "none";

/** agnusdei.ai's header and footer links, in its order (site/index.html;
 * test/routes/storefront.test.ts fails when they differ). */
export const NAV = [
  ["/schools/", "For Schools"],
  ["/homeschool/", "For Homeschool"],
  ["/#human-led", "Our Approach"],
  ["/bede/tour/", "Bede overview"],
  ["/bede/", "Launch demo"],
] as const;

export const FOOTER = [
  ["/", "Home"],
  ["/schools/", "For Schools"],
  ["/homeschool/", "For Homeschool"],
  ["/educators/", "For Educators"],
  ["/faq/", "FAQ"],
  ["/research/", "Research &amp; Findings"],
  ["/privacy/", "Privacy"],
  ["/bede/tour/", "Bede overview"],
  ["/bede/", "Launch Bede demo"],
  ["/survey/", "Share your experience"],
  ["/inquire/", "Plan your engagement"],
] as const;

/** Licensing-only components, drawn in agnusdei.ai's own variables (with
 * fallbacks for when its stylesheets cannot load). */
const LOCAL_STYLE = `
  body { margin: 0; background: var(--bede-paper, #fbf8f1); color: var(--bede-ink, #1b2b3b);
    font-family: Georgia, Cambria, "Times New Roman", serif; line-height: 1.7; }
  .lic { max-width: 46rem; margin: 0 auto; padding: 2.5rem 1.25rem 3.5rem; }
  .lic-paths { display: flex; flex-wrap: wrap; gap: .5rem; margin: 0 0 2rem; }
  .lic-paths a { font-family: system-ui, -apple-system, "Segoe UI", sans-serif; font-size: .95rem;
    padding: .45rem .9rem; border: 1px solid var(--bede-rule, #d9d0c0); border-radius: 999px;
    color: var(--bede-ink, #1b2b3b); text-decoration: none; }
  .lic-paths a[aria-current="page"] { background: var(--bede-ink, #1b2b3b); border-color: var(--bede-ink, #1b2b3b);
    color: var(--bede-paper, #fbf8f1); }
  .lic .eyebrow { font: 600 .72rem/1.8 system-ui, -apple-system, "Segoe UI", sans-serif;
    letter-spacing: .14em; text-transform: uppercase; color: var(--bede-gold, #92703b); margin: 0; }
  .lic h1 { font-size: clamp(1.8rem, 4vw, 2.4rem); line-height: 1.2; margin: .3rem 0 .6rem; }
  .lic h2 { font-size: 1.25rem; line-height: 1.3; margin: 0 0 .4rem; }
  .lic .lede { font-size: 1.1rem; color: var(--bede-ink-soft, #394957); margin: 0 0 1.75rem; }
  .lic-card { background: #fff; border: 1px solid var(--bede-rule, #d9d0c0); border-radius: 12px;
    padding: 1.5rem; margin: 0 0 1.25rem; box-shadow: var(--bede-shadow, none); }
  .lic-card.quiet { background: var(--bede-paper-warm, #f2ecdf); box-shadow: none; }
  .lic .amount { font-size: 2rem; margin: .2rem 0 0; }
  .lic-prices { display: grid; grid-template-columns: repeat(auto-fit, minmax(12rem, 1fr)); gap: 1rem; margin: 1rem 0 .25rem; }
  .lic-price { border: 1px solid var(--bede-rule, #d9d0c0); border-radius: 10px; padding: .9rem 1rem; }
  .lic-price p { margin: 0; }
  .lic .per, .lic .fine { color: var(--bede-muted, #536067); }
  .lic .fine { font-size: .95rem; margin: .75rem 0 0; }
  .lic ul, .lic ol { margin: .5rem 0 0; padding-left: 1.25rem; }
  .lic li { margin: .3rem 0; }
  .lic label { display: block; font-family: system-ui, -apple-system, "Segoe UI", sans-serif; font-size: .95rem; margin: 0 0 .35rem; }
  .lic input[type="email"] { width: 100%; padding: .75rem .9rem; border: 1px solid var(--bede-rule, #d9d0c0);
    border-radius: 8px; font: inherit; background: var(--bede-paper, #fbf8f1); color: inherit; }
  .lic .cta { display: inline-block; margin-top: .9rem; padding: .8rem 1.4rem; border: 1px solid var(--bede-ink, #1b2b3b);
    border-radius: 999px; background: var(--bede-ink, #1b2b3b); color: var(--bede-paper, #fbf8f1);
    font: 600 1rem/1.2 system-ui, -apple-system, "Segoe UI", sans-serif; text-decoration: none; cursor: pointer; }
  .lic .cta:hover { background: var(--bede-forest-deep, #304333); border-color: var(--bede-forest-deep, #304333); }
  .lic .cta[disabled] { opacity: .6; cursor: wait; }
  .lic .text-link { color: var(--bede-forest-deep, #304333); font-weight: 600; }
  .lic .banner { background: var(--bede-paper-warm, #f2ecdf); border-left: 4px solid var(--bede-gold, #92703b);
    padding: .9rem 1rem; margin: 0 0 1.5rem; display: none; }
  .lic .banner.on { display: block; }
  .lic .result { display: none; margin-top: .9rem; padding: .75rem .9rem; border-radius: 8px; background: var(--bede-paper-warm, #f2ecdf); }
  .lic .result.on { display: block; }
  .lic .result.err { color: var(--bede-alert, #7e4137); }
  .classical-brand img { width: 54px; height: 54px; }
`;

/** The shared page: agnusdei.ai's stylesheets, header and footer around
 * `body`. `path` marks which of the two licensing paths is current. */
export function licensingLayout(input: { title: string; path: LicensingPath; body: string; script?: string }): string {
  const nav = NAV.map(([href, label]) =>
    href === "/bede/"
      ? `<a class="nav-demo" href="${SITE}${href}" target="_blank" rel="noopener noreferrer">${label}</a>`
      : `<a href="${SITE}${href}">${label}</a>`).join("\n      ");
  const footer = FOOTER.map(([href, label]) => `<a href="${SITE}${href}">${label}</a>`).join("\n        ");
  const paths = input.path === "none"
    ? ""
    : `<nav class="lic-paths" aria-label="Who this page is for">
    <a href="/"${input.path === "families" ? ' aria-current="page"' : ""}>Families and co-ops</a>
    <a href="/schools"${input.path === "schools" ? ' aria-current="page"' : ""}>Private and charter schools</a>
  </nav>`;
  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>${input.title}</title>
<link rel="icon" type="image/png" href="${SITE}/assets/favicon.png">
${SITE_STYLESHEETS.map((sheet) => `<link rel="stylesheet" href="${SITE}${sheet}">`).join("\n")}
<style>${LOCAL_STYLE}</style>
</head>
<body class="classical-offers bede-theme">
<a class="skip-link" href="#main-content">Skip to content</a>
<header class="classical-header">
  <a class="classical-brand" href="${SITE}/" aria-label="Agnus Dei Technologies home">
    <img src="${SITE}/assets/agnus-dei-logo.png" alt="" width="54" height="54">
    <span>AGNUS DEI<small>TECHNOLOGIES</small></span>
  </a>
  <nav class="classical-nav" aria-label="Main navigation">
      ${nav}
  </nav>
</header>
<main id="main-content" class="lic">
  ${paths}
${input.body}
</main>
<footer>
  <nav class="footer-links" aria-label="Footer navigation">
        ${footer}
  </nav>
  <p class="footer-copyright">&copy; 2026 Agnus Dei Technologies, LLC. All rights reserved.</p>
</footer>
${input.script ? `<script>${input.script}</script>` : ""}
</body>
</html>`;
}

/** What the trial form says back, keyed by the trial endpoint's answer.
 * Exported so the copy rules are checked against it. */
export const TRIAL_MESSAGES = {
  issued: "Check your email. Your license key is on its way. It can take a few minutes, so look in spam too. Your trial ends on ",
  delayed: "Your trial is set up. Our email did not go out yet, and we keep trying. You can also press the button again in two minutes. Your trial ends on ",
  alreadyActive: `This email already has a trial. To get its key again, write to ${SUPPORT_EMAIL}. That trial ends on `,
  busy: "Too many tries from this network. Wait a few minutes and try again.",
  badEmail: "That email address does not look right. Check it and try again.",
  serverError: "Something went wrong on our side. Try again in a few minutes.",
  networkError: "We could not reach the server. Check your connection and try again.",
} as const;

function trialScript(canPay: boolean): string {
  const m = JSON.stringify(TRIAL_MESSAGES);
  return `
(function () {
  var M = ${m};
  ${canPay ? `var params = new URLSearchParams(location.search);
  if (params.get("welcome") === "1") {
    document.getElementById("welcome").className = "banner on";
    history.replaceState(null, "", "/");
  }` : ""}
  var form = document.getElementById("trial-form");
  var result = document.getElementById("trial-result");
  var button = document.getElementById("trial-submit");
  function show(text, ok) {
    result.textContent = text;
    result.className = "result on" + (ok ? "" : " err");
  }
  form.addEventListener("submit", function (event) {
    event.preventDefault();
    var email = document.getElementById("trial-email").value.trim();
    if (!email || email.indexOf("@") < 1) { show(M.badEmail, false); return; }
    button.disabled = true;
    fetch("/v1/trial", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ email: email }),
    }).then(function (response) {
      return response.json().then(function (body) { return { status: response.status, body: body }; });
    }).then(function (answered) {
      var s = answered.body && answered.body.status;
      var until = (answered.body && answered.body.expires) + ".";
      if (answered.status === 200 && s === "trial_issued") show(M.issued + until, true);
      else if (answered.status === 200 && s === "trial_created_email_delayed") show(M.delayed + until, true);
      else if (answered.status === 200 && s === "already_active") show(M.alreadyActive + until, true);
      else if (answered.status === 429) show(M.busy, false);
      else if (answered.status === 400) show(M.badEmail, false);
      else show(M.serverError, false);
    }).catch(function () {
      show(M.networkError, false);
    }).finally(function () {
      button.disabled = false;
    });
  });
})();`;
}

/** licensing.agnusdei.ai/: families and homeschool co-ops. */
export function storefrontPage(options: { checkoutAvailable?: boolean } = {}): string {
  const canPay = options.checkoutAvailable ?? true;
  const annual = dollars(ANNUAL_PRICE_CENTS);
  const monthly = dollars(MONTHLY_PRICE_CENTS);
  const saving = dollars(ANNUAL_SAVING_CENTS);
  const membership = `
  <section class="lic-card" aria-labelledby="family-heading">
    <h2 id="family-heading">Family Membership</h2>
    <p>One price for the household, for up to six children.</p>
    <div class="lic-prices">
      <div class="lic-price">
        <p class="eyebrow">Annual</p>
        <p class="amount">${annual}<span class="per">/year</span></p>
        <p class="per">Save ${saving} a year</p>
      </div>
      <div class="lic-price">
        <p class="eyebrow">Monthly</p>
        <p class="amount">${monthly}<span class="per">/month</span></p>
        <p class="per">${dollars(MONTHLY_PRICE_CENTS * 12)} over a year</p>
      </div>
    </div>
    ${canPay
      ? `<a class="cta" id="subscribe" href="/checkout/family-annual">Subscribe for ${annual}/year</a>
    <p class="fine">Secure checkout by Stripe.</p>`
      : `<p class="fine" id="membership-not-open">Paid membership is not open yet. Start with the free trial above.</p>`}
  </section>`;
  const afterTrial = canPay
    ? "When the trial ends, lessons stop until you subscribe or apply a license."
    : "When the trial ends, lessons stop until a license is applied.";
  const body = `
  ${canPay ? `<div id="welcome" class="banner" role="status">Thank you. Your membership is active. Your license key and the download link are on their way to the email you used at checkout.</div>` : ""}
  <p class="eyebrow">Bede for homeschool families and co-ops</p>
  <h1>Start your ${TRIAL_DAYS}-day free trial</h1>
  <p class="lede">For one household with up to ${TRIAL_CHILDREN} children. Free for ${TRIAL_DAYS} days, no card required. Your license key arrives by email.</p>

  <section class="lic-card" aria-labelledby="trial-heading">
    <h2 id="trial-heading">Get your trial key</h2>
    <form id="trial-form" novalidate>
      <label for="trial-email">Email address for your license key</label>
      <input id="trial-email" name="email" type="email" placeholder="you@example.com" autocomplete="email" required>
      <button class="cta" id="trial-submit" type="submit">Start free trial</button>
    </form>
    <div id="trial-result" class="result" role="status"></div>
    <p class="fine">${afterTrial}</p>
  </section>
${membership}
  <section class="lic-card quiet" aria-labelledby="how-heading">
    <h2 id="how-heading">How it works</h2>
    <ol>
      <li>Enter your email above. Your license key arrives within a few minutes.</li>
      <li>Download and install Bede from the link in that email.</li>
      <li>When Bede asks for a license key, paste the one from the email.</li>
    </ol>
    <p class="fine">Bede runs on your own computer at home.</p>
  </section>

  <section class="lic-card quiet" aria-labelledby="coop-heading">
    <h2 id="coop-heading">Running a co-op?</h2>
    <p>A household trial covers one family. Co-ops arrange a separate offer with us.</p>
    <a class="text-link" href="${SITE}/inquire/?audience=coop">Send a co-op inquiry <span aria-hidden="true">&rarr;</span></a>
  </section>

  <p class="fine">Questions? Email <a class="text-link" href="mailto:${SUPPORT_EMAIL}">${SUPPORT_EMAIL}</a>.</p>`;
  return licensingLayout({
    title: "Start your free trial | Bede for homeschool families and co-ops",
    path: "families",
    body,
    script: trialScript(canPay),
  });
}

/** licensing.agnusdei.ai/schools: private and public charter schools. Nothing
 * here issues a license: schools are licensed by agreement, as
 * agnusdei.ai/schools/ says. */
export function schoolsPage(): string {
  const body = `
  <p class="eyebrow">Bede for private and charter schools</p>
  <h1>School licenses are arranged with us directly</h1>
  <p class="lede">Schools do not use the household trial. Each campus needs its own license. Pricing is sent in reply to your inquiry.</p>

  <section class="lic-card" aria-labelledby="ask-heading">
    <h2 id="ask-heading">Request school pricing</h2>
    <p>Tell us your school name, number of campuses, learner estimates and setup needs. We reply by email.</p>
    <a class="cta" id="school-inquiry" href="${SITE}/inquire/?audience=charter_school">Request school pricing</a>
  </section>

  <section class="lic-card quiet" aria-labelledby="pilot-heading">
    <h2 id="pilot-heading">What the school pilot covers today</h2>
    <ul>
      <li>Teachers lead every demonstration and use example records, never real students' work.</li>
      <li>In the pilot, Bede does not tutor students directly.</li>
      <li>Real student data and direct tutoring need a signed agreement and separate approval.</li>
      <li>Public charter evaluations need a verified nondevotional academic scope.</li>
      <li>Hardware, taxes, system integrations and onsite setup are priced separately.</li>
    </ul>
    <p class="fine"><a class="text-link" href="${SITE}/schools/#school-questions">Read the school and charter FAQs <span aria-hidden="true">&rarr;</span></a></p>
  </section>

  <p class="fine">Questions? Email <a class="text-link" href="mailto:info@agnusdei.ai">info@agnusdei.ai</a>.</p>`;
  return licensingLayout({ title: "Bede for private and charter schools | Licensing", path: "schools", body });
}

/** Why checkout could not start, as a browser is told it. A page that links
 * to /checkout/family-annual (the retired agnusdei.ai chooser did, and a
 * future one may) sends a person here, not a script. */
export type CheckoutRefusal = "unconfigured" | "busy" | "failed";

const REFUSAL_COPY: Record<CheckoutRefusal, { title: string; body: string }> = {
  unconfigured: {
    title: "Online checkout is not open yet",
    body: "The Annual Family Membership cannot be bought online yet.",
  },
  busy: {
    title: "Too many attempts in a short time",
    body: "Please wait a minute, then try Subscribe again.",
  },
  failed: {
    title: "Checkout could not be started",
    body: "Something went wrong reaching our payment provider. Please try again in a few minutes.",
  },
};

/** The page itself. Nothing is charged or collected here; it points at the
 * trial, which needs no checkout at all. */
export function checkoutUnavailablePage(reason: CheckoutRefusal = "unconfigured"): string {
  const copy = REFUSAL_COPY[reason];
  return licensingLayout({
    title: `${copy.title} | Bede`,
    path: "none",
    body: `
  <h1>${copy.title}</h1>
  <p class="lede">Nothing was charged. ${copy.body}</p>
  <p>You can start the ${TRIAL_DAYS}-day free trial now. It needs no card.</p>
  <a class="cta" href="/#trial-form">Start the ${TRIAL_DAYS}-day free trial</a>`,
  });
}

const wantsHtml = (req: Request): boolean => (req.headers.get("accept") ?? "").includes("text/html");

function refusalPage(reason: CheckoutRefusal, status: number, extra: Record<string, string> = {}): Response {
  return new Response(checkoutUnavailablePage(reason), { status, headers: { ...pageHeaders(), ...extra } });
}

export function handleStorefront(
  req: Request,
  env: Pick<Env, "STRIPE_SECRET_KEY" | "STRIPE_CHECKOUT_LOOKUP_KEYS" | "BEDE_ENVIRONMENT">,
): Response {
  return new Response(storefrontPage({ checkoutAvailable: checkoutAvailable(env) }), { status: 200, headers: pageHeaders() });
}

export function handleSchools(): Response {
  return new Response(schoolsPage(), { status: 200, headers: pageHeaders() });
}

/** The Stripe price checkout sells for a plan, found by its lookup key, or
 * null when there is none or it differs from pricing.json in amount,
 * currency or cadence: a family is never charged a price the storefront does
 * not show. A Stripe error propagates. */
export async function priceIdForPlan(env: Env, plan: Plan): Promise<string | null> {
  if (plan.lookup_key === null) return null;
  const prices = await stripeClient(env).prices.list({ lookup_keys: [plan.lookup_key], active: true, limit: 1 });
  const price = prices.data[0];
  if (!price) return null;
  const live = {
    lookup_key: price.lookup_key ?? "",
    unit_amount: price.unit_amount ?? null,
    currency: price.currency,
    interval: price.recurring?.interval ?? null,
    interval_count: price.recurring?.interval_count ?? null,
  };
  if ((await priceMismatches([plan], async () => [live])).length > 0) {
    console.error(`[license-server] checkout: the Stripe price for ${plan.lookup_key} differs from pricing.json; refused`);
    return null;
  }
  return price.id;
}

export async function handleFamilyAnnualCheckout(
  req: Request,
  env: Env,
  limiter: SlidingWindowLimiter,
): Promise<Response> {
  return handleCheckout(req, env, limiter, "family_annual");
}

export async function handleCheckout(
  req: Request,
  env: Env,
  limiter: SlidingWindowLimiter,
  planId: string,
): Promise<Response> {
  const ip = clientIp(req);
  if (!limiter.check(ip, RATE_LIMITS.checkout)) {
    const refused = rateLimitedResponse(limiter, ip, RATE_LIMITS.checkout);
    if (!wantsHtml(req)) return refused;
    const retry = refused.headers.get("retry-after");
    return refusalPage("busy", refused.status, retry ? { "retry-after": retry } : {});
  }

  const plan = openCheckout(env, planId);
  if (plan === null) {
    // Not open on this deployment: say so plainly and never call Stripe.
    if (wantsHtml(req)) return refusalPage("unconfigured", 503, { "retry-after": "3600" });
    return Response.json({ error: "checkout_not_configured" }, { status: 503, headers: { "retry-after": "3600" } });
  }

  const origin = new URL(req.url).origin;
  let sessionUrl: string;
  try {
    const priceId = await priceIdForPlan(env, plan);
    if (priceId === null) {
      console.error(`[license-server] checkout: no usable Stripe price with lookup key ${plan.lookup_key}`);
      if (wantsHtml(req)) return refusalPage("unconfigured", 503, { "retry-after": "3600" });
      return Response.json({ error: "checkout_not_configured" }, { status: 503, headers: { "retry-after": "3600" } });
    }
    const session = await stripeClient(env).checkout.sessions.create({
      mode: "subscription",
      line_items: [{ price: priceId, quantity: 1 }],
      // The licence is issued from this tag, never from the price, so a
      // family on an older price is still issued (src/sync.ts).
      subscription_data: { metadata: { [PLAN_METADATA_KEY]: plan.id } },
      metadata: { [PLAN_METADATA_KEY]: plan.id },
      success_url: `${origin}/?welcome=1`,
      cancel_url: `${origin}/`,
    });
    if (!session.url) {
      if (wantsHtml(req)) return refusalPage("failed", 502);
      return Response.json({ error: "checkout_session_failed" }, { status: 502 });
    }
    sessionUrl = session.url;
  } catch (err) {
    console.error(
      `[license-server] checkout session creation failed: ${err instanceof Error ? err.message : String(err)}`,
    );
    if (wantsHtml(req)) return refusalPage("failed", 502);
    return Response.json({ error: "checkout_session_failed" }, { status: 502 });
  }

  return new Response(null, { status: 303, headers: { location: sessionUrl } });
}
