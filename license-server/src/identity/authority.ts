import type { HouseholdIdentity } from "../household";
import { isUtcInstant } from "../license/issue";

type CurrentAdult = {
  scope: "bede_adult";
  accountId: string;
  household: string;
  role: "household_owner";
  state: "active";
  emailVerified: true;
  attestation: {
    method: "independent_adult_verification";
    state: "verified";
    verifiedAt: string;
    validUntil: string;
    revokedAt: null;
  };
};

type CurrentHousehold = {
  scope: "bede_household";
  id: string;
  state: "active";
  firstActivationAt: string | null;
  canPurchase: boolean;
  residenceToken?: string;
  independentReview?: boolean;
};

type Grant = {
  scope: "bede";
  digest: string;
  accountId: string;
  household: string;
  issuedAt: string;
  expiresAt: string;
  revokedAt: null;
};

type Snapshot<G> = { grant: G; adult: CurrentAdult; household: CurrentHousehold };
type BrowserGrant = Grant & { kind: "browser" };
type BrowserSnapshot = Snapshot<BrowserGrant> & { verifiedEmail: string };
type InstallationGrant = Grant & {
  kind: "installation"; installId: string; approvedBy: string; approvedAt: string;
};

/**
 * Read the grant, current owner, and household in one consistent lookup.
 * The identity service owns credential issuance, independent adult verification,
 * revocation, and account mapping. Never accept a snapshot from the browser.
 * This interface is not a configured provider or a public endpoint.
 */
export interface BedeAuthorityStore {
  readBrowser(digest: string): Promise<BrowserSnapshot | null>;
  readInstallation(digest: string): Promise<Snapshot<InstallationGrant> | null>;
}

const opaque = (value: unknown): value is string =>
  typeof value === "string" && /^[A-Za-z0-9_-]{1,128}$/.test(value);
const normalizedEmail = (value: unknown): value is string =>
  typeof value === "string" && value.length <= 254 && /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value) &&
  value === value.toLowerCase();
const atOrBefore = (value: unknown, now: number): value is string =>
  isUtcInstant(value) && Date.parse(value) <= now;
const future = (value: unknown, now: number): value is string =>
  isUtcInstant(value) && Date.parse(value) > now;
const installId = (value: unknown): value is string =>
  typeof value === "string" && /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(value);

async function credentialDigest(token: string, kind: "browser" | "installation") {
  // The two credentials are never interchangeable, including at the store.
  if (!(kind === "browser" ? /^bede_session_[0-9a-f]{64}$/ : /^bede_install_[0-9a-f]{64}$/).test(token))
    return null;
  const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(token));
  return Array.from(new Uint8Array(bytes), b => b.toString(16).padStart(2, "0")).join("");
}

function current(snapshot: Snapshot<Grant> | null, digest: string, now: number): boolean {
  if (!snapshot || !Number.isFinite(now)) return false;
  const { grant, adult, household } = snapshot;
  const attestation = adult?.attestation;
  return grant?.scope === "bede" && grant.digest === digest && grant.revokedAt === null &&
    atOrBefore(grant.issuedAt, now) && future(grant.expiresAt, now) &&
    opaque(adult?.accountId) && adult.accountId === grant.accountId &&
    adult.scope === "bede_adult" && adult.role === "household_owner" && adult.state === "active" &&
    adult.emailVerified === true &&
    attestation?.method === "independent_adult_verification" && attestation.state === "verified" &&
    attestation.revokedAt === null && atOrBefore(attestation.verifiedAt, now) && future(attestation.validUntil, now) &&
    opaque(household?.id) && household.scope === "bede_household" && household.state === "active" &&
    household.id === grant.household && household.id === adult.household &&
    (household.firstActivationAt === null || atOrBefore(household.firstActivationAt, now)) &&
    typeof household.canPurchase === "boolean" &&
    (household.residenceToken === undefined || opaque(household.residenceToken)) &&
    (household.independentReview === undefined || typeof household.independentReview === "boolean");
}

/**
 * Provider-independent adapter for the existing licensing boundary.
 * It does not create a session, pair a device, authorize payment, or record
 * learner consent. Its only inputs are a credential and an authoritative read.
 */
export function createBedeHouseholdIdentity(store: BedeAuthorityStore, clock = Date.now): HouseholdIdentity {
  async function browser(token: string) {
    const digest = await credentialDigest(token, "browser");
    if (!digest) return null;
    const snapshot = await store.readBrowser(digest);
    return snapshot?.grant?.kind === "browser" && normalizedEmail(snapshot.verifiedEmail) &&
      current(snapshot, digest, clock()) ? snapshot : null;
  }

  return {
    async resolve(cookie, email) {
      const snapshot = await browser(cookie);
      if (!snapshot || !normalizedEmail(email) || snapshot.verifiedEmail !== email) return null;
      const { household } = snapshot;
      return {
        household: household.id, adultVerified: true, activated: household.firstActivationAt !== null,
        activatedAt: household.firstActivationAt ?? undefined, canPurchase: household.canPurchase,
        residenceToken: household.residenceToken, independentReview: household.independentReview,
      };
    },
    async billingOwner(cookie) {
      const snapshot = await browser(cookie);
      return snapshot ? { household: snapshot.household.id, adultVerified: true, role: "household_owner" } : null;
    },
    async authorizedHost(token) {
      const digest = await credentialDigest(token, "installation");
      if (!digest) return null;
      const snapshot = await store.readInstallation(digest);
      const now = clock();
      if (snapshot?.grant?.kind !== "installation" || !current(snapshot, digest, now)) return null;
      const grant = snapshot.grant;
      if (!installId(grant.installId) || grant.approvedBy !== snapshot.adult.accountId ||
          !atOrBefore(grant.approvedAt, Date.parse(grant.issuedAt)) ||
          Date.parse(grant.approvedAt) < Date.parse(snapshot.adult.attestation.verifiedAt)) return null;
      return { household: snapshot.household.id, installId: grant.installId, authorized: true };
    },
  };
}
