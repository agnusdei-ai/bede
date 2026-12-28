/**
 * POST /v1/account-flag: a family's Bede asks for its account to be reviewed
 * for deprovisioning (homeschool-api/core/account_hold.py).
 *
 * It changes no license. A person decides, through the operator API; the
 * family's own install has already closed access. The body is a license key,
 * an install id and one fixed reason code, so nothing a child said can arrive
 * here. The operator's email carries only the operation id, like every alert.
 *
 *   recorded (or already recorded)    200 {"status":"recorded"}
 *   no license with that key          404 {"error":"unknown_license"}
 *   operator could not be told        503: the install tries again tomorrow
 */

import type { Env } from "../types";
import type { SlidingWindowLimiter } from "../ratelimit";
import { RATE_LIMITS, clientIp, rateLimitedResponse } from "../ratelimit";
import { newOperationId, record } from "../audit/billing_events";
import { sendOperatorAlert } from "../alerts";
import { parseHeartbeatBody } from "./runtime";

const REASON = "safety_contacts_unavailable";

export async function handleAccountFlag(req: Request, env: Env, limiter: SlidingWindowLimiter): Promise<Response> {
  const ip = clientIp(req);
  if (!limiter.check(ip, RATE_LIMITS.activate)) return rateLimitedResponse(limiter, ip, RATE_LIMITS.activate);
  const reason = await req.clone().json().then((b) => (b as { reason?: unknown } | null)?.reason, () => null);
  const body = await parseHeartbeatBody(req);
  if (body === null || reason !== REASON) return Response.json({ error: "invalid_request" }, { status: 400 });

  const license = await env.DB.prepare("select id from licenses where license_key = ?")
    .bind(body.license_key).first<{ id: string }>();
  if (!license) return Response.json({ error: "unknown_license" }, { status: 404 });
  const already = await env.DB
    .prepare("select 1 as n from billing_events where action = 'account_flagged' and license_id = ? limit 1")
    .bind(license.id).first<{ n: number }>();
  if (already) return Response.json({ status: "recorded" });

  const operationId = newOperationId();
  const told = await sendOperatorAlert(env, {
    subject: "A Bede account needs a safety review",
    lines: [
      `Operation ${operationId}. A family's Bede closed its own access because it has no safe adult contact left at home, and asks for the account to be reviewed for deprovisioning.`,
      "Bede can be mistaken. Nothing has been revoked. Do not tell the household why: the reason could put a child at risk.",
    ],
  });
  if (told !== "sent") return Response.json({ error: "operator_not_told" }, { status: 503 });
  await record(env.DB, {
    action: "account_flagged", actorKind: "customer_license_key", licenseId: license.id,
    outcome: "pending", providerDetail: REASON, operationId,
  });
  return Response.json({ status: "recorded" });
}
