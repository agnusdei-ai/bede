/**
 * Minting licence keys. A paid licence is issued by src/sync.ts from the
 * subscription's state in Stripe; a trial by src/routes/trial.ts. Same wire format as scripts/issue_license.py mints, new custody:
 * the key is minted HERE, from the Worker's ED25519_PRIVATE_KEY secret.
 *
 * Validity model (design §6.3): the SIGNED expiry is a nominal +5-year
 * floor — a dead-man's switch so an unreachable server can never be worse
 * than today's offline behavior. The row's valid_until — term end, extended
 * from Stripe's current period end — is the live truth the family's
 * instance heartbeats for. Nobody ever re-pastes a key to renew.
 */

import type { EntitlementConfig } from "./entitlements";
import { buildLicensePayload, signLicenseKey } from "./sign";
import { LICENSE_TERMS } from "../pricing";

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

/** The nominal signed expiry floor for PAID licenses, from pricing.json's
 * `license_terms.family.signed_expiry_years` (design §6.3 — "long nominal
 * signed expiry"). */
export const NOMINAL_PAID_EXPIRY_YEARS = LICENSE_TERMS.family.signed_expiry_years;

/** The trial's baked-in signed expiry, from pricing.json's
 * `license_terms.trial.days`: 30 days since the owner ruling of 2026-10-26,
 * which restored decision 36's original term. 7 days (the owner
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
export const TRIAL_DAYS = LICENSE_TERMS.trial.days;

/** The trial's household cap: the trial IS the product, so pricing.json
 * gives it the same cap as the paid Family plans. */
export const TRIAL_CHILDREN = LICENSE_TERMS.trial.children;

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
  /** Injectable clock (defaults to today) — the trial route never passes
   * it; tests time-travel with it (an issuedDate 40 days back bakes a
   * 10-days-ago expiry into the signature). */
  issuedDate?: string;
  /** BEDE_ENVIRONMENT: staging refuses production's key. */
  environment?: string;
}): Promise<string> {
  const issued = input.issuedDate ?? utcDate(0);
  return signLicenseKey(
    input.privateKeyPem,
    buildLicensePayload({
      id: input.licenseId,
      licensee: input.customerEmail,
      tier: "trial",
      seats: TRIAL_CHILDREN,
      issued,
      expires: plusDaysIso(issued, TRIAL_DAYS),
    }),
    input.environment,
  );
}

function plusDaysIso(dateIso: string, days: number): string {
  const next = new Date(Date.parse(`${dateIso}T00:00:00Z`) + days * 86_400_000);
  return next.toISOString().slice(0, 10);
}

/** Mint the signed license key string for a new paid license. Pure aside
 * from signing — every field is decided before this runs. */
export async function mintPaidLicenseKey(input: {
  privateKeyPem: string;
  licenseId: string;
  customerEmail: string;
  entitlement: EntitlementConfig;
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
      // The +5y nominal floor — renewal extends valid_until, never the
      // signed payload; a family offline past 5 un-renewed years (or an
      // unreachable server for 5 years) hits today's expiry behavior.
      expires: plusYearsIso(issued, NOMINAL_PAID_EXPIRY_YEARS),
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
