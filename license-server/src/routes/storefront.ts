import { householdFor } from "../household";
/**
 * The licensing pages, reached from agnusdei.ai's two paths:
 *
 *   GET /         families and homeschool co-ops (from agnusdei.ai/homeschool/):
 *                 the prices, and only what this deployment offers: the free
 *                 trial (FAMILY_TRIALS), the paid membership (checkout), or
 *                 neither, when it sends families to the inquiry form.
 *   GET /schools  private and charter schools (from agnusdei.ai/schools/):
 *                 no self-service license; the school inquiry and the pilot's
 *                 current limits, as agnusdei.ai/schools/ states them.
 *   GET  /checkout/family-annual  the billing-address form.
 *   POST /checkout/family-annual  tax worked out at that address (src/tax.ts),
 *                 then a page with the tax line and the total and a link to a
 *                 subscription-mode Stripe Checkout Session: the ONE subscribe
 *                 path, never a processor picker.
 *   /checkout/family-deposit      closed (503) until the deposit's mechanics
 *                 are decided.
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
 * The standard plan is bought in a buyer session (src/identity/buyer.ts):
 * email code, address and the parent's confirmation, total, Stripe. Stripe
 * returns the family to /account?paid=1, which shows the key as soon as the
 * payment is confirmed (src/routes/account.ts); it is emailed too.
 */

import type { Env } from "../types";
import type { SlidingWindowLimiter } from "../ratelimit";
import { RATE_LIMITS, clientIp, rateLimitedResponse } from "../ratelimit";
import { SUPPORT_EMAIL } from "../onboarding";
import { TRIAL_DAYS, trialsOpen } from "../license/issue";
import {
  DEPOSIT_PURCHASE_OPEN,
  dollars,
  FAMILY_PRICING,
  foundingPlan,
  openCheckoutPlans,
  PLAN_METADATA_KEY,
  standardPlan,
  unenforcedRestrictions,
  type Plan,
} from "../pricing";
import { CONTRACT_DAYS } from "../billing/contract_cancellation";
import { abandonCheckout, checkoutState, currentSubscription, pendingCheckout } from "../billing/membership";
import { buyerFor, type Buyer } from "../identity/buyer";
import { signInPage } from "./account";
import { stripeClient, stripeKeyAllowed } from "../stripe_client";
import { livePriceOf, priceMismatches } from "./health";
import { decideTax, isJurisdiction, productTaxCode, US_JURISDICTIONS, type BillingAddress, type TaxDecision } from "../tax";
import { maskEmail, newOperationId, record as recordBillingEvent } from "../audit/billing_events";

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

/** The trial's household cap, as src/license/issue.ts signs it. */
export const TRIAL_CHILDREN = "six";

/** Family Membership prices, from src/pricing.json (docs/DECISIONS.md entries
 * 69 and 70). FOUNDING_PRICE_CENTS is the founding plan's yearly price, kept
 * while a founding household renews; ANNUAL_PRICE_CENTS is every other
 * household's. Both are yearly and before tax; there is no monthly offer. */
export const FOUNDING_PRICE_CENTS = foundingPlan().amount_cents;
export const ANNUAL_PRICE_CENTS = standardPlan().amount_cents;
export const DEPOSIT_CENTS = foundingPlan().deposit?.amount_cents ?? 0;
export const BALANCE_CENTS = foundingPlan().deposit?.balance_cents ?? 0;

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

/** Too many tries, on a page a family sees. The /v1 routes answer in JSON. */
export function busyPage(back: string, retryAfter = "60"): Response {
  return new Response(licensingLayout({ title: "Please wait a minute | Bede", path: "none", body: `
  <h1>Please wait a minute</h1>
  <p>Too many tries from this network. Nothing was changed. Wait a minute, then try again.</p>
  <p><a href="${back}">Back</a></p>` }), { status: 429, headers: { ...pageHeaders(), "cache-control": "no-store", "retry-after": retryAfter } });
}

/** The checkout this deployment opens for a plan, or null. A plan opens when
 * pricing.json allows checkout, STRIPE_CHECKOUT_LOOKUP_KEYS names its lookup
 * key, and the Stripe key is in this deployment's mode. Otherwise the page
 * offers only what works. */
export function openCheckout(
  env: Pick<Env, "STRIPE_SECRET_KEY" | "STRIPE_CHECKOUT_LOOKUP_KEYS" | "BEDE_ENVIRONMENT">,
  planId: string,
): Plan | null {
  if (!stripeKeyAllowed(env)) return null;
  return openCheckoutPlans(env).find((plan) => plan.id === planId) ?? null;
}

/** The Family plan /checkout/family-annual sells on this deployment, or null.
 * The code chooses nothing: a deployment that opens exactly one Family lookup
 * key gets that plan; one that opens none, or both, gets null. Only the
 * standard plan can then be bought: unenforcedRestrictions() still refuses the
 * founding one, which nothing counts yet (entries 70 and 74). */
export function familyCheckoutPlan(
  env: Pick<Env, "STRIPE_SECRET_KEY" | "STRIPE_CHECKOUT_LOOKUP_KEYS" | "BEDE_ENVIRONMENT">,
): Plan | null {
  if (!stripeKeyAllowed(env)) return null;
  const family = openCheckoutPlans(env).filter((plan) => plan.audience === "family");
  return family.length === 1 ? family[0]! : null;
}

export function checkoutAvailable(
  env: Pick<Env, "STRIPE_SECRET_KEY" | "STRIPE_CHECKOUT_LOOKUP_KEYS" | "BEDE_ENVIRONMENT">,
): boolean {
  return familyCheckoutPlan(env) !== null;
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
  .lic { width: min(100% - 2rem, 44rem); margin: 0 auto; padding: 3rem 0 4.5rem; }
  .lic-paths { display: flex; flex-wrap: wrap; gap: 0 1.75rem; margin: 0 0 2.5rem;
    border-bottom: 1px solid var(--bede-rule, #d9d0c0); }
  .lic-paths a { display: inline-flex; align-items: center; min-height: 44px; margin-bottom: -1px;
    border-bottom: 2px solid transparent; color: var(--bede-ink-soft, #394957); text-decoration: none;
    font: 550 .95rem/1.3 system-ui, -apple-system, "Segoe UI", sans-serif; }
  .lic-paths a:hover { color: var(--bede-ink, #1b2b3b); }
  .lic-paths a[aria-current="page"] { border-bottom-color: var(--bede-ink, #1b2b3b); color: var(--bede-ink, #1b2b3b); }
  .lic .eyebrow { font: 600 .8rem/1.6 system-ui, -apple-system, "Segoe UI", sans-serif;
    letter-spacing: 0; text-transform: none; color: var(--bede-ink-soft, #45545e); margin: 0; }
  .lic h1 { font-size: clamp(2rem, 4.4vw, 2.7rem); font-weight: 400; line-height: 1.12;
    letter-spacing: -.015em; margin: .35rem 0 .9rem; }
  .lic h2 { font-size: 1.35rem; font-weight: 400; line-height: 1.3; margin: 0 0 .5rem; }
  .lic .lede { font-size: 1.15rem; color: var(--bede-ink-soft, #394957); margin: 0 0 2.25rem; }
  .lic-card { margin: 0; padding: 2rem 0; border-top: 1px solid var(--bede-rule, #d9d0c0); }
  .lic-card.lead { padding: 1.75rem; margin-bottom: 2.5rem; border: 1px solid var(--bede-rule, #d9d0c0);
    border-radius: 10px; background: var(--bede-paper-warm, #f2ecdf); }
  .lic-card.lead + .lic-card { margin-top: 1rem; }
  .lic .amount { font-size: 2rem; margin: .2rem 0 0; }
  .lic-prices { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 13rem), 1fr));
    gap: 1.25rem 2rem; margin: 1.25rem 0 .5rem; }
  .lic-price { padding: .25rem 0 0 1rem; border-left: 2px solid var(--bede-ink, #1b2b3b); }
  .lic-price + .lic-price { border-left-color: var(--bede-rule, #d9d0c0); }
  .lic-price p { margin: 0; }
  .lic-price-line { margin: 0 0 .6rem; font-size: 1.1rem; }
  .lic-price-line strong.amount { font-size: 1.3rem; font-weight: 600; margin: 0; }
  .lic .per, .lic .fine { color: var(--bede-muted, #536067); }
  .lic .fine { font-size: .95rem; margin: .75rem 0 0; }
  .lic ul, .lic ol { margin: .5rem 0 0; padding-left: 1.25rem; }
  .lic li { margin: .35rem 0; }
  .lic label { display: block; font-family: system-ui, -apple-system, "Segoe UI", sans-serif; font-size: .95rem;
    margin: .9rem 0 .35rem; color: var(--bede-ink, #1b2b3b); }
  .lic form label:first-child { margin-top: 0; }
  .lic input:not([type="checkbox"]):not([type="radio"]), .lic select { box-sizing: border-box; width: 100%;
    min-height: 48px; padding: .7rem .9rem; border: 1px solid #b9ae99; border-radius: 6px; font: inherit;
    background: #fff; color: inherit; }
  .lic input:focus-visible, .lic select:focus-visible { outline: 3px solid #735321; outline-offset: 2px; }
  .lic .cta, .lic button { display: inline-flex; align-items: center; justify-content: center; min-height: 48px;
    max-width: 100%; margin-top: 1.1rem; padding: .75rem 1.5rem; border: 1px solid var(--bede-accent-gold, #b8860b);
    border-radius: 6px; background: var(--bede-accent-gold, #b8860b); color: var(--bede-accent-ink, #1c2438);
    font: 600 1rem/1.25 system-ui, -apple-system, "Segoe UI", sans-serif; text-align: center; text-decoration: none; cursor: pointer; }
  .lic .cta:hover, .lic button:hover { background: var(--bede-accent-ink, #1c2438); border-color: var(--bede-accent-ink, #1c2438); color: var(--bede-gold-light, #dfc98e); }
  .lic .cta:focus-visible, .lic button:focus-visible, .lic a:focus-visible { outline: 3px solid #735321; outline-offset: 3px; }
  .lic button.secondary { background: transparent; border-color: var(--bede-ink, #1b2b3b); color: var(--bede-ink, #1b2b3b); }
  .lic button.secondary:hover { background: var(--bede-paper-warm, #f2ecdf); color: var(--bede-ink, #1b2b3b); }
  .lic-card.lead .cta, .lic-card.lead button:not(.secondary) { border-color: var(--bede-accent-ink, #1c2438); }
  .lic .cta[disabled], .lic button[disabled] { opacity: .6; cursor: wait; }
  .lic a { color: var(--bede-ink, #1b2b3b); text-underline-offset: .25em; }
  .lic .text-link { display: inline-flex; align-items: center; gap: .3rem; min-height: 44px; color: var(--bede-ink, #1b2b3b);
    font: 600 .98rem/1.35 system-ui, -apple-system, "Segoe UI", sans-serif; text-decoration-color: var(--bede-gold, #92703b); }
  .lic p .text-link, .lic .fine .text-link { display: inline; min-height: 0; }
  .lic .banner { background: var(--bede-paper-warm, #f2ecdf); border-left: 4px solid var(--bede-gold, #92703b);
    padding: .9rem 1rem; margin: 0 0 1.5rem; display: none; }
  .lic .banner.on { display: block; }
  .lic .result { display: none; margin-top: .9rem; padding: .75rem .9rem; border-radius: 6px; background: #fff; }
  .lic .result.on { display: block; }
  .lic .result.err { color: var(--bede-alert, #7e4137); }
  .lic dl { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: .3rem 1rem; margin: 1rem 0; }
  .lic dt { color: var(--bede-muted, #536067); } .lic dd { margin: 0; }
  .lic .note { margin: 1.75rem 0; padding: .9rem 1.1rem; border-left: 3px solid var(--bede-gold, #92703b);
    background: var(--bede-paper-warm, #f2ecdf); }
  .lic .ref { font-family: ui-monospace, monospace; font-size: .9em; word-break: break-all; }
  .lic h1 + p, .lic h2 + p { margin-top: 0; }
  .lic > h2 { margin-top: 2.5rem; padding-top: 2rem; border-top: 1px solid var(--bede-rule, #d9d0c0); }
  .lic > h1 + p + h2, .lic > h1 + h2 { border-top: 0; padding-top: 0; margin-top: 1.5rem; }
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
  <p class="footer-demo-date">Public demo open through January 15, 2027 (Central Time).</p>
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

function pageScript(canPay: boolean, trials: boolean): string {
  return `
(function () {
  ${canPay ? `var params = new URLSearchParams(location.search);
  if (params.get("welcome") === "1") {
    document.getElementById("welcome").className = "banner on";
    history.replaceState(null, "", "/");
  }` : ""}
  ${trials ? TRIAL_FORM_SCRIPT : ""}
})();`;
}

const TRIAL_FORM_SCRIPT = `
  var M = ${JSON.stringify(TRIAL_MESSAGES)};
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
      var end = answered.body && answered.body.expires;
      var until = (typeof end === "string" && end.includes("T") ?
        new Date(end).toLocaleString("en-US", { timeZone: "America/Chicago", timeZoneName: "short" }) : end) + ".";
      if (answered.status === 200 && s === "trial_issued") show(M.issued + until, true);
      else if (answered.status === 200 && s === "trial_created_email_delayed") show(M.delayed + until, true);
      else if (answered.status === 200 && s === "already_active") show(M.alreadyActive + until, true);
      else if (answered.status === 403) show("Sign in and verify your household to activate Bede.", false);
      else if (s === "trial_used") show("Your trial has ended. Sign in to manage your membership.", false);
      else if (s === "household_review") show("Contact support to verify your household separately.", false);
      else if (answered.status === 429) show(M.busy, false);
      else if (answered.status === 400) show(M.badEmail, false);
      else show(M.serverError, false);
    }).catch(function () {
      show(M.networkError, false);
    }).finally(function () {
      button.disabled = false;
    });
  });`;

/** Where a family writes to us: the inquiry form, set to "A homeschool family". */
const CONTACT = `${SITE}/inquire/?audience=homeschool`;
const contactButton = `<a class="cta" id="family-inquiry" href="${CONTACT}">Contact us about Bede</a>`;

/** licensing.agnusdei.ai/: families and homeschool co-ops. */
export function storefrontPage(options: { checkoutAvailable?: boolean; depositAvailable?: boolean; trialsOpen?: boolean;
  /** The plan checkout sells here. With one, only its price is shown. */
  plan?: Plan | null } = {}): string {
  const trials = options.trialsOpen ?? false;
  const canPay = options.checkoutAvailable ?? true;
  // Shown only where a deposit can really be paid: never while
  // DEPOSIT_PURCHASE_OPEN is false.
  const canDeposit = (options.depositAvailable ?? DEPOSIT_PURCHASE_OPEN) && canPay;
  const founding = dollars(FOUNDING_PRICE_CENTS);
  const annual = dollars(ANNUAL_PRICE_CENTS);
  const membership = `
  <section class="lic-card" aria-labelledby="family-heading">
    <h2 id="family-heading">Family Membership</h2>
    <p>One price for the household, for up to six children.</p>
    ${options.plan ? `<p class="lic-price-line" id="open-price"><strong class="amount">${dollars(options.plan.amount_cents)} a year</strong></p>${options.plan.founding === true ? "" : `
    <p id="renewal-line">Renews each year. Full refund in the first ${CONTRACT_DAYS} days.</p>`}` : `<div class="lic-prices">
      <div class="lic-price">
        <p class="lic-price-line"><strong class="amount">${dollars(FAMILY_PRICING.monthly_cents)} a month</strong>.</p>
      </div>
      <div class="lic-price">
        <p class="lic-price-line">Pay a year in advance and save ${FAMILY_PRICING.annual_prepay_discount_percent}%: <strong class="amount">${annual} a year</strong>.</p>
      </div>
      <div class="lic-price">
        <p class="lic-price-line">Founding families (first ${FAMILY_PRICING.founding_households}) on an annual contract: <strong class="amount">${founding} a year</strong>, kept while you renew.</p>
      </div>
    </div>`}
    <p class="fine" id="before-tax">Prices are before tax. Tax is worked out from your billing address, and you see it before you pay.</p>
    <p class="fine" id="what-is-covered">Your membership covers the Bede AI tutoring system, its ongoing development and updates, and our online homeschooling events, including training. It does not include books, live tutoring or educational coaching. If you choose an online AI service, that company bills you separately.</p>
    ${canDeposit
      ? `<p class="fine" id="deposit-option">You can start with a ${dollars(DEPOSIT_CENTS)} deposit. The ${dollars(BALANCE_CENTS)} balance is due seven days before your onboarding date.</p>`
      : ""}
    ${canPay
      ? `<a class="cta" id="subscribe" href="/checkout/family-annual">Subscribe</a>
    <p class="fine" id="yearly-only">Online checkout sells the yearly membership only.</p>
    <p class="fine">Secure checkout by Stripe. Already a member? <a href="/account">Go to my membership</a>.</p>`
      : `<p class="fine" id="membership-not-open">Paid membership is not open yet. These are the prices we plan to charge when sign-up opens.</p>`}
  </section>`;
  const afterTrial = canPay
    ? "When the trial ends, lessons stop until you subscribe or apply a license."
    : "When the trial ends, lessons stop until a license is applied.";
  // Each branch says only what this deployment offers today.
  const opening = trials
    ? `  <h1>Start your ${TRIAL_DAYS}-day free trial</h1>
  <p class="lede">For one household with up to ${TRIAL_CHILDREN} children. Free for ${TRIAL_DAYS} days, no card required. Your license key arrives by email.</p>

  <section class="lic-card lead" aria-labelledby="trial-heading">
    <h2 id="trial-heading">Get your trial key</h2>
    <form id="trial-form" novalidate>
      <label for="trial-email">Email address for your license key</label>
      <input id="trial-email" name="email" type="email" placeholder="you@example.com" autocomplete="email" required>
      <button class="cta" id="trial-submit" type="submit">Start free trial</button>
    </form>
    <div id="trial-result" class="result" role="status"></div>
    <p class="fine">${afterTrial}</p>
  </section>`
    : canPay
      ? `  <h1>Bede Family Membership</h1>
  <p class="lede">One membership for your household. Free trials are not open yet.</p>`
      : `  <h1>Bede is not open for sign-up yet</h1>
  <p class="lede">You cannot start a free trial or buy a membership online yet. Tell us about your family and we will reply by email.</p>
  ${contactButton}`;
  const howItWorks = trials
    ? `  <section class="lic-card" aria-labelledby="how-heading">
    <h2 id="how-heading">How it works</h2>
    <ol>
      <li>Enter your email above. Your license key arrives within a few minutes.</li>
      <li>Download and install Bede from the link in that email.</li>
      <li>When Bede asks for a license key, paste the one from the email.</li>
    </ol>
    <p class="fine">Bede runs on your own computer at home.</p>
  </section>`
    : "";
  const body = `
  ${canPay ? `<div id="welcome" class="banner" role="status">Thank you. We are checking your payment. We will email you when your membership is active. Please do not pay again.</div>` : ""}
  <p class="eyebrow">Bede for homeschool families and co-ops</p>
${opening}
${membership}
${howItWorks}
  <section class="lic-card" aria-labelledby="coop-heading">
    <h2 id="coop-heading">Running a co-op?</h2>
    <p>We arrange co-op memberships with you directly.</p>
    <a class="text-link" href="${SITE}/inquire/?audience=coop">Send a co-op inquiry <span aria-hidden="true">&rarr;</span></a>
  </section>

  <p class="fine">Questions? Email <a class="text-link" href="mailto:${SUPPORT_EMAIL}">${SUPPORT_EMAIL}</a>.</p>`;
  return licensingLayout({
    title: `${trials ? "Start your free trial" : canPay ? "Family Membership" : "Sign-up is not open yet"} | Bede for homeschool families and co-ops`,
    path: "families",
    body,
    ...(canPay || trials ? { script: pageScript(canPay, trials) } : {}),
  });
}

/** licensing.agnusdei.ai/schools: private and public charter schools. Nothing
 * here issues a license: schools are licensed by agreement, as
 * agnusdei.ai/schools/ says. */
export function schoolsPage(): string {
  const body = `
  <p class="eyebrow">Bede for private and charter schools</p>
  <h1>School licenses are arranged with us directly</h1>
  <p class="lede">Each campus needs its own license. Pricing is sent in reply to your inquiry.</p>

  <section class="lic-card lead" aria-labelledby="ask-heading">
    <h2 id="ask-heading">Request school pricing</h2>
    <p>Tell us your school name, number of campuses, learner estimates and setup needs. We reply by email.</p>
    <a class="cta" id="school-inquiry" href="${SITE}/inquire/?audience=charter_school">Request school pricing</a>
  </section>

  <section class="lic-card" aria-labelledby="pilot-heading">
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
    body: "You cannot buy a membership online yet.",
  },
  busy: {
    title: "Too many attempts in a short time",
    body: "Please wait a minute, then try again.",
  },
  failed: {
    title: "Checkout could not be started",
    body: "Something went wrong reaching our payment provider. Please try again in a few minutes.",
  },
};

/** The page itself. Nothing is charged or collected here. A passing fault
 * offers another try; only a closed checkout points at the inquiry form. */
export function checkoutUnavailablePage(reason: CheckoutRefusal = "unconfigured"): string {
  const copy = REFUSAL_COPY[reason];
  return licensingLayout({
    title: `${copy.title} | Bede`,
    path: "none",
    body: `
  <h1>${copy.title}</h1>
  <p class="lede">Nothing was charged. ${copy.body}</p>
  ${reason === "unconfigured" ? `<p>Contact us and we will reply by email.</p>
  ${contactButton}` : `<a class="cta" id="try-again" href="${CHECKOUT_PATH}">Try again</a>`}`,
  });
}

const wantsHtml = (req: Request): boolean => (req.headers.get("accept") ?? "").includes("text/html");

function refusalPage(reason: CheckoutRefusal, status: number, extra: Record<string, string> = {}): Response {
  return new Response(checkoutUnavailablePage(reason), { status, headers: { ...pageHeaders(), ...extra } });
}

export function handleStorefront(
  req: Request,
  env: Pick<Env, "STRIPE_SECRET_KEY" | "STRIPE_CHECKOUT_LOOKUP_KEYS" | "BEDE_ENVIRONMENT" | "FAMILY_TRIALS">,
): Response {
  return new Response(storefrontPage({ checkoutAvailable: checkoutAvailable(env), plan: familyCheckoutPlan(env), trialsOpen: trialsOpen(env) }), { status: 200, headers: pageHeaders() });
}

export function handleSchools(): Response {
  return new Response(schoolsPage(), { status: 200, headers: pageHeaders() });
}

/** The Stripe price checkout sells for a plan, found by its lookup key, or
 * null when there is none or it differs from pricing.json in amount,
 * currency, cadence, tax behaviour (before tax) or product tax code: a family
 * is never charged a price the storefront does not show. A Stripe error
 * propagates. */
export async function priceIdForPlan(env: Env, plan: Plan): Promise<string | null> {
  return (await priceForPlan(env, plan))?.id ?? null;
}

/** priceIdForPlan, with the price's product id. */
export async function priceForPlan(env: Env, plan: Plan): Promise<{ id: string; productId: string | null } | null> {
  if (plan.lookup_key === null) return null;
  const prices = await stripeClient(env).prices.list({ lookup_keys: [plan.lookup_key], active: true, limit: 1, expand: ["data.product"] });
  const price = prices.data[0];
  if (!price) return null;
  const live = livePriceOf(price);
  if ((await priceMismatches([plan], async () => [live], productTaxCode(env))).length > 0) {
    console.error(`[license-server] checkout: the Stripe price for ${plan.lookup_key} differs from pricing.json; refused`);
    return null;
  }
  return { id: price.id, productId: live.product_id ?? null };
}

/** Whether this household has had a Bede membership already: a paid or
 * complimentary Bede licence here (a trial is not one), or any Stripe
 * subscription, in any status, on a customer with this email. A Stripe error
 * propagates; the caller refuses.
 *
 * This gate PREDATES entry 70 and needs an owner-approved redesign. It was
 * written for #1119's once-only first-year discount. Under entry 70 the
 * founding price is kept while a household renews, and a founding place is
 * reserved by a successful deposit, not by having no past subscription: as
 * written, a household whose card trial was cancelled would be refused the
 * founding price. It is left in place, still applied to the founding plan,
 * because removing an eligibility check is not this change's to make; checkout
 * stays shut by unenforcedRestrictions() meanwhile. */
export async function introductoryAlreadyUsed(env: Env, email: string): Promise<boolean> {
  const normalized = email.trim().toLowerCase();
  if (env.DB) {
    const row = await env.DB
      .prepare(
        `select count(*) as n from licenses l join customers c on c.id = l.customer_id
         where lower(c.email) = ? and l.tier != 'trial'`,
      )
      .bind(normalized)
      .first<{ n: number }>();
    if (Number(row?.n ?? 0) > 0) return true;
  }
  const stripe = stripeClient(env);
  const customers = await stripe.customers.list({ email: normalized, limit: 100 });
  for (const customer of customers.data) {
    const subs = await stripe.subscriptions.list({ customer: customer.id, status: "all", limit: 1 });
    if (subs.data.length > 0) return true;
  }
  return false;
}

/** GET  /checkout/family-annual: the billing-address form, when checkout is open.
 *  POST /checkout/family-annual: tax worked out at that address, then a page
 *       with the tax line and the total and a link to Stripe's payment page. */
export async function handleFamilyAnnualCheckout(
  req: Request,
  env: Env,
  limiter: SlidingWindowLimiter,
): Promise<Response> {
  // Which plan this is comes from the deployment, never from code: see
  // familyCheckoutPlan. No plan, or an ambiguous one, is "not configured".
  return handleCheckout(req, env, limiter, familyCheckoutPlan(env)?.id ?? "");
}

/** What checkout says when it will not go on. JSON callers get the code. */
const TAX_REFUSAL: Record<string, { status: number; title: string; body: string }> = {
  tax_not_configured: { status: 503, title: "Online checkout is not open yet", body: "Tax setup is not finished, so nothing can be bought online yet." },
  destination_not_configured: { status: 409, title: "We cannot sell to that address online yet", body: "Online checkout takes addresses in the 50 states and D.C. only." },
  registration_missing: { status: 409, title: "We cannot sell to that state online yet", body: "Our tax setup for that state is not finished." },
  calculation_not_supported: { status: 409, title: "We cannot sell to that state online yet", body: "Our tax setup for that state is not finished." },
  obligation_unresolved: { status: 409, title: "We cannot sell to that state online yet", body: "Our tax setup for that state is not finished." },
  zero_unexplained: { status: 409, title: "We could not confirm the tax", body: "The tax for that address could not be confirmed, so we stopped." },
  reason_unrecognised: { status: 409, title: "We could not confirm the tax", body: "The tax for that address could not be confirmed, so we stopped." },
  tax_inclusive: { status: 503, title: "Online checkout is not open yet", body: "Our price setup is not finished." },
  calculation_failed: { status: 502, title: "We could not work out the tax", body: "Something went wrong working out the tax. Please try again in a few minutes." },
  jurisdiction_missing: { status: 409, title: "We could not confirm the tax", body: "The tax for that address could not be confirmed, so we stopped." },
  jurisdiction_mismatch: { status: 409, title: "Please check your address", body: "The ZIP code and the state do not match, so we stopped." },
  offer_restrictions_not_enforced: { status: 503, title: "Online checkout is not open yet", body: "The Family Membership cannot be bought online yet." },
  introductory_already_used: { status: 409, title: "We cannot offer the founding price online", body: "This email already has a Bede membership, so we cannot sell the founding price online." },
};

function taxRefusal(req: Request, code: keyof typeof TAX_REFUSAL): Response {
  const r = TAX_REFUSAL[code]!;
  if (!wantsHtml(req)) return Response.json({ error: code }, { status: r.status });
  return new Response(
    licensingLayout({
      title: `${r.title} | Bede`,
      path: "none",
      body: `
  <h1>${r.title}</h1>
  <p class="lede">Nothing was charged. ${r.body}</p>
  ${r.status === 409 && code !== "introductory_already_used" ? `<a class="cta" id="change-address" href="${CHECKOUT_PATH}">Change my address</a>` : ""}
  ${code === "calculation_failed" ? `<a class="cta" href="${CHECKOUT_PATH}">Try again</a>` : ""}
  <p>Questions? Email <a class="text-link" href="mailto:${SUPPORT_EMAIL}">${SUPPORT_EMAIL}</a>.</p>`,
    }),
    { status: r.status, headers: pageHeaders() },
  );
}

const STATE_OPTIONS = US_JURISDICTIONS.map((s) => `<option value="${s}">${s}</option>`).join("");

/** What a buyer confirms, stored with the order as they saw it. */
export const ADULT_STATEMENT = "I am an adult, and the parent or guardian of the children who will use Bede.";

const escapeText = (text: string) => text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
  .replace(/"/g, "&quot;").replace(/'/g, "&#39;");

/** The terms a buyer reads beside the box they tick, and again with the total;
 * kept with the buyer's confirmation. */
export function termsShown(plan: Plan): readonly string[] {
  return [
    `Your membership renews each year at ${dollars(plan.amount_cents)} plus tax. We email you before it renews.`,
    `Cancel in the first ${CONTRACT_DAYS} days and get a full refund, tax included.`,
    "Turn off renewal any time and keep Bede for the year you paid for.",
  ];
}

/** The billing-address form. Exported so the copy rules are checked against it. */
export function addressFormPage(plan: Plan, error: string | null = null, email: string | null = null): string {
  const price = dollars(plan.amount_cents);
  const priceLine = plan.founding === true
    ? `Founding families: ${price} a year, kept while you renew. Prices are before tax.`
    : `${price} a year for up to six children, before tax.`;
  return licensingLayout({
    title: "Your billing address | Bede",
    path: "none",
    body: `
  <h1>Your billing address</h1>
  <p class="lede" id="price-line">${priceLine}</p>
  <p>We work out the tax from your billing address. You see the tax and the total before you pay.</p>
  ${error ? `<div class="result on err" role="alert" id="address-error">${error}</div>` : ""}
  <form class="lic-card" id="address-form" method="post" action="/checkout/family-annual">
    ${email === null ? `<label for="email">Email address for your license key</label>
    <input id="email" name="email" type="email" autocomplete="email" required>`
    : `<p>Your license key goes to <strong id="buyer-email">${escapeText(email)}</strong>.</p>`}
    <label for="line1">Street address</label>
    <input id="line1" name="line1" autocomplete="address-line1" required>
    <label for="line2">Apartment or unit (optional)</label>
    <input id="line2" name="line2" autocomplete="address-line2">
    <label for="city">City</label>
    <input id="city" name="city" autocomplete="address-level2" required>
    <label for="state">State</label>
    <select id="state" name="state" autocomplete="address-level1" required><option value="">Choose a state</option>${STATE_OPTIONS}</select>
    <label for="postal_code">ZIP code</label>
    <input id="postal_code" name="postal_code" autocomplete="postal-code" inputmode="numeric" required>
    ${plan.founding === true ? "" : `<ul id="terms">${termsShown(plan).map((line) => `<li>${line}</li>`).join("")}</ul>`}
    ${email === null ? "" : `<label><input type="checkbox" id="adult" name="adult" value="yes" required> ${ADULT_STATEMENT}</label>`}
    <button class="cta" type="submit">Show my total</button>
  </form>`,
  });
}

/** The tax line and the total, before paying. */
export function totalPage(plan: Plan, decision: TaxDecision, sessionUrl: string): string {
  const taxLine = dollars(decision.taxCents);
  const zeroNote = decision.status === "established_zero"
    ? `<p class="fine" id="zero-tax">No tax applies at this address.</p>`
    : "";
  return licensingLayout({
    title: "Your total | Bede",
    path: "none",
    body: `
  <h1>Your total</h1>
  <section class="lic-card" aria-labelledby="total-heading">
    <h2 id="total-heading">${plan.founding === true ? "Annual Family Membership, founding price" : "Annual Family Membership"}</h2>
    <p>One year: <span id="subtotal">${dollars(plan.amount_cents)}</span></p>
    <p>Tax (${decision.destination.slice(3)}): <span id="tax-line">${taxLine}</span></p>
    <p><strong>Total today: <span id="total">${dollars(decision.totalCents)}</span></strong></p>
    ${zeroNote}
    ${plan.founding === true
      ? `<p class="fine">The membership renews at ${dollars(plan.amount_cents)} a year plus any tax due then, while you keep renewing.</p>`
      : `<ul>${termsShown(plan).map((line) => `<li>${line}</li>`).join("")}</ul>
    <p>Your license key comes by email right after you pay. It is also on <a href="/account">your membership page</a>.</p>`}
    <a class="cta" id="pay" href="${sessionUrl}">Continue to secure payment</a>
    <p class="fine">Secure payment by Stripe. Nothing is charged until you pay there.</p>
  </section>`,
  });
}

const POSTAL = /^\d{5}(-\d{4})?$/;
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

function field(form: FormData, name: string, max = 200): string {
  const value = form.get(name);
  return typeof value === "string" ? value.trim().slice(0, max) : "";
}

/** The address and email from the form, or the reason they cannot be used. */
export function parseAddressForm(form: FormData, verifiedEmail?: string): { email: string; address: BillingAddress } | { error: string } {
  // Lowercased once, so the reuse check and the Stripe customer agree.
  const email = verifiedEmail ?? field(form, "email", 320).toLowerCase();
  const state = field(form, "state").toUpperCase();
  const address: BillingAddress = {
    line1: field(form, "line1"),
    line2: field(form, "line2") || null,
    city: field(form, "city"),
    state,
    postal_code: field(form, "postal_code", 10),
    country: "US",
  };
  if (!EMAIL.test(email)) return { error: "That email address does not look right." };
  if (!address.line1 || !address.city) return { error: "Please fill in the street address and city." };
  if (!isJurisdiction(state)) return { error: "Please choose a state." };
  if (!POSTAL.test(address.postal_code)) return { error: "Please enter a five-digit ZIP code." };
  return { email, address };
}

const CHECKOUT_PATH = "/checkout/family-annual";
const privateHeaders = () => ({ ...pageHeaders(), "cache-control": "private, no-store" });
const seeOther = (location: string) =>
  new Response(null, { status: 303, headers: { location, "cache-control": "private, no-store" } });

/** What a buyer who has a membership, or an unfinished checkout, sees instead
 * of a second one. Null: free to buy. */
async function alreadyBuying(req: Request, env: Env, buyer: Buyer, plan: Plan, startOver: boolean): Promise<Response | null> {
  const html = wantsHtml(req);
  const existing = () => html ? seeOther("/account")
    : Response.json({ error: "existing_membership_or_checkout" }, { status: 409 });
  // By household, and by email for a membership bought before this sign-in.
  if (await currentSubscription(env, buyer.household) || await env.DB.prepare(`select 1 from licenses l
      join customers c on c.id=l.customer_id where lower(c.email)=? and l.payment_provider='stripe' and l.status='active'
      and not exists (select 1 from ended_subscriptions e where e.payment_provider='stripe'
        and e.external_subscription_id=l.external_subscription_id)`).bind(buyer.email).first()) return existing();
  try {
    if (startOver) return await abandonCheckout(env, buyer.household) ? seeOther(CHECKOUT_PATH) : existing();
    const state = await checkoutState(env, buyer.household);
    if (state.kind === "none") return null;
    if (state.kind !== "open" || !html) return existing();
    return new Response(continuePage(plan, state.order.total, state.url), { status: 200, headers: privateHeaders() });
  } catch {
    return html ? refusalPage("failed", 503) : Response.json({ error: "settlement_unconfirmed" }, { status: 503 });
  }
}

/** Shown to a buyer who left Stripe's page without paying. */
export function continuePage(plan: Plan, totalCents: number, url: string): string {
  return licensingLayout({
    title: "Finish your payment | Bede",
    path: "none",
    body: `
  <h1>Finish your payment</h1>
  <p class="lede">You have not paid yet. Your total with tax is ${dollars(totalCents)}.</p>
  <ul>${termsShown(plan).map((line) => `<li>${line}</li>`).join("")}</ul>
  <a class="cta" id="pay" href="${url}">Continue to secure payment</a>
  <form method="post" action="${CHECKOUT_PATH}">
    <input type="hidden" name="start_over" value="yes">
    <button class="secondary" type="submit">Change my address</button>
  </form>`,
  });
}

/** Kept before Stripe is asked for anything, so no checkout exists without it. */
async function recordConfirmation(env: Env, buyer: Buyer, plan: Plan, operation: string): Promise<void> {
  await env.DB.prepare("insert into buyer_confirmations(operation,household,statement,terms,confirmed_at) values (?,?,?,?,?)")
    .bind(operation, buyer.household, ADULT_STATEMENT, termsShown(plan).join(" "), new Date().toISOString()).run();
  await recordBillingEvent(env.DB, { action: "buyer_confirmed", actorKind: "customer_signed_in",
    actorDetail: maskEmail(buyer.email), outcome: "confirmed", operationId: operation });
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
  // Approved restrictions (the first 100 families, the deposit deadline)
  // are not enforced yet, so nothing is sold until they are.
  if (unenforcedRestrictions(plan).length > 0) return taxRefusal(req, "offer_restrictions_not_enforced");
  // The classification is the owner's to record. Without it nothing is sold.
  const taxCode = productTaxCode(env);
  if (taxCode === null) return taxRefusal(req, "tax_not_configured");

  let form = new FormData();
  if (req.method === "POST") {
    try {
      form = await req.formData();
    } catch {
      // An unreadable form is an empty one.
    }
  }
  // The standard plan is bought by whoever proved the email address and says
  // they are the parent (decision 74). The founding plan keeps the household
  // identity and its independent adult check.
  let buyer: Buyer | null = null;
  if (plan.founding !== true) {
    buyer = await buyerFor(req, env);
    if (buyer === null) {
      if (!wantsHtml(req)) return Response.json({ error: "sign_in_required" }, { status: 401 });
      return signInPage("buy", { status: req.method === "POST" ? 401 : 200, plan });
    }
    const already = await alreadyBuying(req, env, buyer, plan, field(form, "start_over") === "yes");
    if (already) return already;
  }
  const email = buyer?.email ?? null;
  if (req.method !== "POST") {
    return new Response(addressFormPage(plan, null, email), { status: 200, headers: privateHeaders() });
  }

  const parsed = parseAddressForm(form, buyer?.email);
  if ("error" in parsed) {
    if (!wantsHtml(req)) return Response.json({ error: "address_invalid" }, { status: 400 });
    return new Response(addressFormPage(plan, parsed.error, email), { status: 400, headers: privateHeaders() });
  }
  if (buyer && field(form, "adult") !== "yes") {
    if (!wantsHtml(req)) return Response.json({ error: "adult_confirmation_required" }, { status: 400 });
    return new Response(addressFormPage(plan, "Please check the box to say you are the parent or guardian.", email),
      { status: 400, headers: privateHeaders() });
  }

  const origin = new URL(req.url).origin;
  let owner: { household: string; residenceToken?: string | null; independentReview?: boolean };
  if (buyer) {
    owner = { household: buyer.household };
  } else {
    let household;
    try {
      household = await householdFor(req, env, parsed.email);
    } catch {
      return Response.json({ error: "identity_unavailable" }, { status: 503 });
    }
    if (household?.canPurchase !== true) return Response.json({ error: "verification_required" }, { status: 403 });
    owner = household;
    try {
      if (await pendingCheckout(env, owner.household))
        return Response.json({ error: "existing_membership_or_checkout" }, { status: 409 });
    } catch {
      return Response.json({ error: "settlement_unconfirmed" }, { status: 503 });
    }
  }
  if (plan.founding && owner.residenceToken && owner.independentReview !== true) {
    const match = await env.DB.prepare(`select 1 from membership_trials where residence_token=? and household<>?
      union all select 1 from reserved_membership_orders where residence_token=? and household<>? limit 1`)
      .bind(owner.residenceToken, owner.household, owner.residenceToken, owner.household).first();
    if (match) return Response.json({ error: "household_review" }, { status: 409 });
  }
  const amount = plan.amount_cents;
  const operationId = newOperationId();
  let decision: TaxDecision;
  let sessionUrl: string;
  let sessionId: string | null = null;
  try {
    const price = await priceForPlan(env, plan);
    const priceId = price?.id ?? null;
    if (price === null) {
      console.error(`[license-server] checkout: no usable Stripe price for ${plan.lookup_key}`);
      if (wantsHtml(req)) return refusalPage("unconfigured", 503, { "retry-after": "3600" });
      return Response.json({ error: "checkout_not_configured" }, { status: 503, headers: { "retry-after": "3600" } });
    }

    // The pre-entry-70 eligibility gate, kept until its owner-approved
    // redesign (see introductoryAlreadyUsed).
    if (plan.founding === true && (await introductoryAlreadyUsed(env, parsed.email))) {
      return taxRefusal(req, "introductory_already_used");
    }

    decision = await decideTax(env, { amountCents: amount, currency: plan.currency, taxCode, reference: plan.id, address: parsed.address });
    await recordTaxDecision(env, decision, operationId);
    if (decision.status === "blocked") return taxRefusal(req, decision.blockReason ?? "calculation_failed");

    if (buyer) await recordConfirmation(env, buyer, plan, operationId);

    const stripe = stripeClient(env);
    // The address is on the customer, and Checkout may not change it, so the
    // tax Stripe charges is worked out at the address decided on here.
    const customer = await stripe.customers.create({
      email: parsed.email,
      address: {
        line1: parsed.address.line1,
        line2: parsed.address.line2 ?? undefined,
        city: parsed.address.city,
        state: parsed.address.state,
        postal_code: parsed.address.postal_code,
        country: parsed.address.country,
      },
      metadata: { [PLAN_METADATA_KEY]: plan.id },
    });
    const taxMetadata = {
      bede_tax_status: decision.status,
      bede_tax_destination: decision.destination,
      bede_tax_reasons: decision.reasons.join(","),
      bede_tax_cents: String(decision.taxCents),
      bede_operation: operationId,
    };
    const session = await stripe.checkout.sessions.create({
      mode: "subscription",
      customer: customer.id,
      // Tax is meant to be worked out from the customer's saved address,
      // which Checkout may not change; "auto" asks only for what the card
      // itself needs. That Stripe Checkout taxes only this address is
      // UNVERIFIED until the staging run; the webhook compares what was
      // charged with what was shown (src/billing/tax_check.ts).
      customer_update: { address: "never", name: "auto" },
      billing_address_collection: "auto",
      automatic_tax: { enabled: true },
      // The plan's own recurring price, with no discount: the founding price
      // is a price, not a coupon (entry 70).
      line_items: [{ price: priceId!, quantity: 1 }],
      // The licence is issued from this tag, never from the price, so a
      // family on an older price is still issued (src/sync.ts).
      subscription_data: { metadata: { [PLAN_METADATA_KEY]: plan.id, ...taxMetadata } },
      metadata: { [PLAN_METADATA_KEY]: plan.id, ...taxMetadata },
      // A card settles at once. A bank debit could take days, and the family
      // would wait that long for a key.
      ...(buyer ? { allowed_payment_method_types: ["card"] } : {}),
      success_url: buyer ? `${origin}/account?paid=1` : `${origin}/?welcome=1`,
      cancel_url: buyer ? `${origin}${CHECKOUT_PATH}` : `${origin}/`,
    });
    if (!session.url) {
      if (wantsHtml(req)) return refusalPage("failed", 502);
      return Response.json({ error: "checkout_session_failed" }, { status: 502 });
    }
    // Only return a usable URL after saving the authorized quote. Concurrent
    // requests cannot expose two pending sessions for the same household.
    const saved = await env.DB.prepare(
      `insert into membership_orders(operation, household, customer, plan, price, currency, subtotal, total, session, expires, residence_token)
       select ?,?,?,?,?,?,?,?,?,?,? where not exists (
         select 1 from reserved_membership_orders o where
           (household=? or (?=1 and residence_token=?)) and
           (subscription is null or
            (subscription is not null and (?=1 or not exists (
              select 1 from ended_subscriptions where payment_provider='stripe' and external_subscription_id=o.subscription
            ))))
       )`
    ).bind(operationId, owner.household, customer.id, plan.id, priceId, plan.currency,
      amount, decision.totalCents, session.id, session.expires_at, owner.residenceToken || null, owner.household,
      Number(plan.founding === true && owner.independentReview !== true), owner.residenceToken || null,
      Number(plan.founding === true)).run();
    if (!saved.meta.changes) {
      await stripe.checkout.sessions.expire(session.id);
      // Pressed twice: the other press has a checkout to continue.
      if (buyer && wantsHtml(req)) return seeOther(CHECKOUT_PATH);
      return Response.json({ error: "existing_membership_or_checkout" }, { status: 409 });
    }
    sessionUrl = session.url;
    sessionId = session.id ?? null;
  } catch (err) {
    console.error(
      `[license-server] checkout session creation failed: ${err instanceof Error ? err.message : String(err)}`,
    );
    if (wantsHtml(req)) return refusalPage("failed", 502);
    return Response.json({ error: "checkout_session_failed" }, { status: 502 });
  }

  if (!wantsHtml(req)) {
    return Response.json({
      session_url: sessionUrl,
      session_id: sessionId,
      subtotal_cents: amount,
      tax_cents: decision.taxCents,
      total_cents: decision.totalCents,
      tax_status: decision.status,
      tax_reasons: decision.reasons,
      destination: decision.destination,
    });
  }
  return new Response(totalPage(plan, decision, sessionUrl), { status: 200, headers: privateHeaders() });
}

/** Every tax decision checkout makes goes in the billing ledger: an
 * established zero with its reasons, a sale that blocked and why. */
async function recordTaxDecision(env: Env, decision: TaxDecision, operationId: string): Promise<void> {
  if (!env.DB) return;
  await recordBillingEvent(env.DB, {
    action: "checkout_tax_decided",
    actorKind: "customer_unauthenticated",
    outcome: decision.status === "blocked" ? "refused" : "confirmed",
    providerDetail: `status=${decision.status} destination=${decision.destination} reasons=${decision.reasons.join(",") || "none"} obligation=${decision.obligation}${decision.blockReason ? ` block=${decision.blockReason}` : ""} tax_cents=${decision.taxCents}`,
    operationId,
  });
}

/** GET|POST /checkout/family-deposit. Closed: FAMILY_DEPOSIT_CHECKOUT has to
 * ask for it, and even then DEPOSIT_PURCHASE_OPEN keeps it shut until the
 * deposit's mechanics are decided. Never calls Stripe, never charges. */
export function handleFamilyDepositCheckout(req: Request, env: Pick<Env, "FAMILY_DEPOSIT_CHECKOUT">): Response {
  const requested = (env.FAMILY_DEPOSIT_CHECKOUT ?? "").trim() === "enabled";
  const code = requested && !DEPOSIT_PURCHASE_OPEN ? "deposit_mechanics_unresolved" : "deposit_not_open";
  if (!wantsHtml(req)) return Response.json({ error: code }, { status: 503 });
  return new Response(
    licensingLayout({
      title: "The deposit is not open yet | Bede",
      path: "none",
      body: `
  <h1>The deposit is not open yet</h1>
  <p class="lede">Nothing was charged. A deposit cannot be paid online yet. Contact us and we will reply by email.</p>
  ${contactButton}`,
    }),
    { status: 503, headers: pageHeaders() },
  );
}
