/**
 * Historical customer flags only. New Stripe notifications are handled by
 * billing/reversals.ts and must never create customer-wide refund flags.
 */
export type HoldAction = "hold" | "revoke";

export const REFUND_AND_DISPUTE_POLICY: Readonly<Record<"refund" | "dispute", HoldAction>> = { refund: "hold", dispute: "hold" };
