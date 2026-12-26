/**
 * While paid checkout is not open, no trial email implies that it is.
 *
 * A trial-only deployment (no Stripe key) answers 503 at checkout and its
 * storefront says "Paid membership is not open yet". The two trial emails
 * used to point at "the plans and their full terms" and say "continuing means
 * subscribing" regardless, sending a family to plans nobody could buy.
 */

import { describe, expect, it } from "vitest";
import { trialDeliveryEmail, trialEndingEmail } from "../../src/email/resend";
import { SUPPORT_EMAIL } from "../../src/onboarding";

const STOREFRONT = "https://licensing.example.test";

function closed() {
  return [
    trialDeliveryEmail({
      expiresDate: "2027-01-15",
      licenseKey: "payload.signature",
      storefrontUrl: STOREFRONT,
      checkoutOpen: false,
    }).html,
    trialEndingEmail({
      expiresDate: "2027-01-15",
      daysLeft: 3,
      termDays: 30,
      storefrontUrl: STOREFRONT,
      checkoutOpen: false,
    }).html,
  ];
}

describe("trial emails while paid checkout is not open", () => {
  it.each(closed().map((html, i) => [i === 0 ? "welcome" : "trial ending", html]))(
    "%s says membership is not open and offers no plans",
    (_name, html) => {
      expect(html).toContain("Paid membership is not open yet");
      expect(html).toContain(SUPPORT_EMAIL);
      expect(html).not.toMatch(/the plans/i);
      expect(html).not.toMatch(/subscrib/i);
      expect(html).not.toContain(STOREFRONT);
    },
  );

  it("the welcome email uses the US spelling", () => {
    expect(closed()[0]).not.toMatch(/licence/i);
  });

  it("with checkout open the plans are still named, as before", () => {
    const html = trialEndingEmail({
      expiresDate: "2027-01-15",
      daysLeft: 3,
      termDays: 30,
      storefrontUrl: STOREFRONT,
      checkoutOpen: true,
    }).html;
    expect(html).toContain(STOREFRONT);
    expect(html).not.toContain("Paid membership is not open yet");
  });
});
