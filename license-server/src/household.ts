import type { Env } from "./types";

/** Private service binding. Resolve the authenticated session, verify ownership
 * of the requested email and return only opaque identifiers. Never derive the
 * household from the email, address, or a client-supplied identifier. */
export interface HouseholdIdentity {
  resolve(cookie: string, email: string): Promise<{
    household: string;
    adultVerified: boolean;
    activated: boolean;
    canPurchase: boolean;
    residenceToken?: string;
    independentReview?: boolean;
  } | null>;
}

export async function householdFor(req: Request, env: Env, email: string) {
  const cookie = req.headers.get("cookie")?.match(/(?:^|;\s*)__Host-bede=([^;]+)/)?.[1];
  if (!cookie || !env.HOUSEHOLDS) return null;
  const identity = await env.HOUSEHOLDS.resolve(cookie, email);
  return identity?.adultVerified === true && identity.household?.trim() ? identity : null;
}
