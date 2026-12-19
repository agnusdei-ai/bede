/**
 * Reconciliation: find every paid purchase that has not become a working,
 * delivered licence, retry it where that is safe, and tell the operator.
 *
 * Two passes, run from the scheduled handler (src/index.ts):
 *
 *   LOCAL, every tick (15 minutes). Fulfilment rows stuck short of `issued`
 *   for longer than FULFILMENT_WINDOW_MINUTES are retried through the same
 *   path the webhook uses (src/fulfil_issue.ts). An unmapped price is retried
 *   too, which is how a purchase made while the price was missing recovers
 *   once STRIPE_PRICE_ID_ANNUAL is set and deployed.
 *
 *   STRIPE, hourly (the tick in the first quarter of each hour). Asks Stripe
 *   for invoices paid in the last STRIPE_LOOKBACK_HOURS and checks each
 *   subscription has a licence. This catches the case the local pass cannot:
 *   a purchase that left no row at all (the webhook never arrived, or the
 *   database was down when it did). It needs Invoices read and Subscriptions
 *   read on the Stripe key; a 401 or 403 is recorded as 'unavailable' and
 *   alerted, never reported as a clean run.
 *
 * Never a second licence for one subscription: every issuance goes through
 * issueLicenseForEvent, and the partial unique index on
 * (payment_provider, external_subscription_id) holds even if the webhook
 * arrives in the middle of a retry.
 *
 * Alerts carry absolute counts (one stranded family alerts) and opaque
 * operation ids, never customer data. A row is named in an alert at most once
 * a day (alerted_at).
 */

import type { Env } from "./types";
import type { PaymentEvent } from "./adapters/base";
import { annualPriceId, configuredEntitlements } from "./config";
import { entitlementForPriceId, shortestConfiguredTermDays } from "./license/entitlements";
import { extendLicenseForRenewal, type Logger } from "./license/issue";
import { fulfilIssue } from "./fulfil_issue";
import {
  beginFulfilment,
  claimForRetry,
  classifyIssueError,
  markFailed,
  type FulfilmentRow,
} from "./fulfilment";
import { recordRenewal } from "./routes/webhooks";
import { sendOperatorAlert, type AlertOutcome } from "./alerts";
import { stripeClient } from "./billing/subscription";

export const FULFILMENT_WINDOW_MINUTES = 30;
export const STRIPE_LOOKBACK_HOURS = 48;
export const MAX_RETRY_ATTEMPTS = 20;
export const REALERT_HOURS = 24;
const MAX_INVOICE_PAGES = 3;

/** A paid invoice, as much of it as reconciliation reads. */
export interface PaidInvoice {
  readonly id: string;
  readonly subscriptionId: string | null;
  readonly billingReason: string | null;
  /** Unix seconds; null when Stripe did not say. */
  readonly paidAt: number | null;
  readonly customerId: string | null;
  readonly customerEmail: string | null;
  readonly priceId: string | null;
  /** ISO end of the latest line period. */
  readonly periodEnd: string | null;
}

export interface ReconcileDeps {
  listPaidInvoices(sinceUnix: number): Promise<PaidInvoice[]>;
  /** The subscription's status, or null when Stripe has no such subscription. */
  retrieveSubscriptionStatus(subscriptionId: string): Promise<string | null>;
}

export function stripeReconcileDeps(env: Pick<Env, "STRIPE_SECRET_KEY">): ReconcileDeps {
  return {
    async listPaidInvoices(sinceUnix) {
      const stripe = stripeClient(env);
      const out: PaidInvoice[] = [];
      let startingAfter: string | undefined;
      for (let page = 0; page < MAX_INVOICE_PAGES; page++) {
        const list = await stripe.invoices.list({
          status: "paid",
          created: { gte: sinceUnix },
          limit: 100,
          ...(startingAfter ? { starting_after: startingAfter } : {}),
        });
        for (const inv of list.data) {
          const sub =
            inv.parent?.type === "subscription_details" && inv.parent.subscription_details
              ? inv.parent.subscription_details.subscription
              : null;
          const ends = (inv.lines?.data ?? [])
            .map((line) => line.period?.end)
            .filter((end): end is number => typeof end === "number" && end > 0)
            .sort((a, b) => a - b);
          const price = (inv.lines?.data ?? [])
            .map((line) => line.pricing?.price_details?.price)
            .find((p): p is string => typeof p === "string" && p.length > 0);
          out.push({
            id: inv.id ?? "",
            subscriptionId: typeof sub === "string" ? sub : sub?.id ?? null,
            billingReason: inv.billing_reason ?? null,
            paidAt: inv.status_transitions?.paid_at ?? null,
            customerId: typeof inv.customer === "string" ? inv.customer : inv.customer?.id ?? null,
            customerEmail: inv.customer_email ?? null,
            priceId: price ?? null,
            periodEnd: ends.length > 0 ? new Date(ends[ends.length - 1]! * 1000).toISOString() : null,
          });
        }
        if (!list.has_more || list.data.length === 0) break;
        startingAfter = list.data[list.data.length - 1]!.id;
      }
      return out;
    },
    async retrieveSubscriptionStatus(subscriptionId) {
      try {
        const sub = await stripeClient(env).subscriptions.retrieve(subscriptionId);
        return sub.status;
      } catch (err) {
        if ((err as { statusCode?: number }).statusCode === 404) return null;
        throw err;
      }
    },
  };
}

function minutesBefore(iso: string, minutes: number): string {
  return new Date(Date.parse(iso) - minutes * 60_000).toISOString();
}

function quietLogger(): Logger {
  return {
    info: (message) => console.log(`[license-server] ${message}`),
    error: (message) => console.error(`[license-server] ${message}`),
  };
}

async function recordRun(
  db: D1Database,
  run: { ranAt: string; scope: "local" | "stripe"; outcome: string; detail?: string | null; checked: number; stranded: number; retried: number },
): Promise<void> {
  await db
    .prepare(
      `insert into reconciliation_runs (id, ran_at, scope, outcome, detail_code, checked, stranded, retried)
       values (?, ?, ?, ?, ?, ?, ?, ?)`,
    )
    .bind(crypto.randomUUID(), run.ranAt, run.scope, run.outcome, run.detail ?? null, run.checked, run.stranded, run.retried)
    .run();
}

function eventForRenewRow(row: FulfilmentRow): PaymentEvent {
  return {
    external_event_id: row.external_event_id ?? `reconcile:${row.operation_id}`,
    type: "subscription_renewed",
    customer_email: row.customer_email ?? "",
    external_customer_id: row.external_customer_id ?? "",
    external_subscription_id: row.external_subscription_id,
    tier: "core",
    seats: 6,
    provider: "stripe",
    price_id: row.price_id,
    term_end: row.term_end,
    external_invoice_id: row.external_invoice_id,
  };
}

async function retryRenew(env: Env, row: FulfilmentRow, logger: Logger): Promise<boolean> {
  const rows = configuredEntitlements(env);
  const event = eventForRenewRow(row);
  const renewed = await extendLicenseForRenewal({
    db: env.DB,
    event,
    logger,
    fallbackTermDays: entitlementForPriceId(rows, row.price_id)?.termDays ?? shortestConfiguredTermDays(rows),
  });
  await recordRenewal(env, event, renewed, row.operation_id, "system_cron");
  return renewed.updated;
}

/** Retry stuck rows and record the local run. */
export async function reconcileLocal(
  env: Env,
  nowIso: string,
  logger: Logger = quietLogger(),
): Promise<{ checked: number; retried: number; stuck: number }> {
  const staleBefore = minutesBefore(nowIso, FULFILMENT_WINDOW_MINUTES);
  const due = await env.DB
    .prepare(
      `select * from fulfilments
       where state in ('claimed', 'failed') and updated_at < ? and attempts < ?
       order by updated_at limit 25`,
    )
    .bind(staleBefore, MAX_RETRY_ATTEMPTS)
    .all<FulfilmentRow>();
  let retried = 0;
  for (const row of due.results ?? []) {
    if (!(await claimForRetry(env.DB, row.operation_id, staleBefore, nowIso))) continue;
    try {
      if (row.kind === "issue") {
        const outcome = await fulfilIssue(env, row.operation_id, logger);
        if (outcome.state === "issued") retried += 1;
      } else if (await retryRenew(env, row, logger)) {
        retried += 1;
      }
    } catch (err) {
      await markFailed(env.DB, row.operation_id, classifyIssueError(err), new Date().toISOString());
    }
  }
  const stuck = await env.DB
    .prepare(
      `select count(*) as n from fulfilments where state in ('claimed', 'failed') and created_at < ?`,
    )
    .bind(staleBefore)
    .first<{ n: number }>();
  const checked = (due.results ?? []).length;
  await recordRun(env.DB, { ranAt: nowIso, scope: "local", outcome: "ok", checked, stranded: stuck?.n ?? 0, retried });
  return { checked, retried, stuck: stuck?.n ?? 0 };
}

export type StripeRunOutcome = "ok" | "unavailable" | "not_configured" | "error";

/** Check Stripe's paid invoices against our licences and record the run. */
export async function reconcileStripe(
  env: Env,
  nowIso: string,
  deps: ReconcileDeps | null = null,
  logger: Logger = quietLogger(),
): Promise<{ outcome: StripeRunOutcome; checked: number; stranded: number; retried: number }> {
  if (annualPriceId(env).length === 0 || !env.STRIPE_SECRET_KEY) {
    await recordRun(env.DB, { ranAt: nowIso, scope: "stripe", outcome: "not_configured", checked: 0, stranded: 0, retried: 0 });
    return { outcome: "not_configured", checked: 0, stranded: 0, retried: 0 };
  }
  const provider = deps ?? stripeReconcileDeps(env);
  const windowEnd = Math.floor(Date.parse(minutesBefore(nowIso, FULFILMENT_WINDOW_MINUTES)) / 1000);
  const since = Math.floor(Date.parse(nowIso) / 1000) - STRIPE_LOOKBACK_HOURS * 3600;
  let checked = 0;
  let stranded = 0;
  let retried = 0;
  try {
    const invoices = await provider.listPaidInvoices(since);
    for (const inv of invoices) {
      if (!inv.subscriptionId || inv.paidAt === null || inv.paidAt > windowEnd) continue;
      checked += 1;
      const licence = await env.DB
        .prepare(
          "select id, valid_until from licenses where payment_provider = 'stripe' and external_subscription_id = ?",
        )
        .bind(inv.subscriptionId)
        .first<{ id: string; valid_until: string | null }>();

      if (inv.billingReason === "subscription_create") {
        if (licence) continue;
        const existing = await env.DB
          .prepare("select operation_id from fulfilments where payment_provider = 'stripe' and kind = 'issue' and external_subscription_id = ?")
          .bind(inv.subscriptionId)
          .first<{ operation_id: string }>();
        if (existing) continue; // the local pass owns it, and counts it
        const status = await provider.retrieveSubscriptionStatus(inv.subscriptionId);
        const begun = await beginFulfilment(env.DB, {
          kind: "issue",
          source: "reconciliation",
          provider: "stripe",
          externalSubscriptionId: inv.subscriptionId,
          externalInvoiceId: inv.id,
          externalCustomerId: inv.customerId,
          priceId: inv.priceId,
          customerEmail: inv.customerEmail,
          nowIso,
        });
        if (status === "active" || status === "trialing" || status === "past_due") {
          try {
            const outcome = await fulfilIssue(env, begun.operationId, logger);
            if (outcome.state === "issued") retried += 1;
            else stranded += 1;
          } catch (err) {
            await markFailed(env.DB, begun.operationId, classifyIssueError(err), new Date().toISOString());
            stranded += 1;
          }
        } else {
          // Paid once, but the subscription is no longer live: issue nothing,
          // and leave a failed row so the operator sees it.
          await markFailed(env.DB, begun.operationId, "subscription_not_live", nowIso);
          stranded += 1;
        }
        continue;
      }

      if (inv.billingReason === "subscription_cycle") {
        const begun = await beginFulfilment(env.DB, {
          kind: "renew",
          source: "reconciliation",
          provider: "stripe",
          externalSubscriptionId: inv.subscriptionId,
          externalInvoiceId: inv.id,
          externalCustomerId: inv.customerId,
          priceId: inv.priceId,
          termEnd: inv.periodEnd,
          customerEmail: inv.customerEmail,
          nowIso,
        });
        if (begun.state === "issued" || begun.state === "delivered") continue;
        if (!licence) {
          await markFailed(env.DB, begun.operationId, "unknown_subscription", nowIso);
          stranded += 1;
          continue;
        }
        if (inv.periodEnd && (licence.valid_until === null || licence.valid_until < inv.periodEnd)) {
          const row = await env.DB
            .prepare("select * from fulfilments where operation_id = ?")
            .bind(begun.operationId)
            .first<FulfilmentRow>();
          if (row && (await retryRenew(env, row, logger))) retried += 1;
        } else {
          // Already extended (the webhook did it before the row existed).
          await env.DB
            .prepare(
              "update fulfilments set state = 'issued', license_id = ?, issued_at = coalesce(issued_at, ?), updated_at = ? where operation_id = ? and state in ('claimed', 'failed')",
            )
            .bind(licence.id, nowIso, nowIso, begun.operationId)
            .run();
        }
      }
    }
  } catch (err) {
    const status = (err as { statusCode?: number }).statusCode;
    const outcome: StripeRunOutcome = status === 401 || status === 403 ? "unavailable" : "error";
    await recordRun(env.DB, {
      ranAt: nowIso,
      scope: "stripe",
      outcome,
      detail: outcome === "unavailable" ? "stripe_permission_denied" : "stripe_request_failed",
      checked,
      stranded,
      retried,
    });
    logger.error(`Stripe reconciliation ${outcome}: the check did not complete`);
    return { outcome, checked, stranded, retried };
  }
  await recordRun(env.DB, { ranAt: nowIso, scope: "stripe", outcome: "ok", checked, stranded, retried });
  return { outcome: "ok", checked, stranded, retried };
}

/**
 * Build and send the operator alert for this tick, if anything needs a
 * person. Absolute counts: a single stranded family alerts. Each row is named
 * at most once every REALERT_HOURS; a Stripe check that could not run is
 * alerted at most once a day too.
 */
export async function alertIfNeeded(
  env: Env,
  nowIso: string,
  stripeOutcome: StripeRunOutcome | null,
): Promise<AlertOutcome | "nothing_to_report"> {
  const staleBefore = minutesBefore(nowIso, FULFILMENT_WINDOW_MINUTES);
  const realertBefore = minutesBefore(nowIso, REALERT_HOURS * 60);
  const attention = await env.DB
    .prepare(
      `select f.operation_id, f.state, f.error_code,
              (select d.status from license_deliveries d where d.license_id = f.license_id) as delivery_status
       from fulfilments f
       where ((f.state in ('claimed', 'failed') and f.created_at < ?)
           or (f.state = 'issued' and f.kind = 'issue' and f.issued_at < ?))
         and (f.alerted_at is null or f.alerted_at < ?)
       order by f.created_at limit 200`,
    )
    .bind(staleBefore, staleBefore, realertBefore)
    .all<{ operation_id: string; state: string; error_code: string | null; delivery_status: string | null }>();
  const rows = attention.results ?? [];
  const money = rows.filter((row) => !(row.state === "issued" && row.delivery_status === "refused"));
  const refused = rows.length - money.length;

  let stripeUnavailable = false;
  if (stripeOutcome === "unavailable" || stripeOutcome === "error") {
    const earlier = await env.DB
      .prepare(
        `select count(*) as n from reconciliation_runs
         where scope = 'stripe' and outcome in ('unavailable', 'error') and ran_at >= ? and ran_at <= ?`,
      )
      .bind(realertBefore, nowIso)
      .first<{ n: number }>();
    // This run is already recorded, so 1 means it is the first in a day.
    stripeUnavailable = (earlier?.n ?? 0) <= 1;
  }
  if (money.length === 0 && !stripeUnavailable) return "nothing_to_report";

  const claimed = money.filter((row) => row.state === "claimed").length;
  const failedByCode = new Map<string, number>();
  for (const row of money.filter((r) => r.state === "failed")) {
    const code = row.error_code ?? "unexpected";
    failedByCode.set(code, (failedByCode.get(code) ?? 0) + 1);
  }
  const undelivered = money.filter((row) => row.state === "issued").length;
  const lines: string[] = [];
  lines.push(`${money.length} paid purchase(s) need attention.`);
  if (claimed > 0) lines.push(`${claimed} started but not finished after ${FULFILMENT_WINDOW_MINUTES} minutes.`);
  for (const [code, n] of [...failedByCode.entries()].sort()) lines.push(`${n} failed: ${code}.`);
  if (undelivered > 0) lines.push(`${undelivered} issued but the email has not gone out.`);
  if (refused > 0) lines.push(`${refused} not delivered because this deployment only writes to its allowlist.`);
  if (stripeUnavailable) {
    lines.push(
      "The hourly check against Stripe could not run (Stripe refused the request, or it failed). Payments that left no record here cannot be found until it runs again.",
    );
  }
  const ids = money.slice(0, 50).map((row) => row.operation_id);
  if (ids.length > 0) lines.push(`Operations: ${ids.join(", ")}.`);
  lines.push("Look them up with GET /operator/fulfilments?state=stuck.");

  const outcome = await sendOperatorAlert(env, {
    subject: `Bede licence server: ${money.length} paid purchase(s) need attention`,
    lines,
  });
  if (outcome === "sent") {
    for (const row of money) {
      await env.DB
        .prepare("update fulfilments set alerted_at = ? where operation_id = ?")
        .bind(nowIso, row.operation_id)
        .run();
    }
  }
  return outcome;
}

/** One scheduled tick: local pass always, Stripe pass when asked, then the
 * alert. Never throws into the scheduled handler. */
export async function reconcile(
  env: Env,
  nowIso: string,
  options: { includeStripe: boolean; deps?: ReconcileDeps | null },
): Promise<void> {
  try {
    await reconcileLocal(env, nowIso);
    let stripeOutcome: StripeRunOutcome | null = null;
    if (options.includeStripe) stripeOutcome = (await reconcileStripe(env, nowIso, options.deps ?? null)).outcome;
    await alertIfNeeded(env, nowIso, stripeOutcome);
  } catch (err) {
    console.error(`[license-server] reconciliation failed: ${err instanceof Error ? err.name : "error"}`);
  }
}
