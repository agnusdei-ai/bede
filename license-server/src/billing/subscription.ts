/**
 * Reading a subscription's real state back from the provider, and changing it.
 *
 * `cancellation.ts` decides what a screen may SAY; this is where the facts it
 * judges come from. The split matters because the rule those decisions rest
 * on — never assert anything we did not read back — is only worth having if
 * something really does the reading.
 *
 * **The provider's vocabulary is translated here and nowhere else**, the
 * `adapters/base.ts` idiom: a `Stripe.Subscription` never leaves this module,
 * so the route handlers and the decision layer stay free of one vendor's
 * shape and a second provider would translate into the same one.
 *
 * **Only a live, cancellable subscription resolves.** `canceled`, `unpaid`,
 * `incomplete_expired` and the rest answer `null` rather than being mapped to
 * the nearest screen, because a screen about stopping a charge needs a charge
 * that could still happen. A customer looking at an already-dead subscription
 * is better told we could not confirm its state than shown a cancel button
 * that will do nothing.
 */

import { PLAN_METADATA_KEY, planById } from "../pricing";
import type Stripe from "stripe";
import { stripeClient, stripeKeyAllowed } from "../stripe_client";
import type { Env } from "../types";
import type { BillingCadence } from "../pricing";
import type {
  BillingPhase,
  Money,
  OpenInvoice,
  OriginalExpiryRule,
  RemainingTrialAccess,
  VerifiedBillingState,
} from "../cancellation";

/** Only the fields this module reads, so a test can state a subscription
 * instead of constructing Stripe's own object. */
export interface SubscriptionSnapshot {
  readonly id: string;
  readonly status: string;
  readonly cancel_at_period_end: boolean;
  /** Unix seconds. */
  readonly current_period_end: number | null;
  /** Unix seconds; present while `status` is `trialing`. */
  readonly trial_end: number | null;
  readonly plan_nickname: string | null;
  readonly interval: string | null;
  readonly amount_minor_units: number | null;
  readonly currency: string | null;
  /** renewalBill(). While it is "unpaid", current_period_end is the end of
   * the time paid for, not of the year still to be charged. */
  readonly renewal?: "paid" | "unpaid" | null;
}

export interface InvoiceSnapshot {
  readonly amount_minor_units: number;
  readonly currency: string;
  /** Unix seconds. */
  readonly created: number;
  readonly status: string;
}

/** Whether the provider can be reached at all. An unconfigured secret is a
 * deployment that cannot cancel, and saying so up front is the honest answer
 * — the same shape as checkout's 503 rather than a screen that fails on
 * submit after the customer has committed to the action. */
export function providerConfigured(env: Pick<Env, "STRIPE_SECRET_KEY" | "BEDE_ENVIRONMENT">): boolean {
  // A key in the other mode from this deployment cannot be used
  // (src/stripe_client.ts), so it is the same as no key here.
  return stripeKeyAllowed(env);
}

function instantFromUnix(seconds: number | null): string | null {
  if (typeof seconds !== "number" || !Number.isFinite(seconds) || seconds <= 0) return null;
  return new Date(seconds * 1000).toISOString();
}

function cadenceFromInterval(interval: string | null): BillingCadence | null {
  // Translated, never inferred in the other direction: this reports what
  // Stripe says, and `conversion.ts` is where a DECLARED cadence is
  // cross-checked against it before anyone is charged.
  if (interval === "year") return "annual";
  if (interval === "month") return "monthly";
  return null;
}

/**
 * Which phase this subscription is in, or null when it is not a live
 * cancellable subscription at all.
 *
 * `cancel_at_period_end` is checked BEFORE the status, because a trialing
 * subscription already set to stop and an active one already set to stop are
 * the same screen: renewal is cancelled and there is nothing further to do.
 */
export function phaseOf(sub: SubscriptionSnapshot): BillingPhase | null {
  if (sub.status !== "active" && sub.status !== "trialing") return null;
  if (sub.cancel_at_period_end) {
    return sub.status === "trialing" ? "trial_conversion_cancelled" : "paid_renewal_cancelled";
  }
  return sub.status === "trialing" ? "authorized_trial" : "paid_active";
}

function money(sub: SubscriptionSnapshot): Money | null {
  if (
    typeof sub.amount_minor_units !== "number" ||
    !Number.isInteger(sub.amount_minor_units) ||
    sub.amount_minor_units <= 0 ||
    typeof sub.currency !== "string" ||
    sub.currency.length === 0
  ) {
    return null;
  }
  return { minorUnits: sub.amount_minor_units, currency: sub.currency };
}

/**
 * Build the state the decision layer judges.
 *
 * `providerConfirmed` is hardcoded `true` here, and that is the point: this
 * function is only reachable with a snapshot that came back from the
 * provider, so the one place allowed to set the flag is the one place that
 * did the reading.
 *
 * The policy inputs — remaining trial access, whether a refund guarantee
 * applies — are ARGUMENTS. They are decisions rather than facts about a
 * subscription, and this module has no business inventing either.
 */
export function verifiedStateFrom(input: {
  readonly subscription: SubscriptionSnapshot;
  readonly openInvoices: readonly InvoiceSnapshot[];
  readonly remainingTrialAccess: RemainingTrialAccess | OriginalExpiryRule | null;
  readonly refundPolicyApplies: boolean;
  readonly cardGateOpen: boolean;
}): VerifiedBillingState | null {
  const sub = input.subscription;
  const phase = phaseOf(sub);
  if (phase === null) return null;

  // On a trial, the end of access and the date of the first charge are the
  // same instant from two sources; prefer `trial_end`, which Stripe sets for
  // exactly this.
  const trialing = sub.status === "trialing";
  const periodEnd = instantFromUnix(sub.current_period_end);
  const trialEnd = instantFromUnix(sub.trial_end);

  const onTrial = phase === "authorized_trial" || phase === "trial_conversion_cancelled";
  // Resolve the adopted rule against THIS subscription. The original trial
  // expiry is Stripe's `trial_end` and nothing else: no fallback to the period
  // end, because a fallback would show a date that is not the expiry the
  // customer was promised. An absent value yields an unreadable instant, which
  // `describe` refuses by name rather than rendering a guess.
  const rule = input.remainingTrialAccess;
  const resolved: RemainingTrialAccess | null =
    rule !== null && rule.kind === "continues_until_original_expiry"
      ? onTrial
        ? { kind: "continues_until", untilIso: trialEnd ?? "" }
        : null
      : rule;

  return {
    phase,
    planName: sub.plan_nickname,
    cadence: cadenceFromInterval(sub.interval),
    paidAccessEndsAtIso: trialing ? trialEnd : periodEnd,
    nextRenewalAtIso: trialing ? trialEnd : periodEnd,
    nextCharge: money(sub),
    openInvoices: input.openInvoices.map(
      (inv): OpenInvoice => ({
        amount: { minorUnits: inv.amount_minor_units, currency: inv.currency },
        dateIso: new Date(inv.created * 1000).toISOString(),
        status: inv.status,
      }),
    ),
    providerConfirmed: true,
    remainingTrialAccess: resolved,
    refundPolicyApplies: input.refundPolicyApplies,
    cardGateOpen: input.cardGateOpen,
  };
}

/** The narrow provider surface the routes depend on, so route tests drive the
 * REAL handler code against a fake satisfying the same contract rather than a
 * mocked module. */
export interface BillingProvider {
  read(subscriptionId: string): Promise<{
    subscription: SubscriptionSnapshot;
    openInvoices: readonly InvoiceSnapshot[];
  } | null>;
  /**
   * Disable the next renewal and answer the state read back AFTER the change.
   *
   * Returning the post-change state is what lets the caller confirm rather
   * than assume. A write whose result is never read back is precisely the
   * false confirmation this whole path exists to prevent, so the signature
   * makes the read unavoidable.
   */
  cancelAtPeriodEnd(subscriptionId: string): Promise<SubscriptionSnapshot | null>;
}

/** The hosted portal can set only cancel_at. A custom date beyond the
 * current period does not rule out another renewal. */
export function renewalStopped(sub: Stripe.Subscription): boolean {
  if (sub.cancel_at_period_end === true) return true;
  const item = sub.items?.data?.[0];
  const end = sub.status === "trialing" ? sub.trial_end : item?.current_period_end;
  return !!end && sub.items.data.length === 1 && !sub.items.has_more &&
    typeof sub.cancel_at === "number" && sub.cancel_at === end;
}

/** The bill for the period that has just begun. Stripe moves the period first,
 * holds a draft for about an hour, then charges it. Null: the latest bill is
 * not a renewal for the current period. */
export function renewalBill(sub: Stripe.Subscription): "paid" | "unpaid" | null {
  const invoice = sub.latest_invoice;
  const start = sub.items?.data?.[0]?.current_period_start;
  if (!invoice || typeof invoice === "string" || invoice.billing_reason !== "subscription_cycle" ||
      !start || invoice.lines?.data[0]?.period.start !== start) return null;
  if (invoice.status === "paid") return "paid";
  return ["draft", "open", "uncollectible"].includes(invoice.status ?? "") ? "unpaid" : null;
}

function toSnapshot(sub: Stripe.Subscription): SubscriptionSnapshot {
  const item = sub.items?.data?.[0];
  const price = item?.price;
  const renewal = renewalBill(sub);
  return {
    renewal,
    id: sub.id,
    status: sub.status,
    cancel_at_period_end: renewalStopped(sub),
    // Stripe moved the period boundary onto the subscription ITEM; read the
    // item first and fall back to the subscription, so this keeps working
    // across that change rather than silently reading undefined.
    current_period_end: (renewal === "unpaid" ? item?.current_period_start : undefined) ??
      (item as { current_period_end?: number } | undefined)?.current_period_end ??
      (sub as unknown as { current_period_end?: number }).current_period_end ??
      null,
    trial_end: sub.trial_end ?? null,
    // The plan Bede sold, by the name on the price list. A price in Stripe has
    // no nickname unless someone types one, and that must not block canceling.
    plan_nickname: planById(sub.metadata?.[PLAN_METADATA_KEY])?.label ?? price?.nickname ?? null,
    interval: price?.recurring?.interval ?? null,
    amount_minor_units: price?.unit_amount ?? null,
    currency: price?.currency ?? null,
  };
}

/** The real provider. Deliberately thin: everything interesting is in the
 * pure functions above, which is what makes them testable. */
export function stripeProvider(env: Pick<Env, "STRIPE_SECRET_KEY" | "BEDE_ENVIRONMENT">): BillingProvider {
  const stripe = stripeClient(env);
  return {
    async read(subscriptionId) {
      const sub = await stripe.subscriptions
        .retrieve(subscriptionId, { expand: ["items.data.price", "latest_invoice"] })
        .catch(() => null);
      if (sub === null) return null;
      // Only invoices the customer could still be charged for: a paid one is
      // not an item "needing review".
      const invoices = await stripe.invoices
        .list({ subscription: subscriptionId, status: "open", limit: 10 })
        .catch(() => null);
      const subscription = toSnapshot(sub);
      // Turning off renewal voids an unpaid renewal bill, so it is not one the
      // customer has to look into.
      const renewing = subscription.renewal === "unpaid" ? (sub.latest_invoice as Stripe.Invoice).id : null;
      return {
        subscription,
        openInvoices: (invoices?.data ?? []).filter((inv) => inv.id !== renewing).map((inv) => ({
          amount_minor_units: inv.amount_due ?? 0,
          currency: inv.currency ?? "usd",
          created: inv.created,
          status: inv.status ?? "open",
        })),
      };
    },
    async cancelAtPeriodEnd(subscriptionId) {
      const updated = await stripe.subscriptions
        .update(subscriptionId, { cancel_at_period_end: true, expand: ["latest_invoice"] })
        .catch(() => null);
      return updated === null ? null : toSnapshot(updated);
    },
  };
}
