/**
 * Operator alerts: a short email to OPERATOR_ALERT_EMAIL when a paid purchase
 * needs a person (an hourly Stripe check that could not run, a subscription
 * that could not be synced, a refund or dispute hold, a subscription paid for
 * a revoked licence).
 *
 * **What an alert may carry: counts and opaque operation ids, nothing else.**
 * No customer email, name, licence key, amount or Stripe id. The operator
 * looks the operation up through the token-authenticated operator API, which
 * is where customer data belongs; an inbox is not.
 *
 * **It never throws into its caller.** An alert is about a problem in a
 * webhook or a cron run; an alert that could fail that run would make the
 * problem worse. Unset or malformed OPERATOR_ALERT_EMAIL is logged as a clear
 * error and reported as 'unconfigured' (and /v1/health fails once a price is
 * configured, so a selling deployment cannot run without one).
 *
 * It sends through createResendClient, so the recipient allowlist applies: a
 * staging Worker alerts only an allowlisted address.
 */

import type { Env } from "./types";
import { createResendClient } from "./email/resend";

export type AlertOutcome = "sent" | "unconfigured" | "failed";

export function alertAddress(env: Pick<Env, "OPERATOR_ALERT_EMAIL">): string | null {
  const value = (env.OPERATOR_ALERT_EMAIL ?? "").trim();
  return /^[^\s@,]+@[^\s@,]+$/.test(value) ? value : null;
}

function escapeHtml(text: string): string {
  return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

export async function sendOperatorAlert(
  env: Env,
  alert: { subject: string; lines: readonly string[] },
): Promise<AlertOutcome> {
  const to = alertAddress(env);
  if (to === null) {
    console.error(`[license-server] operator alert NOT sent: OPERATOR_ALERT_EMAIL is not set — ${alert.subject}`);
    return "unconfigured";
  }
  try {
    await createResendClient(env).send({
      to,
      subject: alert.subject,
      html: alert.lines.map((line) => `<p>${escapeHtml(line)}</p>`).join("\n"),
    });
    return "sent";
  } catch (err) {
    console.error(
      `[license-server] operator alert FAILED to send — ${alert.subject}: ${err instanceof Error ? err.name : "error"}`,
    );
    return "failed";
  }
}
