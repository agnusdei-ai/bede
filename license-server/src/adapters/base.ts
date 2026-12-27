/**
 * Payment adapter seam — mirrored from homeschool-api/services/adapters/base.py.
 *
 * base.py's idiom: one canonical vendor shape + one translating implementation
 * per provider, with translation living INSIDE the adapter so the rest of the
 * service never learns a vendor's vocabulary. Here the canonical shape is
 * Stripe-shaped on purpose (the canonical shape follows the Phase-1 provider,
 * exactly as base.py's follows Anthropic's): a Square adapter, if ever built,
 * TRANSLATES into this shape, and the issuance logic never changes.
 *
 * SECURITY — the reason verification lives in this interface (design §8's
 * highest-severity risk): a webhook handler that dispatched BEFORE verifying
 * the signature would be an unauthenticated "issue me a free license"
 * endpoint. The handler's contract is that it receives an ALREADY-VERIFIED
 * PaymentEvent and nothing else; `verifyAndParse` is the only door in.
 */

import type { Env } from "../types";
import type { ChargedTax, RenewalInvoice } from "../billing/tax_check";

/** The canonical event vocabulary. A webhook names WHICH subscription or
 * charge changed; what the licence becomes is read back from the provider
 * (src/sync.ts), so the order events arrive in does not matter. */
export type PaymentEventType =
  /** Something about a subscription changed: a checkout completed, an
   * invoice was paid or failed, the subscription was created, updated or
   * deleted. The licence is synced from the subscription's current state. */
  | "subscription_changed"
  /** A charge was refunded, in full or in part. The invoice determines scope. */
  | "charge_refunded"
  /** A dispute (chargeback) was opened on a charge. Places a hold. */
  | "charge_disputed"
  /** A renewal invoice was drafted; its tax is checked (src/billing/tax_check.ts). */
  | "renewal_invoice_drafted";

export type PaymentProvider = "stripe";

export interface PaymentEvent {
  /** The provider's own event id, claimed once (at-least-once delivery). */
  readonly external_event_id: string;
  readonly type: PaymentEventType;
  readonly provider: PaymentProvider;
  readonly external_customer_id: string;
  /** subscription_changed: the subscription to sync. Empty for a checkout
   * with no subscription (a one-off payment), which is not a Bede purchase. */
  readonly external_subscription_id: string;
  /** charge_refunded / charge_disputed: the charge concerned. */
  readonly external_charge_id?: string | null;
  /** charge_refunded: true when the whole charge was refunded. */
  readonly refund_id?: string;
  readonly refund_failed?: boolean;
  readonly refund_full?: boolean;
  /** charge_disputed: the dispute id. */
  readonly external_dispute_id?: string | null;
  /** subscription_changed from a completed checkout or a first invoice: the
   * tax charged beside the tax recorded before payment. */
  readonly tax_check?: ChargedTax | null;
  /** renewal_invoice_drafted: the renewal to check; null when the invoice is
   * not a Bede renewal (nothing to do). */
  readonly renewal?: RenewalInvoice | null;
}

/** Provider registration surface. One adapter per payment provider; exactly
 * one is configured at launch (Stripe — "one path, never a picker"). */
export interface PaymentAdapter {
  readonly provider: PaymentProvider;

  /**
   * Verify this request's authenticity FIRST and only then translate it.
   * Throws on a missing/invalid signature, an unexpected payload, or any
   * event this adapter cannot vouch for — callers must answer 400 and write
   * NOTHING on a throw.
   *
   * Returns null for a VERIFIED event this adapter deliberately ignores
   * (Stripe delivers many event types this worker never asked for) — callers
   * must acknowledge those with 200 and must not dispatch them. Keeping
   * "failed verification" (throw → 400) distinct from "verified, no decision"
   * (null → 200) stops Stripe from retrying events that never failed.
   */
  verifyAndParse(req: Request, env: Env): Promise<PaymentEvent | null>;
}
