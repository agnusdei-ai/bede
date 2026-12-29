import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import worker from "../src/index";
import { assumeOfferRestrictionsEnforcedForTests } from "../src/pricing";
import type { HouseholdIdentity } from "../src/household";
import type { Env } from "../src/types";
import { createTestD1 } from "./helpers/d1sqlite";
import { buyerCookie } from "./helpers/buyer";
import { SAMPLE_TAX_CODE, StripeFake } from "./helpers/stripe_fake";

const origin = "https://licensing.agnusdei.ai";
const email = "adult@example.invalid";
const verified = {
  household: "opaque-household", adultVerified: true, activated: true,
  activatedAt: new Date().toISOString(), canPurchase: true,
};
let stripe: StripeFake;
let nextIp = 1;

beforeEach(() => {
  // Exercise the identity boundary even if checkout's separate offer gate is
  // eventually lifted. No live provider, credentials, or network are used.
  assumeOfferRestrictionsEnforcedForTests(true);
  stripe = new StripeFake().install();
});
afterEach(() => assumeOfferRestrictionsEnforcedForTests(false));

function env(identity?: HouseholdIdentity): Env {
  return {
    DB: createTestD1(), BEDE_ENVIRONMENT: "production", PUBLIC_BASE_URL: origin,
    // Open, so the refusals below come from the household check itself.
    FAMILY_TRIALS: "enabled",
    HOUSEHOLDS: identity, STRIPE_SECRET_KEY: "rk_live_fixture",
    STRIPE_CHECKOUT_LOOKUP_KEYS: "bede_family_annual",
    STRIPE_PRODUCT_TAX_CODE: SAMPLE_TAX_CODE,
  } as Env;
}

function requests(cookie?: string) {
  const headers = new Headers({ "cf-connecting-ip": "203.0.113." + nextIp++, origin });
  if (cookie) headers.set("cookie", cookie);
  const trial = new Headers(headers);
  trial.set("content-type", "application/json");
  return [
    new Request(origin + "/v1/trial", {
      method: "POST", headers: trial,
      body: JSON.stringify({ email, household: "forged", adultVerified: true, activatedAt: verified.activatedAt }),
    }),
    new Request(origin + "/checkout/family-annual", {
      method: "POST", headers, body: new URLSearchParams({
        email, line1: "1 Test Street", city: "Test", state: "TX", postal_code: "78701",
        household: "forged", adultVerified: "true",
      }),
    }),
  ];
}

/** The trial asks the household identity. The standard checkout never does: it
 * needs a buyer session, so no household cookie or claim opens it. */
async function refused(e: Env, trialStatus: number, cookie?: string) {
  const [trial, checkout] = requests(cookie);
  expect((await worker.fetch(trial!, e)).status).toBe(trialStatus);
  const bought = await worker.fetch(checkout!, e);
  expect(bought.status).toBe(401);
  expect(await bought.json()).toEqual({ error: "sign_in_required" });
}

async function noSideEffects(e: Env) {
  for (const table of ["customers", "licenses", "membership_trials", "membership_orders", "license_deliveries"]) {
    expect(await e.DB.prepare("select count(*) as n from " + table).first(), table).toEqual({ n: 0 });
  }
  expect(stripe.calls).toEqual([]);
}

describe("production household authority before a trial or checkout", () => {
  it("refuses a cookie or claimed household if the provider is missing", async () => {
    const e = env();
    await refused(e, 403, "__Host-bede=forged");
    await noSideEffects(e);
  });

  it("does not ask the identity service to resolve a request without a session", async () => {
    const resolve = vi.fn(async () => verified);
    const e = env({ resolve });
    await refused(e, 403);
    expect(resolve).not.toHaveBeenCalled();
    await noSideEffects(e);
  });

  it.each([
    null, { ...verified, adultVerified: false }, { ...verified, household: "" },
    { ...verified, household: " whitespace " }, { ...verified, household: 42 },
    { ...verified, activated: "true" }, { ...verified, canPurchase: "true" },
    { ...verified, residenceToken: {} }, { ...verified, independentReview: "true" },
  ])("refuses an unverified or malformed identity (%j)", async identity => {
    const resolve = vi.fn(async () => identity as Awaited<ReturnType<HouseholdIdentity["resolve"]>>);
    const e = env({ resolve });
    await refused(e, 403, "__Host-bede=fixture");
    expect(resolve).toHaveBeenCalledTimes(1);
    expect(resolve).toHaveBeenCalledWith("fixture", email);
    await noSideEffects(e);
  });

  it("returns a generic 503 before writing or calling Stripe during an identity service outage", async () => {
    const e = env({ resolve: async () => { throw new Error("private identity error"); } });
    const result = await worker.fetch(requests("__Host-bede=fixture")[0]!, e);
    expect(result.status).toBe(503);
    expect(result.headers.get("x-content-type-options")).toBe("nosniff");
    expect(await result.json()).toEqual({ error: "identity_unavailable" });
    await noSideEffects(e);
  });

  it("does not confuse purchase authority with activation", async () => {
    const noActivation = env({ resolve: async () => ({ ...verified, activated: false }) });
    expect((await worker.fetch(requests("__Host-bede=fixture")[0]!, noActivation)).status).toBe(403);
    await noSideEffects(noActivation);
  });

  it("never lets a buyer's sign-in start a trial", async () => {
    const resolve = vi.fn(async () => null);
    const e = env({ resolve });
    const buyer = await buyerCookie(e, "parent@family.example");
    expect((await worker.fetch(requests(buyer)[0]!, e)).status).toBe(403);
    // Nor does its value work under the household cookie's name.
    expect((await worker.fetch(requests(buyer.replace("__Host-bede-buyer", "__Host-bede"))[0]!, e)).status).toBe(403);
    await noSideEffects(e);
  });
});

it("does not expose sandbox sessions, portal or host activation on production", async () => {
  const billingOwner = vi.fn(async () => ({ household: verified.household, adultVerified: true, role: "household_owner" as const }));
  const authorizedHost = vi.fn(async () => ({ household: verified.household, installId: "test-host", authorized: true }));
  const e = { ...env({ resolve: async () => verified, billingOwner, authorizedHost }), SANDBOX_SESSIONS: true };
  for (const [path, method] of [
    ["/membership/sign-in", "GET"], ["/membership/request-code", "POST"],
    ["/membership/sign-out", "POST"], ["/membership", "GET"],
    ["/membership/billing", "POST"], ["/membership/request-cancellation", "POST"],
    ["/v1/membership/activate", "POST"],
  ]) {
    const res = await worker.fetch(new Request(origin + path, {
      method, headers: { origin, cookie: "__Host-bede=fixture", authorization: "Bearer " + "a".repeat(64) },
    }), e);
    expect(res.status, path).toBe(404);
  }
  expect(billingOwner).not.toHaveBeenCalled();
  expect(authorizedHost).not.toHaveBeenCalled();
  await noSideEffects(e);
});
