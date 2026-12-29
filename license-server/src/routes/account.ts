/**
 * A member's own pages (decision 74): sign in with an emailed code, see the
 * key, the paid-through date and the next renewal, change the card, pay an
 * overdue bill, cancel, or take back a payment Bede could not match.
 *
 *   GET  /account            the membership, or the sign-in form
 *   GET  /account/sign-in    the sign-in form
 *   POST /account/code       email a code to the address typed
 *   POST /account/verify     exchange the code for a one-hour session
 *   POST /account/sign-out
 *   POST /account/billing    Stripe's own page for cards and bills
 *   POST /account/end        end an overdue membership now
 *   POST /account/renew      turn renewal back on
 *   POST /account/refund     refund a payment that gave no membership or year
 *
 * Canceling inside 30 days and turning off renewal stay on the /cancel pages;
 * this page hands them the key. Everything here answers 503 until checkout is
 * open or somebody has bought, so a closed deployment sends no codes.
 */
import type Stripe from "stripe";
import { currentSubscription, checkoutState, recoveryEnd, ref } from "../billing/membership";
import { endUnpaidMembership, resumeRenewal } from "../billing/self_service";
import { dropUnchargedOrder, finishNow, refundRenewal, refundUnmatched, retryRefund, settleOrder, ungrantedRenewal, unmatchedPayment,
  UNMATCHED_WAIT_SECONDS, type Payment } from "../billing/payment_refund";
import { sendOperatorAlert } from "../alerts";
import { renewalBill, renewalStopped } from "../billing/subscription";
import { RECOVERY_DAYS, storefrontUrl } from "../config";
import { buyerSignInCode, createResendClient, formatInstantCentral, formatMoney } from "../email/resend";
import { buyerFor, CODE_MINUTES, normalizeBuyerEmail, redeemBuyerCode, sendBuyerCode, signOutBuyer, type Buyer } from "../identity/buyer";
import { DOWNLOAD_URL, SUPPORT_EMAIL } from "../onboarding";
import { dollars, type Plan } from "../pricing";
import { clientIp, networkOf, RATE_LIMITS, type SlidingWindowLimiter } from "../ratelimit";
import { stripeClient } from "../stripe_client";
import { syncSubscription } from "../sync";
import type { Env } from "../types";
import { createPortalSession } from "./billing";
import { busyPage, checkoutAvailable, licensingLayout, pageHeaders } from "./storefront";

/** Where a buyer goes after signing in. A closed list, never a typed address. */
const NEXT = { buy: "/checkout/family-annual", membership: "/account" } as const;
export type Next = keyof typeof NEXT;
const nextOf = (value: string | null): Next => (value === "buy" ? "buy" : "membership");

export const ACCOUNT_PATHS: Readonly<Record<string, "GET" | "POST">> = {
  "/account": "GET", "/account/sign-in": "GET", "/account/code": "POST", "/account/verify": "POST",
  "/account/sign-out": "POST", "/account/billing": "POST", "/account/end": "POST", "/account/refund": "POST",
  "/account/renew": "POST",
};

const esc = (text: string) => text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
  .replace(/"/g, "&quot;").replace(/'/g, "&#39;");

function page(title: string, body: string, options: { status?: number; script?: string; cookies?: string[] } = {}): Response {
  const headers = new Headers({ ...pageHeaders(), "cache-control": "private, no-store" });
  headers.set("content-security-policy", headers.get("content-security-policy")!
    .replace("form-action 'self'", "form-action 'self' https://billing.stripe.com"));
  for (const cookie of options.cookies ?? []) headers.append("set-cookie", cookie);
  return new Response(licensingLayout({ title: `${esc(title)} | Bede`, path: "none", body: `\n  <h1>${esc(title)}</h1>\n${body}`,
    ...(options.script ? { script: options.script } : {}) }), { status: options.status ?? 200, headers });
}

function seeOther(location: string, cookies: string[] = []): Response {
  const headers = new Headers({ location, "cache-control": "private, no-store" });
  for (const cookie of cookies) headers.append("set-cookie", cookie);
  return new Response(null, { status: 303, headers });
}

/** Open while Bede sells online, and for good once anyone has bought: closing
 * sales must never shut a member out. */
export async function accountsOpen(env: Env): Promise<boolean> {
  return checkoutAvailable(env) || (await env.DB.prepare("select 1 from membership_orders limit 1").first()) !== null;
}

const errorLine = (error?: string) => error ? `<div class="result on err" role="alert">${esc(error)}</div>` : "";

/** Step one: the email address. */
export function signInPage(next: Next, options: { status?: number; error?: string; plan?: Plan } = {}): Response {
  const buying = next === "buy";
  return page(buying ? "Buy Bede" : "Your membership", `
  ${options.plan ? `<p class="lede" id="price-line">${dollars(options.plan.amount_cents)} a year for up to six children, before tax.</p>` : ""}
  <p>${buying ? "First, tell us where to send your license key." : "Use the email address you bought Bede with."} We will email you a code.</p>
  ${errorLine(options.error)}
  <form class="lic-card" method="post" action="/account/code">
    <input type="hidden" name="next" value="${next}">
    <label for="email">Email address</label>
    <input id="email" name="email" type="email" autocomplete="email" required>
    <button class="cta" type="submit">Email me a code</button>
  </form>${buying ? "" : `
  <p class="fine">Can't get into your email? <a href="/cancel">Cancel with your license key</a>.</p>`}`, { status: options.status });
}

/** Step two: the code. */
function codePage(next: Next, email: string | null, options: { status?: number; error?: string; cookies?: string[] } = {}): Response {
  return page("Enter your code", `
  <p>${email ? `We emailed a code to <strong>${esc(email)}</strong>.` : "We emailed you a code."} It works for ${CODE_MINUTES} minutes.</p>
  ${errorLine(options.error)}
  <form class="lic-card" method="post" action="/account/verify">
    <input type="hidden" name="next" value="${next}">
    ${email ? `<input type="hidden" name="email" value="${esc(email)}">` : ""}
    <label for="code">Code</label>
    <input id="code" name="code" inputmode="numeric" autocomplete="one-time-code" maxlength="12" required>
    <button class="cta" type="submit">Continue</button>
  </form>
  <p class="fine">No email? Look in spam, or <a href="/account/sign-in?next=${next}">ask for a new code</a>.</p>`, options);
}

interface Member {
  id: string; status: string; revoked_by: string | null; valid_until: string; license_key: string;
  subscription: string; customer: string; due: number | null; stopped: number | null; ended: string | null; signed: number; refunding: number;
  /** The family's end of it is saved, and not all done yet. */
  ending: number;
}

/** Every paid license this buyer may see: bought by this household, or on the
 * address they proved. */
async function memberships(env: Env, buyer: Buyer): Promise<Member[]> {
  return (await env.DB.prepare(`select l.id,l.status,l.revoked_by,l.valid_until,l.license_key,
      l.external_subscription_id as subscription,l.external_customer_id as customer,r.due,n.stopped,e.status as ended,
      exists(select 1 from contract_cancellations x where x.license_id=l.id) as signed,
      exists(select 1 from unmatched_refunds u where u.subscription=l.external_subscription_id) as refunding,
      exists(select 1 from membership_endings m where m.subscription=l.external_subscription_id and m.reason<>'ended') as ending
    from licenses l join customers c on c.id=l.customer_id
    left join membership_recovery r on r.subscription=l.external_subscription_id
    left join membership_renewal n on n.subscription=l.external_subscription_id
    left join ended_subscriptions e on e.payment_provider='stripe' and e.external_subscription_id=l.external_subscription_id
    where l.tier='core' and l.payment_provider='stripe' and (lower(c.email)=? or exists (
      select 1 from membership_orders o where o.household=? and o.subscription=l.external_subscription_id))
    order by l.created_at desc limit 5`).bind(buyer.email, buyer.household).all<Member>()).results;
}

const date = (value: string | number) => `<strong>${esc(formatInstantCentral(new Date(value).toISOString()))}</strong>`;
const money = (r: { amount: number; currency: string }) => `<strong>${esc(formatMoney(r.amount, r.currency))}</strong>`;
const RECORDS = "You can still view and export your family's records in Bede.";
const buyAgain = (env: Env) => checkoutAvailable(env) ? `<a class="cta" href="${NEXT.buy}">Buy Bede</a>` : "";
const button = (action: string, fields: Record<string, string>, label: string, secondary = true) => `
    <form method="post" action="${action}">${Object.entries(fields).map(([name, value]) =>
      `<input type="hidden" name="${name}" value="${esc(value)}">`).join("")}
      <button${secondary ? ' class="secondary"' : ""} type="submit">${label}</button></form>`;

/** Stripe's page for one unpaid bill, or null. Never any other address. */
function billLink(sub: Stripe.Subscription | null): string | null {
  const invoice = sub?.latest_invoice;
  if (!invoice || typeof invoice === "string" || invoice.status !== "open" || !invoice.hosted_invoice_url) return null;
  const url = new URL(invoice.hosted_invoice_url);
  return url.origin === "https://invoice.stripe.com" ? url.href : null;
}

type Renewing = { kind: "checking" } | { kind: "refund" | "disputed"; payment: Payment } | { kind: "unknown" };

/** A renewal Stripe was paid for that is not on the license yet: finish it
 * now, or say what became of the money. Null: the year is on the license. */
async function paidRenewal(env: Env, row: Member): Promise<Renewing | null> {
  await syncSubscription(env, row.subscription, { actor: "customer_signed_in" });
  const now = await env.DB.prepare("select status,valid_until,license_key,revoked_by from licenses where id=?").bind(row.id)
    .first<Pick<Member, "status" | "valid_until" | "license_key" | "revoked_by">>();
  const state = await ungrantedRenewal(env, { ...row, ...now });
  if (!state) {
    Object.assign(row, now, { due: null, ending: 0 });
    return null;
  }
  if (state.kind === "disputed") return { kind: "disputed", payment: state.payment };
  if (Date.now() / 1000 - state.since < UNMATCHED_WAIT_SECONDS) return { kind: "checking" };
  return state.kind === "refundable" ? { kind: "refund", payment: state.payment } : { kind: "unknown" };
}

async function membershipCard(env: Env, row: Member): Promise<string> {
  let sub: Stripe.Subscription | null = null;
  let renewing: Renewing | null = null;
  if (!row.ended && !row.refunding) {
    sub = await stripeClient(env).subscriptions.retrieve(row.subscription, { expand: ["latest_invoice"] })
      .then((s) => (s.id === row.subscription && ref(s.customer) === row.customer ? s : null)).catch(() => null);
    const end = sub?.items.data[0]?.current_period_end;
    if (sub && end && renewalBill(sub) === "paid" && end * 1000 > Date.parse(row.valid_until)) {
      renewing = await paidRenewal(env, row).catch(() => ({ kind: "checking" as const }));
    }
  }
  const lines: string[] = [];
  const actions: string[] = [];
  const now = Date.now();
  const recovery = recoveryEnd(row);
  const overdue = !row.ended && (recovery !== null || row.revoked_by === "provider_dunning");
  const working = row.status === "active" && (recovery ?? Date.parse(row.valid_until)) > now;

  if (row.refunding && row.status === "active") {
    lines.push("This membership has ended.", RECORDS);
    actions.push(buyAgain(env));
  } else if (renewing) {
    lines.push(...{
      checking: ["We are checking your renewal payment. Please do not pay again. Refresh this page in a few minutes."],
      refund: ["Something went wrong with your renewal.", `You paid ${"payment" in renewing ? money(renewing.payment) : ""}, but we could not match it to your membership, so it was not renewed.`,
        checkoutAvailable(env) ? "Take a full refund, then you can buy again." : "You can take a full refund."],
      disputed: ["Your renewal payment is disputed, so your membership was not renewed. Your bank decides who gets the money."],
      unknown: ["We could not confirm your renewal payment, so your membership was not renewed. We have been told and are checking it. Please do not pay again.",
        `Questions? Write to <a href="mailto:${SUPPORT_EMAIL}">${SUPPORT_EMAIL}</a>.`],
    }[renewing.kind]);
    if (working) lines.push(`Lessons keep working until ${date(recovery ?? Date.parse(row.valid_until) + RECOVERY_DAYS * 86_400_000)}.`);
    if (renewing.kind === "refund") actions.push(button("/account/refund", { license: row.id }, "Refund my renewal", false));
    if (renewing.kind === "disputed") actions.push(button("/account/refund", { license: row.id }, "End my membership"));
    if (renewing.kind !== "refund") actions.push(button("/account/billing", { license: row.id }, "See bills"));
  } else if (row.ending && !row.ended && (row.status === "active" || overdue)) {
    // Nothing to pay or change: the 15-minute job finishes it.
    lines.push("We are ending this membership. It can take a few minutes. You do not need to do anything else.", RECORDS);
  } else if (row.status !== "active" && !overdue) {
    lines.push(row.revoked_by === "refund" ? "We refunded this membership, and it has ended."
      : row.revoked_by === "provider_cancelled" ? "This membership has ended."
      : `This membership is turned off. Write to <a href="mailto:${SUPPORT_EMAIL}">${SUPPORT_EMAIL}</a> to ask why.`, RECORDS);
    // One that was turned off may still be live at Stripe, so it cannot be bought again here.
    if (row.revoked_by === "refund" || row.revoked_by === "provider_cancelled") actions.push(buyAgain(env));
  } else if (row.ended) {
    lines.push("Your renewal was not paid.", working ? `Lessons keep working until ${date(recovery!)}.` : RECORDS);
    actions.push(buyAgain(env));
  } else if (overdue) {
    lines.push("Your renewal payment did not go through.",
      working ? `Lessons keep working until ${date(recovery!)}.` : `Lessons have stopped. ${RECORDS}`);
    const bill = billLink(sub);
    if (bill) actions.push(`<a class="cta" id="pay-bill" href="${esc(bill)}">Pay now</a>`);
    actions.push(button("/account/billing", { license: row.id }, "Change my card"),
      `<p class="fine">Don't want to renew? You can end your membership now. You will not owe this bill.</p>`,
      button("/account/end", { license: row.id }, "End my membership"));
  } else {
    const stopped = sub ? renewalStopped(sub) : row.stopped === 1;
    const price = sub?.items.data[0]?.price?.unit_amount;
    const over = Date.parse(row.valid_until) <= now;
    const cost = price ? ` at ${dollars(price)} plus tax` : "";
    if (row.signed) lines.push("You canceled this membership. Lessons keep working until your refund is complete.");
    else if (over && stopped) lines.push("Your paid year has ended. It will not renew.", RECORDS);
    else if (over) lines.push(`We are renewing your membership now${cost}.`);
    else lines.push(`You have paid for Bede until ${date(row.valid_until)}.`, stopped ? "It will not renew." : `It renews on that date${cost}.`);
    if (sub === null) lines.push("We could not check your renewal with Stripe just now. Refresh this page to try again.");
    if (sub?.status === "active" && stopped && !over && !row.signed) {
      actions.push(`<p>Changed your mind? If you turn renewal back on, it renews on ${date(row.valid_until)}${cost}.</p>`,
        button("/account/renew", { license: row.id }, "Turn renewal back on"));
    }
    actions.push(button("/account/billing", { license: row.id }, "Change card or see bills"),
      button("/cancel/view", { license_key: row.license_key }, row.signed ? "See my cancellation" : stopped ? "See cancellation choices" : "Cancel or turn off renewal"));
  }
  // A payment problem comes before the key the family already has.
  const needsAction = overdue || renewing !== null;
  const key = working && !row.ending ? `
    <h3>Your license key</h3>
    <p class="ref" data-key>${esc(row.license_key)}</p>
    <button type="button" data-copy>Copy key</button>
    <p>Install Bede, then paste this key when it asks. If Bede is already installed, open Parent Setup and find License.</p>
    <p><a class="text-link" href="${esc(DOWNLOAD_URL)}">Download Bede</a></p>` : "";
  return `<section class="lic-card"><h2>Family Membership</h2>
    ${lines.map((line) => `<p>${line}</p>`).join("\n    ")}
    ${(needsAction ? [...actions, key] : [key, ...actions]).join("\n    ")}</section>`;
}

const SCRIPT = `
sessionStorage.removeItem("bede-wait");
document.querySelectorAll("[data-copy]").forEach(function (button) {
  button.addEventListener("click", function () {
    var key = button.parentNode.querySelector("[data-key]");
    navigator.clipboard.writeText(key.textContent).then(function () { button.textContent = "Copied"; }, function () {
      getSelection().selectAllChildren(key);
    });
  });
});`;
/** Looks again every five seconds, for about two minutes, then says so. A
 * refresh by hand starts it again. */
const WAIT_SCRIPT = `
var tries = Number(sessionStorage.getItem("bede-wait") || 0);
if (tries < 24) { sessionStorage.setItem("bede-wait", tries + 1); setTimeout(function () { location.reload(); }, 5000); }
else {
  sessionStorage.removeItem("bede-wait");
  document.getElementById("wait-note").textContent = "This is taking longer than usual. Refresh this page in a few minutes. We will also email your key.";
}`;

type Settling = { kind: "none" } | { kind: "waiting" } | { kind: "unpaid" } | { kind: "unmatched"; payment: Payment }
  /** Lasting, and not something the family can put right. */
  | { kind: "unknown" };

/** Finish a purchase now instead of waiting for Stripe's notice. */
async function settle(env: Env, buyer: Buyer, rows: Member[]): Promise<Settling> {
  const bound = await currentSubscription(env, buyer.household);
  if (bound) {
    if (rows.some((row) => row.subscription === bound)) return { kind: "none" };
    await syncSubscription(env, bound, { actor: "customer_signed_in" });
    return { kind: "waiting" };
  }
  const state = await checkoutState(env, buyer.household);
  if (state.kind === "none") return state;
  if (state.kind === "open") return { kind: "unpaid" };
  if (state.kind !== "complete") return unknownPayment(env, buyer);
  if (state.subscription) await syncSubscription(env, state.subscription, { actor: "customer_signed_in" });
  if (await currentSubscription(env, buyer.household)) return { kind: "waiting" };
  const found = await unmatchedPayment(env, buyer.household);
  if (!found) return { kind: "none" };
  const { order, state: money } = found;
  if (money.kind === "refunded" || money.kind === "disputed") {
    // Already paid back, or a bank is deciding. Stripe's notice does this too.
    if (await settleOrder(env, order, money.payment)) await finishNow(env, money.payment.charge);
    return { kind: "none" };
  }
  if (Date.now() / 1000 - money.since < UNMATCHED_WAIT_SECONDS) return { kind: "waiting" };
  if (money.kind === "refundable") return { kind: "unmatched", payment: money.payment };
  if (money.kind !== "uncharged") return unknownPayment(env, buyer);
  await dropUnchargedOrder(env, order, money.subscription);
  return { kind: "none" };
}

/** A checkout Stripe calls finished whose payment cannot be read. A real
 * fault: the operator is told once. */
async function unknownPayment(env: Env, buyer: Buyer): Promise<Settling> {
  const order = await env.DB.prepare("select operation from reserved_membership_orders where household=? and subscription is null limit 1")
    .bind(buyer.household).first<{ operation: string }>();
  if (order) {
    const first = await env.DB.prepare("insert or ignore into membership_reviews(charge,reason) values (?,'payment not found')").bind(order.operation).run();
    if (first.meta.changes === 1 && await sendOperatorAlert(env, { subject: "Bede: a payment could not be found", lines: [
      `A family finished checkout, and their payment cannot be read back from Stripe. Order ${order.operation}. They see a page saying you are checking it.`,
    ] }) === "failed") {
      await env.DB.prepare("delete from membership_reviews where charge=? and reason='payment not found'").bind(order.operation).run();
    }
  }
  return { kind: "unknown" };
}

interface RefundRow { charge: string; amount: number; currency: string; state: "requested" | "started" | "complete" | "failed" | "disputed" }

/** Refunds of this household's orders, and of the memberships it may see. */
async function refundsFor(env: Env, buyer: Buyer, rows: Member[]): Promise<RefundRow[]> {
  return (await env.DB.prepare(`select u.charge,u.amount,u.currency,u.state from unmatched_refunds u
    left join membership_orders o on o.operation=u.operation
    where o.household=? or u.license_id in (select value from json_each(?)) order by u.requested_at desc limit 5`)
    .bind(buyer.household, JSON.stringify(rows.map((row) => row.id))).all<RefundRow>()).results;
}

function refundNote(r: RefundRow): string {
  const text = {
    requested: `We have your refund request for ${money(r)}. We are sending it to Stripe.`,
    started: `Your ${money(r)} refund has started. Stripe, our payment company, is processing it.`,
    complete: `Your ${money(r)} refund is complete. It may take your bank a few days to show it.`,
    failed: `Your ${money(r)} refund did not go through. We have been told. You can also try it again.`,
    disputed: `Your ${money(r)} payment is disputed, so your bank decides who gets the money. It gave you no membership.`,
  }[r.state];
  return `<div class="note"><p>${text}</p>${r.state === "failed" ? button("/account/refund", { charge: r.charge }, "Try my refund again") : ""}</div>`;
}

async function accountPage(env: Env, buyer: Buyer): Promise<Response> {
  let rows = await memberships(env, buyer);
  let settling: Settling;
  try {
    settling = await settle(env, buyer, rows);
  } catch (err) {
    console.error(`[license-server] membership page could not check a payment: ${err instanceof Error ? err.name : "error"}`);
    settling = { kind: "waiting" };
  }
  if (settling.kind === "waiting") {
    const before = rows.length;
    rows = await memberships(env, buyer);
    if (rows.length > before) settling = { kind: "none" };
  }
  // Before the refunds are read: this can start or finish one.
  const cards = await Promise.all(rows.map((row) => membershipCard(env, row)));
  const member = rows.some((row) => row.status === "active" && !row.ended && !row.refunding);
  // A finished refund is old news to a family that has a membership again.
  const refunds = (await refundsFor(env, buyer, rows)).filter((r) => !(member && r.state === "complete"));
  const top = settling.kind === "waiting"
    ? `<section class="lic-card lead" id="waiting"><h2>We are checking your payment</h2>
    <p id="wait-note">Your key will show here in a moment. If it does not, refresh this page in a few minutes. We will also email your key.</p>
    <p>Please do not pay again.</p></section>`
    : settling.kind === "unpaid"
      ? `<section class="lic-card lead"><h2>You have not paid yet</h2><a class="cta" href="${NEXT.buy}">Finish your payment</a></section>`
      : settling.kind === "unmatched"
        ? `<section class="lic-card lead" id="unmatched"><h2>Something went wrong with your payment</h2>
    <p>You paid ${money(settling.payment)}, but we could not match it to your order. You have no membership yet.</p>
    <p>Take a full refund, then you can buy again.</p>${button("/account/refund", {}, "Refund my payment", false)}</section>`
        : settling.kind === "unknown"
          ? `<section class="lic-card lead" id="unknown"><h2>We could not find your payment</h2>
    <p>You finished checkout, but we cannot find the payment. We have been told and are checking it. Please do not pay again.</p>
    <p>Questions? Write to <a href="mailto:${SUPPORT_EMAIL}">${SUPPORT_EMAIL}</a>.</p></section>`
          : "";
  // A card for an ended membership has its own Buy button.
  const none = rows.length === 0 && settling.kind === "none"
    ? `${refunds.length ? "<p>You have no membership now.</p>" : `<p>There is no membership for <strong>${esc(buyer.email)}</strong>. If you used another address, sign out and try that one.</p>`}${buyAgain(env)}` : "";
  return page("Your membership", `
  ${top}
  ${refunds.map(refundNote).join("")}
  ${none}
  ${cards.join("\n")}
  <section class="lic-card"><p class="fine">Signed in as ${esc(buyer.email)}.</p>${button("/account/sign-out", {}, "Sign out")}</section>`,
  { script: settling.kind === "waiting" ? WAIT_SCRIPT : SCRIPT });
}

const tryAgain = (status: number, text = "Nothing was changed. Please try again in a few minutes.") =>
  page("That did not work", `<p>${text}</p><a class="cta" href="/account">Go to my membership</a>`, { status });

export async function handleAccount(req: Request, env: Env, limiter: SlidingWindowLimiter): Promise<Response> {
  const url = new URL(req.url);
  const allowed = ACCOUNT_PATHS[url.pathname]!;
  if (req.method !== allowed) return Response.json({ error: "method_not_allowed" }, { status: 405, headers: { Allow: allowed } });
  const signingIn = ["/account/code", "/account/verify"].includes(url.pathname);
  const limit = signingIn ? RATE_LIMITS.sign_in : RATE_LIMITS.account;
  // A code can be asked for by anyone, so those count for the whole network.
  const from = signingIn ? networkOf(req) : clientIp(req);
  if (!limiter.check(from, limit)) {
    return busyPage(signingIn ? "/account/sign-in" : "/account", String(Math.ceil(limiter.retryAfterMs(from, limit) / 1000) || 60));
  }
  if (!(await accountsOpen(env))) {
    return page("Memberships are not open yet", "<p>You cannot buy or manage a membership online yet.</p>", { status: 503 });
  }
  const form = req.method === "POST" ? new URLSearchParams((await req.text()).slice(0, 10_000)) : new URLSearchParams();
  const get = (name: string) => (form.get(name) ?? "").trim();

  if (url.pathname === "/account/sign-in") return signInPage(nextOf(url.searchParams.get("next")));
  if (url.pathname === "/account/sign-out") return seeOther("/account", [await signOutBuyer(req, env)]);
  const next = nextOf(get("next"));
  if (url.pathname === "/account/code") {
    const email = normalizeBuyerEmail(get("email"));
    if (!email) return signInPage(next, { status: 400, error: "That email address does not look right." });
    const made = await sendBuyerCode(req, env, email, (code) => createResendClient(env).send({ to: email, ...buyerSignInCode(code) }));
    if (made.status === "sent") return codePage(next, email, { cookies: [made.cookie] });
    if (made.status === "limited") {
      const minutes = Math.ceil(made.waitSeconds / 60);
      const wait = minutes === 1 ? "1 minute" : minutes < 60 ? `${minutes} minutes` : minutes <= 90 ? "about an hour" : `about ${Math.round(minutes / 60)} hours`;
      // Only the browser that asked can use a code.
      return made.hasCode
        ? codePage(next, email, { status: 429, error: `Use the code we already emailed you. You can ask for a new one in ${wait}.` })
        : signInPage(next, { status: 429, error: `We cannot send another code yet. Try again in ${wait}.` });
    }
    return signInPage(next, { status: 502, error: "We could not send the email. Please try again in a few minutes." });
  }
  if (url.pathname === "/account/verify") {
    const session = await redeemBuyerCode(req, env, get("code"));
    if (session) return seeOther(NEXT[next], session.cookies);
    return codePage(next, normalizeBuyerEmail(get("email")), { status: 400, error: "That code did not work. Check it, or ask for a new one." });
  }

  const buyer = await buyerFor(req, env);
  if (!buyer) return signInPage("membership", { status: req.method === "GET" ? 200 : 401 });
  if (url.pathname === "/account") return accountPage(env, buyer);
  try {
    if (url.pathname === "/account/refund") {
      const seen = await memberships(env, buyer);
      let done: boolean;
      if (get("charge")) {
        done = (await refundsFor(env, buyer, seen)).some((r) => r.charge === get("charge")) && await retryRefund(env, get("charge"));
      } else if (get("license")) {
        const license = seen.find((member) => member.id === get("license"));
        done = !!license && await refundRenewal(env, license, "customer_signed_in");
        // Shows the membership as ended at once; the hourly check does it too.
        if (done) await syncSubscription(env, license!.subscription, { actor: "customer_signed_in" }).catch(() => null);
      } else {
        done = await refundUnmatched(env, buyer.household);
      }
      return done ? seeOther("/account") : tryAgain(409, "There is no payment to refund here. If you just paid, wait a few minutes.");
    }
    // Only a membership this buyer may see, never a typed customer or bill.
    const row = (await memberships(env, buyer)).find((member) => member.id === get("license"));
    if (!row) return tryAgain(404);
    if (url.pathname === "/account/end") {
      return await endUnpaidMembership(env, row.id, row.subscription, "customer_signed_in", "asked") !== "paid" ? seeOther("/account")
        : tryAgain(409, "This membership is not overdue. You can turn off its renewal instead.");
    }
    if (url.pathname === "/account/renew") {
      const running = row.status === "active" && !row.signed && !row.refunding && !row.ended && !row.ending && Date.parse(row.valid_until) > Date.now();
      return running && await resumeRenewal(env, row.id, row.subscription) ? seeOther("/account")
        : tryAgain(409, "This membership cannot be renewed. Nothing was changed.");
    }
    const portal = await createPortalSession(env, row.customer, `${storefrontUrl(env)}/account`);
    if (!portal.url || new URL(portal.url).origin !== "https://billing.stripe.com") throw Error("Portal mismatch");
    return seeOther(portal.url);
  } catch (err) {
    console.error(`[license-server] ${url.pathname} failed: ${err instanceof Error ? err.name : "error"}`);
    return tryAgain(503);
  }
}
