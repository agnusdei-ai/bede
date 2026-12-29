/**
 * The delivery ledger: every issued license key goes out through here, so the
 * server always knows whether a given key reached the mail provider, and
 * retries the ones that did not.
 *
 * What this fixes. Before it, a failed send simply threw. By then the license
 * row existed and the request that caused it was spent: a purchase's webhook
 * event was already claimed (so Stripe's retry was a no-op), and a trial's
 * second request answered "already active" without re-sending. The customer
 * held nothing and nothing on the server could say so. Now every attempt is
 * recorded in `license_deliveries`, a failure is retried on a backoff by the
 * scheduled handler, and the customer, the operator and the cron all read the
 * same row.
 *
 * "sent" means the provider accepted the message and gave us its id. It does
 * not mean the mailbox received it; bounce handling belongs to the provider.
 */

import type { Env } from "./types";
import {
  RecipientNotAllowedError,
  createResendClient,
  licenseDeliveryEmail,
  membershipConfirmation,
  sendFailureReason,
  trialDeliveryEmail,
} from "./email/resend";
import { sendOperatorAlert } from "./alerts";
import { storefrontUrl } from "./config";
import { checkoutAvailable } from "./routes/storefront";
import { trialEndLabel } from "./license/issue";
import { trialExpiresDate } from "./routes/trial";

/** Total attempts (the first plus retries) before a key is left for the
 * operator. */
export const MAX_DELIVERY_ATTEMPTS = 6;

/** Minutes to wait after the Nth failed attempt before the next one. */
const BACKOFF_MINUTES = [5, 15, 60, 360, 1440];

/** A `pending` row older than this is a Worker that died mid-attempt. */
const STALE_PENDING_MINUTES = 10;

/** A customer asking again sooner than this after a failed attempt is told to
 * wait rather than racing the retry that is already scheduled. */
export const CUSTOMER_RETRY_MIN_MINUTES = 2;

/** `refused`: EMAIL_RECIPIENT_ALLOWLIST does not include the address (a
 * staging Worker). Nothing was sent, it is never retried, and it never counts
 * as sent. */
export type DeliveryStatus = "pending" | "sent" | "failed" | "refused";

export interface DeliveryRow {
  license_id: string;
  status: DeliveryStatus;
  plan_name: string | null;
  attempts: number;
  first_attempt_at: string;
  last_attempt_at: string;
  next_attempt_at: string | null;
  sent_at: string | null;
  provider_message_id: string | null;
  last_error: string | null;
  operation_id?: string | null;
}

export interface DeliveryOutcome {
  /** "sent": the provider accepted it. "failed": it did not, and a retry is
   * scheduled (or the operator is needed once attempts run out). "busy":
   * another attempt is already in flight or the key was already sent. */
  status: "sent" | "failed" | "busy" | "refused";
  attempts: number;
}

function addMinutes(iso: string, minutes: number): string {
  return new Date(Date.parse(iso) + minutes * 60_000).toISOString();
}

/** A short, non-secret reason: the HTTP status and the provider's closed
 * error name, or the error's type. Never a provider message or body, which
 * can echo the recipient's address, and never the key. */
function reasonOf(err: unknown): string {
  return sendFailureReason(err);
}

export async function getDelivery(db: D1Database, licenseId: string): Promise<DeliveryRow | null> {
  return await db
    .prepare("select * from license_deliveries where license_id = ?")
    .bind(licenseId)
    .first<DeliveryRow>();
}

/**
 * Claim the right to attempt a delivery, atomically. Wins when there is no row
 * yet, or the row is `failed`, or it is a stale `pending`. Loses (returns
 * false) when the key was already sent or an attempt is genuinely in flight,
 * so two overlapping callers can never both send.
 */
async function claimAttempt(
  db: D1Database,
  licenseId: string,
  planName: string | null,
  nowIso: string,
  operationId: string | null,
): Promise<boolean> {
  const staleBefore = addMinutes(nowIso, -STALE_PENDING_MINUTES);
  const claim = await db
    .prepare(
      `insert into license_deliveries
         (license_id, status, plan_name, attempts, first_attempt_at, last_attempt_at, operation_id)
       values (?, 'pending', ?, 1, ?, ?, ?)
       on conflict(license_id) do update set
         status = 'pending',
         operation_id = coalesce(license_deliveries.operation_id, excluded.operation_id),
         attempts = license_deliveries.attempts + 1,
         last_attempt_at = excluded.last_attempt_at,
         next_attempt_at = null
       where license_deliveries.status = 'failed'
          or (license_deliveries.status = 'pending' and license_deliveries.last_attempt_at < ?)`,
    )
    .bind(licenseId, planName, nowIso, nowIso, operationId, staleBefore)
    .run();
  return (claim.meta?.changes ?? 1) !== 0;
}

/**
 * Send one key and record exactly what happened. Never throws for a delivery
 * failure: the failure is the recorded outcome, so a caller can still answer
 * its own request (the license exists; the email is delayed) instead of
 * turning a stored key into a 500.
 */
export async function deliverWithLedger(
  env: Env,
  input: {
    licenseId: string;
    planName: string | null;
    to: string;
    subject: string;
    html: string;
    /** The sync operation that issued a paid key (src/sync.ts). */
    operationId?: string | null;
  },
): Promise<DeliveryOutcome> {
  const nowIso = new Date().toISOString();
  const claimed = await claimAttempt(
    env.DB,
    input.licenseId,
    input.planName,
    nowIso,
    input.operationId ?? null,
  );
  if (!claimed) {
    const row = await getDelivery(env.DB, input.licenseId);
    return { status: "busy", attempts: row?.attempts ?? 0 };
  }
  const row = (await getDelivery(env.DB, input.licenseId))!;
  try {
    const client = createResendClient(env);
    const accepted = await client.send({ to: input.to, subject: input.subject, html: input.html });
    const messageId = accepted && typeof accepted === "object" ? (accepted.id ?? null) : null;
    await env.DB
      .prepare(
        `update license_deliveries
           set status = 'sent', sent_at = ?, provider_message_id = ?, next_attempt_at = null, last_error = null
         where license_id = ?`,
      )
      .bind(new Date().toISOString(), messageId, input.licenseId)
      .run();
    return { status: "sent", attempts: row.attempts };
  } catch (err) {
    if (err instanceof RecipientNotAllowedError) {
      // Refused before anything left the Worker. Never retried, never
      // counted as sent, and the licence row is untouched.
      console.error(
        `[license-server] delivery of license ${input.licenseId} refused (${err.code}); not sent`,
      );
      await env.DB
        .prepare(
          `update license_deliveries set status = 'refused', next_attempt_at = null,
             last_error = ?
           where license_id = ?`,
        )
        .bind(err.code, input.licenseId)
        .run();
      return { status: "refused", attempts: row.attempts };
    }
    const reason = reasonOf(err);
    const failedAt = new Date().toISOString();
    const delay = BACKOFF_MINUTES[Math.min(row.attempts - 1, BACKOFF_MINUTES.length - 1)]!;
    const retryAt = row.attempts >= MAX_DELIVERY_ATTEMPTS ? null : addMinutes(failedAt, delay);
    console.error(
      `[license-server] delivery of license ${input.licenseId} failed (attempt ${row.attempts}): ${reason}`,
    );
    await env.DB
      .prepare(
        `update license_deliveries set status = 'failed', next_attempt_at = ?, last_error = ?
         where license_id = ?`,
      )
      .bind(retryAt, reason, input.licenseId)
      .run();
    if (row.attempts === MAX_DELIVERY_ATTEMPTS) {
      await sendOperatorAlert(env, { subject: "Bede: a license email is not going out", lines: [
        `The key email for license ${input.licenseId} failed ${row.attempts} times (${reason}). A member can still see the key at ${storefrontUrl(env)}/account.`,
      ] });
    }
    return { status: "failed", attempts: row.attempts };
  }
}

interface RetryCandidate {
  license_id: string;
  plan_name: string | null;
  tier: string;
  license_key: string;
  payment_provider: string | null;
  email: string;
}

/**
 * Retry every key whose delivery failed and is due. Run by the scheduled
 * handler on a short cadence. Only active licenses are retried (a revoked
 * license must not be mailed), and only up to MAX_DELIVERY_ATTEMPTS.
 */
export async function retryUndelivered(
  env: Env,
  nowIso: string,
): Promise<{ considered: number; sent: number; failed: number }> {
  const staleBefore = addMinutes(nowIso, -STALE_PENDING_MINUTES);
  const due = await env.DB
    .prepare(
      `select d.license_id, d.plan_name, l.tier, l.license_key, l.payment_provider, c.email
       from license_deliveries d
         join licenses l on l.id = d.license_id
         join customers c on c.id = l.customer_id
       where l.status in ('active', 'expired')
         and d.attempts < ?
         and ((d.status = 'failed' and d.next_attempt_at <= ?)
           or (d.status = 'pending' and d.last_attempt_at < ?))
       order by d.next_attempt_at
       limit 25`,
    )
    .bind(MAX_DELIVERY_ATTEMPTS, nowIso, staleBefore)
    .all<RetryCandidate>();

  let sent = 0;
  let failed = 0;
  const rows = due.results ?? [];
  for (const row of rows) {
    const template = templateFor(env, row);
    const outcome = await deliverWithLedger(env, {
      licenseId: row.license_id,
      planName: row.plan_name,
      to: row.email,
      subject: template.subject,
      html: template.html,
    });
    if (outcome.status === "sent") sent += 1;
    else if (outcome.status === "failed") failed += 1;
  }
  return { considered: rows.length, sent, failed };
}

/** The email for a stored key, rebuilt from the row (the key is stored for
 * exactly this). */
export function templateFor(
  env: Env,
  row: { tier: string; license_key: string; plan_name: string | null; license_id?: string;
    /** "none" for a complimentary license, which has no membership page. */
    payment_provider?: string | null },
): { subject: string; html: string } {
  if (row.tier === "trial") {
    return trialDeliveryEmail({
      storefrontUrl: storefrontUrl(env),
      checkoutOpen: checkoutAvailable(env),
      expiresDate: trialEndLabel(trialExpiresDate(row.license_key) ?? "unknown"),
      licenseKey: row.license_key,
    });
  }
  if (env.SANDBOX_SESSIONS && env.BEDE_ENVIRONMENT === "staging") {
    const link = new URL("/membership/sign-in", storefrontUrl(env));
    // The UUID identifies a reconciled order, not an authorization credential.
    if (row.license_id && /^[a-f0-9-]{36}$/.test(row.license_id)) link.searchParams.set("ref", row.license_id);
    return membershipConfirmation(link.toString());
  }
  return licenseDeliveryEmail({
    planName: row.plan_name ?? "Annual Family Membership",
    licenseKey: row.license_key,
    cancelUrl: `${storefrontUrl(env)}/cancel`,
    ...(row.payment_provider === "none" ? {} : { accountUrl: `${storefrontUrl(env)}/account` }),
  });
}

/** The plan name a paid key's email uses when its delivery row has none. */
const DEFAULT_PAID_PLAN_NAME = "Annual Family Membership";

/**
 * Send an active licence's stored key if no attempt has been made. Unlike
 * resendStoredKey it never resets the ledger row, so when another sync is
 * sending, or has sent, the claim in deliverWithLedger loses and nothing goes
 * out. Null when the licence is no longer active.
 */
export async function deliverUnsentKey(
  env: Env,
  licenseId: string,
  operationId: string,
): Promise<DeliveryOutcome | null> {
  const row = await env.DB
    .prepare(
      `select l.license_key, l.tier, l.payment_provider, c.email
       from licenses l join customers c on c.id = l.customer_id
       where l.id = ? and l.status = 'active'`,
    )
    .bind(licenseId)
    .first<{ license_key: string; tier: string; payment_provider: string | null; email: string }>();
  if (!row) return null;
  const template = templateFor(env, { ...row, plan_name: DEFAULT_PAID_PLAN_NAME, license_id: licenseId });
  return await deliverWithLedger(env, {
    licenseId,
    planName: DEFAULT_PAID_PLAN_NAME,
    to: row.email,
    subject: template.subject,
    html: template.html,
    operationId,
  });
}

/**
 * Send a licence's stored key again to the address on file. Used by the
 * operator's resend and by a family's own "send my key again" request. An
 * explicit resend is allowed even for a key already marked sent ("the email
 * never arrived" is exactly when it is used), so the ledger row is reset to
 * failed first: the claim in deliverWithLedger then wins, and the attempt is
 * recorded like any other. Null when there is no such licence.
 */
export async function resendStoredKey(env: Env, licenseId: string): Promise<DeliveryOutcome | null> {
  const row = await env.DB
    .prepare(
      `select l.license_key, l.tier, l.payment_provider, c.email, d.plan_name as plan_name
       from licenses l join customers c on c.id = l.customer_id
         left join license_deliveries d on d.license_id = l.id
       where l.id = ?`,
    )
    .bind(licenseId)
    .first<{ license_key: string; tier: string; payment_provider: string | null; email: string; plan_name: string | null }>();
  if (!row) return null;
  const planName = row.tier === "trial" ? null : (row.plan_name ?? DEFAULT_PAID_PLAN_NAME);
  const nowIso = new Date().toISOString();
  await env.DB
    .prepare(
      `insert into license_deliveries (license_id, status, plan_name, attempts, first_attempt_at, last_attempt_at)
       values (?, 'failed', ?, 0, ?, ?)
       on conflict(license_id) do update set status = 'failed'
       where license_deliveries.status in ('sent', 'refused')`,
    )
    .bind(licenseId, planName, nowIso, nowIso)
    .run();
  const template = templateFor(env, { tier: row.tier, license_key: row.license_key, plan_name: planName, license_id: licenseId, payment_provider: row.payment_provider });
  return await deliverWithLedger(env, {
    licenseId,
    planName,
    to: row.email,
    subject: template.subject,
    html: template.html,
  });
}
