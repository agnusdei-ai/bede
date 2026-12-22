/**
 * After payment: was the tax Stripe charged the tax the family was shown?
 * And at renewal: does the renewal invoice's tax pass the same rules as the
 * first sale? (docs/DECISIONS.md entry 69; review of #1119.)
 *
 * Checkout records what it showed in the session's and the subscription's
 * metadata (`bede_tax_cents`, `bede_tax_destination`). When the first invoice
 * is paid, the tax Stripe actually charged and the state of the invoice's
 * address (the customer's locked address) are compared with that record,
 * once, so a real mismatch raises one flag and one alert. A mismatch
 * HOLDS the licence through the existing hold mechanism (a
 * `customer_billing_flags` row, so a licence issued later is held too),
 * records it in the billing ledger and alerts the operator with an opaque
 * operation id only. Nothing is refunded or re-charged automatically.
 *
 * A renewal invoice (`invoice.created`, billing reason `subscription_cycle`)
 * is classified with src/tax.ts's rules. Anything that is not taxed or an
 * established zero is recorded and the operator is alerted; nothing changes
 * the invoice automatically.
 *
 * A subscription with no `bede_tax_*` record (one bought before tax at
 * checkout existed) is not judged: it keeps its own terms.
 */

import type { Env } from "../types";
import { newOperationId, record as recordBillingEvent } from "../audit/billing_events";
import { sendOperatorAlert } from "../alerts";
import { classifyTaxCalculation, type TaxAnswer } from "../tax";

/** What was charged, read from the session or the first invoice, beside what
 * checkout recorded before payment. */
export interface ChargedTax {
  readonly source: "first_invoice";
  /** The invoice compared; a second delivery for it raises nothing new. */
  readonly invoiceId: string;
  readonly customerId: string;
  readonly subscriptionId: string;
  /** Tax Stripe charged, in cents; null when Stripe did not say. */
  readonly chargedCents: number | null;
  /** The state on the address Stripe charged; null when absent. */
  readonly chargedState: string | null;
  /** bede_tax_cents as recorded at checkout; null when there is no record. */
  readonly recordedCents: string | null;
  /** bede_tax_destination ("US-XX") as recorded at checkout. */
  readonly recordedDestination: string | null;
}

export type ChargedTaxOutcome = "match" | "mismatch" | "not_recorded";

/** Pure: does what was charged match what was shown? */
export function compareChargedTax(c: ChargedTax): ChargedTaxOutcome {
  if (c.recordedCents === null || c.recordedDestination === null) return "not_recorded";
  const shown = Number(c.recordedCents);
  if (!Number.isInteger(shown) || c.chargedCents === null || c.chargedCents !== shown) return "mismatch";
  if (c.chargedState === null || `US-${c.chargedState.toUpperCase()}` !== c.recordedDestination) return "mismatch";
  return "match";
}

/** Compare, and on a mismatch hold, record and alert. Never throws into the
 * webhook: a failure is logged and the event stays processed. */
export async function checkChargedTax(env: Env, c: ChargedTax): Promise<ChargedTaxOutcome> {
  const outcome = compareChargedTax(c);
  if (outcome !== "mismatch") return outcome;
  const operationId = newOperationId();
  const nowIso = new Date().toISOString();
  try {
    // One flag and one alert per invoice, however often or in whatever
    // order its events arrive. The invoice id is kept in external_charge_id.
    if (c.invoiceId) {
      const seen = await env.DB
        .prepare("select 1 as n from customer_billing_flags where reason = 'tax_mismatch' and external_charge_id = ? limit 1")
        .bind(c.invoiceId)
        .first();
      if (seen) return outcome;
    }
    await env.DB
      .prepare(
        `insert into customer_billing_flags (id, payment_provider, external_customer_id, reason, external_charge_id, operation_id, created_at)
         values (?, 'stripe', ?, 'tax_mismatch', ?, ?, ?)`,
      )
      .bind(crypto.randomUUID(), c.customerId, c.invoiceId || null, operationId, nowIso)
      .run();
    await recordBillingEvent(env.DB, {
      action: "checkout_tax_mismatch",
      actorKind: "provider_webhook",
      subscriptionId: c.subscriptionId || null,
      outcome: "confirmed",
      providerDetail: `source=${c.source} shown_cents=${c.recordedCents} charged_cents=${c.chargedCents ?? "none"} shown=${c.recordedDestination} charged=US-${c.chargedState ?? "none"}`,
      operationId,
    });
    const licences = c.customerId
      ? await env.DB
          .prepare("select id from licenses where payment_provider = 'stripe' and external_customer_id = ? and hold_reason is null")
          .bind(c.customerId)
          .all<{ id: string }>()
      : { results: [] as { id: string }[] };
    let held = 0;
    for (const licence of licences.results ?? []) {
      await env.DB
        .prepare("update licenses set hold_reason = 'tax_mismatch', hold_since = ?, hold_operation_id = ? where id = ? and hold_reason is null")
        .bind(nowIso, operationId, licence.id)
        .run();
      held += 1;
      await recordBillingEvent(env.DB, {
        action: "license_hold_placed",
        actorKind: "provider_webhook",
        licenseId: licence.id,
        outcome: "confirmed",
        providerDetail: "tax_mismatch",
        operationId,
      });
    }
    await sendOperatorAlert(env, {
      subject: "Bede licence server: the tax charged differs from the tax shown",
      lines: [
        `The tax Stripe charged at a checkout differs from what the family was shown before paying. ${held} licence(s) held; they stay active until you decide.`,
        `Operation ${operationId}. Compare in the Stripe dashboard, review with GET /operator/licenses?hold=1, and release a hold with POST /operator/licenses/<id>/release-hold.`,
      ],
    });
  } catch (err) {
    console.error(`[license-server] tax mismatch ${operationId} could not be fully recorded (${err instanceof Error ? err.name : "error"})`);
  }
  return outcome;
}

/** A renewal invoice as the rules read it. */
export interface RenewalInvoice {
  readonly invoiceId: string;
  readonly subscriptionId: string;
  readonly subtotalCents: number;
  readonly automaticTaxStatus: string | null;
  readonly addressState: string | null;
  readonly addressCountry: string | null;
  /** state: the jurisdiction Stripe reports for the line, when it does. */
  readonly taxes: ReadonlyArray<{ readonly amount: number; readonly inclusive: boolean; readonly reason: string; readonly state?: string | null }>;
}

export type RenewalOutcome = { readonly ok: true; readonly status: string } | { readonly ok: false; readonly reason: string };

/** Pure: the same rules as the first sale. */
export function classifyRenewal(env: Pick<Env, "TAX_COLLECTION_REQUIRED_STATES" | "TAX_NO_OBLIGATION_STATES">, inv: RenewalInvoice): RenewalOutcome {
  if (inv.automaticTaxStatus !== "complete") return { ok: false, reason: `automatic_tax_${inv.automaticTaxStatus ?? "missing"}` };
  const state = (inv.addressState ?? "").toUpperCase();
  const answer: TaxAnswer = {
    taxExclusive: inv.taxes.filter((t) => !t.inclusive).reduce((n, t) => n + t.amount, 0),
    taxInclusive: inv.taxes.filter((t) => t.inclusive).reduce((n, t) => n + t.amount, 0),
    // Stripe's own state for a line wins; a line with none falls back to the
    // invoice's address. A reported state that differs blocks.
    breakdown: inv.taxes.map((t) => ({ inclusive: t.inclusive, reason: t.reason, state: (t.state ?? state) || null })),
    addressState: state || null,
  };
  const decision = classifyTaxCalculation(env, { state, country: inv.addressCountry ?? "" }, inv.subtotalCents, answer);
  return decision.status === "blocked" ? { ok: false, reason: decision.blockReason ?? "blocked" } : { ok: true, status: decision.status };
}

/** Classify, and when it does not pass, record and alert. Never changes the
 * invoice. Never throws into the webhook. */
export async function checkRenewalTax(env: Env, inv: RenewalInvoice): Promise<RenewalOutcome> {
  const outcome = classifyRenewal(env, inv);
  if (outcome.ok) return outcome;
  const operationId = newOperationId();
  try {
    await recordBillingEvent(env.DB, {
      action: "renewal_tax_flagged",
      actorKind: "provider_webhook",
      subscriptionId: inv.subscriptionId || null,
      outcome: "refused",
      providerDetail: `reason=${outcome.reason} state=${inv.addressState ?? "none"} reasons=${inv.taxes.map((t) => t.reason).join(",") || "none"}`,
      operationId,
    });
    await sendOperatorAlert(env, {
      subject: "Bede licence server: a renewal invoice's tax needs a look",
      lines: [
        "A renewal invoice was drafted whose tax does not pass the checkout rules. Nothing was changed automatically.",
        `Operation ${operationId}. Look at the draft invoice in the Stripe dashboard before it is finalized.`,
      ],
    });
  } catch (err) {
    console.error(`[license-server] renewal tax ${operationId} could not be recorded (${err instanceof Error ? err.name : "error"})`);
  }
  return outcome;
}
