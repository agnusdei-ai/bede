/**
 * The first-30-days cancellation form and its result (decision 72).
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
import { RATE_LIMITS, clientIp, rateLimitedResponse, type SlidingWindowLimiter } from "../ratelimit";
import { stripeKeyAllowed } from "../stripe_client";
import type { Env } from "../types";
import { identifyForContract, recordRequest, type IdentifiedSubscription } from "./cancel";
import { licensingLayout, pageHeaders } from "./storefront";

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
  return page("Continue your cancellation", `<p>Nothing changes until you confirm on the next page.</p>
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

/** What the cancellation page shows above "cancel renewal". */
export async function contractSection(env: Env, who: IdentifiedSubscription, credential: { field: string; value: string }): Promise<string> {
  if (!stripeKeyAllowed(env)) return "";
  const signed = await contractFor(env.DB, who.licenseId);
  if (signed) return result(signed);
  let can: Eligibility;
  try {
    can = await contractEligibility(env, who.licenseId, who.subscriptionId);
  } catch {
    can = { kind: "review" };
  }
  if (can.kind === "ended") {
    return `<p class="note">The 30-day cancellation ended on ${esc(formatInstantCentral(can.deadlineIso))}. You can still cancel your renewal.</p>`;
  }
  if (can.kind === "review") {
    return `<p class="note">If you are in your first 30 days and want a refund, we need to check your payment first.
<a href="/cancel#request">Send us a cancellation request</a> and we will reply by email.</p>`;
  }
  return `<section class="lic-card"><h2>Cancellation agreement</h2>
<p>You can cancel for a full refund until <strong>${esc(formatInstantCentral(can.deadlineIso))}</strong>.</p>
<ul>
  <li>We will refund everything you paid: <strong>${esc(formatMoney(can.amount, can.currency))}</strong>, tax included.</li>
  <li>You owe us nothing more. We will not charge you again.</li>
  <li>You can use Bede until the refund goes through, which may be right away.</li>
  <li>Your family's records stay on your computer.</li>
</ul>
<form method="post" action="/cancel/contract">
  <input type="hidden" name="${credential.field}" value="${esc(credential.value)}" />
  <p><strong>${esc(CONTRACT_STATEMENT)}</strong></p>
  <label><input type="checkbox" name="agree" value="yes" required /> I agree. My family will not be enrolling in Bede</label>
  <label for="signed_name">Sign here: your full name (adult on the account)</label>
  <input id="signed_name" name="signed_name" required maxlength="${MAX_NAME}" autocomplete="name" />
  <label for="feedback">Anything you'd like us to know or improve? (optional)</label>
  <textarea id="feedback" style="box-sizing:border-box;width:100%;font:inherit;padding:.7rem .9rem" name="feedback" rows="3" maxlength="${MAX_FEEDBACK}"></textarea>
  <button type="submit">Cancel my contract</button>
</form></section>
<h2>Or only stop the renewal</h2>`;
}

function result(row: ContractRow): string {
  const money = esc(formatMoney(row.amount, row.currency));
  const refund = {
    signed: `<p>We have your signed cancellation. Stripe has not confirmed the refund of ${money} yet. We will keep trying; you do not need to send it again.</p>`,
    refund_started: `<p>Your refund of <strong>${money}</strong> has started. It is done when Stripe, our payment company, confirms it.</p>`,
    refunded: `<p>Stripe confirmed your refund of <strong>${money}</strong>. Your bank may take several business days to show it.</p>`,
    refund_failed: `<p>We have your signed cancellation, but Stripe could not complete the refund of ${money}. We need to look at it. You do not need to send it again.</p>`,
    review: `<p>We have your signed cancellation, but we need to check the payment before refunding ${money}. You do not need to send it again.</p>`,
  }[row.state];
  return `<section class="lic-card">${refund}
<p>${row.renewal_stopped_at ? "You owe us nothing more. We will not charge you again." : "Stripe has not confirmed that your renewal is stopped yet."}</p>
<p>${row.state === "refunded" ? "Your access has ended." : "You can use Bede until the refund goes through."} Your family's records stay on your computer.</p>
<p>${row.email_sent_at ? "We sent a confirmation to the address on your account." : "Keep this page as your record."}</p>
<dl><dt>Signed by</dt><dd>${esc(row.signed_name)}, ${esc(formatInstantCentral(row.signed_at))}</dd>
<dt>Reference</dt><dd class="ref">${esc(row.id)}</dd></dl></section>`;
}

const finished = (row: ContractRow) =>
  page(row.refund_id && row.state !== "refund_failed" ? "Your contract is canceled" : "We have your cancellation",
    result(row), row.state === "signed" ? 202 : 200);

/** POST /cancel/contract: the signed form. */
export async function handleContractCancelPage(req: Request, env: Env, limiter: SlidingWindowLimiter): Promise<Response> {
  const ip = clientIp(req);
  if (!limiter.check(ip, RATE_LIMITS.cancel)) return rateLimitedResponse(limiter, ip, RATE_LIMITS.cancel);
  const fields = new URLSearchParams(await req.text());
  const get = (name: string) => (fields.get(name) ?? "").trim();
  const back = `<p><a href="/cancel">Back to the cancellation options</a></p>`;
  // Checked first, so an incomplete form does not use up the emailed link.
  const name = get("signed_name");
  if (get("agree") !== "yes" || !name || name.length > MAX_NAME || get("feedback").length > MAX_FEEDBACK) {
    return page("Please complete the form", `<p>Nothing was changed. Type your full name and check the box, then press Cancel my contract.</p>${back}`, 400);
  }
  const who = await identifyForContract(env.DB, { token: get("token"), license_key: get("license_key") });
  if (!who) return page("We couldn't confirm your membership", `<p>Nothing was changed. The link may have expired.</p>${back}`, 404);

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
    return page("The 30 days have ended", `<p>The 30-day cancellation ended on ${esc(formatInstantCentral(can.deadlineIso))}. Nothing was changed. You can still cancel your renewal.</p>${back}`, 409);
  }
  if (can.kind === "review") {
    // Signed in good faith, so it is kept and the owner is told.
    const id = await recordRequest(env, { email: who.email, name, licenseId: who.licenseId, actorKind: who.actorKind,
      detail: "30-day cancellation signed; the payment could not be checked automatically" });
    return page("We have your request", `<p>We could not check your payment automatically, so nothing has been refunded or stopped yet. We will reply by email.</p>
<dl><dt>Reference</dt><dd class="ref">${esc(id)}</dd></dl>${back}`, 202);
  }
  const row = await signContract(env, { ...who, name, feedback: get("feedback") || null, eligible: can });
  return finished(await advanceContract(env, row));
}
