import type { HouseholdIdentity } from "../../src/household";

export const householdFixture: HouseholdIdentity = {
  async resolve(session, email) {
    if (session !== "fixture") return null;
    return { household: "fixture-" + email, adultVerified: true, activated: true, activatedAt: new Date(Date.now()).toISOString(), canPurchase: true };
  },
};
