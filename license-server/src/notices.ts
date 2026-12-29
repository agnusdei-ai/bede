/**
 * The emails a member gets without asking (decision 74): a renewal is coming,
 * a renewal payment failed, a renewal went through (with the new key).
 *
 * Each is one row per license, kind and term, so it is sent once. A send that
 * fails is tried again for as long as it is still true: every 15 minutes, then
 * hourly, then daily. Every one links to the
 * membership page, where the family can act without writing to anyone.
 */
import { sendOperatorAlert } from "./alerts";
import { RECOVERY_DAYS, storefrontUrl } from "./config";
import { createResendClient, membershipNotice, RecipientNotAllowedError, sendFailureReason } from "./email/resend";
import type { Env } from "./types";

export type NoticeKind = "renewal_coming" | "payment_failed" | "renewed";
/** How long before a renewal the family is told. */
export const RENEWAL_NOTICE_DAYS = 30;
/** Failed tries before the operator is told. The tries go on. */
export const ALERT_AFTER_ATTEMPTS = 12;
const DAY_MS = 86_400_000;
const HOUR_MS = 3_600_000;
/** Attempts at a row this deployment may never send. */
const NEVER = -1;

export async function queueNotice(db: D1Database, licenseId: string, kind: NoticeKind, term: string): Promise<void> {
  await db.prepare("insert into membership_notices(license_id,kind,term,created_at) values (?,?,?,?) on conflict do nothing")
    .bind(licenseId, kind, term, new Date().toISOString()).run();
}

async function queueRenewalNotices(db: D1Database, nowMs: number): Promise<void> {
  await db.prepare(`insert into membership_notices(license_id,kind,term,created_at)
    select l.id,'renewal_coming',l.valid_until,? from licenses l
    join membership_renewal n on n.subscription=l.external_subscription_id and n.stopped=0
    where l.payment_provider='stripe' and l.status='active' and l.valid_until>? and l.valid_until<=?
    on conflict do nothing`)
    .bind(new Date(nowMs).toISOString(), new Date(nowMs).toISOString(),
      new Date(nowMs + RENEWAL_NOTICE_DAYS * DAY_MS).toISOString()).run();
}

interface Due {
  license_id: string; kind: NoticeKind; term: string; attempts: number; email: string; license_key: string;
  status: string; valid_until: string; stopped: number | null; due: number | null; alerted_at: string | null;
  subtotal: number | null;
}

/** What was true when it was queued may not be now: a family who has since
 * paid or stopped renewal is not told otherwise, and no email names a date
 * that has passed. */
function stillTrue(row: Due, nowMs: number): boolean {
  if (row.status !== "active") return false;
  if (row.kind === "payment_failed") {
    return row.due !== null && new Date(row.due * 1000).toISOString() === row.term && nowMs < (row.due * 1000) + RECOVERY_DAYS * DAY_MS;
  }
  return row.valid_until === row.term && (row.kind === "renewed" || (row.stopped === 0 && nowMs < Date.parse(row.term)));
}

export async function sendNotices(env: Env, nowMs = Date.now()): Promise<{ sent: number; failed: number }> {
  await queueRenewalNotices(env.DB, nowMs);
  const ago = (ms: number) => new Date(nowMs - ms).toISOString();
  // A little under each step, so a cron run a few seconds early still counts.
  const due = "(q.claimed_at is null or q.claimed_at < case when q.attempts<4 then ? when q.attempts<28 then ? else ? end)";
  const steps = [ago(10 * 60_000), ago(HOUR_MS - 5 * 60_000), ago(DAY_MS - HOUR_MS)];
  const rows = await env.DB.prepare(`select q.license_id,q.kind,q.term,q.attempts,c.email,l.license_key,l.status,
      l.valid_until,n.stopped,r.due,q.alerted_at,o.subtotal
    from membership_notices q join licenses l on l.id=q.license_id join customers c on c.id=l.customer_id
    left join membership_renewal n on n.subscription=l.external_subscription_id
    left join membership_recovery r on r.subscription=l.external_subscription_id
    left join membership_orders o on o.subscription=l.external_subscription_id
    where q.sent_at is null and q.attempts>=0 and ${due}
    order by q.attempts,q.created_at limit 25`).bind(...steps).all<Due>();
  let sent = 0;
  let failed = 0;
  for (const row of rows.results) {
    const key = [row.license_id, row.kind, row.term];
    if (!stillTrue(row, nowMs)) {
      await env.DB.prepare("delete from membership_notices where license_id=? and kind=? and term=? and sent_at is null").bind(...key).run();
      continue;
    }
    const claimed = await env.DB.prepare(`update membership_notices set claimed_at=?,attempts=attempts+1
      where license_id=? and kind=? and term=? and sent_at is null and attempts=?`)
      .bind(new Date(nowMs).toISOString(), ...key, row.attempts).run();
    if (claimed.meta.changes !== 1) continue;
    try {
      await createResendClient(env).send({ to: row.email, ...membershipNotice({
        kind: row.kind, accountUrl: `${storefrontUrl(env)}/account`, licenseKey: row.license_key, renewalCents: row.subtotal,
        dateIso: row.kind === "payment_failed" ? new Date(Date.parse(row.term) + RECOVERY_DAYS * DAY_MS).toISOString() : row.term,
      }) });
      await env.DB.prepare("update membership_notices set sent_at=? where license_id=? and kind=? and term=?")
        .bind(new Date(nowMs).toISOString(), ...key).run();
      sent += 1;
    } catch (err) {
      failed += 1;
      console.error(`[license-server] ${row.kind} notice for license ${row.license_id} failed (${sendFailureReason(err)})`);
      // An address this deployment may never write to is not tried again.
      if (err instanceof RecipientNotAllowedError) {
        await env.DB.prepare("update membership_notices set attempts=? where license_id=? and kind=? and term=?")
          .bind(NEVER, ...key).run();
      } else if (row.attempts + 1 >= ALERT_AFTER_ATTEMPTS && !row.alerted_at) {
        // Told once, but the alert uses the same mail: asked for again until
        // it goes out.
        const told = await sendOperatorAlert(env, { subject: "Bede: a member's email is not going out", lines: [
          `The ${row.kind} email for license ${row.license_id} has failed ${row.attempts + 1} times and is still being tried. The family can see the same at ${storefrontUrl(env)}/account.`,
        ] });
        if (told !== "failed") await env.DB.prepare("update membership_notices set alerted_at=? where license_id=? and kind=? and term=?")
          .bind(new Date(nowMs).toISOString(), ...key).run();
      }
    }
  }
  return { sent, failed };
}
