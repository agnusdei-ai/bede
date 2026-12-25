/**
 * POST /v1/trial — the self-serve, no-card trial (spec "Trial flow"):
 *
 *   200 {"status":"trial_issued","expires":"YYYY-MM-DD"} — key minted + emailed
 *   200 {"status":"trial_created_email_delayed","expires":"YYYY-MM-DD"} — key
 *        minted and stored, but the mail provider did not accept the message.
 *        The server retries on a backoff and a second request re-tries too;
 *        nothing is lost (src/delivery.ts)
 *   200 {"status":"already_active","expires":"YYYY-MM-DD"} — one trial
 *        per verified household; nothing re-sent (the operator API's resend re-delivers,
 *        so a third party can't be email-bombed by re-posting their address)
 *   400 {"error":"invalid_request"} — bad JSON / not a plausible email
 *   429 — per-IP window tripped (RATE_LIMITS.trial, the strictest bucket)
 *
 * A verified, activated household gets one lifetime trial. Migration 0011
 * enforces this during concurrent requests, including different emails.
 */
import { householdFor } from "../household";
import type { Env } from "../types";
import type { SlidingWindowLimiter } from "../ratelimit";
import { RATE_LIMITS, clientIp, rateLimitedResponse } from "../ratelimit";
import { decodeLicensePayload } from "../license/encode";
import { TRIAL_DAYS, mintTrialLicenseKey, upsertCustomer, utcDate } from "../license/issue";
import { trialDeliveryEmail } from "../email/resend";
import { storefrontUrl } from "../config";
import { checkoutAvailable } from "./storefront";
import { CUSTOMER_RETRY_MIN_MINUTES, deliverWithLedger, getDelivery } from "../delivery";

/** Plausible-email check — deliberately simple: something@something.tld,
 * no whitespace. Delivery failure — the only truth that matters —
 * surfaces at Resend. */
export function plausibleEmail(email: string): boolean {
  if (email.length > 254 || /\s/.test(email)) return false;
  const at = email.indexOf("@");
  if (at <= 0 || at !== email.lastIndexOf("@")) return false;
  const domain = email.slice(at + 1);
  const dot = domain.lastIndexOf(".");
  return dot > 0 && dot < domain.length - 1 && !domain.includes("@");
}

/** The signed expiry date a trial license key carries, or null when the
 * key doesn't decode (never blocks — see module docstring). */
export function trialExpiresDate(licenseKey: string): string | null {
  const payload = decodeLicensePayload(licenseKey);
  const expires = payload?.["expires"];
  return typeof expires === "string" && /^\d{4}-\d{2}-\d{2}$/.test(expires) ? expires : null;
}

/** The signed ISSUED date a trial key carries, or null when it does not
 * decode. `reminders.ts` needs this rather than inferring the day of a trial
 * from the current `TRIAL_DAYS`: keys signed before decision 36 carry a 30-day
 * term, so subtracting today's term from their remaining days puts them at
 * the wrong day of their own trial. The payload has always carried `issued`;
 * nothing was reading it. */
export function trialIssuedDate(licenseKey: string): string | null {
  const payload = decodeLicensePayload(licenseKey);
  const issued = payload?.["issued"];
  return typeof issued === "string" && /^\d{4}-\d{2}-\d{2}$/.test(issued) ? issued : null;
}

/** Whether any of the customer's trial rows still carries unexpired signed
 * time. ISO dates compare correctly as strings. */
function hasActiveTrial(expiryDates: (string | null)[], todayIso: string): boolean {
  return expiryDates.some((date) => date !== null && date >= todayIso);
}

export async function handleTrial(req: Request, env: Env, limiter: SlidingWindowLimiter): Promise<Response> {
  const ip = clientIp(req);
  if (!limiter.check(ip, RATE_LIMITS.trial)) {
    return rateLimitedResponse(limiter, ip, RATE_LIMITS.trial);
  }
  return trialCore(req, env);
}

async function trialCore(req: Request, env: Env): Promise<Response> {
  const raw = await req.text();
  if (raw.length === 0 || raw.length > 10_000) return invalidRequest();
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return invalidRequest();
  }
  if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) return invalidRequest();
  const emailRaw = (parsed as Record<string, unknown>)["email"];
  if (typeof emailRaw !== "string") return invalidRequest();
  const email = emailRaw.trim().toLowerCase();
  if (!plausibleEmail(email)) return invalidRequest();

  const owner = await householdFor(req, env, email);
  if (owner?.activated !== true) return Response.json({ status: "verification_required" }, { status: 403 });
  const db = env.DB;
  const todayIso = utcDate(0);
  const nowIso = new Date().toISOString();

  const paid = await db.prepare("select 1 from membership_orders where household=? and subscription is not null limit 1")
    .bind(owner.household).first();
  if (paid) return Response.json({ status: "trial_used" }, { status: 409 });
  const priorTrials = await db
    .prepare(
      `select l.id as id, l.license_key as license_key
       from licenses l join customers c on c.id = l.customer_id
       where (c.email = ? or l.id in (select license_id from membership_trials where household=?)) and l.tier = 'trial'`,
    )
    .bind(email, owner.household)
    .all<{ id: string; license_key: string }>();
  const priorRows = priorTrials.results ?? [];
  const priorExpiries = priorRows.map((row) => trialExpiresDate(row.license_key));
  if (hasActiveTrial(priorExpiries, todayIso)) {
    const activeExpiry = priorExpiries
      .filter((date): date is string => date !== null && date >= todayIso)
      .sort()
      .at(-1)!;
    // The key may exist without ever having reached the customer (the mail
    // provider was down when it was issued). Asking again is the customer's
    // recovery path, so re-try THAT delivery — and only that one: a key the
    // provider already accepted is never re-sent by a repeat request, which
    // keeps a third party from using this endpoint to mail someone else.
    const activeRow = priorRows.find((row) => trialExpiresDate(row.license_key) === activeExpiry);
    const delivery = activeRow ? await getDelivery(db, activeRow.id) : null;
    if (activeRow && delivery && delivery.status !== "sent") {
      const waitUntil = Date.parse(delivery.last_attempt_at) + CUSTOMER_RETRY_MIN_MINUTES * 60_000;
      if (Date.now() >= waitUntil) {
        const outcome = await deliverTrialKey(env, activeRow.id, email, activeRow.license_key);
        if (outcome === "sent") {
          return Response.json({ status: "trial_issued", expires: activeExpiry });
        }
      }
      return Response.json({ status: "trial_created_email_delayed", expires: activeExpiry });
    }
    return Response.json({ status: "already_active", expires: activeExpiry });
  }

  // Mint the trial: tier "trial", TRIAL_DAYS-day baked-in signed expiry, no
  // valid_until (the server defers on trials — one authority per kind),
  // payment_provider "none". Seats 6: the trial IS the product, same
  // household cap as paid.
  //
  if (priorRows.length) return Response.json({ status: "trial_used" }, { status: 409 });
  // Reserve a stable license ID. A retry after interruption may finish the
  // same reservation. Two emails cannot insert two licenses with this ID.
  await db.prepare(`insert into membership_trials(household,license_id,residence_token)
    select ?,?,? where ?=1 or not exists (
      select 1 from membership_trials where residence_token=? and household<>?
      union all select 1 from membership_orders where residence_token=? and household<>?
      and (subscription is not null or expires>unixepoch())
    ) on conflict do nothing`)
    .bind(owner.household, crypto.randomUUID(), owner.residenceToken || null,
      Number(owner.independentReview === true), owner.residenceToken || null, owner.household,
      owner.residenceToken || null, owner.household).run();
  const reservation = await db.prepare("select license_id from membership_trials where household=?")
    .bind(owner.household).first<{ license_id: string }>();
  if (!reservation) return Response.json({ status: "household_review" }, { status: 409 });
  const licenseId = reservation.license_id;
  const licenseKey = await mintTrialLicenseKey({
    privateKeyPem: env.ED25519_PRIVATE_KEY,
    licenseId,
    customerEmail: email,
    environment: env.BEDE_ENVIRONMENT,
  });
  const customerId = await upsertCustomer(db, email, nowIso);
  // ON CONFLICT DO NOTHING + migration 0002's partial unique index: a
  // concurrent same-email request that passed the SELECT above cannot
  // double-issue — the loser reads changes === 0 and answers from the
  // winner's row (upsertCustomer's idiom).
  const inserted = await db
    .prepare(
      `insert into licenses (id, customer_id, tier, seats, max_activations, status,
         valid_until, payment_provider, external_customer_id, external_subscription_id,
         license_key, created_at)
       values (?, ?, 'trial', 6, 2, 'active', NULL, 'none', NULL, NULL, ?, ?)
       on conflict do nothing`,
    )
    .bind(licenseId, customerId, licenseKey, nowIso)
    .run();
  if ((inserted.meta?.changes ?? 1) === 0) {
    // Lost the concurrent race: the winner's row is now visible — answer
    // from it, never a second license.
    const winner = await db
      .prepare(
        `select l.license_key as license_key
         from licenses l join customers c on c.id = l.customer_id
         where (c.email = ? or l.id in (select license_id from membership_trials where household=?)) and l.tier = 'trial' and l.status = 'active'`,
      )
      .bind(email, owner.household)
      .all<{ license_key: string }>();
    const winnerExpiry = (winner.results ?? [])
      .map((row) => trialExpiresDate(row.license_key))
      .filter((date): date is string => date !== null && date >= todayIso)
      .sort()
      .at(-1);
    if (!winnerExpiry) return Response.json({ status: "household_review" }, { status: 409 });
    return Response.json({ status: "already_active", expires: winnerExpiry });
  }

  // Deliver through the ledger (src/delivery.ts). The row already exists, so a
  // provider failure must not turn into a 500 and a lost key: it is recorded,
  // retried on a backoff, and answered honestly as "created, email delayed".
  const expiresIso = trialExpiresDate(licenseKey)!;
  const outcome = await deliverTrialKey(env, licenseId, email, licenseKey);
  if (outcome === "sent") {
    return Response.json({ status: "trial_issued", expires: expiresIso });
  }
  return Response.json({ status: "trial_created_email_delayed", expires: expiresIso });
}

/** Send a stored trial key through the delivery ledger. */
async function deliverTrialKey(
  env: Env,
  licenseId: string,
  email: string,
  licenseKey: string,
): Promise<"sent" | "failed" | "busy" | "refused"> {
  const template = trialDeliveryEmail({
    expiresDate: trialExpiresDate(licenseKey) ?? "unknown",
    licenseKey,
    storefrontUrl: storefrontUrl(env),
    checkoutOpen: checkoutAvailable(env),
  });
  const outcome = await deliverWithLedger(env, {
    licenseId,
    planName: null,
    to: email,
    subject: template.subject,
    html: template.html,
  });
  return outcome.status;
}

function invalidRequest(): Response {
  return Response.json({ error: "invalid_request" }, { status: 400 });
}

// The trial window's length, re-exported for tests that assert it.
export { TRIAL_DAYS };
