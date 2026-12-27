import { createHash } from "node:crypto";
import { describe, expect, it, vi } from "vitest";
import { createBedeHouseholdIdentity, type BedeAuthorityStore } from "../src/identity/authority";
import { householdFor } from "../src/household";
import type { Env } from "../src/types";

const now = Date.parse("2026-12-27T03:00:00.000Z");
const earlier = "2026-12-26T15:00:00.000Z";
const later = "2026-12-27T04:00:00.000Z";
const email = "adult@example.invalid";
const session = "bede_session_" + "a".repeat(64);
const install = "bede_install_" + "b".repeat(64);
const hash = (value: string) => createHash("sha256").update(value).digest("hex");
const id = "12345678-1234-4123-8123-123456789abc";
type Browser = NonNullable<Awaited<ReturnType<BedeAuthorityStore["readBrowser"]>>>;
type Host = NonNullable<Awaited<ReturnType<BedeAuthorityStore["readInstallation"]>>>;

function fixture() {
  const browser: Browser = {
    grant: { scope: "bede", kind: "browser", accountId: "adult-a", household: "household-a",
      digest: hash(session), issuedAt: earlier, expiresAt: later, revokedAt: null },
    adult: { scope: "bede_adult", accountId: "adult-a", household: "household-a",
      role: "household_owner", state: "active", emailVerified: true,
      attestation: { method: "independent_adult_verification", state: "verified",
        verifiedAt: earlier, validUntil: later, revokedAt: null } },
    verifiedEmail: email,
    household: { scope: "bede_household", id: "household-a", state: "active",
      firstActivationAt: earlier, canPurchase: false },
  };
  const host: Host = { adult: structuredClone(browser.adult), household: structuredClone(browser.household), grant: { ...browser.grant,
    kind: "installation", digest: hash(install), installId: id, approvedBy: "adult-a", approvedAt: earlier } };
  const readBrowser = vi.fn(async (digest: string) => digest === browser.grant.digest ? browser : null);
  const readInstallation = vi.fn(async (digest: string) => digest === host.grant.digest ? host : null);
  const identity = createBedeHouseholdIdentity({ readBrowser, readInstallation }, () => now);
  return { browser, host, readBrowser, readInstallation, identity };
}

describe("Bede household authority adapter", () => {
  it("uses the verified email and stable household, without requiring a paid child seat", async () => {
    const f = fixture();
    const request = new Request("https://licensing.example.invalid/v1/trial", {
      headers: { cookie: "__Host-bede=" + session },
    });
    expect(await householdFor(request, { HOUSEHOLDS: f.identity } as Env, email)).toMatchObject({
      household: "household-a", adultVerified: true, activated: true,
      activatedAt: earlier, canPurchase: false,
    });
    expect(f.readBrowser).toHaveBeenCalledWith(hash(session));
    expect(await f.identity.resolve(session, "other@example.invalid")).toBeNull();

    // A new verified email belongs to the same household and activation time.
    f.browser.verifiedEmail = "updated@example.invalid";
    expect(await f.identity.resolve(session, email)).toBeNull();
    expect(await f.identity.resolve(session, "updated@example.invalid")).toMatchObject({
      household: "household-a", activatedAt: earlier,
    });
  });

  it("keeps activation, purchase and billing authority separate", async () => {
    const f = fixture();
    f.browser.household.firstActivationAt = null;
    f.browser.household.canPurchase = true;
    expect(await f.identity.resolve(session, email)).toMatchObject({
      activated: false, activatedAt: undefined, canPurchase: true,
    });
    expect(await f.identity.billingOwner!(session)).toEqual({
      household: "household-a", adultVerified: true, role: "household_owner",
    });
  });

  it.each([
    ["scope", "portal"], ["kind", "installation"], ["accountId", "adult-b"],
    ["household", "household-b"], ["digest", "wrong"], ["expiresAt", new Date(now).toISOString()],
    ["issuedAt", later], ["revokedAt", earlier],
  ])("rejects a browser grant with mismatched %s", async (field, value) => {
    const f = fixture();
    Object.assign(f.browser.grant, { [field]: value });
    expect(await f.identity.resolve(session, email)).toBeNull();
    expect(await f.identity.billingOwner!(session)).toBeNull();
  });

  it.each([
    ["scope", "portal_adult"], ["role", "teacher"], ["state", "revoked"],
    ["emailVerified", false], ["household", "household-b"],
  ])("rejects an adult account with %s = %s", async (field, value) => {
    const f = fixture();
    Object.assign(f.browser.adult, { [field]: value });
    expect(await f.identity.resolve(session, email)).toBeNull();
  });

  it.each([
    ["method", "email"], ["state", "pending"], ["state", "revoked"],
    ["state", "review"], ["validUntil", new Date(now).toISOString()],
    ["verifiedAt", later], ["revokedAt", earlier],
  ])("requires current independent adult verification: %s = %s", async (field, value) => {
    const f = fixture();
    Object.assign(f.browser.adult.attestation, { [field]: value });
    expect(await f.identity.resolve(session, email)).toBeNull();
    expect(await f.identity.billingOwner!(session)).toBeNull();
  });

  it.each([
    ["scope", "portal_paid_seat"], ["state", "review"], ["id", "household-b"],
    ["firstActivationAt", later], ["canPurchase", "true"], ["residenceToken", "1 Test Street"],
    ["independentReview", "approved"],
  ])("refuses malformed household authority: %s = %s", async (field, value) => {
    const f = fixture();
    Object.assign(f.browser.household, { [field]: value });
    expect(await f.identity.resolve(session, email)).toBeNull();
  });

  it("does not let another product's payment or claimed child consent establish adult authority", async () => {
    const f = fixture();
    Object.assign(f.browser, { paidPortalSeat: true, childConsent: true });
    Object.assign(f.browser.adult.attestation, { state: "pending" });
    expect(await f.identity.resolve(session, email)).toBeNull();
    Object.assign(f.browser.adult.attestation, { state: "verified" });
    expect(await f.identity.resolve(session, email)).toEqual({
      household: "household-a", adultVerified: true, activated: true,
      activatedAt: earlier, canPurchase: false, residenceToken: undefined, independentReview: undefined,
    });
  });

  it("rejects mismatched digests returned by an inconsistent authority store", async () => {
    const f = fixture();
    f.readBrowser.mockResolvedValueOnce({ ...f.browser, grant: { ...f.browser.grant, digest: hash(install) } });
    expect(await f.identity.resolve(session, email)).toBeNull();
    f.readInstallation.mockResolvedValueOnce({ ...f.host, grant: { ...f.host.grant, digest: hash(session) } });
    expect(await f.identity.authorizedHost!(install)).toBeNull();
  });

  it("does not treat a browser, local parent or Portal token as an installation credential", async () => {
    const f = fixture();
    for (const token of [session, "local.jwt.fixture", "portal-session"]) {
      expect(await f.identity.authorizedHost!(token)).toBeNull();
    }
    expect(f.readInstallation).not.toHaveBeenCalled();
    expect(await f.identity.billingOwner!(install)).toBeNull();
    expect(f.readBrowser).not.toHaveBeenCalled();
    expect(await f.identity.authorizedHost!(install)).toEqual({ household: "household-a", installId: id, authorized: true });
    expect(f.readInstallation).toHaveBeenCalledWith(hash(install));
    expect(f.host).not.toHaveProperty("verifiedEmail");
  });

  it.each([
    ["approvedBy", "adult-b"], ["approvedAt", later], ["approvedAt", "2026-12-26T14:59:59.999Z"], ["installId", "forged"],
    ["household", "household-b"], ["expiresAt", new Date(now).toISOString()], ["revokedAt", earlier],
  ])("rejects a native grant with invalid %s", async (field, value) => {
    const f = fixture();
    Object.assign(f.host.grant, { [field]: value });
    expect(await f.identity.authorizedHost!(install)).toBeNull();
  });

  it("rechecks native approval authority on each request and does not cache a revoked attestation", async () => {
    const f = fixture();
    expect(await f.identity.authorizedHost!(install)).not.toBeNull();
    Object.assign(f.host.adult.attestation, { state: "revoked" });
    expect(await f.identity.authorizedHost!(install)).toBeNull();
    expect(f.readInstallation).toHaveBeenCalledTimes(2);
  });

  it("requires a fresh installation approval if the owner is verified again after the original approval", async () => {
    const f = fixture();
    expect(await f.identity.authorizedHost!(install)).not.toBeNull();
    f.host.adult.attestation.verifiedAt = "2026-12-26T15:00:01.000Z";
    expect(await f.identity.authorizedHost!(install)).toBeNull();
  });

  it("propagates a provider outage for the licensing route to refuse, rather than returning invented authority", async () => {
    const f = fixture();
    f.readBrowser.mockRejectedValueOnce(new Error("identity service unavailable"));
    await expect(f.identity.resolve(session, email)).rejects.toThrow();
    f.readInstallation.mockRejectedValueOnce(new Error("identity service unavailable"));
    await expect(f.identity.authorizedHost!(install)).rejects.toThrow();
  });

  it("refuses a malformed provider result, including a missing grant or attestation", async () => {
    const f = fixture();
    f.readBrowser.mockResolvedValueOnce({ adult: f.browser.adult } as Browser);
    expect(await f.identity.resolve(session, email)).toBeNull();
    f.readBrowser.mockResolvedValueOnce({ ...f.browser, adult: { ...f.browser.adult, attestation: null } } as unknown as Browser);
    expect(await f.identity.resolve(session, email)).toBeNull();
  });
});
