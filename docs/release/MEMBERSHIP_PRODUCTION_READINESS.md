# Bede membership: production readiness checklist

**Evidence snapshot:** December 26, 2026 (Central time). This checklist distinguishes a passing test, a hosted sandbox result, and authorization to sell. None of these substitutes for another.

## Candidate and existing code

- #1141: merged into the membership test branch; its changes were reconciled into #1138.
- #1138: merged into main by the owner, base commit `b138ed6e7d497d6e00b1d044fc8bac83c15b8476`.
- #1156: human, U.S. English membership copy and contributor guidance. Exact head `58dae1bed17e22867dcfc19550d6bebf12a88275`. Local: 759 licensing tests in 48 files, both TypeScript checks, nomenclature and diff checks passed. Check all CI and the current revision before merge.
- #1157: native installer workflow publishes the compact Standard bundle for dependent package builds even when the default target selection omits bundles. Local regression and related packaging tests passed; exact-head CI pending.
- Hosted sandbox evidence below was collected on the earlier approved stage revision `1b06f4c5b662aa040817c1047a74f386092f8073`, not #1156.

## 1. Payment and membership acceptance

| Scenario | Checked-in coverage | Hosted result / remaining work |
|---|---|---|
| Card decline, correction and payment | `routes/webhooks.test.ts`, `sync.test.ts` | Passed for $2,599 standard annual sandbox: unpaid issued nothing, paid issued one membership and one confirmation. |
| 3-D Secure | Settlement and order matching in `routes/webhooks.test.ts` | Passed real Stripe test challenge: no entitlement before completion; one after payment. |
| ACH delayed and canceled | `routes/webhooks.test.ts`, `sync.test.ts` | Passed: processing/unpaid, then cancellation; zero licenses and email, terminal state persisted. |
| ACH settles successfully | Same | Passed: pending/unpaid issued nothing; paid created one active membership and one delivery. |
| ACH fails after verification | Same | Passed: insufficient funds, amount received zero, Checkout unpaid, one order, zero licenses/deliveries and one terminal marker after cancellation. |
| Duplicate signed events and out-of-order delivery | `routes/webhooks.test.ts`, `checkout_tax.test.ts` | Distinct signed Stripe events reconciled to one membership; exact same signed event resend remains unverified on hosted staging. |
| Invalid signature / wrong provider mode | `routes/webhooks.test.ts`, `adapters/stripe.test.ts` | Unsigned hosted request returned 400; wrong-mode and tampering tested locally. |
| Amount, price, currency, customer or order mismatch; concurrent checkout | `checkout_tax.test.ts`, `routes/webhooks.test.ts`, `routes/storefront.test.ts` | Local fail-closed checks. Hosted pre-recorded order only; commercial checkout remains closed. |
| Membership email and access | `delivery.test.ts`, `staging-access.test.ts`, `routes/webhooks.test.ts` | One confirmation accepted by sender and received in controlled Gmail (Trash; Inbox placement not proved). New separate 10-minute sign-in code requires hosted acceptance on the new candidate. |
| Device activation / install cap | `routes/runtime.test.ts`, `routes/webhooks.test.ts` | Hosted API: first device and retry, second device, third rejected with 409, validation 200. Native signed app pairing on physical devices not proved by API calls. |
| Billing portal and cancellation | `routes/billing.test.ts`, `routes/cancel.test.ts`, `routes/webhooks.test.ts` | Hosted sandbox portal and Stripe renewal cancel/reinstate verified. Existing paid period preserved; test renewal left off. |
| Genuine renewal failure, seven-day access, 30-day founding recovery | `sync.test.ts`, `routes/webhooks.test.ts`, `sync_recovery.test.ts` | Local exact deadline and recovery tests. A genuine provider renewal and recovery on hosted staging are still open. |
| No-card 720-hour trial, abuse/reuse and conversion | `routes/trial.test.ts`, `routes/trial_retained_access.test.ts`, `conversion.test.ts`, `license/` | Local checks. Native production identity and hosted trial-to-paid journey remain open. |
| Refunds, disputes and replay | `adapters/stripe.test.ts`, `billing/holds.test.ts`, `sync_review*.test.ts`, `routes/webhooks.test.ts` | Local evidence only; staged wrapper does not process these provider events. Do not label as hosted reversal qualification. |
| Tax across 50 states and D.C. | `checkout_tax.test.ts` | Local 51-jurisdiction matrix; unresolved tax must block. Live provider tax/address-lock evidence not verified. |
| Deposit and $1,999 founding membership | `pricing.test.ts`, `checkout_tax.test.ts` | Both prices match sandbox catalog. Deposit cannot issue a license. First-100 policy and actual founding sale remain closed. |

The hosted results above were recorded at the earlier prices of $1,999 and $2,599. Entry 79 in [`DECISIONS.md`](../DECISIONS.md) replaced them, so the catalog match needs checking again at $4,849.20.

Repeat the local licensing checks from the repository, with locked dependencies installed:

```sh
cd license-server
npm ci
npm run typecheck
npx --no-install tsc -p tsconfig.test.json
npm test
```

For an authorized exact revision only, use Wrangler dry-run with the independently verified isolated staging configuration. Never use the default production deployment target. A dry-run is not a hosted verification.

Next staging exercise:
- [ ] Confirm eligible exact candidate, all CI green, isolated target/account/database, test-mode Stripe, closed checkout, previous version and rollback command.
- [ ] Reuse a known paid fictional order to request one new sign-in code; verify actual controlled mailbox delivery, one use, expiration, sign-out, denial for unknown reference, and host/session separation. Do not create a payment merely to exercise sign-in.
- [ ] Verify direct resend of an already processed signed event, if supported by the authorized Stripe test interface. Verify unchanged license and delivery counts.
- [ ] Qualify a genuine provider renewal failure and recovery without changing a production clock or charging live. Record both provider and D1 timestamps, exact deadlines and final fixture cleanup.

## 2. Household identity and native pairing

- [ ] Reconcile existing adult verification and authorization services; use opaque household IDs, not email, address or browser claims.
- [ ] Preserve the no-card Bede trial and keep any separate paid child-seat product outside the Bede membership authority.
- [ ] Implement and test the private `HOUSEHOLDS` resolver, verified adult billing session, independent host authorization, revocation, residence-review token and existing-license mapping.
- [ ] Prove native pairing and activation from supported signed installer builds using a fictional household. Confirm the browser receives no signed device license.
- [ ] Keep trial issuance and paid checkout closed until the production binding passes the negative and positive authorization cases.

## 3. Commerce preflight (no live sale)

- [ ] Read the authorized live Stripe account; confirm mode/account before any action. Current connected Stripe account list provides sandbox only.
- [ ] Compare live price lookup keys, product, annual USD $4,849.20 amounts, exclusive tax treatment, and product tax code with `pricing.json`; no live writes in this preflight.
- [ ] Record actual tax registrations and reviewed jurisdiction decisions, including 51/51 resolved classifications, in the existing configuration. Confirm provider calculation and locked address; unresolved states fail closed.
- [ ] Enforce the approved 100-household restriction and exact deposit cutoff. Reserve only after verified provider settlement; separate trial, temporary checkout hold, deposit, balance and entitlement. Do not assume unsettled business rules.
- [ ] Verify the production webhook version, scoped event set, signatures, restricted credential names, and billing portal terms, without logging credential values.
- [ ] Verify production health and checkout gate remain closed until final release review. As of this snapshot production health returned 200, checkout 503, Stripe/portal/tax code unset, 51 unresolved jurisdictions and deposit off.

## 4. Installer and operations

- [ ] Confirm the operator build run for main `b138ed6e` (11 successful jobs, 10 unexpired engineering artifacts) remains available; engineering availability is not notarization or physical qualification.
- [ ] Rebuild exact merged release candidate across Mac arm64/Intel, Windows x64, Linux AMD64/ARM64 and required offline/runtime bundles. Use explicit workflow targets including bundles and checks.
- [ ] Verify installer checksums, SBOMs, signing/notarization/trust and physical install coverage for distribution being offered. Do not describe unsigned engineering packages as trusted installers.
- [ ] Exercise activation, renewal access, offline behavior, uninstall/reinstall and migration/restore on authorized test data.
- [ ] Confirm production alert delivery, billing and email delivery retry visibility, failure escalation, backup recovery, staging/production separation and rollback. Staging reconciliation is never run because the isolated Worker has no schedules; production reconciliation is not configured. Strengthen the deployment and rollback checks to assert the membership schema and core health rather than treating health failure as a warning. Record exact previous version, schema compatibility and restoration procedure.

## 5. Final release gate

- [ ] All scoped PRs reviewed and merged only after exact-head test and CI success.
- [ ] Evidence attached for the real staged purchase, email, sign-in, native activation, recovery and settlement flows; document any explicitly accepted limitation separately.
- [ ] Production identity, commerce, tax and operations checks pass. No staging fixture, test key or credential is reused in production.
- [ ] Owner authorizes the exact production revision, release scope and live sales separately from staging. Deploy and verify with live checkout still closed first.
- [ ] Enable the approved offer only after the previous checks and verify monitoring; do not make a live charge without a separately authorized, appropriate purchase.

**Go/no-go:** production sales remain closed until the identity, commerce and release gates have actual evidence. A green CI run or a successful sandbox payment alone does not open sales.
