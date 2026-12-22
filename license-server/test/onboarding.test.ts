/**
 * Every license email tells a family where to download Bede and who to write
 * to. Both addresses are owner decisions (src/onboarding.ts); this fails while
 * either is empty or a test host, so a placeholder cannot reach a customer.
 */
import { describe, expect, it } from "vitest";
import { DOWNLOAD_URL, SUPPORT_EMAIL } from "../src/onboarding";
import { licenseDeliveryEmail, trialDeliveryEmail } from "../src/email/resend";

const TEST_HOSTS = ["example", "localhost", "test", "staging", "workers.dev"];

describe("customer onboarding addresses", () => {
  it("the download address is a real https address", () => {
    const url = new URL(DOWNLOAD_URL);
    expect(url.protocol).toBe("https:");
    for (const word of TEST_HOSTS) expect(url.hostname).not.toContain(word);
  });

  it("the support address is a real mailbox", () => {
    expect(SUPPORT_EMAIL).toMatch(/^[^@\s]+@[^@\s]+\.[a-z]{2,}$/i);
    for (const word of TEST_HOSTS) expect(SUPPORT_EMAIL).not.toContain(word);
  });
});

describe("what a key email asks a family to do", () => {
  const sample = "eyJzYW1wbGUiOiJrZXkifQ.c2FtcGxlLXNpZ25hdHVyZS1vbmx5";
  const emails = [
    licenseDeliveryEmail({ planName: "Annual Family Membership", licenseKey: sample }),
    trialDeliveryEmail({ expiresDate: "2027-01-15", licenseKey: sample, storefrontUrl: "https://license.example.com" }),
  ];

  it("gives the key on its own, a download link and a support contact, and no developer step", () => {
    for (const { html } of emails) {
      expect(html).toContain(`>${sample}</p>`);
      expect(html).not.toContain("LICENSE_KEY=");
      expect(html).not.toContain("make setup");
      expect(html).toContain("Download Bede using the link below, install it, and enter this license key when asked.");
      expect(html).toContain("After activation, follow the setup steps to begin your first activity.");
      expect(html).toContain(`href="${DOWNLOAD_URL}"`);
      expect(html).toContain(`mailto:${SUPPORT_EMAIL}`);
    }
  });
});
