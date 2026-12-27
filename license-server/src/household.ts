import type { Env } from "./types";

/** Private service binding. Resolve the authenticated session, verify ownership
 * of the requested email and return only opaque identifiers. Never derive the
 * household from the email, address, or a client-supplied identifier. */
export interface HouseholdIdentity {
  /** Billing authority is separate from trial eligibility and purchase rights. */
  billingOwner?(cookie: string): Promise<{
    household: string; adultVerified: boolean; role: "household_owner";
  } | null>;
  /** The identity service binds a device credential to an approved installation.
   * Browser cookies and user-supplied household or device IDs never suffice. */
  authorizedHost?(credential: string): Promise<{
    household: string; installId: string; authorized: boolean;
  } | null>;
  resolve(cookie: string, email: string): Promise<{
    household: string;
    adultVerified: boolean;
    activated: boolean;
    /** Immutable first successful activation, UTC ISO with milliseconds.
     * Supplied only by the verified identity service, never by the browser. */
    activatedAt?: string;
    canPurchase: boolean;
    residenceToken?: string;
    independentReview?: boolean;
  } | null>;
}

export async function householdFor(req: Request, env: Env, email: string) {
  const cookie = req.headers.get("cookie")?.match(/(?:^|;\s*)__Host-bede=([^;]+)/)?.[1];
  if (!cookie || !env.HOUSEHOLDS) return null;
  const identity = await env.HOUSEHOLDS.resolve(cookie, email);
  if (identity?.adultVerified !== true || typeof identity.household !== "string" ||
      !identity.household.trim() || identity.household !== identity.household.trim() ||
      typeof identity.activated !== "boolean" || typeof identity.canPurchase !== "boolean" ||
      (identity.residenceToken !== undefined && (typeof identity.residenceToken !== "string" ||
        !identity.residenceToken.trim() || identity.residenceToken !== identity.residenceToken.trim())) ||
      (identity.independentReview !== undefined && typeof identity.independentReview !== "boolean")) return null;
  return identity;
}
