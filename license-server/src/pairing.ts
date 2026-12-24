// Only imported by staging.ts. The existing host route remains the authority
// for payment, issuance, expiry, and the atomic device limit.
import { createResendClient } from "./email/resend";
import { clientIp, globalLimiter } from "./ratelimit";
import type { Env } from "./types";

export async function digest(token: string) {
  const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(token));
  return Array.from(new Uint8Array(bytes), b => b.toString(16).padStart(2, "0")).join("");
}

const sender = "Bede · Agnus Dei Technologies <bede@agnusdei.ai>";
const headers = { "cache-control": "private, no-store" };
const result = (status: number) => new Response(null, { status, headers });

export async function pair(req: Request, env: Env) {
  if (env.BEDE_ENVIRONMENT !== "staging" || req.method !== "POST" ||
      req.headers.has("origin") || req.headers.has("cookie")) return result(403);
  if (env.RESEND_FROM_ADDRESS !== sender || !env.RESEND_API_KEY || !env.STAGING_ADULT_INBOX)
    return result(503);
  const length = Number(req.headers.get("content-length"));
  if (req.headers.get("content-type") !== "application/json" || !(length > 0 && length <= 1024))
    return result(400);
  if (new URL(req.url).pathname === "/v1/pair/start" && env.EMAIL_SEND_LIMITER &&
      !(await env.EMAIL_SEND_LIMITER.limit({ key: "family-pair:" + clientIp(req) })).success) return result(429);
  if (!globalLimiter.check(clientIp(req), { bucket: "family-pair", limit: 15 })) return result(429);
  const body = await req.json<Record<string, unknown>>().catch(() => null);
  if (!body || typeof body.request !== "string" || !/^[a-f0-9]{64}$/.test(body.request) ||
      typeof body.device !== "string" || !/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(body.device))
    return result(400);
  const challenge = await digest(body.request);
  const inbox = env.STAGING_ADULT_INBOX.trim().toLowerCase();
  const owner = await digest(inbox);
  const device = body.device;
  const proof = (code: string) => digest([body.request, device, code].join(":"));
  if (new URL(req.url).pathname === "/v1/pair/start") {
    if (typeof body.email !== "string" || body.email.trim().toLowerCase() !== inbox) return result(429);
    // Eight digits, sampled uniformly. The raw request secret lives only
    // inside the initiating wizard, never in the email or database.
    let n: number;
    do { n = crypto.getRandomValues(new Uint32Array(1))[0]!; } while (n >= 4200000000);
    const code = String(n % 100000000).padStart(8, "0");
    const created = await env.DB.prepare(`update sandbox_pairing
      set challenge=?, installation=?, proof=?, sent=unixepoch(), attempts=0
      where inbox_hash=? and approved_until>unixepoch() and sent<=unixepoch()-60
      and (challenge is null or sent<=unixepoch()-300)`)
      .bind(challenge, device, await proof(code), owner).run();
    if (!created.meta.changes) return result(429);
    const lines = ["Your Bede confirmation code", code,
      "Enter this code in the Bede application you already opened.",
      "We will never ask you to tell anyone this code, including support.",
      "Didn’t request it? Ignore this email."];
    try {
      const receipt = await createResendClient(env).send({ to: inbox, subject: lines[0]!,
        html: lines.map(line => `<p>${line}</p>`).join(""), text: lines.join("\n\n") });
      if (!receipt?.id) throw new Error("Missing delivery receipt");
    } catch {
      await env.DB.prepare("update sandbox_pairing set challenge=null,proof=null where challenge=?")
        .bind(challenge).run();
      return result(503);
    }
    return result(202);
  }
  if (typeof body.code !== "string" || !/^[0-9]{8}$/.test(body.code)) return result(403);
  const token = "pair_" + Array.from(crypto.getRandomValues(new Uint8Array(32)),
    b => b.toString(16).padStart(2, "0")).join("");
  const hash = await digest(token);
  const entered = await proof(body.code);
  // One statement consumes the code, charges a failed attempt, or refuses
  // an expired/replayed request. Failed requests never replace a valid grant.
  const row = await env.DB.prepare(`update sandbox_pairing set attempts=attempts+1,
    granted_device=case when proof=? then installation else granted_device end,
    grant_hash=case when proof=? then ? else grant_hash end,
    grant_until=case when proof=? then min(approved_until,unixepoch()+900) else grant_until end,
    challenge=case when proof=? or attempts>=4 then null else challenge end,
    proof=case when proof=? or attempts>=4 then null else proof end
    where inbox_hash=? and challenge=? and installation=? and approved_until>unixepoch()
    and sent>unixepoch()-300 and attempts<5 returning grant_hash`)
    .bind(entered,entered,hash,entered,entered,entered,owner,challenge,device).first<{grant_hash:string|null}>();
  return row?.grant_hash === hash ? Response.json({ token }, { headers }) : result(403);
}
