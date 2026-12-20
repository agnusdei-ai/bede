/**
 * Refunds and disputes: record them, hold the licence, tell the operator.
 *
 * Never an automatic revocation while the owner's decision is pending
 * (src/billing/refund_policy.ts holds the one line that changes that).
 *
 * The hold is keyed on the Stripe customer: every paid licence that customer
 * holds is held. That is conservative (a customer with two subscriptions has
 * both held for one refund), and safe because a hold is not a revocation and
 * the operator releases it with one call.
 *
 * A hold does not change runtime validation: /v1/validate answers as before,
 * so a family is not cut off mid-lesson by a refund the operator may have
 * issued on purpose.
 */

import Stripe from "stripe";
import type { Env } from "../types";
import type { PaymentEvent } from "../adapters/base";
import { record as recordBillingEvent } from "../audit/billing_events";
import { sendOperatorAlert } from "../alerts";
import { newOperationId } from "../fulfilment";
import { REFUND_AND_DISPUTE_POLICY, type HoldAction } from "./refund_policy";
import { stripeClient } from "./subscription";
import { OVERRIDABLE_REVOCATION } from "../license/issue";
import { configuredEntitlements } from "../config";
import { BEDE_CHECKOUT_METADATA } from "../adapters/stripe";

export interface HoldDeps {
  /** The customer a charge belongs to (a dispute names only its charge).
   * Needs Charges read on the Stripe key. Throws on a provider error; answers
   * null when the charge has no customer. */
  retrieveChargeCustomer(chargeId: string): Promise<string | null>;
  /** Whether this Stripe customer has, or had, a subscription to one of the
   * given Bede prices, or completed a checkout our storefront created (the
   * bede_checkout marker). The price list may be empty (a deploy without the
   * price id): the marker still answers, since a purchase made while the price
   * was set can be recovered later. Asked only when Bede holds no trace of the
   * customer (no licence, no fulfilment row). Throws when it cannot tell (a
   * provider error, too many to read, or no key configured); the caller then
   * records conservatively. */
  customerHasBedeSubscription(customerId: string, priceIds: readonly string[]): Promise<boolean>;
}

export function stripeHoldDeps(env: Pick<Env, "STRIPE_SECRET_KEY">): HoldDeps {
  return {
    async retrieveChargeCustomer(chargeId) {
      const charge: Stripe.Charge = await stripeClient(env).charges.retrieve(chargeId);
      return typeof charge.customer === "string" ? charge.customer : charge.customer?.id ?? null;
    },
    async customerHasBedeSubscription(customerId, priceIds) {
      if (!env.STRIPE_SECRET_KEY) throw new Error("stripe_unconfigured");
      const stripe = stripeClient(env);
      if (priceIds.length > 0) {
        const wanted = new Set(priceIds);
        const list = await stripe.subscriptions.list({ customer: customerId, status: "all", limit: 100 });
        if (list.data.some((sub) => sub.items.data.some((item) => wanted.has(item.price.id)))) return true;
        if (list.has_more) throw new Error("too_many_subscriptions");
      }
      const sessions = await stripe.checkout.sessions.list({ customer: customerId, limit: 100 });
      if (sessions.data.some((s) => s.metadata?.[BEDE_CHECKOUT_METADATA.key] === BEDE_CHECKOUT_METADATA.value)) {
        return true;
      }
      if (sessions.has_more) throw new Error("too_many_checkouts");
      return false;
    },
  };
}

/** Is this customer one of Bede's? A licence or a purchase fulfilment row says yes
 * without asking Stripe. Otherwise Stripe is asked whether the customer holds
 * a subscription to a configured Bede price or a checkout our storefront
 * made. With no price configured Stripe is still asked (the checkout marker):
 * a purchase made while the price was set can be recovered once it is set
 * again, so an empty price is not "nothing was sold". "unknown" when Stripe
 * cannot answer (a provider error, no key). */
async function customerIsBede(
  env: Env,
  customerId: string,
  deps: HoldDeps,
): Promise<"bede" | "not_bede" | "unknown"> {
  const trace = await env.DB
    .prepare(
      `select 1 as n from licenses where payment_provider = 'stripe' and external_customer_id = ?
       union all
       select 1 as n from fulfilments where payment_provider = 'stripe' and external_customer_id = ?
         -- A tombstone is written for ANY ended subscription on the account,
         -- another product's included, so it is not a sign of a Bede customer.
         and coalesce(error_code, '') != 'ended_before_checkout'
       limit 1`,
    )
    .bind(customerId, customerId)
    .first<{ n: number }>();
  if (trace) return "bede";
  const priceIds = configuredEntitlements(env)
    .map((row) => row.priceId)
    .filter((id) => id.length > 0);
  try {
    return (await deps.customerHasBedeSubscription(customerId, priceIds)) ? "bede" : "not_bede";
  } catch (err) {
    console.error(
      `[license-server] could not check whether a customer is a Bede subscriber (${err instanceof Error ? err.name : "error"})`,
    );
    return "unknown";
  }
}

export interface HoldResult {
  operationId: string;
  held: number;
  revoked: number;
  unresolved: boolean;
  /** The refund or dispute belongs to another product on the same Stripe
   * account: nothing was stored or sent. */
  notBede?: boolean;
}

export async function applyHold(
  env: Env,
  event: PaymentEvent,
  policy: Readonly<Record<"refund" | "dispute", HoldAction>> = REFUND_AND_DISPUTE_POLICY,
  deps?: HoldDeps,
): Promise<HoldResult> {
  const reason: "refund" | "dispute" = event.type === "charge_refunded" ? "refund" : "dispute";
  const action = policy[reason];
  const operationId = newOperationId();
  const nowIso = new Date().toISOString();
  const ledgerAction = reason === "refund" ? "refund_received" : "dispute_opened";
  const word = reason === "refund" ? "refund" : "dispute";

  const holdDeps = deps ?? stripeHoldDeps(env);
  let customerId: string | null = event.external_customer_id.length > 0 ? event.external_customer_id : null;
  let lookupFailed = false;
  if (customerId === null && event.external_charge_id) {
    try {
      customerId = await holdDeps.retrieveChargeCustomer(event.external_charge_id);
    } catch (err) {
      console.error(
        `[license-server] ${word} ${operationId}: could not look up the charge's customer (${err instanceof Error ? err.name : "error"})`,
      );
      customerId = null;
      lookupFailed = true;
    }
  }

  const notOurs = { operationId, held: 0, revoked: 0, unresolved: false, notBede: true } as const;
  if (customerId === null && !lookupFailed) {
    // The charge has no customer. Every Bede purchase is a subscription, and
    // a subscription always has a customer, so this is another product's
    // charge on the same Stripe account: store nothing, alert nobody.
    console.log(`[license-server] ${word} ${operationId}: charge has no customer; not a Bede purchase, ignored`);
    return notOurs;
  }

  if (customerId !== null && (await customerIsBede(env, customerId, holdDeps)) === "not_bede") {
    // Another product's customer: no flag, no ledger row, no alert. Keeping a
    // flag would hold a Bede licence this customer buys later for a refund
    // on something else.
    console.log(`[license-server] ${word} ${operationId}: customer has no Bede subscription; ignored`);
    return notOurs;
  }

  if (customerId === null) {
    await recordBillingEvent(env.DB, {
      action: ledgerAction,
      actorKind: "provider_webhook",
      outcome: "pending",
      providerDetail: "customer_unresolved",
      operationId,
    });
    await sendOperatorAlert(env, {
      subject: `Bede licence server: a ${word} could not be matched to a licence`,
      lines: [
        `A ${word} was recorded but Bede could not tell which customer it belongs to, so no licence was held.`,
        `Operation ${operationId}. Find the ${word} in the Stripe dashboard and check the customer's licence with GET /operator/licenses.`,
      ],
    });
    return { operationId, held: 0, revoked: 0, unresolved: true };
  }

  // Remembered against the customer, so a licence issued LATER (a purchase
  // stranded by a lost webhook, recovered by the reconciliation) is held too.
  await env.DB
    .prepare(
      `insert into customer_billing_flags (id, payment_provider, external_customer_id, reason, external_charge_id, operation_id, created_at)
       values (?, 'stripe', ?, ?, ?, ?, ?)`,
    )
    .bind(crypto.randomUUID(), customerId, reason, event.external_charge_id ?? null, operationId, nowIso)
    .run();

  await recordBillingEvent(env.DB, {
    action: ledgerAction,
    actorKind: "provider_webhook",
    outcome: "confirmed",
    providerDetail: reason === "refund" ? (event.refund_full ? "full refund" : "partial refund") : "dispute opened",
    operationId,
  });

  const licences = await env.DB
    .prepare(
      "select id, status, revoked_by from licenses where payment_provider = 'stripe' and external_customer_id = ?",
    )
    .bind(customerId)
    .all<{ id: string; status: string; revoked_by: string | null }>();
  let held = 0;
  let revoked = 0;
  for (const licence of licences.results ?? []) {
    await env.DB
      .prepare(
        `update licenses set hold_reason = ?, hold_since = coalesce(hold_since, ?), hold_operation_id = ?
         where id = ?`,
      )
      .bind(reason, nowIso, operationId, licence.id)
      .run();
    held += 1;
    await recordBillingEvent(env.DB, {
      action: "license_hold_placed",
      actorKind: "provider_webhook",
      licenseId: licence.id,
      outcome: "confirmed",
      providerDetail: reason,
      operationId,
    });
    if (action === "revoke") {
      // On top of a dunning revocation the reason is replaced, so a later
      // paid invoice cannot reactivate a refunded or disputed licence.
      const changed = await env.DB
        .prepare(
          `update licenses set status = 'revoked', revoked_by = ?
           where id = ? and (status != 'revoked' or revoked_by = '${OVERRIDABLE_REVOCATION}')`,
        )
        .bind(reason, licence.id)
        .run();
      if ((changed.meta?.changes ?? 0) === 0) continue;
      revoked += 1;
      await recordBillingEvent(env.DB, {
        action: "license_revoked",
        actorKind: "provider_webhook",
        licenseId: licence.id,
        outcome: "confirmed",
        providerDetail: `revoked on ${reason} by policy`,
        operationId,
      });
    }
  }

  await sendOperatorAlert(env, {
    subject: `Bede licence server: a ${word} was recorded`,
    lines: [
      `A ${word} was recorded on ${held} licence(s)${revoked > 0 ? `, and ${revoked} was revoked by policy` : ", which stay active until you decide"}.`,
      ...(held === 0
        ? [`Any licence issued later for this customer (a purchase still being recovered) will be held too, and you will be told.`]
        : []),
      `Operation ${operationId}. Review with GET /operator/licenses?hold=1, and release a hold with POST /operator/licenses/<id>/release-hold.`,
    ],
  });
  return { operationId, held, revoked, unresolved: false };
}

/**
 * A licence was just issued. If its Stripe customer has a refund or dispute
 * on record (customer_billing_flags, written by applyHold), hold it the same
 * way applyHold would have, record it and tell the operator. Without this, a
 * refund for a purchase whose licence did not exist yet held nothing, and the
 * reconciliation then issued a working, unheld licence to the refunded family.
 *
 * Follows the same policy as applyHold: a hold today, a revocation only once
 * the owner changes REFUND_AND_DISPUTE_POLICY. Never throws into issuance: a
 * failure is logged by type and the licence stays as issued.
 */
export async function holdIfCustomerFlagged(
  env: Env,
  licenseId: string,
  customerId: string | null,
  actorKind: "provider_webhook" | "system_cron",
  policy: Readonly<Record<"refund" | "dispute", HoldAction>> = REFUND_AND_DISPUTE_POLICY,
): Promise<{ held: boolean; revoked: boolean }> {
  if (!customerId) return { held: false, revoked: false };
  try {
    const flag = await env.DB
      .prepare(
        `select reason, operation_id from customer_billing_flags
         where payment_provider = 'stripe' and external_customer_id = ?
         order by case reason when 'dispute' then 0 else 1 end, created_at desc limit 1`,
      )
      .bind(customerId)
      .first<{ reason: "refund" | "dispute"; operation_id: string }>();
    if (!flag) return { held: false, revoked: false };
    const nowIso = new Date().toISOString();
    const placed = await env.DB
      .prepare(
        `update licenses set hold_reason = ?, hold_since = coalesce(hold_since, ?), hold_operation_id = ?
         where id = ? and hold_reason is null`,
      )
      .bind(flag.reason, nowIso, flag.operation_id, licenseId)
      .run();
    if (Number(placed.meta?.changes ?? 0) === 0) return { held: false, revoked: false };
    await recordBillingEvent(env.DB, {
      action: "license_hold_placed",
      actorKind,
      licenseId,
      outcome: "confirmed",
      providerDetail: `${flag.reason} recorded before the licence was issued`,
      operationId: flag.operation_id,
    });
    let revoked = false;
    if (policy[flag.reason] === "revoke") {
      const changed = await env.DB
        .prepare(`update licenses set status = 'revoked', revoked_by = ? where id = ? and status = 'active'`)
        .bind(flag.reason, licenseId)
        .run();
      revoked = Number(changed.meta?.changes ?? 0) > 0;
      if (revoked) {
        await recordBillingEvent(env.DB, {
          action: "license_revoked",
          actorKind,
          licenseId,
          outcome: "confirmed",
          providerDetail: `revoked on ${flag.reason} by policy`,
          operationId: flag.operation_id,
        });
      }
    }
    const word = flag.reason === "refund" ? "refund" : "dispute";
    await sendOperatorAlert(env, {
      subject: `Bede licence server: a licence issued after a ${word} was held`,
      lines: [
        `1 licence was issued for a customer with a ${word} on record, and was held${revoked ? " and revoked by policy" : ". It stays active until you decide"}.`,
        `Operation ${flag.operation_id}. Review with GET /operator/licenses?hold=1, and release a hold with POST /operator/licenses/<id>/release-hold.`,
      ],
    });
    return { held: true, revoked };
  } catch (err) {
    console.error(
      `[license-server] could not check for a recorded refund or dispute (${err instanceof Error ? err.name : "error"})`,
    );
    return { held: false, revoked: false };
  }
}
