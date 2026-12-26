/**
 * Every Bede email arrives in the agnusdei.ai look (owner report 2026-12-16:
 * the trial email had no logo and no colors), with a plain-text copy of the
 * same words, and in the plain copy rules: no exclamation mark, no em dash.
 */

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { EMAIL_COLORS, LOGO_URL, htmlToText } from "../../src/email/layout";
import {
  cancellationConfirmedEmail,
  licenseDeliveryEmail,
  trialDeliveryEmail,
  trialEndingEmail,
} from "../../src/email/resend";
import { DOWNLOAD_URL, SUPPORT_EMAIL } from "../../src/onboarding";

const KEY = "eyJhbGciOiJFZERTQSJ9payloadpayloadpayload.c2lnbmF0dXJlc2lnbmF0dXJlc2lnbmF0dXJl";
const STOREFRONT = "https://licensing.example.test";

const EMAILS: Array<[string, { subject: string; html: string }]> = [
  ["license", licenseDeliveryEmail({ planName: "Annual Family Membership", licenseKey: KEY })],
  ["trial, checkout open", trialDeliveryEmail({ expiresDate: "2027-01-16", licenseKey: KEY, storefrontUrl: STOREFRONT })],
  [
    "trial, checkout closed",
    trialDeliveryEmail({ expiresDate: "2027-01-16", licenseKey: KEY, storefrontUrl: STOREFRONT, checkoutOpen: false }),
  ],
  ["trial ending", trialEndingEmail({ expiresDate: "2027-01-16", daysLeft: 3, termDays: 30, storefrontUrl: STOREFRONT })],
  [
    "trial ending, checkout closed",
    trialEndingEmail({ expiresDate: "2027-01-16", daysLeft: 1, termDays: 30, storefrontUrl: STOREFRONT, checkoutOpen: false }),
  ],
  [
    "trial cancellation",
    cancellationConfirmedEmail({
      confirmedAtIso: "2026-12-20T09:00:00.000Z",
      paidAccessEndsAtIso: null,
      trialAccessUntilIso: "2027-01-16T00:00:00.000Z",
      reference: "req_1",
      storefrontUrl: STOREFRONT,
    }),
  ],
  [
    "renewal cancellation",
    cancellationConfirmedEmail({
      confirmedAtIso: "2026-12-20T09:00:00.000Z",
      paidAccessEndsAtIso: "2027-12-20T00:00:00.000Z",
      reference: "req_2",
      storefrontUrl: STOREFRONT,
    }),
  ],
];

describe("the Bede email layout", () => {
  it("uses agnusdei.ai's own colors", () => {
    const css = readFileSync(
      fileURLToPath(new URL("../../../site/assets/cohesive-theme.css", import.meta.url)),
      "utf8",
    );
    const site = (name: string) => css.match(new RegExp(`--bede-${name}:\\s*(#[0-9a-fA-F]{6})`))?.[1]?.toLowerCase();
    expect(EMAIL_COLORS.ink).toBe(site("ink"));
    expect(EMAIL_COLORS.inkSoft).toBe(site("ink-soft"));
    expect(EMAIL_COLORS.paper).toBe(site("paper"));
    expect(EMAIL_COLORS.paperWarm).toBe(site("paper-warm"));
    expect(EMAIL_COLORS.gold).toBe(site("gold"));
    expect(EMAIL_COLORS.goldLight).toBe(site("gold-light"));
    expect(EMAIL_COLORS.forest).toBe(site("forest"));
    expect(EMAIL_COLORS.forestDeep).toBe(site("forest-deep"));
    expect(EMAIL_COLORS.muted).toBe(site("muted"));
    expect(EMAIL_COLORS.rule).toBe(site("rule"));
  });

  it("names a logo that is the site's own file", () => {
    expect(LOGO_URL).toBe("https://agnusdei.ai/assets/agnus-dei-logo.png");
  });

  it.each(EMAILS)("%s: a full HTML document with the logo, the colors and the footer", (_name, email) => {
    const { html } = email;
    expect(html.startsWith("<!doctype html>")).toBe(true);
    expect(html).toContain(`<img src="${LOGO_URL}" width="54" height="59" alt="Agnus Dei"`);
    // The header names Bede in text too, for a client that holds images.
    expect(html).toContain(">Bede</div>");
    expect(html).toContain(`background:${EMAIL_COLORS.paper}`);
    expect(html).toContain(`border-bottom:3px solid ${EMAIL_COLORS.gold}`);
    expect(html).toContain(`color:${EMAIL_COLORS.ink}`);
    expect(html).toContain(`mailto:${SUPPORT_EMAIL}`);
    // Every paragraph is styled: none is left as a bare <p>.
    expect(html).not.toContain("<p>");
    // A hidden preheader, so the inbox shows a real line beside the subject.
    expect(html).toMatch(/<div style="display:none[^"]*">[^<]+<\/div>/);
  });

  it.each(EMAILS)("%s: the plain copy rules", (_name, email) => {
    const text = htmlToText(email.html);
    expect(text).not.toContain("!");
    expect(text).not.toContain("—");
    expect(email.subject).not.toContain("!");
    expect(email.subject).not.toContain("—");
  });

  it("the key emails carry a download button and the key in its own box", () => {
    for (const email of [EMAILS[0]![1], EMAILS[1]![1]]) {
      expect(email.html).toMatch(new RegExp(`<a style="display:inline-block;[^"]*" href="${DOWNLOAD_URL}">Download Bede</a>`));
      expect(email.html).toContain(">Download Bede</a>");
      expect(email.html).toMatch(new RegExp(`word-break:break-all;">${KEY}</p>`));
    }
  });

  it("the plain-text copy has the same words, the key on its own line and no markup", () => {
    const text = htmlToText(EMAILS[1]![1].html);
    expect(text).toContain("Thank you for trying Bede.");
    expect(text).toContain("30-day free trial runs through 2027-01-16.");
    expect(text.split("\n")).toContain(KEY);
    expect(text).toContain(`Download Bede (${DOWNLOAD_URL})`);
    // The address is given once, not again under the button.
    expect(text.split(DOWNLOAD_URL).length - 1).toBe(1);
    // The logo link says nothing; the footer link is just the address.
    expect(text.match(/https:\/\/agnusdei\.ai\/?$/gm)).toHaveLength(1);
    expect(text.trimEnd().endsWith("https://agnusdei.ai/")).toBe(true);
    expect(text).toContain(SUPPORT_EMAIL);
    expect(text).not.toMatch(/<[a-z!/]/i);
    expect(text).not.toMatch(/&[a-z]+;/i);
    // The hidden preheader and the head are left out.
    expect(text.startsWith("Bede")).toBe(true);
    expect(text).not.toContain("Your key and download link are inside");
  });
});
