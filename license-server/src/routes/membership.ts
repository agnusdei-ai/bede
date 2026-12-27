import type { Env } from "../types";
import { stripeClient, stripeKeyAllowed } from "../stripe_client";
import { record as recordBillingEvent } from "../audit/billing_events";
import { recoveryEnd, ref } from "../billing/membership";
import { renewalStopped } from "../billing/subscription";
import { clientIp, rateLimitedResponse, type SlidingWindowLimiter } from "../ratelimit";
import { licensingLayout, pageHeaders } from "./storefront";
import { handleActivate } from "./runtime";

const privateHeaders = { "cache-control": "private, no-store" };
const limit = { bucket: "membership", limit: 30 };
const error = (status: number, message: string) =>
  Response.json({ error: message }, { status, headers: privateHeaders });

function page(content: string, status = 200, sessionControls = "") {
  const body = `<h1>Manage membership</h1><section class="lic-card">
  <h2>Family membership</h2>${content}</section>
  <section class="lic-card"><h2>Leaving Bede</h2>
  <p>Stopping renewal won't refund your payment or delete your records. Uninstalling Bede won't cancel your subscription.</p>
  <p>Back up your records before switching computers. Restoring your membership won't restore lessons.</p>
  </section>${sessionControls}`;
  const headers = pageHeaders();
  headers["content-security-policy"] = headers["content-security-policy"]!
    .replace("form-action 'self'", "form-action 'self' https://billing.stripe.com")
    .replace("script-src 'unsafe-inline'", "script-src 'none'");
  return new Response(licensingLayout({ title: "Manage membership | Bede", path: "none", body }),
    { status, headers: { ...headers, ...privateHeaders } });
}

type Purchase = {
  license_id: string; due: number | null; customer: string; subscription: string; operation: string; plan: string;
  status: string; valid_until: string; license_key: string; max_activations: number; used: number;
};

async function purchases(env: Env, household: string) {
  // A completed redirect, email match, pending order or provider customer alone
  // cannot open billing or assign a host. Only a reconciled order qualifies.
  return (await env.DB.prepare(`select o.customer,o.subscription,o.operation,o.plan,
    l.id as license_id,r.due,l.status,l.valid_until,l.license_key,l.max_activations,
    (select count(*) from activations a where a.license_id=l.id) as used
    from membership_orders o join licenses l on l.external_subscription_id=o.subscription
    and l.external_customer_id=o.customer and l.payment_provider='stripe'
    left join membership_recovery r on r.subscription=o.subscription
    where o.household=? and l.tier='core' and o.plan in ('family_annual','family_founding_annual')
    and not exists (select 1 from ended_subscriptions e where e.payment_provider='stripe'
      and e.external_subscription_id=o.subscription) limit 2`).bind(household).all<Purchase>()).results;
}

async function activate(req: Request, env: Env, limiter: SlidingWindowLimiter) {
  if (req.headers.has("cookie") || req.headers.has("origin")) return error(403, "host_only");
  const token = req.headers.get("authorization")?.match(/^Bearer ([^\s]{24,512})$/)?.[1];
  const host = token && await env.HOUSEHOLDS?.authorizedHost?.(token);
  if (!host || host.authorized !== true || !host.household.trim() || !host.installId.trim())
    return error(403, "authorization_required");
  const orders = await purchases(env, host.household);
  const order = orders[0];
  if (!order || orders.length !== 1 || order.status !== "active" ||
      !((recoveryEnd(order) ?? Date.parse(order.valid_until)) > Date.now())) return error(409, "membership_unavailable");
  const response = await handleActivate(new Request(req.url, {
    method: "POST", headers: { "cf-connecting-ip": clientIp(req), "content-type": "application/json" },
    body: JSON.stringify({ license_key: order.license_key, install_id: host.installId }),
  }), env, limiter);
  if (!response.ok) return response;
  const state = await response.json() as { status: string; valid_until: string };
  if (state.status !== "active" || !(Date.parse(state.valid_until) > Date.now()))
    return error(409, "membership_unavailable");
  return Response.json({ ...state, license_key: order.license_key }, { headers: privateHeaders });
}

const requestForm = `<form method="post" action="/membership/request-cancellation">
  <p>If you can't manage billing through Stripe, you can ask us to stop renewal. We'll review your request; renewal won't stop right away.</p>
  <button type="submit">Request cancellation</button></form>`;

// This path never contacts Stripe. Bind the request to the owner's sole
// reconciled purchase and keep one pending request across retries.
async function requestCancellation(env: Env, row: Purchase, logout: string) {
  const id = crypto.randomUUID();
  const created = await env.DB.prepare(`insert into cancellation_requests
    (id,received_at,account_email,license_id,status)
    select ?,?,c.email,l.id,'received' from licenses l join customers c on c.id=l.customer_id
    where l.id=? and not exists (select 1 from cancellation_requests
      where license_id=l.id and status='received')`)
    .bind(id, new Date().toISOString(), row.license_id).run();
  if (created.meta.changes === 1) {
    await recordBillingEvent(env.DB, { action: "cancellation_requested", actorKind: "sandbox_household_owner",
      licenseId: row.license_id, subscriptionId: row.subscription, outcome: "pending", requestId: id });
  }
  const receipt = await env.DB.prepare(`select id, received_at from cancellation_requests
    where license_id=? and status='received' order by received_at limit 1`)
    .bind(row.license_id).first<{ id: string; received_at: string }>();
  if (!receipt || !/^[a-f0-9-]{36}$/i.test(receipt.id)) throw Error("Missing request receipt");
  return page(`<p>Cancellation request received on ${new Date(receipt.received_at).toUTCString()}.
    Reference: ${receipt.id}. Renewal cancellation is pending review and has not been confirmed.</p>
    <a href="/membership">Return to membership</a>`, 202, logout);
}

export async function handleMembership(req: Request, env: Env, limiter: SlidingWindowLimiter) {
  const url = new URL(req.url);
  if (env.BEDE_ENVIRONMENT !== "staging" || !stripeKeyAllowed(env) ||
      url.protocol !== "https:" || url.origin !== env.PUBLIC_BASE_URL) return error(404, "unavailable");
  if (!limiter.check(clientIp(req), limit)) return rateLimitedResponse(limiter, clientIp(req), limit);
  const portal = url.pathname === "/membership/billing";
  const cancel = url.pathname === "/membership/request-cancellation";
  if (cancel && !env.SANDBOX_SESSIONS) return error(404, "unavailable");
  const host = url.pathname === "/v1/membership/activate";
  if (req.method !== (portal || host || cancel ? "POST" : "GET")) return error(405, "method_not_allowed");
  const logout = env.SANDBOX_SESSIONS ?
    '<form method="post" action="/membership/sign-out"><button type="submit">Sign out</button></form>' : "";
  let fallback = "";
  try {
    if (host) return await activate(req, env, limiter);
    if ((portal || cancel) && req.headers.get("origin") !== url.origin &&
        !(req.headers.get("origin") === "null" && req.headers.get("sec-fetch-site") === "same-origin"))
      return error(403, "wrong_origin");
    const cookie = req.headers.get("cookie")?.match(/(?:^|;\s*)__Host-bede=([^;]+)/)?.[1];
    const owner = cookie && await env.HOUSEHOLDS?.billingOwner?.(cookie);
    if (!owner || owner.adultVerified !== true || owner.role !== "household_owner" || !owner.household.trim())
      return page("<p>Sign in with the adult account you use for your family membership.</p>", 403, env.SANDBOX_SESSIONS ? '<a href="/membership/sign-in">Sandbox sign-in</a>' : "");
    const rows = await purchases(env, owner.household);
    const row = rows[0];
    if (!row || rows.length !== 1) return page(
      "<p>We couldn't find one membership for this account. If you just paid, refresh the page before trying to buy again.</p>", 409, logout);
    if (cancel) return await requestCancellation(env, row, logout);
    if (env.SANDBOX_SESSIONS) fallback = requestForm;
    const stripe = stripeClient(env);
    const sub = await stripe.subscriptions.retrieve(row.subscription);
    if (sub.livemode !== false || sub.id !== row.subscription || ref(sub.customer) !== row.customer ||
        sub.metadata.bede_operation !== row.operation || sub.metadata.bede_plan !== row.plan)
      throw Error("Subscription mismatch");
    const configuration = env.STRIPE_PORTAL_CONFIGURATION;
    if (!configuration?.startsWith("bpc_")) throw Error("Portal not configured");
    if (portal) {
      const session = await stripe.billingPortal.sessions.create({
        customer: row.customer, configuration, return_url: url.origin + "/membership",
      });
      const target = new URL(session.url);
      if (session.livemode !== false || session.customer !== row.customer ||
          session.configuration !== configuration || target.origin !== "https://billing.stripe.com" ||
          target.username || target.password) throw Error("Portal mismatch");
      return new Response(null, { status: 303, headers: { ...privateHeaders, location: target.href } });
    }
    const recovery = recoveryEnd(row);
    const end = recovery ?? Date.parse(row.valid_until);
    const active = row.status === "active" && end > Date.now();
    const renewal = sub.status === "canceled" ? "Subscription ended" :
      sub.status !== "active" ? "Review your payment status" :
      renewalStopped(sub) ? "Renewal is off" : sub.cancel_at ? "Cancellation scheduled" : "Renewal is on";
    const through = active ? new Date(end).toUTCString() : null;
    const label = recovery === null ? "Paid access through " : "Temporary renewal recovery access until ";
    return page(`<p><strong>${renewal}</strong></p>
      <p>${through ? label + through : "Paid access is not confirmed."}</p>
      <p>Computers linked to your membership: ${row.used} of ${row.max_activations}</p>
      <form method="post" action="/membership/billing">
      <button type="submit">Manage billing with Stripe</button></form>
      <p>View your bills, update your payment method, or manage renewal.</p>`, 200, (renewalStopped(sub) ? "" : fallback) + logout);
  } catch {
    return host ? error(503, "service_unavailable") :
      page("<p>We couldn't check your billing status. Please try again.</p>", 503, fallback + logout);
  }
}
