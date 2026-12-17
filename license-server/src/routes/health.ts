/**
 * GET /v1/health — "is this deployment fully set up?", for the person who just
 * deployed it. Reports only whether each piece is present and usable, never a
 * value: no key, token or address is ever returned. 200 when every check
 * passes, 503 otherwise, so a deploy script or an uptime monitor can use the
 * status code alone.
 */

import type { Env } from "../types";
import { importPrivateKeyPem } from "../license/sign";

export interface HealthReport {
  ok: boolean;
  checks: {
    database: boolean;
    delivery_ledger: boolean;
    signing_key: boolean;
    email_key: boolean;
    email_sender: boolean;
  };
}

export async function handleHealth(env: Env): Promise<Response> {
  const checks: HealthReport["checks"] = {
    database: false,
    delivery_ledger: false,
    signing_key: false,
    email_key: false,
    email_sender: false,
  };

  try {
    const row = await env.DB.prepare("select count(*) as n from licenses").first<{ n: number }>();
    checks.database = row !== null;
  } catch {
    checks.database = false;
  }
  try {
    // The newest migration: a deploy that skipped it would lose every
    // delivery record silently, so it is checked by name.
    const row = await env.DB
      .prepare("select count(*) as n from license_deliveries")
      .first<{ n: number }>();
    checks.delivery_ledger = row !== null;
  } catch {
    checks.delivery_ledger = false;
  }
  try {
    checks.signing_key =
      typeof env.ED25519_PRIVATE_KEY === "string" &&
      env.ED25519_PRIVATE_KEY.length > 0 &&
      (await importPrivateKeyPem(env.ED25519_PRIVATE_KEY)) !== null;
  } catch {
    checks.signing_key = false;
  }
  checks.email_key = typeof env.RESEND_API_KEY === "string" && env.RESEND_API_KEY.length > 0;
  checks.email_sender = typeof env.RESEND_FROM_ADDRESS === "string" && /@/.test(env.RESEND_FROM_ADDRESS);

  const ok = Object.values(checks).every(Boolean);
  const body: HealthReport = { ok, checks };
  return Response.json(body, { status: ok ? 200 : 503, headers: { "cache-control": "no-store" } });
}
