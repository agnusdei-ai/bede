/**
 * The three cancellation routes.
 *
 * An authenticated route cannot be the only route: inability or unwillingness
 * to authenticate must not prevent someone from stopping a recurring charge.
 * So there are three tiers, and the ordering is deliberate — each is more
 * available than the last and less able to confirm an outcome.
 *
 *   1. ACCOUNT ROUTE — a one-time link emailed to the address of record.
 *      The license server has no passwords and must not grow one, so this is
 *      what "sign in to billing" means here. Confirms the outcome.
 *   2. LICENCE-KEY ROUTE — the key the family already holds, in their own
 *      email and on /account. Authenticates the PURCHASE without an
 *      account login at all, and still confirms the outcome. This is the tier
 *      that answers "I cannot get into my email either".
 *   3. RECORDED REQUEST — no authentication. Durably records the request and
 *      its timestamp and says exactly that, never that billing has stopped.
 *      Reachable by someone who has lost both the key and the address.
 *
 * **None of them requires an agent conversation, a reason, or a retention
 * interstitial**, and none is gated on a lesson, Community or agent
 * entitlement. A cancellation route that can be withheld is not a
 * cancellation route.
 *
 * **Nothing here decides what the customer is told.** Every outcome goes
 * through `cancellation.ts`'s `describe`/`describeOutcome`, so the claims a
 * screen may make are a policy in one place rather than a property of
 * whoever wrote this handler. These functions fetch, write, and hand over.
 *
 * **Tier 3 exists because the other two can fail, so it must not depend on
 * the provider at all.** It writes a row and returns a reference. That is
 * also why it is the only tier that never claims charges stopped.
 */

import type { Env } from "../types";
import type { SlidingWindowLimiter } from "../ratelimit";
import { RATE_LIMITS, clientIp, rateLimitedResponse } from "../ratelimit";
import { describe, describeOutcome, alternativeRouteMayAsk } from "../cancellation";
import { ADOPTED_PROMISES, type PromiseAuthorisation, mayPromise } from "../promises";
import { cancellationConfirmedEmail, cancellationLinkEmail, createResendClient, sendFailureReason } from "../email/resend";
import { storefrontUrl } from "../config";
import { LICENSE_FOR_KEY } from "../license/lookup";
import { endUnpaidMembership } from "../billing/self_service";
import { syncSubscription } from "../sync";
import { sendOperatorAlert } from "../alerts";
import type { OriginalExpiryRule, RemainingTrialAccess } from "../cancellation";
import { maskEmail, record as recordBillingEvent } from "../audit/billing_events";
import type { ActorKind } from "../audit/billing_events";
import {
  providerConfigured,
  stripeProvider,
  verifiedStateFrom,
  type BillingProvider,
} from "../billing/subscription";

/** How long an emailed cancellation link stays usable. Long enough to reach a
 * phone and be opened later in the evening; short enough that a forwarded or
 * archived email is not a standing power to cancel. */
export const CANCEL_LINK_TTL_MINUTES = 60;

/** The policy inputs this path needs and does not get to invent. Supplied by
 * the caller so an unresolved decision refuses a screen rather than acquiring
 * a default here — see `cancellation.ts`. */
export interface CancellationPolicy {
  readonly remainingTrialAccess: RemainingTrialAccess | OriginalExpiryRule | null;
  readonly refundPolicyApplies: boolean;
  readonly cardGateOpen: boolean;
}

/**
 * The policy as it stands today.
 *
 * `remainingTrialAccess` is the owner's ruling of 2026-10-12: cancelling a
 * trial prevents its conversion to a paid subscription, and existing trial
 * access continues until that subscription's own original trial expiry. It is
 * a RULE here and a date only after `verifiedStateFrom` resolves it against
 * the subscription, because the expiry is a per-subscription fact. The ruling
 * is two flips by design: this value and `ADOPTED_PROMISES.retained_trial_access`.
 *
 * Everything else is still unresolved and stays shut: `refundPolicyApplies`
 * false shows no refund link, because there is no approved guarantee to link
 * to, and `cardGateOpen` false keeps payment-method management off every
 * screen, so this surface cannot become a second, earlier route to card
 * collection.
 */
export const CURRENT_POLICY: CancellationPolicy = {
  remainingTrialAccess: { kind: "continues_until_original_expiry" },
  refundPolicyApplies: false,
  cardGateOpen: false,
};

export type IdentifiedSubscription = SubscriptionRef & { readonly actorKind: ActorKind };

interface SubscriptionRef {
  readonly licenseId: string;
  readonly subscriptionId: string;
  readonly email: string;
}

async function parseJson(req: Request): Promise<Record<string, unknown> | null> {
  try {
    const body = await req.json();
    return typeof body === "object" && body !== null ? (body as Record<string, unknown>) : null;
  } catch {
    return null;
  }
}

function str(body: Record<string, unknown>, key: string): string | null {
  const value = body[key];
  return typeof value === "string" && value.trim().length > 0 ? value.trim() : null;
}

/** Hex SHA-256. Cancellation links are stored hashed: a leaked row must not be
 * a working link, and the server never needs the token back in plaintext. */
async function hashToken(token: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(token));
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

function normalizeEmail(value: string): string {
  return value.trim().toLowerCase();
}

/** A paid, provider-backed licence with a subscription that could still be
 * charged. A trial licence minted with no card has no subscription to cancel
 * and is deliberately not found here — there is nothing to stop. */
async function subscriptionForLicenseKey(
  db: D1Database,
  licenseKey: string,
): Promise<SubscriptionRef | null> {
  const row = await db
    .prepare(
      `select l.id as license_id, l.external_subscription_id, c.email
         from licenses l join customers c on c.id = l.customer_id
        where l.id = ${LICENSE_FOR_KEY}
          and l.external_subscription_id is not null
          and l.external_subscription_id != ''`,
    )
    .bind(licenseKey, licenseKey)
    .first<{ license_id: string; external_subscription_id: string; email: string }>();
  if (row === null) return null;
  return {
    licenseId: row.license_id,
    subscriptionId: row.external_subscription_id,
    email: row.email,
  };
}

async function subscriptionForToken(
  db: D1Database,
  token: string,
  nowIso: string,
  allowUsed = false,
): Promise<SubscriptionRef | null> {
  const tokenHash = await hashToken(token);
  const row = await db
    .prepare(
      `select t.license_id, l.external_subscription_id, c.email
         from cancel_tokens t
         join licenses l on l.id = t.license_id
         join customers c on c.id = l.customer_id
        where t.token_hash = ? and (t.used_at is null or ?) and t.expires_at > ?
          and l.external_subscription_id is not null
          and l.external_subscription_id != ''`,
    )
    .bind(tokenHash, Number(allowUsed), nowIso)
    .first<{ license_id: string; external_subscription_id: string; email: string }>();
  if (row === null) return null;
  return {
    licenseId: row.license_id,
    subscriptionId: row.external_subscription_id,
    email: row.email,
  };
}

/**
 * Identify the subscription from whichever credential the caller presented.
 *
 * Both tiers answer `null` identically for "no such thing" and for "not
 * yours", so neither can be used to discover whether an email or a key
 * exists. Same reasoning as `streaming_transcription.py`'s owner check
 * reading as "unknown session" rather than confirming an id.
 */
async function identify(
  db: D1Database,
  body: Record<string, unknown>,
  nowIso: string,
): Promise<(SubscriptionRef & { actorKind: ActorKind }) | null> {
  // The ledger needs WHICH tier proved the request, not merely that one did:
  // the same change on an emailed link and on a held licence key is the same
  // change on different authority, and that distinction is most of what the
  // authorisation control is.
  const token = str(body, "token");
  if (token !== null) {
    const ref = await subscriptionForToken(db, token, nowIso);
    return ref === null ? null : { ...ref, actorKind: "customer_email_link" };
  }
  const licenseKey = str(body, "license_key");
  if (licenseKey !== null) {
    const ref = await subscriptionForLicenseKey(db, licenseKey);
    return ref === null ? null : { ...ref, actorKind: "customer_license_key" };
  }
  return null;
}

/** Whose subscription a credential names, without spending it. */
export function peekSubscription(db: D1Database, body: Record<string, unknown>): Promise<IdentifiedSubscription | null> {
  return identify(db, body, new Date().toISOString());
}

/**
 * Identify for the signed 30-day form. An emailed link is spent by the first
 * press; after that it can only reopen the cancellation that press signed.
 */
export async function identifyForContract(
  db: D1Database,
  body: { token: string; license_key: string },
): Promise<IdentifiedSubscription | null> {
  if (!body.token) return identify(db, body, "");
  const nowIso = new Date().toISOString();
  const ref = await subscriptionForToken(db, body.token, nowIso, true);
  if (ref === null) return null;
  const spent = await db.prepare(`update cancel_tokens set used_at = ? where token_hash = ? and used_at is null`)
    .bind(nowIso, await hashToken(body.token)).run();
  const signed = await db.prepare("select id from contract_cancellations where license_id = ?").bind(ref.licenseId).first();
  return spent.meta.changes === 1 || signed ? { ...ref, actorKind: "customer_email_link" } : null;
}

/** Keep a request a person has to finish, and tell the owner. Without the
 * alert a saved request would wait where nobody looks. */
export async function recordRequest(env: Env, input: {
  email: string; name: string | null; licenseId: string | null; actorKind: ActorKind;
  detail: string | null; reference?: string | null;
}): Promise<string> {
  const id = crypto.randomUUID();
  await env.DB.prepare(
    `insert into cancellation_requests
       (id, received_at, account_email, name, subscription_reference, license_id, status, provider_detail)
     values (?, ?, ?, ?, ?, ?, 'received', ?)`,
  ).bind(id, new Date().toISOString(), normalizeEmail(input.email), input.name, input.reference ?? null, input.licenseId, input.detail).run();
  await recordBillingEvent(env.DB, { action: "cancellation_requested", actorKind: input.actorKind,
    actorDetail: maskEmail(input.email), licenseId: input.licenseId, outcome: "pending", requestId: id });
  await alertRequest(env, id);
  return id;
}

async function alertRequest(env: Env, id: string): Promise<void> {
  await sendOperatorAlert(env, { subject: "Bede: a cancellation request needs you", lines: [
    `Request ${id} was received and nothing has been stopped yet. Find it with GET /operator/cancellations.`,
  ] });
}

/** The answer when we cannot say whose subscription this is. Always points at
 * tier 3, because a customer who cannot authenticate still has a route. */
function unidentified(): Response {
  return Response.json(
    {
      error: "not_identified",
      alternative_route: "/v1/cancel/request",
      fields: ["account_email", "name", "subscription_reference"],
    },
    { status: 404 },
  );
}

function providerUnavailable(): Response {
  // 503, never a screen that fails on submit: an honest "we cannot do this
  // right now" before the customer commits to the action, plus the route that
  // works without us.
  return Response.json(
    {
      error: "provider_unavailable",
      alternative_route: "/v1/cancel/request",
    },
    { status: 503 },
  );
}

/** Stripe has ended it for good, so there is nothing to turn off or charge. */
async function hasEnded(db: D1Database, subscriptionId: string): Promise<boolean> {
  return (await db.prepare("select 1 from ended_subscriptions where payment_provider='stripe' and external_subscription_id=?")
    .bind(subscriptionId).first()) !== null;
}

const alreadyEnded = () => Response.json({ ok: false, error: "membership_ended" }, { status: 409 });

/**
 * Read the subscription back and hand the state to the decision layer.
 *
 * POST, not GET, although it only reads: the credential is in the body, and a
 * licence key or a one-time token in a query string is a credential written
 * into every access log and `Referer` header between here and the customer.
 */
export async function handleCancelState(
  request: Request,
  env: Env,
  limiter: SlidingWindowLimiter,
  deps: {
    provider?: BillingProvider;
    policy?: CancellationPolicy;
    /** Which promises this deployment may make. Defaults to none — see
     * `src/promises.ts`. Threaded to `describe` because the trial-access
     * policy and the retained-trial-access promise are one decision, and the
     * screen must not be able to say half of it. */
    authorisation?: PromiseAuthorisation;
  } = {},
): Promise<Response> {
  const ip = clientIp(request);
  if (!limiter.check(ip, RATE_LIMITS.cancel)) {
    return rateLimitedResponse(limiter, ip, RATE_LIMITS.cancel);
  }
  const body = await parseJson(request);
  if (body === null) return Response.json({ error: "invalid_request" }, { status: 400 });

  const provider = deps.provider ?? (providerConfigured(env) ? stripeProvider(env) : null);
  if (provider === null) return providerUnavailable();

  const ref = await identify(env.DB, body, new Date().toISOString());
  if (ref === null) return unidentified();
  if (await hasEnded(env.DB, ref.subscriptionId)) return alreadyEnded();

  const read = await provider.read(ref.subscriptionId);
  if (read === null) return providerUnavailable();
  if (read.subscription.status === "canceled" || read.subscription.status === "incomplete_expired") return alreadyEnded();
  // Its renewal was declined. There is nothing to turn off, but the family can
  // pay it or end it.
  if (read.subscription.status === "past_due" || read.subscription.status === "unpaid") {
    return Response.json({ ok: false, error: "renewal_overdue", alternative_route: "/v1/cancel/confirm" }, { status: 409 });
  }

  const policy = deps.policy ?? CURRENT_POLICY;
  const state = verifiedStateFrom({
    subscription: read.subscription,
    openInvoices: read.openInvoices,
    ...policy,
  });
  // Not a live cancellable subscription. Better told we cannot confirm its
  // state than shown a cancel button that will do nothing.
  if (state === null) return providerUnavailable();

  const described = describe(state, deps.authorisation ?? ADOPTED_PROMISES);
  if (!described.ok) {
    // A refusal is reported as a refusal, with its reasons. The caller renders
    // "we couldn't confirm" and the alternative route — never a screen with a
    // gap where a date should be.
    return Response.json(
      { ok: false, refusals: described.refusals, alternative_route: "/v1/cancel/request" },
      { status: 409 },
    );
  }
  return Response.json({ ok: true, screen: described.screen,
    // The paid year is over and the next one is about to be charged.
    renewal_due: read.subscription.renewal === "unpaid" });
}

/**
 * Perform the cancellation: disable the next renewal, read the result back,
 * and report only what the provider actually confirmed.
 *
 * Order is **write → read back → record → answer**. A request we could not
 * confirm is recorded as a tier-3 row and answered `pending`, so the customer
 * gets a reference and the alternative route rather than a cheerful screen
 * about a change that may not have happened.
 */
export async function handleCancelConfirm(
  request: Request,
  env: Env,
  limiter: SlidingWindowLimiter,
  deps: {
    provider?: BillingProvider;
    policy?: CancellationPolicy;
    authorisation?: PromiseAuthorisation;
    /** Test seam for the confirmation send. Production builds the real client. */
    sendConfirmation?: (input: { to: string; subject: string; html: string }) => Promise<void>;
  } = {},
): Promise<Response> {
  const ip = clientIp(request);
  if (!limiter.check(ip, RATE_LIMITS.cancel)) {
    return rateLimitedResponse(limiter, ip, RATE_LIMITS.cancel);
  }
  const body = await parseJson(request);
  if (body === null) return Response.json({ error: "invalid_request" }, { status: 400 });

  const nowIso = new Date().toISOString();
  const provider = deps.provider ?? (providerConfigured(env) ? stripeProvider(env) : null);
  if (provider === null) return providerUnavailable();

  const ref = await identify(env.DB, body, nowIso);
  if (ref === null) return unidentified();
  // A second press, or an old page: nothing for a person to look into.
  if (await hasEnded(env.DB, ref.subscriptionId)) return alreadyEnded();

  // Spend the one-time link BEFORE acting. A link that survives its own use
  // could cancel a subscription the customer re-started in between, and the
  // update is idempotent, so spending it early costs nothing if the write
  // then fails — the customer uses the key route or tier 3.
  const token = str(body, "token");
  if (token !== null) {
    await env.DB.prepare(`update cancel_tokens set used_at = ? where token_hash = ? and used_at is null`)
      .bind(nowIso, await hashToken(token))
      .run();
  }

  const updated = await provider.cancelAtPeriodEnd(ref.subscriptionId);
  let confirmed = updated?.cancel_at_period_end === true;
  // Stripe has already moved to the next year, so "at the end of the period"
  // is a year too late. Not paid yet: end it now, and void the bill. Paid: the
  // family has that year, once it is on the license.
  let ended = false;
  let paidUntil: string | null = null;
  if (updated?.renewal || updated?.status === "past_due" || updated?.status === "unpaid") {
    try {
      const ending = await endUnpaidMembership(env, ref.licenseId, ref.subscriptionId, ref.actorKind, "renewal_off");
      // Saved, and finished by the cron. Nobody at Bede has to do anything.
      if (ending === "ending") return Response.json({ ok: true, outcome: "ending", request_recorded_at: nowIso }, { status: 202 });
      ended = ending === "ended";
      if (!ended) await syncSubscription(env, ref.subscriptionId, { actor: ref.actorKind });
      paidUntil = (await env.DB.prepare("select valid_until from licenses where id=?").bind(ref.licenseId)
        .first<{ valid_until: string | null }>())?.valid_until ?? null;
      confirmed = true;
    } catch (err) {
      console.error(`[license-server] renewal not stopped: ${err instanceof Error ? err.name : "error"}`);
      confirmed = false;
    }
  }
  if (updated === null || !confirmed) {
    // The provider did not confirm. Record the request so "we received your
    // request on <timestamp>" is a true sentence, and say nothing about
    // charges having stopped.
    const requestId = crypto.randomUUID();
    await env.DB.prepare(
      `insert into cancellation_requests
         (id, received_at, account_email, license_id, status, provider_detail)
       values (?, ?, ?, ?, 'received', ?)`,
    )
      .bind(requestId, nowIso, ref.email, ref.licenseId, "provider did not confirm the change")
      .run();
    await recordBillingEvent(env.DB, {
      action: "renewal_cancelled",
      actorKind: ref.actorKind,
      actorDetail: maskEmail(ref.email),
      licenseId: ref.licenseId,
      subscriptionId: ref.subscriptionId,
      // An attempted change that did not take is as much a fact as one that
      // did, and the audit has to see it.
      outcome: "pending",
      providerDetail: "provider did not confirm the change",
      requestId,
    });
    await alertRequest(env, requestId);
    return Response.json(
      {
        ok: false,
        outcome: "pending",
        request_id: requestId,
        request_recorded_at: nowIso,
        claims: describeOutcome({
          kind: "pending",
          requestRecordedAtIso: nowIso,
          requestId,
          // No retry is implemented, so none is promised.
          retryScheduled: false,
        }),
        alternative_route: "/v1/cancel/request",
      },
      { status: 502 },
    );
  }

  // Retained trial access: stated only for a trial, only when the policy and
  // the promise are both in place, and only from the expiry the provider just
  // read back. The date is never taken from the request, and a missing one
  // means the sentence is not said at all.
  const policy = deps.policy ?? CURRENT_POLICY;
  const trialAccessUntilIso =
    updated.status === "trialing" &&
    policy.remainingTrialAccess?.kind === "continues_until_original_expiry" &&
    mayPromise("retained_trial_access", deps.authorisation ?? ADOPTED_PROMISES) &&
    typeof updated.trial_end === "number" &&
    updated.trial_end > 0
      ? new Date(updated.trial_end * 1000).toISOString()
      : null;

  const paidAccessEndsAtIso =
    updated.status === "trialing"
      ? null
      : paidUntil !== null
      ? paidUntil
      : typeof updated.current_period_end === "number" && updated.current_period_end > 0
        ? new Date(updated.current_period_end * 1000).toISOString()
        : null;

  const recordId = crypto.randomUUID();
  await env.DB.prepare(
    `insert into cancellation_requests
       (id, received_at, account_email, license_id, status, confirmed_at, provider_detail)
     values (?, ?, ?, ?, 'confirmed', ?, ?)`,
  )
    .bind(
      recordId,
      nowIso,
      ref.email,
      ref.licenseId,
      nowIso,
      ended ? `unpaid renewal ended on ${updated.id}` : `cancel_at_period_end set on ${updated.id}`,
    )
    .run();

  // Tell the customer, and record WHETHER WE MANAGED TO as a separate fact
  // from whether the cancellation happened. The cancellation is already
  // confirmed by the provider at this point and nothing below can undo it:
  // a failed send clears one sentence (`mayClaimEmailSent`) and leaves the
  // outcome exactly as it is. Conflating the two would let a Resend outage
  // read, later, as a cancellation that did not take.
  let confirmationEmailSent = false;
  try {
    const { subject, html } = cancellationConfirmedEmail({
      confirmedAtIso: nowIso,
      paidAccessEndsAtIso,
      trialAccessUntilIso,
      reference: recordId,
      storefrontUrl: storefrontUrl(env),
    });
    const client = deps.sendConfirmation
      ? { send: deps.sendConfirmation }
      : createResendClient(env);
    await client.send({ to: ref.email, subject, html });
    confirmationEmailSent = true;
    await env.DB.prepare(
      `update cancellation_requests set confirmation_email_sent_at = ? where id = ?`,
    )
      .bind(new Date().toISOString(), recordId)
      .run();
  } catch (err) {
    // Visible as the real gap it is, and nothing more than that.
    console.error(
      `[license-server] cancellation ${recordId} confirmed; confirmation email FAILED (${sendFailureReason(err)})`,
    );
  }

  await recordBillingEvent(env.DB, {
    action: "renewal_cancelled",
    actorKind: ref.actorKind,
    actorDetail: maskEmail(ref.email),
    licenseId: ref.licenseId,
    subscriptionId: ref.subscriptionId,
    outcome: "confirmed",
    providerDetail: ended ? `unpaid renewal ended on ${updated.id}` : `cancel_at_period_end set on ${updated.id}`,
  });

  return Response.json({
    ok: true,
    outcome: "confirmed",
    confirmed_at: nowIso,
    membership_ended: ended,
    // Paid for a year the license did not get. /account offers it back.
    renewal_unmatched: !ended && paidUntil !== null && Date.parse(paidUntil) <= Date.parse(nowIso),
    paid_access_ends_at: paidAccessEndsAtIso,
    trial_access_until: trialAccessUntilIso,
    claims: describeOutcome({
      kind: "confirmed",
      confirmedAtIso: nowIso,
      paidAccessEndsAtIso,
      // The REAL delivery result, never an assumption: a false "we emailed
      // you" sends a customer looking in their inbox for proof that does not
      // exist, and a false "we could not" undersells a confirmation they
      // already have in hand.
      confirmationEmailSent,
    }),
  });
}

/**
 * Tier 3: record a cancellation request from someone who cannot authenticate.
 *
 * **Deliberately provider-independent.** This tier exists because the other
 * two can fail, so it must not be able to fail the same way. It writes a row
 * and returns a reference, and that row is what makes "your request was
 * received on <timestamp>" true rather than reassuring.
 *
 * **It never claims billing has stopped**, and the response carries
 * `describeOutcome`'s pending claim set to make that structural rather than a
 * matter of how the page is worded.
 *
 * Answers the same 202 whether or not the email matches anything, so this
 * cannot be used to discover who holds a subscription.
 */
export async function handleCancelRequest(
  request: Request,
  env: Env,
  limiter: SlidingWindowLimiter,
): Promise<Response> {
  const ip = clientIp(request);
  if (!limiter.check(ip, RATE_LIMITS.cancel)) {
    return rateLimitedResponse(limiter, ip, RATE_LIMITS.cancel);
  }
  const body = await parseJson(request);
  if (body === null) return Response.json({ error: "invalid_request" }, { status: 400 });

  // Allowlist, checked against the decision layer's own list rather than a
  // second copy: a cancellation form is not an identity-proofing exercise,
  // and a password or card field here is how this page becomes
  // indistinguishable from a phishing page.
  const offered = Object.keys(body);
  const forbidden = offered.filter((field) => !alternativeRouteMayAsk(field));
  if (forbidden.length > 0) {
    return Response.json({ error: "unexpected_fields", fields: forbidden }, { status: 400 });
  }

  const email = str(body, "account_email");
  if (email === null) return Response.json({ error: "account_email_required" }, { status: 400 });

  const nowIso = new Date().toISOString();
  const reference = str(body, "subscription_reference");

  // Best-effort association, so an operator sees which subscription this
  // probably is. A miss is NOT a rejection — the whole premise of this tier is
  // that the customer could not identify their subscription.
  const matched = reference === null ? null : await subscriptionForLicenseKey(env.DB, reference);

  // Recorded as unauthenticated on purpose: the authority here is weaker than
  // either other tier, and a ledger that hid that would overstate it.
  const requestId = await recordRequest(env, { email, name: str(body, "name"), licenseId: matched?.licenseId ?? null,
    actorKind: "customer_unauthenticated", detail: null, reference });

  return Response.json(
    {
      ok: true,
      request_id: requestId,
      received_at: nowIso,
      claims: describeOutcome({
        kind: "pending",
        requestRecordedAtIso: nowIso,
        requestId,
        retryScheduled: false,
      }),
    },
    { status: 202 },
  );
}

/**
 * Tier 1 step one: mint a one-time cancellation link and email it.
 *
 * Answers the same 202 whichever way it went, so this cannot be used to
 * enumerate customers — and it is the reason tier 2 exists, since a customer
 * who no longer reads that mailbox would otherwise be stuck behind a link
 * they will never receive.
 */
export async function handleCancelEmailLink(
  request: Request,
  env: Env,
  limiter: SlidingWindowLimiter,
  deps: { send?: (to: string, link: string) => Promise<void>; ctx?: Pick<ExecutionContext, "waitUntil"> } = {},
): Promise<Response> {
  const ip = clientIp(request);
  if (!limiter.check(ip, RATE_LIMITS.cancel)) {
    return rateLimitedResponse(limiter, ip, RATE_LIMITS.cancel);
  }
  const body = await parseJson(request);
  if (body === null) return Response.json({ error: "invalid_request" }, { status: 400 });
  const email = str(body, "account_email");
  if (email === null) return Response.json({ error: "account_email_required" }, { status: 400 });

  // After the answer, so its timing does not say whether the address matched.
  const work = emailCancelLink(env, email, deps.send);
  if (deps.ctx) deps.ctx.waitUntil(work);
  else await work;

  return Response.json(
    {
      ok: true,
      // Said whether or not anything matched. The alternative routes are named
      // here too, so a customer whose address no longer works is not left
      // waiting for an email that is never coming.
      message: "If that address has a subscription, a cancellation link is on its way.",
      alternative_routes: ["/v1/cancel/state (with your licence key)", "/v1/cancel/request"],
    },
    { status: 202 },
  );
}

async function emailCancelLink(env: Env, email: string, send?: (to: string, link: string) => Promise<void>): Promise<void> {
  const nowIso = new Date().toISOString();
  const row = await env.DB.prepare(
    `select l.id as license_id
       from licenses l join customers c on c.id = l.customer_id
      where lower(c.email) = ?
        and l.external_subscription_id is not null
        and l.external_subscription_id != ''
        and l.status = 'active'
      order by l.created_at desc limit 1`,
  )
    .bind(normalizeEmail(email))
    .first<{ license_id: string }>();

  if (row !== null) {
    const token = crypto.randomUUID().replace(/-/g, "") + crypto.randomUUID().replace(/-/g, "");
    const expiresAt = new Date(Date.parse(nowIso) + CANCEL_LINK_TTL_MINUTES * 60_000).toISOString();
    await env.DB.prepare(
      `insert into cancel_tokens (token_hash, license_id, created_at, expires_at)
       values (?, ?, ?, ?)`,
    )
      .bind(await hashToken(token), row.license_id, nowIso, expiresAt)
      .run();
    try {
      if (send) await send(email, token);
      else await createResendClient(env).send({
        to: normalizeEmail(email),
        // In the fragment: a browser never sends it, so no log holds it.
        ...cancellationLinkEmail(`${storefrontUrl(env)}/cancel/link#${token}`),
      });
    } catch (err) {
      console.error(`[license-server] cancellation link not sent (${sendFailureReason(err)})`);
      return;
    }
    await recordBillingEvent(env.DB, {
      action: "cancellation_link_issued",
      actorKind: "customer_email_link",
      actorDetail: maskEmail(email),
      licenseId: row.license_id,
      outcome: "confirmed",
    });
  }
}
