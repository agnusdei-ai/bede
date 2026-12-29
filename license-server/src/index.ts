/**
 * Bede License Server — Cloudflare Worker entrypoint.
 *
 * The full launch surface (spec "Two paths share one server"):
 *
 *   Purchase path (no operator steps):
 *     GET  /                        families and co-ops: the trial (+ membership card when checkout is open)
 *     GET  /schools                 private and charter schools: inquiry only, no self-service license
 *     GET  /checkout/family-annual  the billing-address form
 *     POST /checkout/family-annual  tax at that address, then the total and a link to Stripe Checkout
 *     GET|POST /checkout/family-deposit  closed (503) until the deposit's mechanics are decided
 *     /account, /account/*          a member's own pages: sign in by emailed code, key, bills, cancel
 *     POST /v1/trial                self-serve, no-card trial key
 *     POST /v1/webhooks/stripe      verified events → sync the subscription
 *     POST /v1/billing/portal       Stripe Customer Portal, by licence key
 *     POST /v1/key/resend           email the key again, to the address on file
 *
 *   Runtime path (the family instance's daily heartbeat):
 *     POST /v1/activate             bind an install to a license (cap 2)
 *     POST /v1/validate             server-tracked status + valid_until
 *
 *   Operator surface (Bearer OPERATOR_TOKEN):
 *     GET  /operator/licenses
 *     GET  /operator/cancellations              requests and signed 30-day forms
 *     POST /operator/comp
 *     POST /operator/licenses/:id/revoke
 *     POST /operator/licenses/:id/resend
 *     POST /operator/licenses/:id/reinstate     lift an administrative revocation
 *     POST /operator/licenses/:id/release-hold  clear a refund or dispute hold
 *     POST /operator/subscriptions/:id/sync     set the licence from Stripe
 *     POST /operator/test-clock-checkout        staging only, test keys only
 *
 * Rate limiting: every public surface gets its own per-IP sliding-window
 * bucket (core/middleware.py's pattern) EXCEPT the Stripe webhook — its
 * gate is the signature check, and throttling it could drop Stripe's
 * legitimate retries (at-least-once delivery is the idempotency
 * machinery's whole reason to exist). Unknown paths answer 404 so the
 * surface stays exactly as wide as what is built; a known path hit with
 * the wrong method answers 405.
 */

import type { Env } from "./types";
import { globalLimiter } from "./ratelimit";
import { handleStripeWebhook } from "./routes/webhooks";
import {
  cancelEntryPage,
  handleCancelConfirmPage,
  handleCancelEmailLinkPage,
  handleCancelRequestPage,
  handleCancelViewPage,
} from "./routes/cancel_pages";
import {
  handleCancelConfirm,
  handleCancelEmailLink,
  handleCancelRequest,
  handleCancelState,
} from "./routes/cancel";
import { cancelLinkPage, handleContractCancelPage } from "./routes/contract_cancel";
import { finishContractCancellations } from "./billing/contract_cancellation";
import { finishSelfService } from "./billing/self_service";
import { purgeBuyerSignIns } from "./identity/buyer";
import { sendNotices } from "./notices";
import { ACCOUNT_PATHS, handleAccount } from "./routes/account";
import { handleStorefront, handleSchools, handleFamilyAnnualCheckout, handleFamilyDepositCheckout, pageHeaders as cancelPageHeaders } from "./routes/storefront";
import { handleMembership } from "./routes/membership";
import { handleBillingPortal, handleKeyResend } from "./routes/billing";
import { handleTrial } from "./routes/trial";
import { handleActivate, handleValidate } from "./routes/runtime";
import { handleOperator } from "./routes/operator";
import { sendDueTrialReminders } from "./reminders";
import { retryUndelivered } from "./delivery";
import { reconcile } from "./reconcile";
import { handleHealth } from "./routes/health";
import { serve } from "./http_guards";
import { purgeStagingData } from "./staging_purge";

/** The once-a-day cron in wrangler.jsonc (trial-ending reminders). */
const DAILY_CRON = "0 14 * * *";

function methodNotAllowed(allow: string): Response {
  return Response.json({ error: "method_not_allowed" }, {
    status: 405,
    headers: { Allow: allow },
  });
}

export default {
  /**
   * The daily trial-ending reminder (wrangler.jsonc's cron trigger).
   *
   * Cessation is NOT here and needs nothing: a trial's expiry is SIGNED
   * into the key, and the family instance enforces it offline via
   * `core/licensing.py` + `main.py`'s daily re-evaluation + `LicenseGate`. This
   * job only tells a family it is coming, so a failure here costs a courtesy
   * and never changes who has access. See src/reminders.ts.
   */
  async scheduled(event: ScheduledController, env: Env): Promise<void> {
    const nowIso = new Date().toISOString();
    // Both crons fire together at 14:00 UTC. The daily one sends reminders
    // only; everything else belongs to the 15-minute one, so the delivery
    // retry, the reconciliation and its operator alert never run twice at
    // once. (A trigger with no cron name, such as a manual test run, does
    // everything.)
    const daily = event.cron === DAILY_CRON;
    if (!daily) {
      // Every tick re-tries license emails that did not go out
      // (src/delivery.ts), so a provider outage is recovered in minutes.
      const retried = await retryUndelivered(env, nowIso);
      console.log(
        `license deliveries ${nowIso}: considered=${retried.considered} sent=${retried.sent} failed=${retried.failed}`,
      );
      try {
        await finishContractCancellations(env);
      } catch (err) {
        console.error(`[license-server] 30-day cancellations not checked: ${err instanceof Error ? err.name : "error"}`);
      }
      for (const [what, job] of [["self-service steps", () => finishSelfService(env)],
        ["member notices", () => sendNotices(env)], ["sign-in cleanup", () => purgeBuyerSignIns(env.DB)]] as const) {
        try {
          await job();
        } catch (err) {
          console.error(`[license-server] ${what} not finished: ${err instanceof Error ? err.name : "error"}`);
        }
      }
      // The tick in the first quarter of each hour syncs every Bede
      // subscription from Stripe (src/reconcile.ts). It never throws into
      // this handler.
      const minute = new Date(event.scheduledTime ?? Date.now()).getUTCMinutes();
      await reconcile(env, nowIso, { includeStripe: minute < 15 });
    }
    // The trial-ending reminders stay on their once-a-day cadence.
    if (event.cron === undefined || daily) {
      const today = nowIso.slice(0, 10);
      const run = await sendDueTrialReminders(env, today);
      console.log(
        `trial reminders ${today}: considered=${run.considered} sent=${run.sent} failed=${run.failed}`,
      );
      // Staging only (BEDE_ENVIRONMENT=staging): its data is disposable.
      // Production never runs this (src/staging_purge.ts).
      const purged = await purgeStagingData(env, nowIso);
      if (purged.ran) {
        console.log(`staging purge ${today}: customers=${purged.customers} licenses=${purged.licenses}`);
      }
    }
  },

  async fetch(request: Request, env: Env, ctx?: ExecutionContext): Promise<Response> {
    // Guards and headers wrap every route (src/http_guards.ts).
    return serve(request, env, (req, e) => route(req, e, ctx));
  },
} satisfies ExportedHandler<Env>;

async function route(request: Request, env: Env, ctx?: ExecutionContext): Promise<Response> {
  {
    const url = new URL(request.url);
    const path = url.pathname;
    const method = request.method;

    switch (path) {
      case "/membership":
      case "/membership/billing":
      case "/membership/request-cancellation":
      case "/v1/membership/activate":
        return handleMembership(request, env, globalLimiter);
      case "/":
        if (method === "GET" || method === "HEAD") return handleStorefront(request, env);
        return methodNotAllowed("GET, HEAD");
      case "/schools":
      case "/schools/":
        if (method === "GET" || method === "HEAD") return handleSchools();
        return methodNotAllowed("GET, HEAD");
      case "/checkout/family-annual":
        if (method === "GET" || method === "POST") return handleFamilyAnnualCheckout(request, env, globalLimiter);
        return methodNotAllowed("GET, POST");
      case "/checkout/family-deposit":
        if (method === "GET" || method === "POST") return handleFamilyDepositCheckout(request, env);
        return methodNotAllowed("GET, POST");
      case "/v1/health":
        if (method === "GET") return handleHealth(env);
        return methodNotAllowed("GET");
      case "/v1/trial":
        if (method === "POST") return handleTrial(request, env, globalLimiter);
        return methodNotAllowed("POST");
      case "/v1/activate":
        if (method === "POST") return handleActivate(request, env, globalLimiter);
        return methodNotAllowed("POST");
      case "/v1/validate":
        if (method === "POST") return handleValidate(request, env, globalLimiter);
        return methodNotAllowed("POST");
      // A family's own billing routes (src/routes/billing.ts). POST: the
      // licence key or address travels in the body, never in a URL.
      case "/v1/billing/portal":
        if (method === "POST") return handleBillingPortal(request, env, globalLimiter);
        return methodNotAllowed("POST");
      case "/v1/key/resend":
        if (method === "POST") return handleKeyResend(request, env, globalLimiter, ctx);
        return methodNotAllowed("POST");
      // The cancellation SCREENS. Pages are GET and credentials travel by
      // POST: a licence key or one-time token in a query string is written
      // into every access log and Referer header between here and the
      // customer. See src/routes/cancel_pages.ts.
      case "/cancel":
        if (method === "GET" || method === "HEAD") {
          return new Response(cancelEntryPage(), { status: 200, headers: cancelPageHeaders() });
        }
        return methodNotAllowed("GET, HEAD");
      // Where the emailed link lands. Its code is in the fragment, which is
      // never sent here, and opening it changes nothing.
      case "/cancel/link":
        if (method === "GET") return cancelLinkPage();
        return methodNotAllowed("GET");
      case "/cancel/contract":
        if (method === "POST") return handleContractCancelPage(request, env, globalLimiter);
        return methodNotAllowed("POST");
      case "/cancel/view":
        if (method === "POST") return handleCancelViewPage(request, env, globalLimiter);
        return methodNotAllowed("POST");
      case "/cancel/confirm":
        if (method === "POST") return handleCancelConfirmPage(request, env, globalLimiter);
        return methodNotAllowed("POST");
      case "/cancel/request":
        if (method === "POST") return handleCancelRequestPage(request, env, globalLimiter);
        return methodNotAllowed("POST");
      case "/cancel/email-link":
        if (method === "POST") return handleCancelEmailLinkPage(request, env, globalLimiter, { ctx });
        return methodNotAllowed("POST");
      // The three cancellation tiers. Each is more available than the last
      // and less able to confirm an outcome — see src/routes/cancel.ts. None
      // requires an agent conversation, a reason, or any entitlement.
      case "/v1/cancel/email-link":
        if (method === "POST") return handleCancelEmailLink(request, env, globalLimiter, { ctx });
        return methodNotAllowed("POST");
      case "/v1/cancel/state":
        // POST although it only reads: the credential is in the body, and a
        // licence key or one-time token in a query string is a credential
        // written into every access log between here and the customer.
        if (method === "POST") return handleCancelState(request, env, globalLimiter);
        return methodNotAllowed("POST");
      case "/v1/cancel/confirm":
        if (method === "POST") return handleCancelConfirm(request, env, globalLimiter);
        return methodNotAllowed("POST");
      case "/v1/cancel/request":
        if (method === "POST") return handleCancelRequest(request, env, globalLimiter);
        return methodNotAllowed("POST");
      case "/v1/webhooks/stripe":
        if (method === "POST") return handleStripeWebhook(request, env);
        return methodNotAllowed("POST");
      default:
        // A member's own pages (src/routes/account.ts).
        if (path in ACCOUNT_PATHS) return handleAccount(request, env, globalLimiter);
        if (path === "/operator" || path.startsWith("/operator/")) {
          return handleOperator(request, env, globalLimiter);
        }
        return Response.json({ error: "not found" }, { status: 404 });
    }
  }
}
