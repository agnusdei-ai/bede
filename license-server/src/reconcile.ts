/**
 * The hourly reconciliation: list every Bede subscription in Stripe and sync
 * each one (src/sync.ts).
 *
 * A purchase whose webhook was lost, a cancellation whose webhook was lost,
 * and a subscription that changed while this Worker was down all end in the
 * right licence on the next run, because the run reads Stripe's current state
 * rather than replaying events. Bede's subscriptions are the ones checkout
 * tagged with `metadata.bede_plan`, found with Stripe's subscription search;
 * another product's subscriptions on the same account are never read.
 *
 * Each run is recorded in reconciliation_runs with an outcome:
 *
 *   ok              every page read and every subscription synced
 *   partial         some pages read: a request failed part way
 *                   (stripe_request_failed), the list was longer than one run
 *                   reads (stripe_list_truncated), or a sync failed (sync_failed)
 *   unavailable     the key is in the other Stripe mode (stripe_mode_mismatch)
 *                   or lacks permission (stripe_permission_denied)
 *   error           the first request failed (stripe_request_failed)
 *   not_configured  no Stripe key
 *
 * Anything but ok is alerted to the operator, once a day while it lasts.
 * not_configured is alerted only when Bede holds Stripe licences.
 */

import type Stripe from "stripe";
import type { Env } from "./types";
import { licensablePlans, PLAN_METADATA_KEY } from "./pricing";
import { syncSubscription, type SyncOutcome } from "./sync";
import { sendOperatorAlert, type AlertOutcome } from "./alerts";
import { newOperationId, record as recordBillingEvent } from "./audit/billing_events";
import {
  StripeKeyModeError,
  StripeUnconfiguredError,
  isStripePermissionError,
  stripeClient,
} from "./stripe_client";

/** How often an unresolved problem is alerted again. */
export const REALERT_HOURS = 24;
/** Pages of 100 subscriptions one run reads. */
export const MAX_PAGES = 50;

export type StripeRunOutcome = "ok" | "partial" | "unavailable" | "not_configured" | "error";
export type StripeRunDetail =
  | "stripe_mode_mismatch"
  | "stripe_permission_denied"
  | "stripe_request_failed"
  | "stripe_list_truncated"
  | "sync_failed";

export interface SubscriptionPage {
  /** Subscription ids only: search is eventually consistent, so each is
   * read with subscriptions.retrieve before anything is written. */
  readonly ids: readonly string[];
  /** Pass back for the next page; null on the last. */
  readonly next: string | null;
}

export interface ReconcileDeps {
  listPage(page: string | null): Promise<SubscriptionPage>;
}

/** reconciliation_runs scope for a sent "Stripe check" alert. */
const ALERT_SCOPE = "stripe_alert";

/** Stripe's search query for every subscription tagged with a Bede plan. */
export function bedeSubscriptionQuery(): string {
  return licensablePlans()
    .map((plan) => `metadata["${PLAN_METADATA_KEY}"]:"${plan.id}"`)
    .join(" OR ");
}

export function stripeReconcileDeps(env: Env): ReconcileDeps {
  return {
    async listPage(page) {
      const params: Stripe.SubscriptionSearchParams = {
        query: bedeSubscriptionQuery(),
        limit: 100,
      };
      if (page !== null) params.page = page;
      const result = await stripeClient(env).subscriptions.search(params);
      return {
        ids: result.data.map((sub) => sub.id),
        next: result.has_more && result.next_page ? result.next_page : null,
      };
    },
  };
}

export interface StripeRunResult {
  outcome: StripeRunOutcome;
  detail: StripeRunDetail | null;
  checked: number;
  changed: number;
  /** Operation ids of the subscriptions that could not be synced. */
  failed: readonly string[];
}

async function recordRun(
  db: D1Database,
  run: { ranAt: string; scope: string; outcome: string; detail?: string | null; checked: number; stranded: number; retried: number },
): Promise<void> {
  await db
    .prepare(
      `insert into reconciliation_runs (id, ran_at, scope, outcome, detail_code, checked, stranded, retried)
       values (?, ?, ?, ?, ?, ?, ?, ?)`,
    )
    .bind(crypto.randomUUID(), run.ranAt, run.scope, run.outcome, run.detail ?? null, run.checked, run.stranded, run.retried)
    .run();
}

const CHANGED: ReadonlySet<SyncOutcome> = new Set(["issued", "updated", "reactivated", "revoked"]);

export async function reconcileStripe(env: Env, nowIso: string, deps: ReconcileDeps | null = null): Promise<StripeRunResult> {
  let outcome: StripeRunOutcome = "ok";
  let detail: StripeRunDetail | null = null;
  let checked = 0;
  let changed = 0;
  const failed: string[] = [];

  let source: ReconcileDeps | null = deps;
  if (source === null) {
    try {
      stripeClient(env); // refuses an unset key or one in the wrong mode
      source = stripeReconcileDeps(env);
    } catch (err) {
      if (err instanceof StripeUnconfiguredError) outcome = "not_configured";
      else if (err instanceof StripeKeyModeError) {
        outcome = "unavailable";
        detail = "stripe_mode_mismatch";
      } else throw err;
    }
  }

  const seen = new Set<string>();
  /** Sync one subscription by retrieve; true when it changed a licence. A
   * failure is recorded with an operation id and counted. */
  const syncOne = async (id: string, mustExist = false): Promise<boolean> => {
    checked += 1;
    let failure: string | null = null;
    let operationId = newOperationId();
    let didChange = false;
    try {
      const synced = await syncSubscription(env, id, { actor: "system_cron" });
      didChange = CHANGED.has(synced.outcome);
      if (synced.outcome === "incomplete_data") {
        failure = "live subscription with no customer email or period end";
        operationId = synced.operationId;
      } else if (mustExist && synced.outcome === "not_found") {
        failure = "active licence whose subscription Stripe does not have";
        operationId = synced.operationId;
      }
    } catch (err) {
      console.error(`[license-server] sync of ${id} failed (${err instanceof Error ? err.name : "error"})`);
      failure = `sync failed: ${err instanceof Error ? err.name : "error"}`;
    }
    if (failure !== null) {
      // The ledger row ties the opaque operation id an alert names to the
      // subscription (GET /operator/operations/:id).
      await recordBillingEvent(env.DB, {
        action: "subscription_check_failed",
        actorKind: "system_cron",
        subscriptionId: id,
        outcome: "failed",
        providerDetail: failure,
        operationId,
      });
      failed.push(operationId);
    }
    return didChange;
  };

  if (source !== null) {
    let page: string | null = null;
    for (let pages = 0; ; pages++) {
      if (pages >= MAX_PAGES) {
        outcome = "partial";
        detail = "stripe_list_truncated";
        break;
      }
      let result: SubscriptionPage;
      try {
        result = await source.listPage(page);
      } catch (err) {
        if (isStripePermissionError(err)) {
          outcome = pages === 0 ? "unavailable" : "partial";
          detail = "stripe_permission_denied";
        } else {
          outcome = pages === 0 ? "error" : "partial";
          detail = "stripe_request_failed";
        }
        console.error(`[license-server] Stripe reconciliation: listing failed (${err instanceof Error ? err.name : "error"})`);
        break;
      }
      for (const id of result.ids) {
        seen.add(id);
        if (await syncOne(id)) changed += 1;
      }
      if (result.next === null) break;
      page = result.next;
    }
  }

  // The other direction: every active Stripe-linked licence the search did
  // not return (a tag removed in the dashboard, or a search index behind) is
  // checked by retrieve too. Only after a complete listing, and only with a
  // usable key.
  if (source !== null && (outcome === "ok" || outcome === "partial")) {
    const active = await env.DB
      .prepare("select external_subscription_id as id from licenses where payment_provider = 'stripe' and status = 'active' and external_subscription_id is not null")
      .all<{ id: string }>();
    for (const { id } of active.results ?? []) {
      if (seen.has(id)) continue;
      if (await syncOne(id, true)) changed += 1;
    }
  }

  if (failed.length > 0 && outcome === "ok") {
    outcome = "partial";
    detail = "sync_failed";
  }
  await recordRun(env.DB, { ranAt: nowIso, scope: "stripe", outcome, detail, checked, stranded: failed.length, retried: changed });
  return { outcome, detail, checked, changed, failed };
}

function problemLine(run: StripeRunResult): string | null {
  switch (run.detail) {
    case "stripe_mode_mismatch":
      return "The hourly Stripe check did not run: STRIPE_SECRET_KEY is in the other Stripe mode from this deployment (a test key on production, or a live key on staging). Put the right key with wrangler secret put STRIPE_SECRET_KEY; the next run checks every subscription.";
    case "stripe_permission_denied":
      return "Stripe refused the hourly check's request. Give the key Subscriptions read and Customers read in the Stripe dashboard; the next run checks every subscription.";
    case "stripe_request_failed":
      return run.outcome === "partial"
        ? `The hourly Stripe check stopped part way after ${run.checked} subscription(s) because a Stripe request failed. The next run checks every subscription again; no action is needed unless this repeats.`
        : "The hourly Stripe check could not reach Stripe. The next run checks every subscription again; if this repeats, check Stripe's status page and the key.";
    case "stripe_list_truncated":
      return `The hourly Stripe check read its limit of ${MAX_PAGES * 100} subscriptions and stopped. Raise MAX_PAGES in src/reconcile.ts.`;
    case "sync_failed":
      return `${run.failed.length} subscription(s) could not be synced. Operations: ${run.failed.slice(0, 50).join(", ")}. Look each up with GET /operator/operations/<id> to find its subscription, make sure Stripe has an email for the customer and /v1/health passes, then run POST /operator/subscriptions/<subscription id>/sync. The next hourly run also syncs it.`;
    default:
      return run.outcome === "not_configured"
        ? "The hourly Stripe check did not run: STRIPE_SECRET_KEY is not set, but this deployment holds Stripe licences. Put the key with wrangler secret put STRIPE_SECRET_KEY."
        : null;
  }
}

/** Alert the operator when the run was not ok, at most once a day. */
export async function alertIfNeeded(env: Env, nowIso: string, run: StripeRunResult): Promise<AlertOutcome | "nothing_to_report"> {
  if (run.outcome === "ok") return "nothing_to_report";
  if (run.outcome === "not_configured") {
    const held = await env.DB
      .prepare("select 1 as n from licenses where payment_provider = 'stripe' limit 1")
      .first<{ n: number }>();
    if (!held) return "nothing_to_report";
  }
  const line = problemLine(run);
  if (line === null) return "nothing_to_report";
  const realertBefore = new Date(Date.parse(nowIso) - REALERT_HOURS * 3_600_000).toISOString();
  const lastSent = await env.DB
    .prepare("select max(ran_at) as ran_at from reconciliation_runs where scope = ? and outcome = 'sent' and ran_at <= ?")
    .bind(ALERT_SCOPE, nowIso)
    .first<{ ran_at: string | null }>();
  if (lastSent?.ran_at != null && lastSent.ran_at > realertBefore) return "nothing_to_report";
  const outcome = await sendOperatorAlert(env, {
    subject: "Bede licence server: the hourly Stripe check needs attention",
    lines: [line],
  });
  if (outcome === "sent") {
    await recordRun(env.DB, { ranAt: nowIso, scope: ALERT_SCOPE, outcome: "sent", checked: 0, stranded: 0, retried: 0 });
  }
  return outcome;
}

/** One scheduled tick. Never throws into the scheduled handler. */
export async function reconcile(
  env: Env,
  nowIso: string,
  options: { includeStripe: boolean; deps?: ReconcileDeps | null },
): Promise<StripeRunResult | null> {
  if (!options.includeStripe) return null;
  try {
    const run = await reconcileStripe(env, nowIso, options.deps ?? null);
    await alertIfNeeded(env, nowIso, run);
    return run;
  } catch (err) {
    console.error(`[license-server] reconciliation failed: ${err instanceof Error ? err.name : "error"}`);
    return null;
  }
}
