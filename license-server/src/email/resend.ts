/**
 * Resend HTTP delivery — the email vendor the family instance already uses
 * (homeschool-api/services/email_service.py calls Resend's REST API), called
 * here over `fetch` with no SDK. Plain REST, JSON in / JSON out, and an
 * error that PROPAGATES: a failed delivery must be visible (the event is
 * already recorded; the operator API's resend action — later staged task —
 * re-delivers the stored key), never silently swallowed.
 */

import { dollars } from "../pricing";
import type { Env } from "../types";
import { TRIAL_DAYS } from "../license/issue";
import { DOWNLOAD_URL, SUPPORT_EMAIL } from "../onboarding";
import { emailButton, emailKeyBlock, emailLayout, htmlToText } from "./layout";

const RESEND_URL = "https://api.resend.com/emails";

export interface ResendClient {
  /** Resolves when the provider ACCEPTED the message; rejects otherwise.
   * The provider's own message id is returned when it gave one, so a
   * delivery can later be matched to the provider's dashboard and logs. */
  send(input: { to: string; subject: string; html: string; text?: string }): Promise<void | { id?: string }>;
}

/** Escape for interpolation into HTML email bodies — customer emails are
 * data, and data never reaches HTML unescaped. */
function escapeHtml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

/** What every key email says to do with the key — written for a family
 * installing Bede, not for a developer: no command, no file to edit. The key
 * is shown on its own (the app also accepts it with the old `LICENSE_KEY=`
 * prefix, which earlier emails asked for). */
function activationSteps(licenseKey: string, keyLabel: string): string[] {
  const download = escapeHtml(DOWNLOAD_URL);
  const support = escapeHtml(SUPPORT_EMAIL);
  return [
    "<p>To get started, download Bede, install it, and paste this key when Bede asks for it.</p>",
    emailButton(download, "Download Bede"),
    emailKeyBlock(keyLabel, escapeHtml(licenseKey)),
    "<p>Once the key is in, Bede walks you through setup and your first lesson.</p>",
    `<p>Questions? Write to us at <a href="mailto:${support}">${support}</a>.</p>`,
  ];
}

/** Every template's body, put in the shared layout (logo, colors, footer).
 * `preheader` is the line an inbox shows beside the subject. */
function branded(lines: string[], preheader: string): string {
  return emailLayout({
    body: lines.filter((line) => line.length > 0).join("\n"),
    preheader: escapeHtml(preheader),
    supportEmail: escapeHtml(SUPPORT_EMAIL),
  });
}

/** No license, invitation or bearer credential belongs in a membership notice. */
export function membershipConfirmation(membershipUrl: string) {
  return {
    subject: "Your Bede family membership is active",
    html: branded([
      "<p>Welcome to Bede. Your family's membership is active. Open Bede on the computer linked to your membership.</p>",
      "<p>To view your bills, change your payment method, or manage renewal, choose Manage membership. We'll email you a one-time sign-in code when you request it.</p>",
      emailButton(escapeHtml(membershipUrl), "Manage membership"),
      "<p>Moving to a new computer? Use your backup to bring your family's learning records with you.</p>",
    ], "Your family membership is ready."),
  };
}

/** A separate, purpose-bound sign-in email. Not a license or installation credential. */
export function membershipSignInCode(code: string) {
  return {
    subject: "Your Bede membership sign-in code",
    html: branded([
      "<p>Enter this code on the Manage membership page. It works once and expires in 10 minutes.</p>",
      emailKeyBlock("Your sign-in code:", escapeHtml(code)),
      "<p>Didn't ask for a code? You can ignore this email. Don't share your code with anyone.</p>",
    ], "Your code expires in 10 minutes."),
  };
}

export function licenseDeliveryEmail(input: {
  planName: string;
  licenseKey: string;
  /** Where a paid membership is canceled. */
  cancelUrl?: string;
  /** The membership page. Absent for a complimentary license. */
  accountUrl?: string;
}): { subject: string; html: string } {
  return {
    subject: `Your Bede license: ${input.planName}`,
    html: branded(
      [
        "<p>Thank you for choosing Bede.</p>",
        `<p>Your ${escapeHtml(input.planName)} is active.</p>`,
        ...activationSteps(input.licenseKey, "Your license key:"),
        input.accountUrl
          ? `<p>Your key, bills and renewal are on your membership page. You sign in with this email address: <a href="${escapeHtml(input.accountUrl)}">${escapeHtml(input.accountUrl)}</a></p>`
          : "<p>Keep this email, since it holds your key. If you lose it, write to us and we will send it again.</p>",
        input.cancelUrl
          ? `<p>To cancel a paid membership: <a href="${escapeHtml(input.cancelUrl)}">${escapeHtml(input.cancelUrl)}</a></p>`
          : "",
        "<p>The Bede team</p>",
      ],
      `Your ${input.planName} is active. Your key and download link are inside.`,
    ),
  };
}

/** The buyer's sign-in code (src/identity/buyer.ts). */
export function buyerSignInCode(code: string): { subject: string; html: string } {
  return {
    subject: "Your Bede sign-in code",
    html: branded([
      "<p>Type this code on the Bede page that asked for it. It works once, for 10 minutes.</p>",
      emailKeyBlock("Your code:", escapeHtml(code)),
      "<p>Didn't ask for it? Ignore this email. We will never ask you for this code.</p>",
    ], "Your code works for 10 minutes."),
  };
}

/** What a member is told without asking (src/notices.ts). `dateIso` is the
 * renewal date, the last day of lessons, or the new paid-through date. */
export function membershipNotice(input: {
  kind: "renewal_coming" | "payment_failed" | "renewed"; accountUrl: string; dateIso: string; licenseKey: string;
  /** What a renewal costs before tax. Null when this server did not sell it. */
  renewalCents?: number | null;
}): { subject: string; html: string } {
  const date = escapeHtml(formatInstantCentral(input.dateIso));
  const button = (label: string) => emailButton(escapeHtml(input.accountUrl), label);
  if (input.kind === "renewal_coming") {
    return { subject: "Your Bede membership renews soon", html: branded([
      `<p>Your Bede membership renews on <strong>${date}</strong>. We will charge the card on file ${input.renewalCents ? `<strong>${dollars(input.renewalCents)} plus tax</strong> ` : ""}for another year.</p>`,
      "<p>You can change your card or turn off renewal on your membership page.</p>",
      button("Go to my membership"), "<p>The Bede team</p>",
    ], "You can change your card or turn off renewal.") };
  }
  if (input.kind === "payment_failed") {
    return { subject: "Your Bede renewal payment did not go through", html: branded([
      "<p>We could not charge your card for another year of Bede.</p>",
      `<p>Lessons keep working until <strong>${date}</strong>. After that, you can still view and export your family's records.</p>`,
      "<p>You can pay with this card or another one on your membership page. You can also end your membership there.</p>",
      button("Fix my payment"), "<p>The Bede team</p>",
    ], "Lessons keep working for a few more days.") };
  }
  return { subject: "Your Bede membership is renewed", html: branded([
    `<p>Thank you. You have paid for Bede until <strong>${date}</strong>.</p>`,
    "<p>Here is your new license key. In Bede, open Parent Setup, find License, paste the key, and press Apply. Your old key will stop working soon.</p>",
    emailKeyBlock("Your new license key:", escapeHtml(input.licenseKey)),
    "<p>Your lessons and records stay as they are.</p>",
    button("Go to my membership"), "<p>The Bede team</p>",
  ], "Your new license key is inside.") };
}

/** The trial template — deliberately its own email (the spec's delivery
 * rule): it says TRIAL up front, carries the baked-in expiry date, and
 * points at the same paste-a-key setup. No billing language — no card was
 * ever taken.
 *
 * **And no price, cadence or recurrence claim**, which it used to carry: it
 * asserted "$2,149/year" on day zero, in the first email a family receives,
 * before they had chosen a plan or a billing frequency. Material terms are
 * disclosed in full against a chosen plan immediately before billing
 * information is collected, and nowhere else — a partial set read three
 * weeks early is the version a family remembers, and it is the version they
 * were never asked to consent to. */
export function trialDeliveryEmail(input: {
  expiresDate: string;
  licenseKey: string;
  /** Where the plans and their full terms are shown. Passed in rather than
   * hardcoded so the link is this deployment's own. */
  storefrontUrl: string;
  /** Whether paid checkout is open (storefront.ts's checkoutAvailable). While
   * it is not, the email says so instead of pointing at plans that cannot be
   * bought. Omitted means open, the behavior before this field existed. */
  checkoutOpen?: boolean;
}): {
  subject: string;
  html: string;
} {
  const checkoutOpen = input.checkoutOpen ?? true;
  return {
    // `TRIAL_DAYS`, never a literal: a key is signed with the term in
    // force when it was minted, and a literal here would mislabel any key
    // signed under a different one.
    subject: `Your Bede ${TRIAL_DAYS}-day free trial`,
    html: branded([
      "<p>Thank you for trying Bede.</p>",
      // No card was taken, and that is stated as the fact it is. What is NOT
      // stated is the old blanket "nothing will auto-charge": register entry
      // 39 §2 forbids retaining it, because the trial now converts to a
      // recurring subscription once a family provides a card and authorizes
      // the charge. Saying "no card was taken" is true and narrow; saying
      // "nothing will ever auto-charge" is a promise about a flow that now
      // exists.
      `<p>Your ${TRIAL_DAYS}-day free trial runs through <strong>${escapeHtml(input.expiresDate)}</strong>. We did not ask for a card, and none is on file. When the trial ends, lessons stop until you add a license.</p>`,
      ...activationSteps(input.licenseKey, "Your trial license key"),
      // Same rule as the trial-ending notice below: no price, no cadence, no
      // recurrence claim. This one asserted "$2,149/year" on DAY ZERO, before
      // the family had chosen a plan or a billing frequency, in the first
      // email they receive. Material terms are shown in full against a chosen
      // plan immediately before billing information is collected — nowhere
      // else, because a partial set read early is the version a family
      // remembers.
      checkoutOpen
        ? `<p>To stay with Bede once the trial ends, the plans and their full terms are at <a href="${escapeHtml(input.storefrontUrl)}">${escapeHtml(input.storefrontUrl)}</a>.</p>`
        : "<p>Paid membership is not open yet.</p>",
      "<p>The Bede team</p>",
    ], `Your free trial runs through ${input.expiresDate}. Your key and download link are inside.`),
  };
}

/** The trial-ending reminder — the one notice sent between issuance and the
 * product stopping.
 *
 * Deliberately plain about the consequence. A reminder that says "upgrade now!"
 * and not "the app stops tutoring on this date" is a sales email pretending to
 * be a service one, and the family finds out the hard way. So it states the
 * date and what happens on it, because a family about to lose lessons is owed
 * both in plain words.
 *
 * `termDays` is the KEY's own term, passed in rather than read from
 * `TRIAL_DAYS`: a trial already running when decision 36 shortened the term
 * carries 30 days, and telling that family their "7-day trial" ends in three
 * weeks would be both wrong and confusing.
 *
 * **This is not decision 36’s §3 pre-card notice.** That one must state the plan,
 * the billing cadence, the exact recurring amount and currency, when the first
 * charge lands, and how to cancel before it — and three of those are
 * unresolved (decision 36). Writing a half-set of those disclosures into this
 * email would produce something a later reader mistakes for the real notice,
 * so this stays a trial-ending note and says only what is true today.
 */
export function trialEndingEmail(input: {
  expiresDate: string;
  daysLeft: number;
  termDays: number;
  /** Where the plans and their full terms are shown. Passed in rather than
   * hardcoded: the notice must point at the real storefront for THIS
   * deployment, and a stale link in a billing email is a dead end at the
   * one moment a family is deciding whether to stay. */
  storefrontUrl: string;
  /** As trialDeliveryEmail's: while paid checkout is not open, the notice
   * says so rather than describing a subscription nobody can start. */
  checkoutOpen?: boolean;
}): {
  subject: string;
  html: string;
} {
  const { storefrontUrl } = input;
  const checkoutOpen = input.checkoutOpen ?? true;
  const when =
    input.daysLeft <= 0
      ? "today"
      : input.daysLeft === 1
        ? "tomorrow"
        : `in ${input.daysLeft} days`;
  return {
    subject: `Your Bede trial ends ${when}`,
    html: branded([
      `<p>Your Bede ${input.termDays}-day free trial ends on <strong>${escapeHtml(input.expiresDate)}</strong> (${escapeHtml(when)}).</p>`,
      "<p>After that, lessons stop until you add a license. You can still sign in, and nothing on your computer is deleted. Your family's work stays in your home.</p>",
      // Narrow and true: no card is on file. Deliberately NOT the old
      // blanket "nothing will auto-charge", which decision 36 §2 forbids
      // retaining now that the trial converts.
      checkoutOpen
        ? "<p>No card is on file. If you subscribe, you will enter a card and agree to the recurring charge yourself.</p>"
        : "<p>No card is on file.</p>",
      // DELIBERATELY NAMES NO PRICE, CADENCE OR RECURRENCE. This line used
      // to read "$2,149 USD per year ... recurring yearly until cancelled",
      // which was three separate problems in one sentence. It stated
      // material terms (plan, amount, currency, cadence, recurrence) in an
      // email this file’s own docstring says is NOT the pre-card notice. It
      // asserted ANNUAL before the customer had selected a cadence, which
      // the approved flow puts first. And it promised a charge recurring
      // "until cancelled" while no cancellation route existed anywhere in
      // the product — a representation about an experience a family could
      // not actually have. Material terms belong where they can be shown in
      // full, immediately before billing information is collected, against
      // a plan the customer has chosen; an email sent on day 2 is none of
      // those things. So this points at where the plans are shown and makes
      // one promise only — the promise that nothing is decided here.
      checkoutOpen
        ? `<p>To keep using Bede, choose a plan at <a href="${escapeHtml(storefrontUrl)}">${escapeHtml(storefrontUrl)}</a>. You pick the plan and how often you pay, and you see the price, the first charge date and how to cancel before you enter a card.</p>`
        : `<p>Paid membership is not open yet. If you want to keep using Bede, write to us at <a href="mailto:${escapeHtml(SUPPORT_EMAIL)}">${escapeHtml(SUPPORT_EMAIL)}</a>.</p>`,
      "<p>If Bede is not right for your family, you don't need to do anything.</p>",
      "<p>The Bede team</p>",
    ], `Your Bede trial ends ${input.expiresDate} (${when}).`),
  };
}

/**
 * The cancellation confirmation.
 *
 * **Every sentence is generated from the verified outcome**, never from
 * assumed terms. There is no price, no cadence and no plan name in here: a
 * cancellation confirmation is not the moment to restate what somebody is
 * paying, and reconstructing those from configuration would mean a stale
 * figure arriving at exactly the point a customer is checking our accuracy.
 * `test/email/disclosure.test.ts`'s scan covers this template for the same
 * reason it covers the trial emails.
 *
 * **The access-end date is OPTIONAL and omitted when it is not
 * authoritative.** `paidAccessEndsAtIso` null simply drops the sentence; a
 * guessed date in a billing email is worse than no date, because the customer
 * plans around it.
 *
 * **Nothing here promises a refund or Community access.** Both are unresolved
 * (`src/promises.ts`), so the only refund sentence present is the DISCLAIMER —
 * that cancelling renewal does not itself refund the current payment — which
 * exists precisely so a customer does not assume the opposite.
 */
/** A readable form of an instant, always in UTC and always labelled so. The
 * exact ISO value is shown beside it, so the readable form can never be the
 * only statement of when access ends. */
export function formatInstantUtc(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const months = ["January","February","March","April","May","June","July","August","September","October","November","December"];
  const hh = String(d.getUTCHours()).padStart(2, "0");
  const mm = String(d.getUTCMinutes()).padStart(2, "0");
  return `${months[d.getUTCMonth()]} ${d.getUTCDate()}, ${d.getUTCFullYear()}, ${hh}:${mm} UTC`;
}

export function cancellationConfirmedEmail(input: {
  /** The instant the provider confirmed it. */
  readonly confirmedAtIso: string;
  /** Authoritative end of already-paid access, or null when we do not have
   * one we can stand behind. */
  readonly paidAccessEndsAtIso: string | null;
  /** The subscription's own original trial expiry, set ONLY for a verified
   * trial cancellation under the adopted retained-access ruling. Null for a
   * paid renewal, and null whenever the expiry was not read back. */
  readonly trialAccessUntilIso?: string | null;
  /** The ledger/request reference, so a support enquiry and our own record
   * meet. */
  readonly reference: string;
  readonly storefrontUrl: string;
}): { subject: string; html: string } {
  const accountUrl = `${input.storefrontUrl}/account`;
  const confirmed = `<p><strong>Cancellation confirmed:</strong> ${escapeHtml(formatInstantCentral(input.confirmedAtIso))}</p>`;
  if (input.trialAccessUntilIso) {
    const until = input.trialAccessUntilIso;
    return {
      subject: "Your Bede trial will not convert to a paid subscription",
      html: branded([
        "<p>Your Bede trial will not convert to a paid subscription.</p>",
        `<p>You can continue using your trial until <strong>${escapeHtml(formatInstantUtc(until))}</strong> (${escapeHtml(until)}).</p>`,
        "<p>Canceling does not restart or extend the trial.</p>",
        confirmed,
        `<p><strong>Reference:</strong> ${escapeHtml(input.reference)}</p>`,
        emailButton(escapeHtml(accountUrl), "Go to my membership"),
        "<p>The Bede team</p>",
      ], "Your trial will not convert to a paid subscription."),
    };
  }
  const ends = input.paidAccessEndsAtIso;
  const over = ends !== null && Date.parse(ends) <= Date.parse(input.confirmedAtIso);
  return {
    subject: "Your Bede renewal is canceled",
    html: branded([
      "<p>Your subscription will not renew.</p>",
      confirmed,
      ends === null ? "" : `<p><strong>${over ? "Paid access ended" : "Paid access ends"}:</strong> ${escapeHtml(formatInstantCentral(ends))}</p>`,
      `<p><strong>Reference:</strong> ${escapeHtml(input.reference)}</p>`,
      ends === null
        ? "<p>You can keep using the plan you have already paid for.</p>"
        : over
          ? "<p>Your paid year has ended, so lessons have stopped. We did not charge you for another year. You can still view and export your family's records.</p>"
          : "<p>You can keep using Bede until then. Changed your mind? Before then, you can turn renewal back on from your membership page.</p>",
      // The disclaimer, not a promise. Present so nobody assumes the inverse.
      // Nothing was paid for a year that has not begun.
      over ? "" : "<p>Canceling renewal does not automatically refund your current payment.</p>",
      emailButton(escapeHtml(accountUrl), "Go to my membership"),
      "<p>The Bede team</p>",
    ], "Your subscription will not renew."),
  };
}

/** For a family to read: Central time, as the trial's end is shown. */
export function formatInstantCentral(iso: string): string {
  return new Date(iso).toLocaleString("en-US", { timeZone: "America/Chicago", dateStyle: "long", timeStyle: "short" }) + " Central time";
}

export function formatMoney(minorUnits: number, currency: string): string {
  return new Intl.NumberFormat("en-US", { style: "currency", currency: currency.toUpperCase() }).format(minorUnits / 100);
}

export function cancellationLinkEmail(link: string): { subject: string; html: string } {
  return {
    subject: "Your Bede cancellation link",
    html: branded([
      "<p>Use this link to cancel Bede. Opening it changes nothing.</p>",
      emailButton(escapeHtml(link), "Continue"),
      "<p>It works once, for one hour. Didn't ask for it? Ignore this email.</p>",
    ], "Opening this link changes nothing."),
  };
}

/** The family's copy of the 30-day cancellation they signed (decision 72). */
export function contractCancelledEmail(input: {
  statement: string; signedName: string; signedAtIso: string; amount: number; currency: string;
  refunded: boolean; reference: string;
}): { subject: string; html: string } {
  const money = escapeHtml(formatMoney(input.amount, input.currency));
  return {
    subject: "Your Bede contract is canceled",
    html: branded([
      input.refunded
        ? `<p>Your <strong>${money}</strong> refund is complete. It may take your bank a few days to show it.</p>`
        : `<p>Your <strong>${money}</strong> refund has started. It is not complete yet. Stripe, our payment company, is processing it.</p>`,
      `<p>We will not charge you again. ${input.refunded ? "Lessons have stopped. You can still view and export your family's records in Bede." : "Lessons keep working until your refund is complete."} Your family's lesson records stay on your computer.</p>`,
      `<p><strong>You signed:</strong> ${escapeHtml(input.statement)}</p>`,
      `<p>${escapeHtml(input.signedName)}, ${escapeHtml(formatInstantCentral(input.signedAtIso))}</p>`,
      `<p><strong>Reference:</strong> ${escapeHtml(input.reference)}</p>`,
      "<p>The Bede team</p>",
    ], "Your contract is canceled."),
  };
}

/** The mail settings every send reads. `env` satisfies it, and every caller
 * passes `env`, so the allowlist cannot be forgotten at a call site. */
export type MailConfig = Pick<Env, "RESEND_API_KEY" | "RESEND_FROM_ADDRESS" | "EMAIL_RECIPIENT_ALLOWLIST"> &
  Partial<Pick<Env, "BEDE_ENVIRONMENT">>;

/** Thrown when a send is refused because the recipient is not on
 * EMAIL_RECIPIENT_ALLOWLIST. The message carries no address. */
/** Resend's error names are short snake_case tokens (validation_error,
 * rate_limit_exceeded, ...). Anything else is reported as no code at all, so
 * free text from the provider can never reach a log or a stored row. */
export function providerErrorCode(name: unknown): string | null {
  return typeof name === "string" && /^[a-z][a-z0-9_]{0,47}$/.test(name) ? name : null;
}

/** A send the provider refused. Its message is built from the HTTP status and
 * a closed, short provider code only: never the response body, which can
 * carry the recipient's address. */
export class ResendDeliveryError extends Error {
  constructor(
    readonly status: number,
    readonly code: string | null,
  ) {
    super(`Resend delivery failed (${status}${code ? ` ${code}` : ""})`);
    this.name = "ResendDeliveryError";
  }
}

/** What may be logged or stored about a failed send: a short token, never
 * the error object or a provider message. */
export function sendFailureReason(err: unknown): string {
  if (err instanceof ResendDeliveryError) return `resend_${err.status}${err.code ? `_${err.code}` : ""}`;
  if (err instanceof RecipientNotAllowedError) return err.code;
  return err instanceof Error && /^[A-Za-z][A-Za-z0-9_]{0,47}$/.test(err.name) ? err.name : "error";
}

export class RecipientNotAllowedError extends Error {
  constructor(
    /** Why: not on the allowlist, or a reserved domain that can receive
     * nothing (RFC 2606/6761), such as a committed placeholder. */
    readonly code: "recipient_not_allowlisted" | "recipient_reserved_domain" = "recipient_not_allowlisted",
  ) {
    super(
      code === "recipient_reserved_domain"
        ? "recipient is on a reserved domain that can receive nothing; nothing was sent"
        : "recipient is not on EMAIL_RECIPIENT_ALLOWLIST; nothing was sent",
    );
    this.name = "RecipientNotAllowedError";
  }
}

/** Domains reserved by RFC 2606 and RFC 6761: mail to them goes nowhere.
 * A committed placeholder such as owner@example.invalid must never be POSTed
 * to the mail provider, even when it is on the allowlist. */
const RESERVED_TLDS = [".invalid", ".example", ".test", ".localhost"];
const RESERVED_DOMAINS = ["example.com", "example.net", "example.org"];

export function isReservedRecipient(address: string): boolean {
  const at = address.trim().toLowerCase().lastIndexOf("@");
  if (at < 0) return false;
  const domain = address.trim().toLowerCase().slice(at + 1).replace(/\.$/, "");
  if (RESERVED_TLDS.some((tld) => domain.endsWith(tld) || domain === tld.slice(1))) return true;
  return RESERVED_DOMAINS.some((d) => domain === d || domain.endsWith(`.${d}`));
}

/** The allowlist as exact, lowercased addresses. `null` means no
 * restriction (empty or unset). A value that is set but holds no usable
 * address answers an empty list, which refuses everything: a staging Worker
 * with a broken allowlist must write to nobody, never to everybody. */
export function parseAllowlist(raw: string | undefined): string[] | null {
  const text = (raw ?? "").trim();
  if (text.length === 0) return null;
  return text
    .split(",")
    .map((part) => part.trim().toLowerCase())
    .filter((part) => /^[^\s@]+@[^\s@]+$/.test(part));
}

/** Whether this deployment may write to `to`. On staging an unset or empty
 * allowlist refuses everything rather than allowing everything: there the
 * allowlist is all that keeps a public test page and its crons from emailing
 * strangers from the production sending domain. */
export function recipientAllowed(
  mail: Pick<Env, "EMAIL_RECIPIENT_ALLOWLIST"> & Partial<Pick<Env, "BEDE_ENVIRONMENT">>,
  to: string,
): boolean {
  const allowed = parseAllowlist(mail.EMAIL_RECIPIENT_ALLOWLIST);
  if (allowed === null) return mail.BEDE_ENVIRONMENT !== "staging";
  return allowed.includes(to.trim().toLowerCase());
}

/**
 * The one place an email leaves this Worker. The recipient allowlist is
 * checked here, before the request is built, so a refused send never reaches
 * the mail provider whichever route, cron or alert asked for it.
 */
export function createResendClient(mail: MailConfig): ResendClient {
  const apiKey = mail.RESEND_API_KEY;
  const fromAddress = mail.RESEND_FROM_ADDRESS;
  return {
    async send({ to, subject, html, text }: { to: string; subject: string; html: string; text?: string }): Promise<{ id?: string }> {
      if (isReservedRecipient(to)) throw new RecipientNotAllowedError("recipient_reserved_domain");
      if (!recipientAllowed(mail, to)) throw new RecipientNotAllowedError();
      const response = await fetch(RESEND_URL, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${apiKey}`,
          "Content-Type": "application/json",
        },
        // Replies go to SUPPORT_EMAIL (bede@agnusdei.ai), the address every
        // email gives for questions (owner direction 2026-12-16). Every email
        // also carries a plain-text copy of the same words, for a client that
        // shows text only (owner report 2026-12-16).
        body: JSON.stringify({
          from: fromAddress,
          reply_to: SUPPORT_EMAIL,
          to,
          subject,
          html,
          text: text ?? htmlToText(html),
        }),
      });
      if (!response.ok) {
        // Never swallow, and never keep the body: the provider can echo the
        // request (the recipient's address among it) into its error message.
        // Only the status and Resend's own short error name are kept.
        const body = (await response.json().catch(() => null)) as { name?: unknown } | null;
        throw new ResendDeliveryError(response.status, providerErrorCode(body?.name));
      }
      const accepted = (await response.json().catch(() => null)) as { id?: unknown } | null;
      return typeof accepted?.id === "string" ? { id: accepted.id } : {};
    },
  };
}
