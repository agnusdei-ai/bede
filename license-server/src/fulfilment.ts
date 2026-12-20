/**
 * The fulfilment ledger: one row per paid purchase (kind 'issue') and per
 * paid renewal invoice (kind 'renew'), so "a family paid and holds nothing"
 * is a query rather than a support email.
 *
 *   claimed -> issued -> delivered
 *   claimed -> failed            (with a closed error code)
 *   failed  -> claimed           (a retry)
 *   renew rows stop at issued: the key was delivered when it was first issued.
 *
 * Why it exists. The webhook used to claim a Stripe event and then issue. If
 * issuing threw, the claim stood, Stripe's retry was deduplicated, and the
 * purchase produced nothing, with no record anywhere. Now the webhook releases
 * its claim on a failure (so Stripe retries) AND this row records the failure,
 * so the scheduled reconciliation (src/reconcile.ts) can retry and alert even
 * if Stripe stops retrying.
 *
 * The operation id is opaque ('op_' + uuid) and carries no customer data, so
 * it is the one id an operator alert may name. It is also written onto the
 * delivery row and the billing ledger rows, so one id traces a payment to its
 * licence to its email.
 *
 * This module holds no Stripe client and sends no email: it is the state
 * machine only. Issuing a licence from a row lives in src/fulfil_issue.ts.
 */

/** Closed vocabulary. A raw provider or database message never goes in the
 * row: it can echo customer data, and an alert lists these codes. */
export type FulfilmentErrorCode =
  | "unmapped_price"
  | "missing_subscription_id"
  | "signing_key_invalid"
  | "database_error"
  | "unknown_subscription"
  | "subscription_not_live"
  /** The subscription's live status (or the customer's address) could not
   * be read from Stripe before a retry, so nothing was issued. Retried. */
  | "subscription_check_unavailable"
  /** A tombstone: the subscription ended (customer.subscription.deleted)
   * before any checkout for it was seen here. Nothing was paid that we know
   * of, so it is not alerted; a later checkout for it turns it into
   * `subscription_not_live`, which is. */
  | "ended_before_checkout"
  | "unexpected";

/**
 * Error codes nothing ever retries: not the local pass, not a late Stripe
 * redelivery of the checkout event (beginFulfilment will not re-open one).
 * `subscription_not_live` means the subscription ended (often refunded and
 * cancelled) before its licence was issued: retrying it would issue and email
 * a working licence for a subscription nobody is paying for. The row stays
 * so the alert names it. `ended_before_checkout` is the tombstone a
 * cancellation leaves when no purchase for the subscription has been seen
 * yet (markSubscriptionEnded); it is not alerted until a payment shows up.
 */
export const TERMINAL_ERROR_CODES = ["subscription_not_live", "ended_before_checkout"] as const;

export function isTerminalErrorCode(code: string | null | undefined): boolean {
  return code !== null && code !== undefined && (TERMINAL_ERROR_CODES as readonly string[]).includes(code);
}
const TERMINAL_SQL = TERMINAL_ERROR_CODES.map((code) => `'${code}'`).join(", ");

export type FulfilmentKind = "issue" | "renew";
export type FulfilmentState = "claimed" | "issued" | "delivered" | "failed";

export interface FulfilmentRow {
  operation_id: string;
  payment_provider: string;
  kind: FulfilmentKind;
  source: "webhook" | "reconciliation";
  external_event_id: string | null;
  external_subscription_id: string;
  external_invoice_id: string | null;
  external_customer_id: string | null;
  price_id: string | null;
  term_end: string | null;
  customer_email: string | null;
  state: FulfilmentState;
  error_code: FulfilmentErrorCode | null;
  license_id: string | null;
  attempts: number;
  created_at: string;
  updated_at: string;
  issued_at: string | null;
  delivered_at: string | null;
  alerted_at: string | null;
}

export function newOperationId(): string {
  return `op_${crypto.randomUUID()}`;
}

/** Classify a thrown error into the closed vocabulary. The checks read the
 * error's text only to classify it; the text itself is never stored. */
export function classifyIssueError(err: unknown): FulfilmentErrorCode {
  const name = err instanceof Error ? err.name : "";
  const text = err instanceof Error ? err.message : String(err);
  if (name === "DataError" || /importKey|pkcs8|private key|PEM/i.test(text)) return "signing_key_invalid";
  if (/D1_|SQLITE|database/i.test(text)) return "database_error";
  return "unexpected";
}

export interface BeginInput {
  readonly kind: FulfilmentKind;
  readonly source: "webhook" | "reconciliation";
  readonly provider: string;
  readonly externalEventId?: string | null;
  readonly externalSubscriptionId: string;
  readonly externalInvoiceId?: string | null;
  readonly externalCustomerId?: string | null;
  readonly priceId?: string | null;
  readonly termEnd?: string | null;
  readonly customerEmail?: string | null;
  readonly nowIso: string;
}

/**
 * Open (or re-open) the row for this purchase or renewal and return its
 * operation id and state. A row already `issued` or `delivered` is returned
 * unchanged: the caller treats the work as done. A `claimed` or `failed` row
 * is taken back to `claimed` with one more attempt counted.
 *
 * The partial unique indexes make the insert the concurrency guarantee: two
 * deliveries of the same purchase land on one row.
 */
export async function beginFulfilment(
  db: D1Database,
  input: BeginInput,
): Promise<{ operationId: string; state: FulfilmentState; errorCode: FulfilmentErrorCode | null }> {
  const conflictTarget =
    input.kind === "issue"
      ? "(payment_provider, external_subscription_id) where kind = 'issue'"
      : "(payment_provider, external_invoice_id) where kind = 'renew' and external_invoice_id is not null";
  await db
    .prepare(
      `insert into fulfilments
         (operation_id, payment_provider, kind, source, external_event_id,
          external_subscription_id, external_invoice_id, external_customer_id,
          price_id, term_end, customer_email, state, attempts, created_at, updated_at)
       values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'claimed', 1, ?, ?)
       on conflict ${conflictTarget} do update set
         attempts = fulfilments.attempts + 1,
         updated_at = excluded.updated_at,
         state = 'claimed',
         price_id = coalesce(excluded.price_id, fulfilments.price_id),
         customer_email = coalesce(excluded.customer_email, fulfilments.customer_email)
       where fulfilments.state in ('claimed', 'failed')
         and coalesce(fulfilments.error_code, '') not in (${TERMINAL_SQL})`,
    )
    .bind(
      newOperationId(),
      input.provider,
      input.kind,
      input.source,
      input.externalEventId ?? null,
      input.externalSubscriptionId,
      input.externalInvoiceId ?? null,
      input.externalCustomerId ?? null,
      input.priceId ?? null,
      input.termEnd ?? null,
      input.customerEmail ?? null,
      input.nowIso,
      input.nowIso,
    )
    .run();
  const row =
    input.kind === "issue"
      ? await db
          .prepare(
            "select operation_id, state, error_code from fulfilments where payment_provider = ? and external_subscription_id = ? and kind = 'issue'",
          )
          .bind(input.provider, input.externalSubscriptionId)
          .first<{ operation_id: string; state: FulfilmentState; error_code: FulfilmentErrorCode | null }>()
      : await db
          .prepare(
            "select operation_id, state, error_code from fulfilments where payment_provider = ? and external_invoice_id = ? and kind = 'renew'",
          )
          .bind(input.provider, input.externalInvoiceId ?? null)
          .first<{ operation_id: string; state: FulfilmentState; error_code: FulfilmentErrorCode | null }>();
  if (!row) throw new Error("fulfilment row was not created");
  return { operationId: row.operation_id, state: row.state, errorCode: row.error_code };
}

export async function getFulfilment(db: D1Database, operationId: string): Promise<FulfilmentRow | null> {
  return await db
    .prepare("select * from fulfilments where operation_id = ?")
    .bind(operationId)
    .first<FulfilmentRow>();
}

/**
 * Record the licence on its row. Refuses a TERMINAL row: a cancellation that
 * landed while this licence was being issued made it terminal, and marking it
 * issued here would erase that (and clear its error code) and let the email
 * go out. Returns whether the row changed; the caller treats `false` on a
 * terminal row as "the subscription ended: do not deliver".
 */
export async function markIssued(
  db: D1Database,
  operationId: string,
  licenseId: string,
  nowIso: string,
): Promise<boolean> {
  const result = await db
    .prepare(
      `update fulfilments
         set state = 'issued', license_id = ?, issued_at = coalesce(issued_at, ?),
             updated_at = ?, error_code = null
       where operation_id = ? and state in ('claimed', 'failed')
         and coalesce(error_code, '') not in (${TERMINAL_SQL})`,
    )
    .bind(licenseId, nowIso, nowIso, operationId)
    .run();
  return Number(result.meta?.changes ?? 0) > 0;
}

/** Called from the delivery ledger on a successful send, so the 15-minute
 * delivery retry advances the row too. */
export async function markDelivered(db: D1Database, licenseId: string, nowIso: string): Promise<void> {
  await db
    .prepare(
      `update fulfilments set state = 'delivered', delivered_at = ?, updated_at = ?
       where license_id = ? and kind = 'issue' and state = 'issued'`,
    )
    .bind(nowIso, nowIso, licenseId)
    .run();
}

export async function markFailed(
  db: D1Database,
  operationId: string,
  code: FulfilmentErrorCode,
  nowIso: string,
): Promise<void> {
  await db
    .prepare(
      `update fulfilments set state = 'failed', error_code = ?, updated_at = ?
       where operation_id = ? and state in ('claimed', 'failed')
         and coalesce(error_code, '') not in (${TERMINAL_SQL})`,
    )
    .bind(code, nowIso, operationId)
    .run();
}

/**
 * The subscription ended (customer.subscription.deleted). Make sure no issue
 * row for it can ever be issued afterwards, whatever order Stripe delivers in:
 *
 *   - an issue row short of `issued` (claimed, or failed awaiting a retry) is
 *     made terminal `subscription_not_live`. That includes a row whose
 *     licence is being issued right now: markIssued then refuses it, and
 *     fulfilIssue revokes the licence it inserted instead of emailing it;
 *   - with no issue row and no licence at all, a TOMBSTONE row is inserted
 *     (`ended_before_checkout`), so a checkout delivered late (Stripe's
 *     redelivery after an outage, or a first delivery that failed before its
 *     row was written) finds a terminal row and issues nothing.
 *
 * Call this BEFORE revoking: a licence inserted between this call and the
 * revoke is then revoked by the revoke, and one inserted after it meets the
 * terminal row. Returns what it did.
 */
export async function markSubscriptionEnded(
  db: D1Database,
  input: {
    provider: string;
    externalSubscriptionId: string;
    externalEventId: string;
    externalCustomerId?: string | null;
    nowIso: string;
  },
): Promise<"made_terminal" | "tombstoned" | "none"> {
  if (input.externalSubscriptionId.length === 0) return "none";
  const updated = await db
    .prepare(
      `update fulfilments set state = 'failed', error_code = 'subscription_not_live', updated_at = ?
       where payment_provider = ? and kind = 'issue' and external_subscription_id = ?
         and state in ('claimed', 'failed')
         and coalesce(error_code, '') not in (${TERMINAL_SQL})`,
    )
    .bind(input.nowIso, input.provider, input.externalSubscriptionId)
    .run();
  if (Number(updated.meta?.changes ?? 0) > 0) return "made_terminal";
  const inserted = await db
    .prepare(
      `insert into fulfilments
         (operation_id, payment_provider, kind, source, external_event_id,
          external_subscription_id, external_customer_id, state, error_code,
          attempts, created_at, updated_at)
       select ?, ?, 'issue', 'webhook', ?, ?, ?, 'failed', 'ended_before_checkout', 0, ?, ?
       where not exists (
         select 1 from licenses where payment_provider = ? and external_subscription_id = ?
       )
       on conflict do nothing`,
    )
    .bind(
      newOperationId(),
      input.provider,
      input.externalEventId,
      input.externalSubscriptionId,
      input.externalCustomerId ?? null,
      input.nowIso,
      input.nowIso,
      input.provider,
      input.externalSubscriptionId,
    )
    .run();
  return Number(inserted.meta?.changes ?? 0) > 0 ? "tombstoned" : "none";
}

/** A paid checkout (or a paid first invoice) was seen for a subscription
 * whose tombstone says it had already ended: the family may have paid for a
 * subscription that is over, so the row becomes `subscription_not_live`,
 * which the operator alert names. */
export async function markTombstonePaid(db: D1Database, operationId: string, nowIso: string): Promise<boolean> {
  const result = await db
    .prepare(
      `update fulfilments set error_code = 'subscription_not_live', updated_at = ?
       where operation_id = ? and error_code = 'ended_before_checkout'`,
    )
    .bind(nowIso, operationId)
    .run();
  return Number(result.meta?.changes ?? 0) > 0;
}

/** Take a stuck row for a retry. Wins only when the row is still short of
 * issued and nobody touched it since `staleBeforeIso`, so two overlapping
 * cron ticks cannot both retry the same purchase. A tick on an
 * `unmapped_price` row is not counted as an attempt: it is waiting for the
 * price to be configured, not trying and failing, and counting those ticks
 * used up the row's whole retry budget before its first real attempt. */
export async function claimForRetry(
  db: D1Database,
  operationId: string,
  staleBeforeIso: string,
  nowIso: string,
): Promise<boolean> {
  const result = await db
    .prepare(
      `update fulfilments set state = 'claimed',
         attempts = attempts + case when error_code = 'unmapped_price' then 0 else 1 end,
         updated_at = ?
       where operation_id = ? and state in ('claimed', 'failed') and updated_at < ?
         and coalesce(error_code, '') not in (${TERMINAL_SQL})`,
    )
    .bind(nowIso, operationId, staleBeforeIso)
    .run();
  return (result.meta?.changes ?? 0) === 1;
}
