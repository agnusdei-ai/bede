/**
 * Reconciliation: find every paid purchase that has not become a working,
 * delivered licence, retry it where that is safe, and tell the operator.
 *
 * Two passes, run from the scheduled handler (src/index.ts):
 *
 *   LOCAL, every tick (15 minutes). Fulfilment rows stuck short of `issued`
 *   for longer than FULFILMENT_WINDOW_MINUTES are retried through the same
 *   path the webhook uses (src/fulfil_issue.ts). An unmapped price is retried
 *   too (with no cap on attempts), which is how a purchase made while the price was missing recovers
 *   once STRIPE_PRICE_ID_ANNUAL is set and deployed.
 *
 *   STRIPE, hourly (the tick in the first quarter of each hour). Asks Stripe
 *   for invoices paid since STRIPE_LOOKBACK_HOURS before the last completed
 *   run, so an outage cannot skip a payment (listed by creation
 *   over STRIPE_CREATED_LOOKBACK_DAYS, since a renewal can be paid weeks after
 *   it was created) on a configured Bede price, and checks each
 *   subscription has a licence. This catches the case the local pass cannot:
 *   a purchase that left no row at all (the webhook never arrived, or the
 *   database was down when it did). It needs Invoices read and Subscriptions
 *   read on the Stripe key; a 401 or 403 is recorded as 'unavailable', and a
 *   list longer than one run reads as 'partial'. Both are alerted, never
 *   reported as a clean run.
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
  markTombstonePaid,
  TERMINAL_ERROR_CODES,
  type FulfilmentRow,
} from "./fulfilment";
import { recordRenewal } from "./routes/webhooks";
import { sendOperatorAlert, type AlertOutcome } from "./alerts";
import { stripeClient } from "./billing/subscription";
import { record as recordBillingEvent } from "./audit/billing_events";

export const FULFILMENT_WINDOW_MINUTES = 30;
/** Paid within this many hours. Filtered on the invoice's PAID time. */
export const STRIPE_LOOKBACK_HOURS = 48;
/** How far back to list invoices by CREATION time. Stripe lists by creation,
 * and a renewal invoice can sit in dunning for weeks before it is paid (the
 * dunning-recovery case, where the licence was revoked and the reactivating
 * webhook is the one that got lost), so the creation window must cover the
 * retry schedule, not just the paid window. */
export const STRIPE_CREATED_LOOKBACK_DAYS = 35;
/** Retries per row. An `unmapped_price` row is not capped: it cannot succeed
 * until the price is configured, and once it is, the purchase must still be
 * issued however long that took. Each retry is a database read, no Stripe
 * call. */
export const MAX_RETRY_ATTEMPTS = 20;
export const REALERT_HOURS = 24;
const MAX_INVOICE_PAGES = 10;

export { TERMINAL_ERROR_CODES };
const TERMINAL_SQL = TERMINAL_ERROR_CODES.map((code) => `'${code}'`).join(", ");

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

export interface PaidInvoicePage {
  readonly invoices: PaidInvoice[];
  /** Stripe had more invoices than were read. The run is then 'partial',
   * never 'ok': a check that did not finish is not an all-clear. */
  readonly truncated: boolean;
}

export interface ReconcileDeps {
  /** Paid invoices CREATED at or after `createdSinceUnix`. */
  listPaidInvoices(createdSinceUnix: number): Promise<PaidInvoicePage>;
  /** The subscription's status, or null when Stripe has no such subscription. */
  retrieveSubscriptionStatus(subscriptionId: string): Promise<string | null>;
  /** The subscription customer's email, for an issue row stored without one
   * (a Bede checkout whose price did not map at the time). Null when Stripe
   * has none. Optional: without it such a row cannot be issued and is
   * recorded as `subscription_check_unavailable`. */
  retrieveCustomerEmail?(subscriptionId: string): Promise<string | null>;
}

/** Stripe statuses a licence may be issued for. Anything else (canceled,
 * unpaid, incomplete_expired, paused, or no such subscription) is not live. */
export const LIVE_SUBSCRIPTION_STATUSES = ["active", "trialing", "past_due"] as const;
export function isLiveStatus(status: string | null): boolean {
  return status !== null && (LIVE_SUBSCRIPTION_STATUSES as readonly string[]).includes(status);
}

export function stripeReconcileDeps(env: Pick<Env, "STRIPE_SECRET_KEY">): ReconcileDeps {
  return {
    async listPaidInvoices(createdSinceUnix) {
      const stripe = stripeClient(env);
      const out: PaidInvoice[] = [];
      let startingAfter: string | undefined;
      let truncated = false;
      for (let page = 0; page < MAX_INVOICE_PAGES; page++) {
        const list = await stripe.invoices.list({
          status: "paid",
          created: { gte: createdSinceUnix },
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
        if (page === MAX_INVOICE_PAGES - 1) {
          truncated = true;
          break;
        }
        startingAfter = list.data[list.data.length - 1]!.id;
      }
      return { invoices: out, truncated };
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
    async retrieveCustomerEmail(subscriptionId) {
      const sub = await stripeClient(env).subscriptions.retrieve(subscriptionId, { expand: ["customer"] });
      const customer = sub.customer;
      if (typeof customer === "string" || customer === null) return null;
      if ("deleted" in customer && customer.deleted) return null;
      return (customer as { email?: string | null }).email ?? null;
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
  run: { ranAt: string; scope: "local" | "stripe" | typeof STRIPE_ALERT_SCOPE; outcome: string; detail?: string | null; checked: number; stranded: number; retried: number },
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
    operationId: row.operation_id,
  });
  await recordRenewal(env, event, renewed, row.operation_id, "system_cron");
  return renewed.updated;
}

/**
 * Before an issue row is retried, confirm with Stripe that its subscription is
 * still live, and fill in a missing email. Returns 'go' to issue, otherwise
 * the row has been marked and nothing is issued:
 *   - 'not_live': the subscription ended (cancelled, refunded and cancelled,
 *     or gone). Terminal, recorded in the billing ledger.
 *   - 'unavailable': the check could not run (no Stripe key, a provider
 *     error, no way to read the address). Retried next tick, never issued.
 * A row whose price still does not map skips the check: fulfilIssue will
 * mark it unmapped without a Stripe call.
 */
async function confirmIssueRetry(
  env: Env,
  row: FulfilmentRow,
  deps: ReconcileDeps | null,
): Promise<"go" | "not_live" | "unavailable"> {
  if (entitlementForPriceId(configuredEntitlements(env), row.price_id) === null) return "go";
  const nowIso = () => new Date().toISOString();
  if (deps === null) {
    await markFailed(env.DB, row.operation_id, "subscription_check_unavailable", nowIso());
    return "unavailable";
  }
  let status: string | null;
  try {
    status = await deps.retrieveSubscriptionStatus(row.external_subscription_id);
  } catch {
    await markFailed(env.DB, row.operation_id, "subscription_check_unavailable", nowIso());
    return "unavailable";
  }
  if (!isLiveStatus(status)) {
    await markFailed(env.DB, row.operation_id, "subscription_not_live", nowIso());
    await recordBillingEvent(env.DB, {
      action: "license_issued",
      actorKind: "system_cron",
      subscriptionId: row.external_subscription_id,
      outcome: "refused",
      providerDetail: "subscription no longer live; not issued",
      operationId: row.operation_id,
    });
    return "not_live";
  }
  if (!row.customer_email) {
    let email: string | null = null;
    try {
      email = deps.retrieveCustomerEmail ? await deps.retrieveCustomerEmail(row.external_subscription_id) : null;
    } catch {
      email = null;
    }
    if (!email) {
      await markFailed(env.DB, row.operation_id, "subscription_check_unavailable", nowIso());
      return "unavailable";
    }
    await env.DB
      .prepare("update fulfilments set customer_email = ? where operation_id = ?")
      .bind(email, row.operation_id)
      .run();
  }
  return "go";
}

/** The default Stripe dependency for the local pass: none without a key. */
function defaultDeps(env: Env): ReconcileDeps | null {
  return env.STRIPE_SECRET_KEY ? stripeReconcileDeps(env) : null;
}

/** Retry stuck rows and record the local run. An issue row is retried only
 * after Stripe confirms its subscription is still live (confirmIssueRetry). */
export async function reconcileLocal(
  env: Env,
  nowIso: string,
  logger: Logger = quietLogger(),
  deps: ReconcileDeps | null | undefined = undefined,
): Promise<{ checked: number; retried: number; stuck: number; unavailable: number }> {
  const provider = deps === undefined ? defaultDeps(env) : deps;
  const staleBefore = minutesBefore(nowIso, FULFILMENT_WINDOW_MINUTES);
  const due = await env.DB
    .prepare(
      `select * from fulfilments
       where state in ('claimed', 'failed') and updated_at < ?
         and coalesce(error_code, '') not in (${TERMINAL_SQL})
         and (attempts < ? or error_code = 'unmapped_price')
       order by updated_at limit 25`,
    )
    .bind(staleBefore, MAX_RETRY_ATTEMPTS)
    .all<FulfilmentRow>();
  let retried = 0;
  let unavailable = 0;
  for (const row of due.results ?? []) {
    if (!(await claimForRetry(env.DB, row.operation_id, staleBefore, nowIso))) continue;
    try {
      if (row.kind === "issue") {
        const check = await confirmIssueRetry(env, row, provider);
        if (check === "unavailable") unavailable += 1;
        if (check !== "go") continue;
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
      `select count(*) as n from fulfilments where state in ('claimed', 'failed') and created_at < ?
         and coalesce(error_code, '') != 'ended_before_checkout'`,
    )
    .bind(staleBefore)
    .first<{ n: number }>();
  const checked = (due.results ?? []).length;
  await recordRun(env.DB, {
    ranAt: nowIso,
    scope: "local",
    outcome: unavailable > 0 ? "unavailable" : "ok",
    detail: unavailable > 0 ? "subscription_check_unavailable" : null,
    checked,
    stranded: stuck?.n ?? 0,
    retried,
  });
  return { checked, retried, stuck: stuck?.n ?? 0, unavailable };
}

export type StripeRunOutcome = "ok" | "partial" | "unavailable" | "not_configured" | "error";

/**
 * Where the paid window starts. Measured from the last run that COMPLETED
 * ('ok'), not from now: after an outage longer than STRIPE_LOOKBACK_HOURS, a
 * window anchored on now would skip every invoice paid during the outage and
 * then record a clean run over a purchase it never looked at. With no
 * completed run yet, the whole creation window is read. Never earlier than
 * the creation window, since Stripe is only asked for invoices created inside
 * it (an outage longer than that keeps alerting daily, so it is not silent).
 */
async function paidWindowStart(db: D1Database, nowUnix: number, createdSince: number): Promise<number> {
  const lastOk = await db
    .prepare("select max(ran_at) as ran_at from reconciliation_runs where scope = 'stripe' and outcome = 'ok'")
    .first<{ ran_at: string | null }>();
  const recent = nowUnix - STRIPE_LOOKBACK_HOURS * 3600;
  if (!lastOk?.ran_at) return createdSince;
  const fromLastOk = Math.floor(Date.parse(lastOk.ran_at) / 1000) - STRIPE_LOOKBACK_HOURS * 3600;
  return Math.max(createdSince, Math.min(recent, fromLastOk));
}

/** reconciliation_runs scope marking that the "Stripe check could not run"
 * alert was actually SENT (not just due). */
const STRIPE_ALERT_SCOPE = "stripe_alert";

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
  const nowUnix = Math.floor(Date.parse(nowIso) / 1000);
  const createdSince = nowUnix - STRIPE_CREATED_LOOKBACK_DAYS * 86_400;
  const paidSince = await paidWindowStart(env.DB, nowUnix, createdSince);
  const prices = configuredEntitlements(env);
  let checked = 0;
  let stranded = 0;
  let retried = 0;
  let truncated = false;
  try {
    const page = await provider.listPaidInvoices(createdSince);
    truncated = page.truncated;
    for (const inv of page.invoices) {
      if (!inv.subscriptionId || inv.paidAt === null || inv.paidAt > windowEnd || inv.paidAt < paidSince) continue;
      // Not one of ours: another product on the same Stripe account. Opening a
      // row would store that customer's email here and raise a standing false
      // alarm. A renewal on an older Bede price still counts when we hold its
      // licence (below).
      const bedePrice = entitlementForPriceId(prices, inv.priceId) !== null;
      const licence = await env.DB
        .prepare(
          "select id, valid_until from licenses where payment_provider = 'stripe' and external_subscription_id = ?",
        )
        .bind(inv.subscriptionId)
        .first<{ id: string; valid_until: string | null }>();
      if (!bedePrice && !licence) continue;
      checked += 1;

      if (inv.billingReason === "subscription_create") {
        if (licence) continue;
        const existing = await env.DB
          .prepare("select operation_id, error_code from fulfilments where payment_provider = 'stripe' and kind = 'issue' and external_subscription_id = ?")
          .bind(inv.subscriptionId)
          .first<{ operation_id: string; error_code: string | null }>();
        if (existing) {
          // A tombstone (the subscription ended before any checkout was
          // seen) with a paid first invoice behind it: a family paid for a
          // subscription that is over. Never issued; the alert now names it.
          if (existing.error_code === "ended_before_checkout" && (await markTombstonePaid(env.DB, existing.operation_id, nowIso))) {
            stranded += 1;
          }
          continue; // otherwise the local pass owns it, and counts it
        }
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
        if (isLiveStatus(status)) {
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
  const outcome: StripeRunOutcome = truncated ? "partial" : "ok";
  await recordRun(env.DB, {
    ranAt: nowIso,
    scope: "stripe",
    outcome,
    detail: truncated ? "stripe_list_truncated" : null,
    checked,
    stranded,
    retried,
  });
  if (truncated) logger.error("Stripe reconciliation partial: more paid invoices than one run reads");
  return { outcome, checked, stranded, retried };
}

/**
 * Build and send the operator alert for this tick, if anything needs a
 * person. Absolute counts: a single stranded family alerts. Each row is named
 * at most once every REALERT_HOURS; a Stripe check that could not run is
 * alerted once every REALERT_HOURS for as long as it keeps failing (a failed
 * send is retried on the next run).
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
       where ((f.state in ('claimed', 'failed') and f.created_at < ?
               -- A tombstone left by a cancellation with no purchase seen
               -- (often another product's subscription): nothing to report.
               and coalesce(f.error_code, '') != 'ended_before_checkout')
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
  if (stripeOutcome === "unavailable" || stripeOutcome === "error" || stripeOutcome === "partial") {
    // Due unless this alert was SENT in the last REALERT_HOURS. Keyed on a
    // successful send, not on earlier failed runs: counting failed runs told
    // the operator once per unbroken outage, and never if that first send
    // failed. Now an outage that lasts days is re-alerted daily, and a failed
    // send is retried on the next run.
    const sent = await env.DB
      .prepare(
        `select count(*) as n from reconciliation_runs
         where scope = ? and outcome = 'sent' and ran_at > ? and ran_at <= ?`,
      )
      .bind(STRIPE_ALERT_SCOPE, realertBefore, nowIso)
      .first<{ n: number }>();
    stripeUnavailable = (sent?.n ?? 0) === 0;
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
      stripeOutcome === "partial"
        ? "The hourly check against Stripe did not finish: Stripe had more paid invoices than one run reads. Payments that left no record here may not have been checked."
        : "The hourly check against Stripe could not run (Stripe refused the request, or it failed). Payments that left no record here cannot be found until it runs again.",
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
    if (stripeUnavailable) {
      await recordRun(env.DB, { ranAt: nowIso, scope: STRIPE_ALERT_SCOPE, outcome: "sent", checked: 0, stranded: 0, retried: 0 });
    }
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
    await reconcileLocal(env, nowIso, quietLogger(), options.deps ?? undefined);
    let stripeOutcome: StripeRunOutcome | null = null;
    if (options.includeStripe) stripeOutcome = (await reconcileStripe(env, nowIso, options.deps ?? null)).outcome;
    await alertIfNeeded(env, nowIso, stripeOutcome);
  } catch (err) {
    console.error(`[license-server] reconciliation failed: ${err instanceof Error ? err.name : "error"}`);
  }
}
