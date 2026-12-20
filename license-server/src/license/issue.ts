/**
 * Issuance — the purchase path's core: a verified PaymentEvent becomes a
 * signed license row (the server's new record of truth) and a delivery
 * email. Same wire format as scripts/issue_license.py mints, new custody:
 * the key is minted HERE, from the Worker's ED25519_PRIVATE_KEY secret.
 *
 * Validity model (design §6.3): the SIGNED expiry is a nominal +5-year
 * floor — a dead-man's switch so an unreachable server can never be worse
 * than today's offline behavior. The row's valid_until — term end, extended
 * by each renewal — is the live truth the family's instance heartbeats for
 * in the later staged task. Nobody ever re-pastes a key to renew.
 */

import type { PaymentEvent } from "../adapters/base";
import type { EntitlementConfig } from "./entitlements";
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

/** The nominal signed expiry floor for PAID licenses: +5 years (design §6.3
 * — "long nominal signed expiry"). */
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
      seats: 6, // the trial IS the product: same household cap as paid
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

/** The first valid_until: the event's paid period end when Stripe carries
 * one (renewal invoices do), else one configured term from now (creation
 * events don't — the Checkout Session object predates the subscription's
 * first period). */
export function firstValidUntil(event: PaymentEvent, entitlement: EntitlementConfig): string {
  if (event.term_end) return event.term_end;
  return new Date(Date.now() + entitlement.termDays * 86_400_000).toISOString();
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
 * Issue a license for a verified, entitlement-mapped event: upsert the
 * customer, mint + sign the key, persist the row.
 *
 * Idempotent at this layer too (beneath the webhook_events claim): the
 * partial unique index on (payment_provider, external_subscription_id) turns
 * a double-issue into a no-op the caller reports as already-issued — Stripe
 * retries and races converge on ONE license row, ONE email.
 */
export async function issueLicenseForEvent(input: {
  db: D1Database;
  event: PaymentEvent;
  entitlement: EntitlementConfig;
  privateKeyPem: string;
  logger: Logger;
  /** BEDE_ENVIRONMENT: staging refuses production's key. */
  environment?: string;
}): Promise<{ issued: IssuedLicense | null; reason: string; existingId?: string }> {
  const { db, event, entitlement, privateKeyPem, logger } = input;

  if (event.external_subscription_id.length === 0) {
    // A creation event without a subscription id cannot be renewed or
    // revoked later — refusing is the only safe shape.
    logger.error(
      `event ${event.external_event_id}: no external_subscription_id — refusing to issue`,
    );
    return { issued: null, reason: "missing_subscription_id" };
  }

  const existing = await db
    .prepare(
      "select id from licenses where payment_provider = ? and external_subscription_id = ?",
    )
    .bind(event.provider, event.external_subscription_id)
    .first<{ id: string }>();
  if (existing) {
    logger.info(
      `event ${event.external_event_id}: license ${existing.id} already exists for subscription ${event.external_subscription_id} — idempotent no-op`,
    );
    return { issued: null, reason: "already_issued", existingId: existing.id };
  }

  const licenseId = crypto.randomUUID();
  const nowIso = new Date().toISOString();
  const licenseKey = await mintPaidLicenseKey({
    privateKeyPem,
    licenseId,
    customerEmail: event.customer_email,
    entitlement,
    environment: input.environment,
  });
  const customerId = await upsertCustomer(db, event.customer_email, nowIso);

  const issued: IssuedLicense = {
    id: licenseId,
    customerId,
    tier: entitlement.tier,
    seats: entitlement.seats,
    maxActivations: entitlement.maxActivations,
    status: "active",
    validUntil: firstValidUntil(event, entitlement),
    paymentProvider: event.provider,
    externalCustomerId: event.external_customer_id,
    externalSubscriptionId: event.external_subscription_id,
    licenseKey,
    createdAt: nowIso,
  };

  try {
    await db
      .prepare(
        `insert into licenses (id, customer_id, tier, seats, max_activations, status,
           valid_until, payment_provider, external_customer_id, external_subscription_id,
           license_key, created_at)
         values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
      )
      .bind(
        issued.id,
        issued.customerId,
        issued.tier,
        issued.seats,
        issued.maxActivations,
        issued.status,
        issued.validUntil,
        issued.paymentProvider,
        issued.externalCustomerId,
        issued.externalSubscriptionId,
        issued.licenseKey,
        issued.createdAt,
      )
      .run();
  } catch (err) {
    // The unique index fired (concurrent duplicate that raced past both the
    // webhook_events claim and the SELECT) — a re-delivery of an event we
    // already handled. Report it as the idempotent no-op it is.
    const message = err instanceof Error ? err.message : String(err);
    if (message.includes("UNIQUE") || message.includes("unique")) {
      logger.info(
        `event ${event.external_event_id}: license insert lost a race for subscription ${event.external_subscription_id} — already issued`,
      );
      const winner = await db
        .prepare(
          "select id from licenses where payment_provider = ? and external_subscription_id = ?",
        )
        .bind(event.provider, event.external_subscription_id)
        .first<{ id: string }>();
      return { issued: null, reason: "already_issued", existingId: winner?.id };
    }
    throw err; // anything else is real — surface it
  }

  logger.info(
    `event ${event.external_event_id}: issued license ${licenseId} (tier ${entitlement.tier}, seats ${entitlement.seats}) for subscription ${event.external_subscription_id}`,
  );
  return { issued, reason: "issued" };
}

/**
 * Renewal: extend valid_until to the newly-paid term's end. valid_until is
 * server-tracked truth — the family's instance picks this up on its daily
 * heartbeat (later staged task); nobody re-pastes a key.
 *
 * **It reactivates a revoked row only when the revocation was for a failed
 * payment** (`revoked_by = 'provider_dunning'`): the money recovered, so does
 * the service. Any other revocation (an operator's, a refund's, a dispute's,
 * a cancelled subscription's, or a legacy row revoked before `revoked_by`
 * existed) stays revoked: removing an administrative revocation takes an
 * explicit operator reinstate (POST /operator/licenses/:id/reinstate). This
 * used to set `status = 'active'` on every paid invoice, which silently undid
 * an operator's revoke and charged the family again. `valid_until` still
 * moves, because the payment is real; the caller records the refusal and
 * alerts the operator so they can refund or reinstate.
 *
 * **`fallbackTermDays` is a parameter rather than a constant, and it used to
 * be `365`.** The fallback fires only when a renewal event carries no
 * `term_end` (normally the invoice's line periods supply one), so it is the
 * failure path — but a hardcoded year would have granted a MONTHLY
 * subscriber twelve months of access off one month's payment, silently, with
 * nothing erroring. The caller resolves the term from the renewal's own price
 * instead. When it cannot, it must pass the SHORTEST configured term, not the
 * longest: under-granting is corrected by the next renewal (`valid_until`
 * moves forward only, never back), whereas over-granting is a year of free
 * service nobody notices.
 */
export async function extendLicenseForRenewal(input: {
  db: D1Database;
  event: PaymentEvent;
  logger: Logger;
  /** Term to use when the event carries no `term_end`. See the note above on
   * why this is supplied rather than assumed. */
  fallbackTermDays: number;
  /** The renewal's fulfilment row. With it, a fallback end date is computed
   * once and pinned on the row, so a retry of the same invoice (a released
   * webhook claim, a reconciliation retry) reuses it instead of adding a
   * second term on top of the first: one payment, one term. */
  operationId?: string | null;
  /** False keeps a licence revoked for a failed payment revoked (the term is
   * still recorded, and the result says `stillRevoked`). Reconciliation passes
   * false when Stripe says the subscription is no longer live: paying an old
   * open invoice after the subscription was cancelled must not reactivate
   * it. Defaults to true, the webhook's behaviour. */
  allowReactivation?: boolean;
}): Promise<RenewalResult> {
  const { db, event, logger, fallbackTermDays, operationId } = input;
  const allowReactivation = input.allowReactivation ?? true;

  if (!event.term_end) {
    // No period end in the event: fall back to one term from the LATER of
    // now and the existing valid_until — renewal never shortens access.
    const row = await db
      .prepare(
        "select id, valid_until from licenses where payment_provider = ? and external_subscription_id = ?",
      )
      .bind(event.provider, event.external_subscription_id)
      .first<{ id: string; valid_until: string | null }>();
    if (!row) {
      logger.error(
        `renewal event ${event.external_event_id}: no license row for subscription ${event.external_subscription_id} — ignoring`,
      );
      return { updated: false, reason: "unknown_subscription" };
    }
    const base = row.valid_until && row.valid_until > new Date().toISOString() ? row.valid_until : new Date().toISOString();
    let extended = new Date(Date.parse(base) + fallbackTermDays * 86_400_000).toISOString();
    if (operationId) {
      // First writer wins; every retry of this invoice reads the same date,
      // and extendTo's max() makes applying it again a no-op.
      await db
        .prepare("update fulfilments set term_end = coalesce(term_end, ?) where operation_id = ?")
        .bind(extended, operationId)
        .run();
      const pinned = await db
        .prepare("select term_end from fulfilments where operation_id = ?")
        .bind(operationId)
        .first<{ term_end: string | null }>();
      if (pinned?.term_end) extended = pinned.term_end;
    }
    const status = await extendTo(db, event.external_subscription_id, event.provider, extended, allowReactivation);
    logger.info(
      `renewal event ${event.external_event_id}: no term_end in event — extended to ${extended} (${fallbackTermDays}d from latest)`,
    );
    return { updated: true, reason: "extended_fallback", licenseId: row.id, ...status };
  }

  const existing = await db
    .prepare(
      "select id from licenses where payment_provider = ? and external_subscription_id = ?",
    )
    .bind(event.provider, event.external_subscription_id)
    .first<{ id: string }>();
  if (!existing) {
    logger.error(
      `renewal event ${event.external_event_id}: no license row for subscription ${event.external_subscription_id} — ignoring`,
    );
    return { updated: false, reason: "unknown_subscription" };
  }

  const status = await extendTo(db, event.external_subscription_id, event.provider, event.term_end, allowReactivation);
  logger.info(
    `renewal event ${event.external_event_id}: extended subscription ${event.external_subscription_id} to ${event.term_end}`,
  );
  return { updated: true, reason: "extended", licenseId: existing.id, ...status };
}

export interface RenewalResult {
  updated: boolean;
  reason: string;
  licenseId?: string;
  /** A licence revoked for a failed payment came back to active. */
  reactivated?: boolean;
  /** The licence is still revoked after this paid renewal: it was revoked
   * administratively, so the money arrived for a licence that does not work.
   * The caller alerts the operator. */
  stillRevoked?: boolean;
}

/**
 * Move valid_until forward and, only for a dunning revocation, reactivate.
 * SQLite evaluates every SET right-hand side against the row as it was
 * before the update, so `revoked_by` is cleared on exactly the rows whose
 * status flips back.
 */
async function extendTo(
  db: D1Database,
  externalSubscriptionId: string,
  provider: "stripe",
  validUntil: string,
  allowReactivation = true,
): Promise<{ reactivated: boolean; stillRevoked: boolean }> {
  const before = await db
    .prepare(
      "select status, revoked_by from licenses where payment_provider = ? and external_subscription_id = ?",
    )
    .bind(provider, externalSubscriptionId)
    .first<{ status: string; revoked_by: string | null }>();
  // RETURNING reads the row as THIS update left it, so a revoke that lands
  // between the read above and the update (an operator re-labelling a
  // dunning revocation) is reported as still revoked, never as reactivated.
  const after = await db
    .prepare(
      `update licenses
       set valid_until = max(valid_until, ?),
           status = case when ? = 1 and status = 'revoked' and revoked_by = 'provider_dunning'
                         then 'active' else status end,
           revoked_by = case when ? = 1 and status = 'revoked' and revoked_by = 'provider_dunning'
                             then null else revoked_by end
       where payment_provider = ? and external_subscription_id = ?
       returning status`,
    )
    .bind(validUntil, allowReactivation ? 1 : 0, allowReactivation ? 1 : 0, provider, externalSubscriptionId)
    .first<{ status: string }>();
  const nowRevoked = after?.status === "revoked";
  return { reactivated: before?.status === "revoked" && after?.status === "active", stillRevoked: nowRevoked };
}

/**
 * Revocation: cancellations and dunning-exhausted payment failures flip the
 * row to revoked. The family's instance learns on its next daily heartbeat
 * and enters gated mode (existing LicenseGateMiddleware UX) — revocation is
 * bounded by that cadence plus the 30-day offline grace, exactly as
 * designed. The signed key stays verifiable forever (offline families on
 * legacy keys are unaffected); the ROW is what stops being valid.
 */
export async function revokeLicenseForEvent(input: {
  db: D1Database;
  event: PaymentEvent;
  logger: Logger;
}): Promise<{ revoked: boolean; reason: string; licenseId?: string }> {
  const { db, event, logger } = input;

  if (event.type === "payment_failed" && event.past_dunning !== true) {
    // Stripe will retry this payment — the family keeps service until the
    // dunning window closes. Not a revocation.
    logger.info(
      `payment_failed event ${event.external_event_id}: dunning in progress (next_payment_attempt set) — not revoking`,
    );
    return { revoked: false, reason: "dunning_in_progress" };
  }

  // Why, recorded with it: a later renewal reactivates only a dunning
  // revocation (see extendTo).
  const revokedBy = event.type === "payment_failed" ? "provider_dunning" : "provider_cancelled";
  const before = await db
    .prepare("select id, status, revoked_by, valid_until from licenses where payment_provider = ? and external_subscription_id = ?")
    .bind(event.provider, event.external_subscription_id)
    .first<{ id: string; status: string; revoked_by: string | null; valid_until: string | null }>();
  if (!before) {
    logger.info(
      `revoke event ${event.external_event_id}: no license row for subscription ${event.external_subscription_id} — nothing to revoke`,
    );
    return { revoked: false, reason: "no_license" };
  }
  if (event.type === "payment_failed" && (await invoiceAlreadyPaid(db, event, before.valid_until))) {
    // A final failure delivered after the paid invoice that settled it (or
    // for a period the licence already covers). Revoking here would cut off
    // a family who paid, until the next paid invoice, up to a year away.
    logger.info(
      `payment_failed event ${event.external_event_id}: invoice already paid — not revoking`,
    );
    return { revoked: false, reason: "invoice_already_paid", licenseId: before.id };
  }
  // A cancellation landing on a licence already revoked for a failed payment
  // RE-LABELS it: the subscription is over, so a late paid invoice (paid by
  // hand from Stripe's dunning email, or a delayed redelivery) must not bring
  // it back. Left as 'provider_dunning', extendTo would reactivate it. A
  // failed payment never overwrites any other reason.
  const result = await db
    .prepare(
      revokedBy === "provider_cancelled"
        ? `update licenses set status = 'revoked', revoked_by = ?
           where payment_provider = ? and external_subscription_id = ?
             and (status != 'revoked' or revoked_by = '${OVERRIDABLE_REVOCATION}')`
        : `update licenses set status = 'revoked', revoked_by = ?
           where payment_provider = ? and external_subscription_id = ? and status != 'revoked'`,
    )
    .bind(revokedBy, event.provider, event.external_subscription_id)
    .run();
  if (result.meta.changes === 0) {
    logger.info(
      `revoke event ${event.external_event_id}: no active license row for subscription ${event.external_subscription_id} — nothing to revoke`,
    );
    return { revoked: false, reason: "no_active_license" };
  }
  const relabelled = before?.status === "revoked";
  logger.info(
    `revoke event ${event.external_event_id}: ${relabelled ? "re-labelled the dunning revocation of" : "revoked"} subscription ${event.external_subscription_id}`,
  );
  return { revoked: true, reason: relabelled ? "relabelled" : "revoked", licenseId: before?.id };
}

/** Whether a final payment failure concerns an invoice that has in fact been
 * paid: its renewal was applied (the renew fulfilment for that invoice id is
 * issued), or the licence is already valid through the period it bills. */
async function invoiceAlreadyPaid(
  db: D1Database,
  event: PaymentEvent,
  validUntil: string | null,
): Promise<boolean> {
  if (event.external_invoice_id) {
    const renewed = await db
      .prepare(
        `select 1 as n from fulfilments
         where payment_provider = ? and kind = 'renew' and external_invoice_id = ?
           and state in ('issued', 'delivered')`,
      )
      .bind(event.provider, event.external_invoice_id)
      .first<{ n: number }>();
    if (renewed) return true;
  }
  return Boolean(event.term_end && validUntil && validUntil >= event.term_end);
}

/**
 * The one revocation reason a later, stronger revocation may overwrite on an
 * already-revoked row. A dunning revocation is the only kind a paid renewal
 * reverses (extendTo), so an operator revoke, a cancellation or a policy
 * revoke landing on top of one must replace the reason, or the next payment
 * silently undoes it.
 */
export const OVERRIDABLE_REVOCATION = "provider_dunning";
