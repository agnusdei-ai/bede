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

export interface HoldDeps {
  /** The customer a charge belongs to (a dispute names only its charge).
   * Needs Charges read on the Stripe key. Throws on a provider error; answers
   * null when the charge has no customer. */
  retrieveChargeCustomer(chargeId: string): Promise<string | null>;
}

export function stripeHoldDeps(env: Pick<Env, "STRIPE_SECRET_KEY">): HoldDeps {
  return {
    async retrieveChargeCustomer(chargeId) {
      const charge: Stripe.Charge = await stripeClient(env).charges.retrieve(chargeId);
      return typeof charge.customer === "string" ? charge.customer : charge.customer?.id ?? null;
    },
  };
}

export interface HoldResult {
  operationId: string;
  held: number;
  revoked: number;
  unresolved: boolean;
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

  let customerId: string | null = event.external_customer_id.length > 0 ? event.external_customer_id : null;
  if (customerId === null && event.external_charge_id) {
    try {
      customerId = await (deps ?? stripeHoldDeps(env)).retrieveChargeCustomer(event.external_charge_id);
    } catch (err) {
      console.error(
        `[license-server] ${word} ${operationId}: could not look up the charge's customer (${err instanceof Error ? err.name : "error"})`,
      );
      customerId = null;
    }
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
      `Operation ${operationId}. Review with GET /operator/licenses?hold=1, and release a hold with POST /operator/licenses/<id>/release-hold.`,
    ],
  });
  return { operationId, held, revoked, unresolved: false };
}
