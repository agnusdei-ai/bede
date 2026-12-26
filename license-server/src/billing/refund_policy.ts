/**
 * What a refund or a dispute does to a licence.
 *
 * **Owner decision pending: automatic revocation on a refund or a dispute is
 * OFF.** Each one places a HOLD instead: it is recorded on the billing ledger,
 * the licence is flagged for the operator (GET /operator/licenses?hold=1), the
 * operator is emailed, and a later renewal does not clear it. The licence
 * keeps working until a person decides.
 *
 * Turning automatic revocation on is this one line: change "hold" to
 * "revoke" for refund, dispute, or both. A revocation made that way is
 * administrative (`revoked_by` 'refund' or 'dispute'), so a later paid
 * renewal cannot undo it either. test/billing/holds.test.ts pins the current
 * value, so flipping it is a visible test change.
 */
export type HoldAction = "hold" | "revoke";

export const REFUND_AND_DISPUTE_POLICY: Readonly<Record<"refund" | "dispute", HoldAction>> = { refund: "hold", dispute: "hold" };
