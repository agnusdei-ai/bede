/**
 * The first-30-days cancellation form and its result (decision 73).
 *
 * Opening a link or a page changes nothing: only the signed form does. The
 * credential travels in the form body, or in the link's fragment, which a
 * browser never sends. What the result page says comes from the stored row,
 * which moves only when Stripe has answered.
 */

import {
  CONTRACT_STATEMENT, advanceContract, contractEligibility, contractFor, signContract,
  type ContractRow, type Eligibility,
} from "../billing/contract_cancellation";
import { formatInstantCentral, formatMoney } from "../email/resend";
import { RATE_LIMITS, clientIp, type SlidingWindowLimiter } from "../ratelimit";
import { stripeKeyAllowed } from "../stripe_client";
import type { Env } from "../types";
import { identifyForContract, recordRequest, type IdentifiedSubscription } from "./cancel";
import { busyPage, licensingLayout, pageHeaders } from "./storefront";

const MAX_NAME = 200;
const MAX_FEEDBACK = 2000;

const esc = (text: string) => text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
  .replace(/"/g, "&quot;").replace(/'/g, "&#39;");

function page(title: string, body: string, status = 200): Response {
  return new Response(licensingLayout({ title: `${esc(title)} | Bede`, path: "none", body: `<h1>${esc(title)}</h1>\n${body}` }),
    { status, headers: { ...pageHeaders(), "cache-control": "private, no-store" } });
}

/** GET /cancel/link: where the emailed link lands. */
export function cancelLinkPage(): Response {
  return page("Cancel Bede", `<p>Nothing changes until you confirm.</p>
<form method="post" action="/cancel/view">
  <label for="token">Code from your email</label>
  <input id="token" name="token" required autocomplete="off" />
  <button type="submit">Continue</button>
</form>
<script>
  var code = location.hash.slice(1);
  if (code) { document.getElementById("token").value = code; history.replaceState(null, "", location.pathname); }
</script>`);
}

/** What the cancellation page shows. `signed`: the contract is already
 * canceled, so nothing else belongs on the page. */
export async function contractSection(env: Env, who: IdentifiedSubscription, credential: { field: string; value: string }): Promise<{ html: string; signed: boolean }> {
  const show = (html: string, signed = false) => ({ html, signed });
  if (!stripeKeyAllowed(env)) return show("");
  const earlier = await contractFor(env.DB, who.licenseId);
  if (earlier) return show(result(earlier), true);
  let can: Eligibility;
  try {
    can = await contractEligibility(env, who.licenseId, who.subscriptionId);
  } catch {
    can = { kind: "review" };
  }
  if (can.kind === "ended") {
    return show(`<p class="note">Your 30-day refund period ended ${esc(formatInstantCentral(can.deadlineIso))}.</p>`);
  }
  if (can.kind === "review") {
    return show(`<p class="note">Want a 30-day refund? We need to check your payment first. <a href="/cancel#request">Send a request</a>.</p>`);
  }
  return show(`<section class="lic-card"><h2>Cancel and get your money back</h2>
<p>Cancel by ${esc(formatInstantCentral(can.deadlineIso))} and we will refund the full <strong>${esc(formatMoney(can.amount, can.currency))}</strong> you paid, including tax.</p>
<ul>
  <li>We will not charge you again.</li>
  <li>Lessons keep working until your refund is complete.</li>
  <li>Your family's lesson records stay on your computer.</li>
</ul>
<form method="post" action="/cancel/contract">
  <input type="hidden" name="${credential.field}" value="${esc(credential.value)}" />
  <label><input type="checkbox" name="agree" value="yes" required /> ${esc(CONTRACT_STATEMENT)}</label>
  <label for="signed_name">Type your full name to sign</label>
  <input id="signed_name" name="signed_name" required maxlength="${MAX_NAME}" autocomplete="name" />
  <label for="feedback">Anything you'd like us to know or improve? (optional)</label>
  <textarea id="feedback" style="box-sizing:border-box;width:100%;font:inherit;padding:.7rem .9rem" name="feedback" rows="3" maxlength="${MAX_FEEDBACK}"></textarea>
  <button type="submit">Cancel my contract</button>
</form></section>
<h2>Or keep Bede this year and don't renew</h2>`);
}

function result(row: ContractRow): string {
  const money = `<strong>${esc(formatMoney(row.amount, row.currency))}</strong>`;
  const refund = {
    signed: `<p>We have your cancellation. Your ${money} refund has not started yet. We will keep trying, so please don't send it again.</p>`,
    refund_started: `<p>Your ${money} refund has started. It is not complete yet. Stripe, our payment company, is processing it.</p>`,
    refunded: `<p>Your ${money} refund is complete. It may take your bank a few days to show it.</p>`,
    refund_failed: `<p>We have your cancellation, but your ${money} refund did not go through. We are looking into it.</p>`,
    review: `<p>We have your cancellation. We need to check your payment before refunding ${money}.</p>`,
  }[row.state];
  return `<section class="lic-card">${refund}
<p>${row.renewal_stopped_at ? "We will not charge you again." : "We have not been able to turn off your renewal yet. We are still trying."} ${
    row.state === "refunded" ? "Lessons have stopped. You can still view and export your family's records in Bede." : "Lessons keep working until your refund is complete."}</p>
<p>${row.email_sent_at ? "We emailed you a confirmation." : "Keep this page as your record."}</p>
<p class="fine">Signed by ${esc(row.signed_name)}, ${esc(formatInstantCentral(row.signed_at))}<br>
Reference <span class="ref">${esc(row.id)}</span></p></section>`;
}

const finished = (row: ContractRow) =>
  page(row.refund_id && row.state !== "refund_failed" ? "Your contract is canceled" : "We have your cancellation",
    result(row), row.state === "signed" ? 202 : 200);

/** POST /cancel/contract: the signed form. */
export async function handleContractCancelPage(req: Request, env: Env, limiter: SlidingWindowLimiter): Promise<Response> {
  const ip = clientIp(req);
  if (!limiter.check(ip, RATE_LIMITS.cancel)) return busyPage("/cancel");
  const fields = new URLSearchParams(await req.text());
  const get = (name: string) => (fields.get(name) ?? "").trim();
  const back = `<p><a href="/cancel">Back</a></p>`;
  // Checked first, so an incomplete form does not use up the emailed link.
  const name = get("signed_name");
  if (get("agree") !== "yes" || !name || name.length > MAX_NAME || get("feedback").length > MAX_FEEDBACK) {
    return page("Something is missing", `<p>Check the box and type your full name. Nothing was changed.</p>${back}`, 400);
  }
  const who = await identifyForContract(env.DB, { token: get("token"), license_key: get("license_key") });
  if (!who) return page("We couldn't find your membership", `<p>Your link may have expired. Nothing was changed.</p>${back}`, 404);

  // Already signed: finish it, whatever this press sent.
  const earlier = await contractFor(env.DB, who.licenseId);
  if (earlier) return finished(await advanceContract(env, earlier));

  let can: Eligibility;
  try {
    if (!stripeKeyAllowed(env)) throw Error("Stripe unavailable");
    can = await contractEligibility(env, who.licenseId, who.subscriptionId);
  } catch {
    can = { kind: "review" };
  }
  if (can.kind === "ended") {
    return page("The 30 days have ended", `<p>They ended ${esc(formatInstantCentral(can.deadlineIso))}. You can still stop your renewal. Nothing was changed.</p>${back}`, 409);
  }
  if (can.kind === "review") {
    // Signed in good faith, so it is kept and the owner is told.
    const id = await recordRequest(env, { email: who.email, name, licenseId: who.licenseId, actorKind: who.actorKind,
      detail: "30-day cancellation signed; the payment could not be checked automatically" });
    return page("We have your request", `<p>We need to check your payment. Nothing is refunded or stopped yet. We will email you.</p>
<p class="fine">Reference <span class="ref">${esc(id)}</span></p>${back}`, 202);
  }
  const row = await signContract(env, { ...who, name, feedback: get("feedback") || null, eligible: can });
  return finished(await advanceContract(env, row));
}
