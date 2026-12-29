import { beforeEach, describe, expect, it } from "vitest";
import {
  FOUNDING_DEADLINE_MS, foundingCapacity, holdFoundingSlot,
  recordSettledDeposit, releaseFoundingSlot,
} from "../src/founding";
import { DEPOSIT_PURCHASE_OPEN, foundingPlan, standardPlan, unenforcedRestrictions } from "../src/pricing";
import { createTestD1 } from "./helpers/d1sqlite";

const heldAt = FOUNDING_DEADLINE_MS - 10_000;
const settledAt = FOUNDING_DEADLINE_MS - 1;
let db: D1Database;

beforeEach(() => { db = createTestD1(); });

const hold = (operation = "op-1", household = "household-1", now = heldAt) =>
  holdFoundingSlot(db, operation, household, now);
const proof = (operation = "op-1", household = "household-1", paymentId = "payment-1") =>
  ({ operation, household, paymentId, subtotalCents: 99_900, currency: "usd", settledAtMs: settledAt });
const settle = (evidence = proof()) => recordSettledDeposit(db, evidence);

describe("founding capacity ledger", () => {
  it("leaves the purchase and offer restrictions in place", () => {
    expect(DEPOSIT_PURCHASE_OPEN).toBe(false);
    expect(unenforcedRestrictions(foundingPlan())).toContain("first_qualifying_families");
    expect(unenforcedRestrictions(foundingPlan())).toContain("founding_eligibility");
    // The standard plan is sold on its own (decision 74).
    expect(unenforcedRestrictions(standardPlan())).toEqual([]);
  });

  it("holds at most 100 distinct slots across concurrent requests", async () => {
    const results = await Promise.all(Array.from({ length: 101 }, (_, i) =>
      hold(`op-${i}`, `household-${i}`)));
    expect(results.filter(r => r === "held")).toHaveLength(100);
    expect(results.filter(r => r === "unavailable")).toHaveLength(1);
    expect(await foundingCapacity(db)).toEqual({ holds: 100, places: 0 });
    expect(await db.prepare("select count(distinct slot) as n from founding_reservations").first()).toEqual({ n: 100 });
  });

  it("does not reserve a place for an activated trial or a hold alone", async () => {
    await db.prepare("insert into membership_trials(household,license_id) values('household-1','trial-1')").run();
    expect(await foundingCapacity(db)).toEqual({ holds: 0, places: 0 });
    expect(await hold()).toBe("held");
    expect(await foundingCapacity(db)).toEqual({ holds: 1, places: 0 });
    expect(await settle()).toBe("recorded");
    expect(await foundingCapacity(db)).toEqual({ holds: 0, places: 1 });
    expect(await db.prepare("select license_id from membership_trials where household='household-1'").first())
      .toEqual({ license_id: "trial-1" });
    expect(await db.prepare("select count(*) as n from licenses").first()).toEqual({ n: 0 });
  });

  it("deduplicates concurrent operations and households", async () => {
    const same = await Promise.all([hold(), hold(), hold()]);
    expect(same.filter(r => r === "held")).toHaveLength(1);
    expect(same.filter(r => r === "replayed")).toHaveLength(2);
    expect(await hold("op-2", "household-1")).toBe("unavailable");
    expect(await hold("op-1", "household-2")).toBe("review");
    expect(await foundingCapacity(db)).toEqual({ holds: 1, places: 0 });
  });

  it("sets the cutoff at midnight Central, with no boundary grace", async () => {
    expect(new Date(FOUNDING_DEADLINE_MS).toISOString()).toBe("2027-01-15T06:00:00.000Z");
    expect(await hold("before", "first", FOUNDING_DEADLINE_MS - 1)).toBe("held");
    expect(await hold("at", "second", FOUNDING_DEADLINE_MS)).toBe("unavailable");
    expect(await hold("after", "third", FOUNDING_DEADLINE_MS + 1)).toBe("unavailable");
    expect(await hold("before", "first", FOUNDING_DEADLINE_MS)).toBe("unavailable");
    expect(await settle(proof("before", "first"))).toBe("recorded");
  });

  it("keeps an unresolved payment held, even after the deadline", async () => {
    expect(await hold()).toBe("held");
    expect(await settle({ ...proof(), settledAtMs: FOUNDING_DEADLINE_MS })).toBe("review");
    expect(await settle({ ...proof(), settledAtMs: FOUNDING_DEADLINE_MS + 1 })).toBe("review");
    expect(await hold("new", "household-1", FOUNDING_DEADLINE_MS + 1)).toBe("unavailable");
    expect(await foundingCapacity(db)).toEqual({ holds: 1, places: 0 });
  });

  it("rejects inconsistent, unbound, stale or missing settlement evidence", async () => {
    expect(await hold()).toBe("held");
    for (const evidence of [
      { ...proof(), operation: "missing" },
      { ...proof(), household: "foreign" },
      { ...proof(), paymentId: "" },
      { ...proof(), subtotalCents: 99_899 },
      { ...proof(), currency: "eur" },
      { ...proof(), settledAtMs: heldAt - 1 },
      { ...proof(), settledAtMs: NaN },
    ]) expect(await settle(evidence)).toBe("review");
    expect(await foundingCapacity(db)).toEqual({ holds: 1, places: 0 });
  });

  it("records one matching settlement and rejects replay across households", async () => {
    await hold();
    await hold("op-2", "household-2");
    expect((await Promise.all([settle(), settle(), settle()])).sort())
      .toEqual(["recorded", "replayed", "replayed"]);
    expect(await settle({ ...proof(), settledAtMs: settledAt - 1 })).toBe("review");
    expect(await settle(proof("op-2", "household-2", "payment-1"))).toBe("review");
    expect(await foundingCapacity(db)).toEqual({ holds: 1, places: 1 });
  });

  it("releases a hold only for explicit terminal unpaid evidence", async () => {
    await hold();
    const release = { operation: "op-1", household: "household-1", kind: "terminal_unpaid" as const,
      evidenceId: "terminal-1", verifiedAtMs: settledAt };
    expect(await releaseFoundingSlot(db, { ...release, verifiedAtMs: heldAt - 1 })).toBe("review");
    expect(await releaseFoundingSlot(db, { ...release, evidenceId: "" })).toBe("review");
    expect(await releaseFoundingSlot(db, { ...release, household: "foreign" })).toBe("review");
    expect(await foundingCapacity(db)).toEqual({ holds: 1, places: 0 });
    expect(await releaseFoundingSlot(db, release)).toBe("recorded");
    expect(await releaseFoundingSlot(db, release)).toBe("replayed");
    expect(await hold()).toBe("unavailable");
    expect(await settle()).toBe("review");
    expect(await hold("op-2", "household-2")).toBe("held");
    expect(await db.prepare("select slot from founding_reservations where operation='op-2'").first()).toEqual({ slot: 1 });
    expect(await releaseFoundingSlot(db, { ...release, operation: "op-2", household: "household-2" })).toBe("review");
  });

  it("releases a settled slot only for matching full-refund evidence", async () => {
    await hold();
    await settle();
    const release = { operation: "op-1", household: "household-1", kind: "full_refund" as const,
      paymentId: "payment-1", evidenceId: "refund-1", verifiedAtMs: settledAt };
    expect(await releaseFoundingSlot(db, { operation: release.operation, household: release.household,
      kind: "terminal_unpaid", evidenceId: "terminal-1", verifiedAtMs: release.verifiedAtMs })).toBe("review");
    expect(await releaseFoundingSlot(db, { ...release, paymentId: "wrong" })).toBe("review");
    expect(await releaseFoundingSlot(db, { ...release, verifiedAtMs: settledAt - 1 })).toBe("review");
    expect(await foundingCapacity(db)).toEqual({ holds: 0, places: 1 });
    expect(await releaseFoundingSlot(db, release)).toBe("recorded");
    expect(await releaseFoundingSlot(db, release)).toBe("replayed");
    expect(await settle()).toBe("replayed");
    expect(await hold("op-2", "household-2", FOUNDING_DEADLINE_MS)).toBe("unavailable");
    expect(await foundingCapacity(db)).toEqual({ holds: 0, places: 0 });
    expect(await hold("op-2", "household-2", settledAt)).toBe("held");
    expect(await settle(proof("op-2", "household-2", "payment-1"))).toBe("review");
  });

  it("allows only one of a competing terminal release or settlement to win", async () => {
    await hold();
    const results = await Promise.all([settle(), releaseFoundingSlot(db, {
      operation: "op-1", household: "household-1", kind: "terminal_unpaid", evidenceId: "terminal-1",
      verifiedAtMs: settledAt,
    })]);
    expect(results.sort()).toEqual(["recorded", "review"]);
    const c = await foundingCapacity(db);
    expect(c.holds).toBe(0);
    expect([0, 1]).toContain(c.places);
  });
});
