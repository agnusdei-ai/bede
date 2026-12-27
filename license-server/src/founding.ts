/**
 * Capacity and replay protection for the founding offer in decisions 69-70.
 * This module is not connected to checkout. A caller must first verify the
 * household and eligibility, then verify provider evidence independently.
 * It does not create payments, issue licenses, determine refund eligibility,
 * or decide when membership starts.
 *
 * Before wiring this in, settle complimentary license eligibility, the
 * membership start date, early cancellation and rescheduling, tax credit,
 * checkout disclosures, the standard offer after the deadline, and retention
 * of the opaque reservation history. The December 22 decision resolves the
 * cutoff and permits the trial to continue after a deposit; older notes in
 * the runbook do not override it. A new hold is not an eligibility decision.
 */

import { foundingPlan } from "./pricing";

// Midnight at the start of January 15, 2027 in America/Chicago.
export const FOUNDING_DEADLINE_MS = Date.parse("2027-01-15T06:00:00.000Z");

const founding = foundingPlan();
const capacity = founding.offer_restrictions!.first_qualifying_families;
const depositSubtotal = founding.deposit!.amount_cents;

interface Reservation {
  operation: string;
  household: string;
  slot: number;
  state: "held" | "settled" | "released";
  held_at_ms: number;
  payment_id: string | null;
  settled_at_ms: number | null;
  release_kind: "terminal_unpaid" | "full_refund" | null;
  release_evidence: string | null;
  released_at_ms: number | null;
}

type HoldResult = "held" | "replayed" | "unavailable" | "review";
type RecordResult = "recorded" | "replayed" | "review";

function validId(value: string): boolean {
  return typeof value === "string" && value.length > 0 && value.trim() === value;
}

function validTime(value: number): boolean {
  return Number.isSafeInteger(value) && value >= 0;
}

async function reservation(db: D1Database, operation: string): Promise<Reservation | null> {
  return db.prepare("select * from founding_reservations where operation=?")
    .bind(operation).first<Reservation>();
}

/**
 * Take a temporary capacity hold before exposing a deposit checkout. Do not
 * count it as a founding place. The same operation cannot claim a new slot
 * after release, and the same household cannot hold two at once.
 *
 * `nowMs` comes from server time, never from a browser. The single SQL insert
 * chooses an available slot and writes it atomically, including the cap check.
 */
export async function holdFoundingSlot(
  db: D1Database, operation: string, household: string, nowMs: number,
): Promise<HoldResult> {
  if (!validId(operation) || !validId(household) || !validTime(nowMs)) return "review";
  if (nowMs >= FOUNDING_DEADLINE_MS) return "unavailable";
  const prior = await reservation(db, operation);
  if (prior) {
    if (prior.household !== household) return "review";
    return prior.state === "held" ? "replayed" : "unavailable";
  }
  const write = await db.prepare(
    `with recursive slots(slot) as (select 1 union all select slot+1 from slots where slot<?)
     insert or ignore into founding_reservations(operation,household,slot,state,held_at_ms)
     select ?,?,slots.slot,'held',? from slots
     where not exists (select 1 from founding_reservations r where r.slot=slots.slot and r.state in ('held','settled'))
     and not exists (select 1 from founding_reservations r where r.household=? and r.state in ('held','settled'))
     order by slots.slot limit 1`,
  ).bind(capacity, operation, household, nowMs, household).run();
  if (write.meta.changes === 1) return "held";
  const concurrent = await reservation(db, operation);
  if (concurrent && concurrent.household !== household) return "review";
  return concurrent?.state === "held" ? "replayed" : "unavailable";
}

/** Evidence from a future provider adapter, after it verifies the signed
 * payment and its binding to the expected checkout, order, and household.
 * Subtotal excludes tax. Unknown, late or inconsistent evidence needs review;
 * it never creates a place or frees the capacity hold. */
export interface SettledDepositEvidence {
  operation: string;
  household: string;
  paymentId: string;
  subtotalCents: number;
  currency: string;
  settledAtMs: number;
}

export async function recordSettledDeposit(
  db: D1Database, proof: SettledDepositEvidence,
): Promise<RecordResult> {
  if (!validId(proof.operation) || !validId(proof.household) || !validId(proof.paymentId) ||
      proof.subtotalCents !== depositSubtotal || proof.currency !== founding.currency ||
      !validTime(proof.settledAtMs) || proof.settledAtMs >= FOUNDING_DEADLINE_MS) return "review";
  const write = await db.prepare(
    `update or ignore founding_reservations
     set state='settled',payment_id=?,settled_at_ms=?
     where operation=? and household=? and state='held' and held_at_ms<=?`,
  ).bind(proof.paymentId, proof.settledAtMs, proof.operation, proof.household, proof.settledAtMs).run();
  if (write.meta.changes === 1) return "recorded";
  const prior = await reservation(db, proof.operation);
  return prior?.household === proof.household && prior.payment_id === proof.paymentId &&
    prior.settled_at_ms === proof.settledAtMs ? "replayed" : "review";
}

/** A future adapter must verify that the held checkout is terminal and unpaid,
 * including any delayed payment; expiry by itself is not sufficient. For
 * settled deposits the caller must verify a policy-approved, completed full
 * refund for that payment. This records evidence; it never requests a refund. */
export type ReleaseEvidence = {
  operation: string;
  household: string;
  evidenceId: string;
  verifiedAtMs: number;
} & (
  { kind: "terminal_unpaid" } |
  { kind: "full_refund"; paymentId: string }
);

export async function releaseFoundingSlot(
  db: D1Database, proof: ReleaseEvidence,
): Promise<RecordResult> {
  if (!validId(proof.operation) || !validId(proof.household) || !validId(proof.evidenceId) ||
      !validTime(proof.verifiedAtMs)) return "review";
  if (proof.kind !== "terminal_unpaid" && proof.kind !== "full_refund") return "review";
  if (proof.kind === "full_refund" && !validId(proof.paymentId)) return "review";

  const write = proof.kind === "terminal_unpaid"
    ? await db.prepare(
        `update or ignore founding_reservations
         set state='released',release_kind='terminal_unpaid',release_evidence=?,released_at_ms=?
         where operation=? and household=? and state='held' and held_at_ms<=?`,
      ).bind(proof.evidenceId, proof.verifiedAtMs, proof.operation, proof.household, proof.verifiedAtMs).run()
    : await db.prepare(
        `update or ignore founding_reservations
         set state='released',release_kind='full_refund',release_evidence=?,released_at_ms=?
         where operation=? and household=? and state='settled' and payment_id=? and settled_at_ms<=?`,
      ).bind(proof.evidenceId, proof.verifiedAtMs, proof.operation, proof.household,
        proof.paymentId, proof.verifiedAtMs).run();

  if (write.meta.changes === 1) return "recorded";
  const prior = await reservation(db, proof.operation);
  return prior?.household === proof.household && prior.state === "released" &&
    prior.release_kind === proof.kind && prior.release_evidence === proof.evidenceId &&
    prior.released_at_ms === proof.verifiedAtMs &&
    (proof.kind === "terminal_unpaid" || prior.payment_id === proof.paymentId) ? "replayed" : "review";
}

export async function foundingCapacity(db: D1Database): Promise<{ holds: number; places: number }> {
  const counts = await db.prepare(
    `select count(case when state='held' then 1 end) as holds,
            count(case when state='settled' then 1 end) as places
     from founding_reservations`,
  ).first<{ holds: number; places: number }>();
  if (!counts) throw new Error("Founding reservation count unavailable");
  return counts;
}
