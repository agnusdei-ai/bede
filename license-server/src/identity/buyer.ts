/**
 * Who is buying: an email address proved by a one-time code (decision 74).
 *
 * This is NOT src/household.ts. That interface carries an independent adult
 * check and decides who may start a trial. A buyer session proves only that
 * someone reads an inbox, so it has no adult, activation or trial field, uses
 * its own cookie, and nothing in the trial path imports this file
 * (test/buyer.test.ts).
 *
 * The code is eight digits, works once for ten minutes, takes five tries, and
 * only in the browser that asked for it: it is stored as a digest salted with
 * a 256-bit value that exists only in that browser's cookie.
 */
import { networkOf } from "../ratelimit";
import type { Env } from "../types";

export const BUYER_COOKIE = "__Host-bede-buyer";
export const CODE_COOKIE = "__Host-bede-code";
export const CODE_MINUTES = 10;
export const CODE_TRIES = 5;
export const SESSION_MINUTES = 60;
/** Codes one network can have sent to an address: at most `limit` in each
 * `seconds`. Counted per network, so a stranger cannot use up a member's. */
export const CODE_LIMITS = [
  { seconds: 60, limit: 1 },
  { seconds: 3600, limit: 5 },
  { seconds: 86_400, limit: 10 },
] as const;
/** And from every network together, so an inbox cannot be flooded. */
export const ADDRESS_LIMITS = [
  { seconds: 3600, limit: 20 },
  { seconds: 86_400, limit: 60 },
] as const;
/** And from one network to every address together, so nobody can make Bede
 * write to a list of strangers. */
export const NETWORK_LIMITS = [
  { seconds: 3600, limit: 30 },
  { seconds: 86_400, limit: 100 },
] as const;

const EMAIL = /^[^\s@<>"',;]+@[^\s@<>"',;]+\.[^\s@<>"',;]+$/;

export interface Buyer {
  readonly household: string;
  readonly email: string;
}

export function normalizeBuyerEmail(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const email = value.trim().toLowerCase();
  return email.length <= 254 && EMAIL.test(email) ? email : null;
}

async function digest(text: string): Promise<string> {
  const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(bytes)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

const secret = () => [...crypto.getRandomValues(new Uint8Array(32))].map((b) => b.toString(16).padStart(2, "0")).join("");

/** Eight evenly spread digits. */
function eightDigits(): string {
  const limit = Math.floor(2 ** 32 / 1e8) * 1e8;
  for (;;) {
    const n = crypto.getRandomValues(new Uint32Array(1))[0]!;
    if (n < limit) return String(n % 1e8).padStart(8, "0");
  }
}

function cookieValue(req: Request, name: string): string | null {
  for (const part of (req.headers.get("cookie") ?? "").split(";")) {
    const [key, value] = part.trim().split("=");
    if (key === name && value && /^[a-f0-9]{64}$/.test(value)) return value;
  }
  return null;
}

const cookie = (name: string, value: string, seconds: number) =>
  `${name}=${value}; Path=/; Secure; HttpOnly; SameSite=Lax; Max-Age=${seconds}`;

const now = () => Math.floor(Date.now() / 1000);

/** Why a code was refused, for the person waiting. */
export interface CodeRefusal {
  status: "limited";
  /** Seconds until a new one can be sent. */
  waitSeconds: number;
  /** This browser can still use the code it already asked for. */
  hasCode: boolean;
}

async function refusal(req: Request, env: Env, email: string, network: string, source: string, at: number): Promise<CodeRefusal> {
  const day = Math.max(...ADDRESS_LIMITS.map((l) => l.seconds));
  const recent = (await env.DB.prepare("select created_at,email,network,source from buyer_codes where (email=? or source=?) and created_at>? order by created_at desc")
    .bind(email, source, at - day).all<{ created_at: number; email: string; network: string; source: string }>()).results;
  const sent = recent.filter((r) => r.email === email);
  // A limit frees up when the oldest of its last `limit` codes is old enough.
  const free = (rows: { created_at: number }[], l: { seconds: number; limit: number }) => (rows[l.limit - 1]?.created_at ?? -Infinity) + l.seconds;
  const until = Math.max(...CODE_LIMITS.map((l) => free(sent.filter((r) => r.network === network), l)), ...ADDRESS_LIMITS.map((l) => free(sent, l)),
    ...NETWORK_LIMITS.map((l) => free(recent.filter((r) => r.source === source), l)));
  const challenge = cookieValue(req, CODE_COOKIE);
  const live = challenge && await env.DB.prepare("select 1 from buyer_codes where challenge=? and email=? and used=0 and tries<? and expires>?")
    .bind(await digest(challenge), email, CODE_TRIES, at).first();
  return { status: "limited", waitSeconds: Math.max(1, until - at), hasCode: !!live };
}

/** Mint a code for this address and send it. "limited": too many already. */
export async function sendBuyerCode(
  req: Request, env: Env, email: string, send: (code: string) => Promise<unknown>,
): Promise<{ status: "sent"; cookie: string } | CodeRefusal | { status: "failed" }> {
  const challenge = secret();
  const code = eightDigits();
  const at = now();
  const id = await digest(challenge);
  const network = await digest(`${email}|${networkOf(req)}`);
  const source = await digest(networkOf(req));
  // One statement, so two requests at once cannot both pass a limit.
  const made = await env.DB.prepare(`insert into buyer_codes(challenge,email,network,source,code,created_at,expires)
    select ?,?,?,?,?,?,? where ${[
      ...CODE_LIMITS.map(() => "(select count(*) from buyer_codes where email=? and network=? and created_at>?) < ?"),
      ...ADDRESS_LIMITS.map(() => "(select count(*) from buyer_codes where email=? and created_at>?) < ?"),
      ...NETWORK_LIMITS.map(() => "(select count(*) from buyer_codes where source=? and created_at>?) < ?")].join(" and ")}`)
    .bind(id, email, network, source, await digest(`${challenge}:${code}`), at, at + CODE_MINUTES * 60,
      ...CODE_LIMITS.flatMap((l) => [email, network, at - l.seconds, l.limit]),
      ...ADDRESS_LIMITS.flatMap((l) => [email, at - l.seconds, l.limit]),
      ...NETWORK_LIMITS.flatMap((l) => [source, at - l.seconds, l.limit])).run();
  if (made.meta.changes !== 1) return refusal(req, env, email, network, source, at);
  try {
    await send(code);
  } catch {
    // Not sent, so it does not count against the address.
    await env.DB.prepare("delete from buyer_codes where challenge=?").bind(id).run();
    return { status: "failed" };
  }
  return { status: "sent", cookie: cookie(CODE_COOKIE, challenge, CODE_MINUTES * 60) };
}

/** Exchange a code for a session. Every wrong answer looks the same. */
export async function redeemBuyerCode(req: Request, env: Env, code: string): Promise<{ cookies: string[] } | null> {
  const challenge = cookieValue(req, CODE_COOKIE);
  const digits = code.replace(/[\s-]/g, "");
  if (!challenge || !/^\d{8}$/.test(digits)) return null;
  const id = await digest(challenge);
  // Count the try first, so tries at the same moment are all counted.
  const row = await env.DB.prepare(`update buyer_codes set tries=tries+1
    where challenge=? and used=0 and tries<? and expires>? returning email,code`)
    .bind(id, CODE_TRIES, now()).first<{ email: string; code: string }>();
  if (!row || row.code !== await digest(`${challenge}:${digits}`)) return null;
  const spent = await env.DB.prepare("update buyer_codes set used=1 where challenge=? and used=0").bind(id).run();
  if (spent.meta.changes !== 1) return null;
  await env.DB.prepare("insert into buyer_accounts(email,household,created_at) values (?,?,?) on conflict(email) do nothing")
    .bind(row.email, `buyer_${crypto.randomUUID()}`, now()).run();
  const account = await env.DB.prepare("select household from buyer_accounts where email=?")
    .bind(row.email).first<{ household: string }>();
  if (!account) return null;
  const session = secret();
  await env.DB.prepare("insert into buyer_sessions(digest,household,email,expires) values (?,?,?,?)")
    .bind(await digest(session), account.household, row.email, now() + SESSION_MINUTES * 60).run();
  return { cookies: [cookie(BUYER_COOKIE, session, SESSION_MINUTES * 60), cookie(CODE_COOKIE, "", 0)] };
}

export async function buyerFor(req: Request, env: Env): Promise<Buyer | null> {
  const session = cookieValue(req, BUYER_COOKIE);
  if (!session) return null;
  return env.DB.prepare("select household,email from buyer_sessions where digest=? and expires>?")
    .bind(await digest(session), now()).first<Buyer>();
}

/** End this browser's session. Returns the cookie that clears it. */
export async function signOutBuyer(req: Request, env: Env): Promise<string> {
  const session = cookieValue(req, BUYER_COOKIE);
  if (session) await env.DB.prepare("delete from buyer_sessions where digest=?").bind(await digest(session)).run();
  return cookie(BUYER_COOKIE, "", 0);
}

/** Codes are kept a day for the limits above; sessions only while they work. */
export async function purgeBuyerSignIns(db: D1Database): Promise<void> {
  await db.prepare("delete from buyer_codes where created_at<?").bind(now() - Math.max(...[...CODE_LIMITS, ...ADDRESS_LIMITS, ...NETWORK_LIMITS].map((l) => l.seconds))).run();
  await db.prepare("delete from buyer_sessions where expires<?").bind(now()).run();
}
