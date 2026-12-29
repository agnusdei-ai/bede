/**
 * The emails a member gets without asking (decision 74): a renewal is coming,
 * a renewal payment failed, a renewal went through (with the new key).
 *
 * Each is one row per license, kind and term, so it is sent once. A send that
 * fails is tried again by the 15-minute cron. Every one links to the
 * membership page, where the family can act without writing to anyone.
 */
import { sendOperatorAlert } from "./alerts";
import { RECOVERY_DAYS, storefrontUrl } from "./config";
import { createResendClient, membershipNotice, RecipientNotAllowedError, sendFailureReason } from "./email/resend";
import type { Env } from "./types";

export type NoticeKind = "renewal_coming" | "payment_failed" | "renewed";
/** How long before a renewal the family is told. */
export const RENEWAL_NOTICE_DAYS = 30;
export const MAX_NOTICE_ATTEMPTS = 12;
const DAY_MS = 86_400_000;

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
  status: string; valid_until: string; stopped: number | null; due: number | null;
}

/** What was true when it was queued may not be now: a family who has since
 * paid or stopped renewal is not told otherwise. */
function stillTrue(row: Due): boolean {
  if (row.status !== "active") return false;
  if (row.kind === "payment_failed") return row.due !== null && new Date(row.due * 1000).toISOString() === row.term;
  return row.valid_until === row.term && (row.kind === "renewed" || row.stopped === 0);
}

export async function sendNotices(env: Env, nowMs = Date.now()): Promise<{ sent: number; failed: number }> {
  await queueRenewalNotices(env.DB, nowMs);
  const stale = new Date(nowMs - 10 * 60_000).toISOString();
  const rows = await env.DB.prepare(`select q.license_id,q.kind,q.term,q.attempts,c.email,l.license_key,l.status,
      l.valid_until,n.stopped,r.due
    from membership_notices q join licenses l on l.id=q.license_id join customers c on c.id=l.customer_id
    left join membership_renewal n on n.subscription=l.external_subscription_id
    left join membership_recovery r on r.subscription=l.external_subscription_id
    where q.sent_at is null and q.attempts<? and (q.claimed_at is null or q.claimed_at<?)
    order by q.created_at limit 25`).bind(MAX_NOTICE_ATTEMPTS, stale).all<Due>();
  let sent = 0;
  let failed = 0;
  for (const row of rows.results) {
    const key = [row.license_id, row.kind, row.term];
    if (!stillTrue(row)) {
      await env.DB.prepare("delete from membership_notices where license_id=? and kind=? and term=? and sent_at is null").bind(...key).run();
      continue;
    }
    const claimed = await env.DB.prepare(`update membership_notices set claimed_at=?,attempts=attempts+1
      where license_id=? and kind=? and term=? and sent_at is null and attempts=? and (claimed_at is null or claimed_at<?)`)
      .bind(new Date(nowMs).toISOString(), ...key, row.attempts, stale).run();
    if (claimed.meta.changes !== 1) continue;
    try {
      await createResendClient(env).send({ to: row.email, ...membershipNotice({
        kind: row.kind, accountUrl: `${storefrontUrl(env)}/account`, licenseKey: row.license_key,
        dateIso: row.kind === "payment_failed" ? new Date(Date.parse(row.term) + RECOVERY_DAYS * DAY_MS).toISOString() : row.term,
      }) });
      await env.DB.prepare("update membership_notices set sent_at=? where license_id=? and kind=? and term=?")
        .bind(new Date(nowMs).toISOString(), ...key).run();
      sent += 1;
    } catch (err) {
      failed += 1;
      console.error(`[license-server] ${row.kind} notice for license ${row.license_id} failed (${sendFailureReason(err)})`);
      const last = row.attempts + 1 >= MAX_NOTICE_ATTEMPTS;
      // An address this deployment may never write to is not tried again.
      if (err instanceof RecipientNotAllowedError) {
        await env.DB.prepare("update membership_notices set attempts=? where license_id=? and kind=? and term=?")
          .bind(MAX_NOTICE_ATTEMPTS, ...key).run();
      } else if (last) {
        await sendOperatorAlert(env, { subject: "Bede: a member's email is not going out", lines: [
          `The ${row.kind} email for license ${row.license_id} failed ${MAX_NOTICE_ATTEMPTS} times. The family can still see it at ${storefrontUrl(env)}/account.`,
        ] });
      }
    }
  }
  return { sent, failed };
}
