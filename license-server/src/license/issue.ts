/**
 * Minting licence keys. A paid licence is issued by src/sync.ts from the
 * subscription's state in Stripe; a trial by src/routes/trial.ts. Same wire format as scripts/issue_license.py mints, new custody:
 * the key is minted HERE, from the Worker's ED25519_PRIVATE_KEY secret.
 *
 * Validity model (decision 74): a paid key is signed for the term it paid for
 * plus RECOVERY_DAYS, because most families run with no connection to this
 * server and the signed date is then the only thing that ends a lapsed
 * membership. A renewal mints a new key for the same license
 * (src/license/renew.ts); an installation that checks in here follows
 * valid_until and never needs it. A complimentary license keeps the nominal
 * five years.
 */

import type { EntitlementConfig } from "./entitlements";
import { RECOVERY_DAYS } from "../config";
import { buildLicensePayload, signLicenseKey } from "./sign";

/** Log replica — Workers' console is fine for operators, but tests need to
 * observe logging. Injectable so the handler stays a pure-ish function. */
export interface Logger {
  info(message: string): void;
  error(message: string): void;
}

/** The issued license row's fields — what the dispatcher persists. */
export interface IssuedLicense {
  readonly id: string;
  readonly customerId: string;
  readonly tier: string;
  readonly seats: number;
  readonly maxActivations: number;
  readonly status: "active" | "revoked";
  /** ISO-8601; null for trials — a trial's authority is the SIGNED
   * `TRIAL_DAYS` expiry in its payload, not a server row. */
  readonly validUntil: string | null;
  readonly paymentProvider: "stripe";
  readonly externalCustomerId: string;
  readonly externalSubscriptionId: string;
  readonly licenseKey: string;
  readonly createdAt: string;
}

/** UTC date (YYYY-MM-DD) for the signed payload's issued/expires fields —
 * exactly what issue_license.py writes (datetime.date.today().isoformat()
 * over the operator's clock; UTC here because a Worker has no locale). */
export function utcDate(offsetDays = 0): string {
  const now = new Date(Date.now() + offsetDays * 86_400_000);
  return now.toISOString().slice(0, 10);
}

/** The nominal signed expiry of a complimentary license. */
export const NOMINAL_PAID_EXPIRY_YEARS = 5;

/** The trial's baked-in signed expiry: **30 days**. Owner ruling of
 * 2026-10-26, restoring decision 36's original term: 7 days (the owner
 * supersession of 2026-10-12) is too short to verify a learning outcome.
 * Keys already signed for 7 days keep their own term; nothing here changes
 * a signed key. The spec's trial
 * lock still holds — "trials must expire, so here the signed payload _is_
 * the authority" — and no server row extends it; every server path defers to
 * this date.
 *
 * Shortening the term is not a one-constant change, because two notice
 * windows were sized against the old one and BOTH break at 7:
 * `reminders.ts`'s window was 7 days before expiry, which on a 7-day trial is
 * the whole trial (it fired on the first cron run, saying "your trial is
 * ending" on day 0 — it still FIRED, which is why it looked fine), and
 * `homeschool-tutor/src/utils/licenseUrgency.ts`'s 7-day floor made the
 * in-app warning light from the minute of issue. Both were fixed then, and
 * both now size themselves from the key's own term, so moving back to 30
 * needed no second fix; see each file. */
export const TRIAL_DAYS = 30;
export const TRIAL_MS = TRIAL_DAYS * 86_400_000;

/** Whether this deployment starts new trials. Closed unless FAMILY_TRIALS says
 * "enabled". Closing it never touches a trial that has already been issued. */
export const trialsOpen = (env: { readonly FAMILY_TRIALS?: string }): boolean =>
  (env.FAMILY_TRIALS ?? "").trim() === "enabled";

export function isUtcInstant(value: unknown): value is string {
  return typeof value === "string" && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/.test(value) &&
    Number.isFinite(Date.parse(value)) && new Date(value).toISOString() === value;
}

export function trialEndLabel(value: string) {
  if (!isUtcInstant(value)) return value;
  return new Intl.DateTimeFormat("en-US", { timeZone: "America/Chicago",
    year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit",
    second: "2-digit", timeZoneName: "short" }).format(new Date(value));
}

function plusYearsIso(dateIso: string, years: number): string {
  const parts = dateIso.split("-");
  if (parts.length !== 3) throw new Error(`not an ISO date: ${dateIso}`);
  const [y, m, d] = parts.map(Number);
  if (y === undefined || m === undefined || d === undefined || Number.isNaN(y) || Number.isNaN(m) || Number.isNaN(d)) {
    throw new Error(`not an ISO date: ${dateIso}`);
  }
  const next = new Date(Date.UTC(y + years, m - 1, d));
  return next.toISOString().slice(0, 10);
}

/** Mint the signed license key string for a TRIAL: same wire format, tier
 * "trial", expiry baked into the payload (+TRIAL_DAYS). Pure aside from
 * signing — every field is decided before this runs. */
export async function mintTrialLicenseKey(input: {
  privateKeyPem: string;
  licenseId: string;
  customerEmail: string;
  /** Verified successful activation, never the time of email delivery. */
  activatedAt: string;
  /** BEDE_ENVIRONMENT: staging refuses production's key. */
  environment?: string;
}): Promise<string> {
  const issued = input.activatedAt;
  if (!isUtcInstant(issued)) throw Error("Missing activation instant");
  return signLicenseKey(
    input.privateKeyPem,
    buildLicensePayload({
      id: input.licenseId,
      licensee: input.customerEmail,
      tier: "trial",
      seats: 6, // the trial IS the product: same household cap as paid
      issued,
      expires: new Date(Date.parse(issued) + TRIAL_MS).toISOString(),
    }),
    input.environment,
  );
}

/** The last day a key for this term works: paid-through plus RECOVERY_DAYS. */
export const signedExpiry = (validUntil: string): string =>
  new Date(Date.parse(validUntil) + RECOVERY_DAYS * 86_400_000).toISOString().slice(0, 10);

/** Mint the signed license key string for a new paid license. Pure aside
 * from signing — every field is decided before this runs. */
export async function mintPaidLicenseKey(input: {
  privateKeyPem: string;
  licenseId: string;
  customerEmail: string;
  entitlement: Pick<EntitlementConfig, "tier" | "seats">;
  /** The paid-through instant. Absent for a complimentary license. */
  validUntil?: string;
  /** BEDE_ENVIRONMENT: staging refuses production's key. */
  environment?: string;
}): Promise<string> {
  const issued = utcDate(0);
  return signLicenseKey(
    input.privateKeyPem,
    buildLicensePayload({
      id: input.licenseId,
      licensee: input.customerEmail,
      tier: input.entitlement.tier,
      seats: input.entitlement.seats,
      issued,
      expires: input.validUntil === undefined
        ? plusYearsIso(issued, NOMINAL_PAID_EXPIRY_YEARS)
        : signedExpiry(input.validUntil),
    }),
    input.environment,
  );
}

/**
 * Upsert the customer by email and return its id. The email UNIQUE column is
 * the arbiter (atomic across concurrent webhooks via on-conflict); the id is
 * a random UUID — a derived id (stripped email) could collide across two
 * DIFFERENT emails and violate the primary key instead.
 */
export async function upsertCustomer(
  db: D1Database,
  email: string,
  nowIso: string,
): Promise<string> {
  await db
    .prepare(
      `insert into customers (id, email, created_at) values (?, ?, ?)
       on conflict(email) do nothing`,
    )
    .bind(crypto.randomUUID(), email, nowIso)
    .run();
  const row = await db
    .prepare("select id from customers where email = ?")
    .bind(email)
    .first<{ id: string }>();
  if (!row) {
    // Unreachable: the row was just inserted or already existed.
    throw new Error(`customer upsert for ${email} did not yield a row`);
  }
  return row.id;
}

/**
 * The revocation reasons a later, stronger revocation (an operator's, or a
 * refund or dispute policy revoke) may overwrite on an already-revoked row.
 * Left as a provider reason, the next sync could treat the licence as the
 * provider's to manage; an administrative revocation must replace it.
 */
export const OVERRIDABLE_REVOCATIONS = ["provider_dunning", "provider_cancelled"] as const;

/** SQL list of OVERRIDABLE_REVOCATIONS, for `revoked_by in (...)`. */
export const OVERRIDABLE_REVOCATIONS_SQL = OVERRIDABLE_REVOCATIONS.map((r) => `'${r}'`).join(", ");
