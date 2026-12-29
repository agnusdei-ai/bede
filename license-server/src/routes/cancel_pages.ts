/**
 * The cancellation screens.
 *
 * **These render; they do not decide.** Every statement and every action on
 * these pages comes from `cancellation.ts`'s `describe`/`describeOutcome`,
 * reached through the SAME handlers the JSON API uses — this module calls
 * `handleCancelState`/`handleCancelConfirm`/`handleCancelRequest`/
 * `handleCancelEmailLink` and renders what comes back. There is therefore one
 * implementation of the policy, not a copy of it in markup.
 *
 * That is a rule and not a convenience. A UI can reintroduce a promise the
 * data does not contain just by choosing the wrong sentence, exactly as
 * `PodWorkRoster` can reintroduce a ranking by choosing the wrong layout. So
 * no conditional here may ask a question about billing state: it may only ask
 * whether the description it was handed permits something. `test/routes/
 * cancel_pages.test.ts` scans this file for the fields that would mean the
 * markup had started deciding — `phase`, `providerConfirmed`,
 * `openInvoices.length`, `status` — and fails if one appears.
 *
 * **Pages are GET; credentials travel by POST.** A license key or a one-time
 * token in a query string is written into every access log and `Referer`
 * header between here and the customer, so the entry page needs no
 * credential and every form posts. A POST that renders a page means a refresh
 * re-posts, which is the lesser cost.
 *
 * **The trial screen is expected to refuse today**, and that refusal is
 * rendered as what it is: we cannot confirm this subscription's state well
 * enough to show a trial cancellation screen, and here is the route that
 * works without us. The remaining-trial-access sentence has two possible
 * answers and nobody has chosen one (see `CURRENT_POLICY`), so this module
 * cannot show either — and it does NOT substitute the paid copy, which would
 * tell a trial subscriber their "paid access continues", a sentence that is
 * false twice over.
 */

import type { Env } from "../types";
import type { SlidingWindowLimiter } from "../ratelimit";
import { busyPage, licensingLayout, pageHeaders } from "./storefront";
import { formatInstantCentral, formatInstantUtc } from "../email/resend";
import {
  handleCancelConfirm,
  handleCancelEmailLink,
  handleCancelRequest,
  handleCancelState,
  peekSubscription,
  type CancellationPolicy,
} from "./cancel";
import type { BillingProvider } from "../billing/subscription";
import { contractSection } from "./contract_cancel";
import type { PromiseAuthorisation } from "../promises";

/** Escaped for interpolation. Customer-supplied data never reaches HTML raw. */
/** An instant, readable and labelled UTC, with the exact ISO value kept in the
 * markup and shown beside it. The readable form never stands alone. */
function timeTag(iso: string): string {
  return `<time datetime="${esc(iso)}"><strong>${esc(formatInstantUtc(iso))}</strong></time> (${esc(iso)})`;
}

/** For a family to read, in Central time; the exact instant is in the tag. */
function when(iso: string): string {
  return `<time datetime="${esc(iso)}"><strong>${esc(formatInstantCentral(iso))}</strong></time>`;
}

function esc(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function page(title: string, body: string, status = 200): Response {
  // The same layout as every other licensing page (agnusdei.ai's header,
  // stylesheets and footer), so cancelling looks like the rest of the site.
  return new Response(
    licensingLayout({ title: `${esc(title)} | Bede`, path: "none", body: `\n${body}\n` }),
    { status, headers: pageHeaders() },
  );
}

/** The two ways to prove a subscription, and the one that needs nothing.
 * Reachable with no credential at all, so it is also the page a customer can
 * be sent to from anywhere. */
export function cancelEntryPage(): string {
  return licensingLayout({ title: "Cancel a Bede subscription | Bede", path: "none", body: cancelEntryBody() });
}

function cancelEntryBody(): string {
  return `<h1>Cancel Bede</h1>
<h2>With your license key</h2>
<p>It is in the email we sent when you bought Bede.</p>
<form method="post" action="/cancel/view">
  <label for="license_key">License key</label>
  <input id="license_key" name="license_key" required autocomplete="off" />
  <button type="submit">Continue</button>
</form>

<h2>By email</h2>
<p>Members can also <a href="/account">sign in</a> to see their key, bills and renewal. Or we will send a link that works for one hour.</p>
<form method="post" action="/cancel/email-link">
  <label for="link_email">Account email</label>
  <input id="link_email" name="account_email" type="email" required />
  <button class="secondary" type="submit">Send me a link</button>
</form>

<h2 id="request">Can’t do either?</h2>
<p>Send a request. We will reply by email.</p>
<form method="post" action="/cancel/request">
  <label for="req_email">Account email</label>
  <input id="req_email" name="account_email" type="email" required />
  <label for="req_name">Your name (optional)</label>
  <input id="req_name" name="name" autocomplete="off" />
  <label for="req_ref">License key or invoice number (optional)</label>
  <input id="req_ref" name="subscription_reference" autocomplete="off" />
  <button class="secondary" type="submit">Send cancellation request</button>
</form>
<p class="fine">We never ask for your password or card number here.</p>`;
}

/** Shapes the handlers answer with. Declared structurally so this module reads
 * the description rather than re-deriving anything from billing state. */
interface ScreenPayload {
  readonly ok: boolean;
  readonly screen?: {
    readonly screen: string;
    readonly action: string | null;
    readonly mayManagePaymentMethod: boolean;
    readonly mayViewInvoices: boolean;
    readonly mayShowRefundLink: boolean;
    readonly mayClaimNoFurtherCharges: boolean;
    readonly invoicesNeedingReview: readonly {
      readonly amount: { readonly minorUnits: number; readonly currency: string };
      readonly dateIso: string;
      readonly status: string;
    }[];
    /** What this screen may say about trial access after cancelling. Null
     * where the question does not arise. The page renders the sentence the
     * DESCRIPTION names; it does not know which policy is in force. */
    readonly trialAccess:
      | { readonly kind: "ends_on_cancellation" }
      | { readonly kind: "continues_until"; readonly untilIso: string }
      | null;
  };
  readonly refusals?: readonly string[];
  readonly error?: string;
  readonly renewal_due?: boolean;
  readonly alternative_route?: string;
}

interface OutcomePayload {
  readonly error?: string;
  readonly outcome?: string;
  readonly confirmed_at?: string;
  readonly paid_access_ends_at?: string | null;
  readonly trial_access_until?: string | null;
  readonly membership_ended?: boolean;
  readonly renewal_unmatched?: boolean;
  readonly request_id?: string;
  readonly request_recorded_at?: string;
  readonly received_at?: string;
  readonly claims?: {
    readonly mayShowSuccess: boolean;
    readonly mayClaimRequestReceived: boolean;
    readonly mayClaimChargesStopped: boolean;
    readonly mayClaimEmailSent: boolean;
    readonly mayPromiseRetry: boolean;
    readonly mustOfferAlternativeRoute: boolean;
    readonly submissionDisabled: boolean;
  };
  readonly alternative_route?: string;
}

/** Re-present a form submission as the JSON request the handlers read, so the
 * pages and the API cannot diverge on how a credential is interpreted. */
async function asJsonRequest(request: Request): Promise<{ req: Request; fields: URLSearchParams }> {
  const fields = new URLSearchParams(await request.text());
  const body: Record<string, string> = {};
  for (const [key, value] of fields) {
    if (value.trim().length > 0) body[key] = value;
  }
  return {
    req: new Request(request.url, {
      method: "POST",
      headers: { "content-type": "application/json", ...credentialHeaders(request) },
      body: JSON.stringify(body),
    }),
    fields,
  };
}

/** The limiter identifies clients by `CF-Connecting-IP`; a reconstructed
 * Request would otherwise look like a different, unthrottled caller. */
function credentialHeaders(request: Request): Record<string, string> {
  const ip = request.headers.get("cf-connecting-ip");
  return ip === null ? {} : { "cf-connecting-ip": ip };
}

/** The page route for tier 3. Deliberately NOT the `alternative_route` the
 * JSON handlers return: that value (`/v1/cancel/request`) is the API endpoint
 * and reads JSON, so posting this page's form to it would 400 at the exact
 * moment a customer had been told "here is the route that works". The JSON
 * answer is for API consumers; a page points at a page. A test caught this
 * before it shipped. */
const REQUEST_PAGE = "/cancel/request";

const membershipLink = `<p><a href="/account">Go to my membership</a></p>`;
const busy = (res: Response) => busyPage("/cancel", res.headers.get("retry-after") ?? undefined);

/** When there is no screen to show: what happened, and what the family can do.
 * `error` is the code the handler answered with. */
function problemPage(error: string | undefined, status: number): Response {
  if (error === "not_identified") {
    return page("We could not find that key or link", `<h1>We could not find that key or link</h1>
<p>Nothing was changed. Check the key, or <a href="/cancel">ask for a new link</a>.</p>`, 404);
  }
  if (error === "membership_ended") {
    return page("This membership has already ended", `<h1>This membership has already ended</h1>
<p>You will not be charged again. You can still view and export your family’s records in Bede.</p>
${membershipLink}`);
  }
  if (error === "provider_unavailable") {
    return page("We could not reach Stripe", `<h1>We could not reach Stripe</h1>
<p>Stripe is our payment company. Nothing was changed. Please try again in a few minutes.</p>
<p>Still not working? <a href="/cancel#request">Send a request</a>.</p>
<p><a href="/cancel">Back</a></p>`, status);
  }
  return page(
    "We couldn’t confirm your subscription",
    `<h1>We couldn’t confirm your subscription</h1>
<p>Nothing has been changed. <a href="/account">Sign in to your membership</a> to pay an overdue bill or end it yourself.</p>
<p>Or send a request and we will reply by email.</p>
<form method="post" action="${REQUEST_PAGE}">
  <label for="fb_email">Account email</label>
  <input id="fb_email" name="account_email" type="email" required />
  <button type="submit">Send cancellation request</button>
</form>
<p><a href="/cancel">Back</a></p>`,
    status,
  );
}

/** The renewal was declined. Paying it needs the membership page; ending it
 * needs only what the family used to get here. */
function overduePage(field: string, credential: string): Response {
  return page("Your renewal payment did not go through", `<h1>Your renewal payment did not go through</h1>
<p>To keep Bede, sign in to pay or change your card.</p>
<p><a class="cta" href="/account">Go to my membership</a></p>
<h2>Don’t want to renew?</h2>
<p>End your membership now. You will not owe this bill. Lessons stop, and you can still view and export your family’s records.</p>
<form method="post" action="/cancel/confirm">
  <input type="hidden" name="${field}" value="${esc(credential)}" />
  <button class="secondary" type="submit">End my membership</button>
</form>
<p><a href="/cancel">Back</a></p>`);
}

function money(amount: { minorUnits: number; currency: string }): string {
  // Minor units divided by 100 covers the currencies this service sells in.
  // A zero-decimal currency would need its own rule, and none is configured,
  // so this stays simple rather than pretending to a generality it lacks.
  return `${(amount.minorUnits / 100).toFixed(2)} ${amount.currency.toUpperCase()}`;
}

/** POST /cancel/view — read the subscription back and show its screen. */
export async function handleCancelViewPage(
  request: Request,
  env: Env,
  limiter: SlidingWindowLimiter,
  deps: {
    provider?: BillingProvider;
    policy?: CancellationPolicy;
    authorisation?: PromiseAuthorisation;
  } = {},
): Promise<Response> {
  const { req, fields } = await asJsonRequest(request);
  const res = await handleCancelState(req, env, limiter, deps);
  if (res.status === 429) return busy(res);
  const body = (await res.json()) as ScreenPayload;
  const credentialField = fields.has("token") ? "token" : "license_key";
  const who = await peekSubscription(env.DB, { [credentialField]: fields.get(credentialField) ?? "" });
  const { html: contract, signed } = who === null ? { html: "", signed: false } : await contractSection(env, who, {
    field: credentialField, value: fields.get(credentialField) ?? "" });
  if (signed) return page("Your cancellation", `<h1>Your cancellation</h1>\n${contract}\n${membershipLink}`);
  if (!body.ok || body.screen === undefined) {
    if (body.error === "renewal_overdue") return overduePage(credentialField, fields.get(credentialField) ?? "");
    // The note alone is no way forward; the signed form is.
    if (contract.includes("<form")) return page("Cancel Bede", `<h1>Cancel Bede</h1>\n${contract}
<p><a href="/cancel">Back</a></p>`);
    return problemPage(body.error, res.status);
  }

  const screen = body.screen;
  const credential = fields.get("license_key") ?? fields.get("token") ?? "";
  const trial = screen.screen === "authorized_trial";

  // Each sentence is chosen by the description, never by a billing fact.
  const heading = trial
    ? "Cancel your subscription"
    : screen.action === null
      ? "Renewal is canceled"
      : contract.includes("<form") ? "Cancel Bede" : "Cancel renewal";

  // The remaining-trial-access sentence, chosen by the description rather than
  // by this module. Both branches are real copy for a real ruling; which one
  // is reachable is decided in `cancellation.ts`, which refuses the screen
  // entirely while the ruling is unmade.
  const trialAccessSentence =
    screen.trialAccess === null
      ? ""
      : screen.trialAccess.kind === "continues_until"
        ? `<p>You can continue using your trial until
${timeTag(screen.trialAccess.untilIso)}.</p>`
        : `<p>Your trial lesson access will end when the cancellation is
complete.</p>`;

  const lead =
    screen.action === null
      ? screen.trialAccess !== null
        ? `<p>Your Bede trial will not convert to a paid subscription.</p>
${trialAccessSentence}`
        : `<p>Your subscription will not renew. Changed your mind? You can turn renewal back on from your membership page.</p>
${membershipLink}`
      : trial
        ? `<p>Cancelling will stop your trial from converting to a paid
subscription, so the scheduled subscription charge will not be made. It does
not restart or extend the trial.</p>
${trialAccessSentence}`
        : body.renewal_due
        ? `<p>Your paid year has just ended. We have not charged you for another one. If you turn off
renewal now, lessons stop and we will not charge you. You can still view and export your family’s records.</p>`
        : `<p>You can use Bede until the time you paid for ends. We will not charge you for
another year. You will not get a refund.</p>`;

  const invoiceNote = screen.mayClaimNoFurtherCharges
    ? ""
    : `<div class="note"><strong>An open bill needs review.</strong><dl>${screen.invoicesNeedingReview
        .map(
          (inv) =>
            `<dt>${esc(inv.dateIso.slice(0, 10))}</dt><dd>${esc(money(inv.amount))} — ${esc(inv.status)}</dd>`,
        )
        .join("")}</dl><p>You can still cancel your renewal.</p></div>`;

  const action =
    screen.action === null
      ? ""
      : `<form method="post" action="/cancel/confirm">
  <input type="hidden" name="${fields.has("token") ? "token" : "license_key"}" value="${esc(credential)}" />${body.renewal_due ? `
  <input type="hidden" name="renewal_due" value="yes" />` : ""}
  <button type="submit">${screen.action === "cancel_subscription" ? "Confirm cancellation" : "Turn off renewal"}</button>
</form>
<p>Want to keep Bede? Nothing was changed. <a href="/account">Go to my membership</a></p>`;

  return page(
    heading,
    `<h1>${esc(heading)}</h1>
${contract}
${lead}
${invoiceNote}
${action}`,
  );
}

/** POST /cancel/confirm — perform it, and say only what was confirmed. */
export async function handleCancelConfirmPage(
  request: Request,
  env: Env,
  limiter: SlidingWindowLimiter,
  deps: {
    provider?: BillingProvider;
    policy?: CancellationPolicy;
    authorisation?: PromiseAuthorisation;
    sendConfirmation?: (input: { to: string; subject: string; html: string }) => Promise<void>;
  } = {},
): Promise<Response> {
  const { req, fields } = await asJsonRequest(request);
  const res = await handleCancelConfirm(req, env, limiter, deps);
  if (res.status === 429) return busy(res);
  const body = (await res.json()) as OutcomePayload;
  if (body.outcome === "ending") {
    return page("We are ending your membership", `<h1>We are ending your membership</h1>
<p>We have your request. It can take a few minutes. You do not need to do anything else.</p>
<p>You can still view and export your family’s records in Bede.</p>
${membershipLink}`, 202);
  }
  const claims = body.claims;
  if (claims === undefined) return problemPage(body.error, res.status);

  if (claims.mayShowSuccess && body.trial_access_until) {
    return page(
      "Your Bede trial will not convert",
      `<h1>Your Bede trial will not convert to a paid subscription.</h1>
<p>You can continue using your trial until ${timeTag(body.trial_access_until)}.</p>
<p>Cancelling does not restart or extend the trial.</p>
${body.confirmed_at ? `<p class="fine">Confirmed ${when(body.confirmed_at)}</p>` : ""}
<p>${
  claims.mayClaimEmailSent
    ? "We emailed you a confirmation."
    : "We could not email you a confirmation, but your cancellation is confirmed. Keep this page as your record."
}</p>
${membershipLink}`,
    );
  }

  if (claims.mayShowSuccess && body.renewal_unmatched) {
    return page("Renewal is canceled", `<h1>Renewal is canceled</h1>
<p>We will not charge you again. You had already paid for another year, but we could not match that payment, so your membership was not renewed.</p>
<p><a class="cta" href="/account">Get my money back</a></p>`);
  }
  if (claims.mayShowSuccess && body.membership_ended) {
    return page("Your membership has ended", `<h1>Your membership has ended</h1>
<p>It will not renew, and we did not charge you for another year.</p>
<p>You can still view and export your family’s records in Bede.</p>
${body.confirmed_at ? `<p class="fine">Confirmed ${when(body.confirmed_at)}</p>` : ""}
<p>${claims.mayClaimEmailSent ? "We emailed you a confirmation." : "We could not email you a confirmation. Keep this page as your record."}</p>
${membershipLink}`);
  }

  if (claims.mayShowSuccess) {
    const endsAt = body.paid_access_ends_at;
    return page(
      "Renewal is canceled",
      `<h1>Renewal is canceled</h1>
${fields.get("renewal_due") === "yes" ? `<p>This year’s renewal payment went through before you turned it off.</p>` : ""}
${claims.mayClaimChargesStopped ? `<p>Your subscription will not renew.</p>` : ""}
${endsAt ? `<p>You can use Bede until ${when(endsAt)}. Before then, you can turn renewal back on from your membership page.</p>` : ""}
${body.confirmed_at ? `<p class="fine">Confirmed ${when(body.confirmed_at)}</p>` : ""}
<p>${
  claims.mayClaimEmailSent
    ? "We emailed you a confirmation."
    : "We could not email you a confirmation, but your cancellation is confirmed. Keep this page as your record."
}</p>
${membershipLink}`,
    );
  }

  // Recorded, not confirmed. Everything here is deliberately about the
  // REQUEST, because the provider has not agreed to anything yet.
  return page(
    "We couldn’t confirm cancellation yet",
    `<h1>We couldn’t confirm cancellation yet</h1>
${
  claims.mayClaimRequestReceived
    ? `<p>We received your request${body.request_recorded_at ? ` ${when(body.request_recorded_at)}` : ""}.</p>`
    : ""
}
<p>It is not canceled yet, so you could still be charged.</p>
${body.request_id ? `<dl><dt>Reference</dt><dd class="ref">${esc(body.request_id)}</dd></dl>` : ""}
${claims.mayPromiseRetry ? `<p>We will retry processing your request and send you an update.</p>` : ""}
${
  claims.mustOfferAlternativeRoute
    ? `<p><a href="/cancel#request">Send us a request instead</a></p>`
    : ""
}
<p><a href="/cancel">Try again</a></p>`,
    res.status,
  );
}

/** POST /cancel/request — tier 3, the route that needs nothing from us. */
export async function handleCancelRequestPage(
  request: Request,
  env: Env,
  limiter: SlidingWindowLimiter,
): Promise<Response> {
  const { req } = await asJsonRequest(request);
  const res = await handleCancelRequest(req, env, limiter);
  if (res.status === 429) return busy(res);
  if (res.status !== 202) {
    const detail = (await res.json()) as { error?: string };
    return page(
      "We couldn’t accept that",
      `<h1>We couldn’t accept that</h1>
<p>${esc(
        detail.error === "unexpected_fields"
          ? "We do not accept that field. We never ask for a password or card details here."
          : "Please check the account email and try again.",
      )}</p>
<p><a href="/cancel">Back</a></p>`,
      res.status,
    );
  }
  const body = (await res.json()) as OutcomePayload;
  return page(
    "Cancellation request received",
    `<h1>Cancellation request received</h1>
<p>It is not canceled yet. We will check your request and email you.</p>
<p class="fine">Received ${body.received_at ? when(body.received_at) : ""}<br>Reference <span class="ref">${esc(body.request_id ?? "")}</span></p>
<p><a href="/cancel">Back</a></p>`,
    202,
  );
}

/** POST /cancel/email-link — tier 1 step one. The same answer either way, so
 * this page cannot be used to discover who holds a subscription. */
export async function handleCancelEmailLinkPage(
  request: Request,
  env: Env,
  limiter: SlidingWindowLimiter,
  deps: { send?: (to: string, link: string) => Promise<void>; ctx?: Pick<ExecutionContext, "waitUntil"> } = {},
): Promise<Response> {
  const { req } = await asJsonRequest(request);
  const res = await handleCancelEmailLink(req, env, limiter, deps);
  if (res.status === 429) return busy(res);
  if (res.status !== 202) {
    return page(
      "We couldn’t accept that",
      `<h1>We couldn’t accept that</h1>
<p>Please check the account email and try again.</p>
<p><a href="/cancel">Back</a></p>`,
      res.status,
    );
  }
  return page(
    "Check your email",
    `<h1>Check your email</h1>
<p>If that address has a subscription, a link is on its way. It works for one hour.</p>
<p>No email? <a href="/cancel">Use your license key or send a request</a>.</p>`,
    202,
  );
}
