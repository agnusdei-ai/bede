# Payments under SOC 2

What a Type 1 and a Type 2 engagement will ask about the payment path, which
control answers each question, and where the evidence comes from. Written so
the gaps are visible before an auditor finds them rather than after.

This is control design and evidence mapping. It is **not** a compliance
opinion and does not assert an audit outcome: the service auditor decides
whether a control is suitably designed and whether it operated, and the
scope, the Trust Services Criteria in play and the final terms are for the
engagement and for counsel to settle.

Companion documents: `docs/PAYMENTS_AND_CANCELLATION.md` (the design),
`docs/INFORMATION_SECURITY_POLICY.md` (the written security program),
`docs/RETENTION_POLICY.md` (retention by category).

## 1. The difference that changes what we build

**Type 1 asks whether controls are suitably designed** at a point in time. A
design is mostly readable: the code, this document, and the tests that pin
each rule.

**Type 2 asks whether they operated** across a period — typically three to
twelve months. That is a different artifact. It is not a description of a
control, it is a *history*: every billing state change in the window, who
caused it, on what authority, and whether it took effect.

**Our four pre-existing billing tables could not produce that history**, and
the reason is structural rather than an oversight. `licenses`,
`webhook_events`, `cancellation_requests` and `trial_reminders` are
current-state or work-queue tables — rows get updated, and "what is true now"
is exactly what they are for. The evidence a Type 2 wants is the part that
gets overwritten.

So `billing_events` (migration `0005`, `license-server/src/audit/billing_events.ts`)
is the ledger: **append-only**, one row per change to what a customer is
charged, carrying `actor_kind` from a closed six-value vocabulary. That column
is the one the audit turns on — a cancellation by the customer over an emailed
link and one performed by an operator are the same change on different
authority, and a ledger that cannot tell them apart evidences nothing about
authorisation, which is most of what the control is.

Three properties, each asserted rather than intended
(`license-server/test/soc2_evidence.test.ts`):

- **Nothing in `src/` updates or deletes a ledger row.** A ledger the
  application can edit is not evidence, because what an auditor looks for is
  precisely what a bug or a convenience would remove.
- **Recording can never fail the action it records.** `record()` returns false
  rather than throwing. Evidence of a cancellation is worth less than the
  cancellation, and a ledger write that could roll back a confirmed change
  would turn an evidence mechanism into a way to charge somebody. A dropped
  row is a real audit gap and is logged as one.
- **Nothing identifying.** `actorDetail` takes a masked address or an operator
  label, never a licence key, token or card detail. An append-only table
  nobody deletes from is the worst possible place for a credential: a leak
  there is permanent by design.

## 2. Payment scenarios, and what evidences each

Status is the build state, not an audit verdict. "Evidence" is what a Type 2
sample would be drawn from.

| # | Scenario | Control | Evidence | Status |
| --- | --- | --- | --- | --- |
| 1 | New purchase | Signature verified before any write; the event only names a subscription, which is read back from Stripe (`subscriptions.retrieve`) and synced (`src/sync.ts`): only money that has arrived issues a licence: one is issued on the first sync that reads it `active` or `trialing` with its latest invoice `paid` (or nothing due), and otherwise answers `awaiting_payment` and issues nothing (a bank debit still processing), never for `incomplete`, and never for a subscription Stripe has reported `canceled` or `incomplete_expired` (`ended_subscriptions`); the entitlement comes from the subscription's `bede_plan` tag, never the price id, so a family on an older price is issued; the unique index on `(payment_provider, external_subscription_id)` makes a concurrent second sync a no-op; a cancellation synced at the same time records the ended row first and revokes by subscription id, the insert happens only while no ended row exists, and the issuing sync re-checks after its insert and revokes without emailing; a licence whose email never began is emailed by the next sync, and a failed send is retried by the delivery cron; checkout refuses a Stripe price whose amount, currency, interval, tax behavior or product tax code differs from `src/pricing.json` (no coupon is involved: the founding price is its own recurring price, DECISIONS.md entry 70); a failure after the claim releases it so the provider retries, and the hourly reconciliation syncs every Bede subscription regardless | `webhook_events` claim; `licenses` row; ledger `license_issued` (actor `provider_webhook`, `system_cron` or `operator`) with the same `operation_id` as the delivery row | Built; checkout not opened (`STRIPE_CHECKOUT_LOOKUP_KEYS` empty) |
| 2 | Renewal | The sync sets `valid_until` to the subscription's current period end and never moves it backwards, so a stale read cannot shorten access; the plan comes from the `bede_plan` tag, never a constant; only a revocation for a failed payment is lifted, when Stripe says `active` and the latest invoice is paid | Ledger `license_renewed` (actor of the caller) | Built |
| 3 | Failed renewal, retries pending | Dunning does not revoke while the provider will retry | Ledger `license_revoked` absent until dunning exhausted | Built; **grace policy undecided** |
| 4 | Dunning exhausted | `past_due` changes nothing while Stripe retries. `unpaid` revokes with `revoked_by = provider_dunning`, lifted only when an active read shows the latest invoice paid; `canceled` or `incomplete_expired` revokes with `provider_cancelled`, never lifted, and relabels a dunning revocation. An operator revoke or a policy revoke replaces either provider reason, so no later sync undoes it | Ledger `license_revoked` (actor `provider_webhook` or `system_cron`, or `operator` with the replaced reason in its detail) | Built |
| 5 | Cancellation of renewal | Write, then read back; three tiers; period-end not immediate | Ledger `renewal_cancelled` with `actor_kind`; `cancellation_requests` | Built |
| 6 | Cancellation the provider did not confirm | Recorded as `pending`, never reported as success | Ledger `renewal_cancelled`/`pending` + request id | Built |
| 7 | Cancellation by someone who cannot authenticate | Tier 3 records the request; touches no provider | Ledger `cancellation_requested`, actor `customer_unauthenticated` | Built |
| 8 | Trial issuance | One active trial per customer, enforced by a partial unique index | Ledger `trial_issued`; `licenses` row | Built |
| 9 | Trial conversion | Select → disclose → notice → 24h → card + authorization → convert | `trial_reminders.sent_at`; consent record | **Gate built; collection not** |
| 10 | Trial cancellation before first charge | Same three tiers; `cancel_at_period_end` on a trialing subscription prevents the charge | Ledger `renewal_cancelled` on a trialing subscription | Routes built; screen **refuses** until the trial-access policy is recorded — a conversion-launch blocker |
| 11 | Refund | Separate action from cancellation; never inferred from one. A refund places a **hold**, never an automatic revocation (owner decision pending; one line in `src/billing/refund_policy.ts`). The refund is remembered against the Stripe customer (`customer_billing_flags`), so a licence issued later for that customer (a stranded purchase the reconciliation recovers) is held and alerted too. A refund on another product sharing the Stripe account (a customer with no Bede licence and no subscription tagged with a Bede plan, or a charge with no customer) is ignored: no flag, no ledger row, no alert; when Stripe cannot say, it is recorded as before | Ledger `refund_received` + `license_hold_placed`; `licenses.hold_reason`; operator alert | Hold built; **refund terms and revocation policy undecided**; no promise can be made (§3) |
| 12 | Chargeback or dispute | `charge.dispute.created` places the same hold; a dispute whose charge cannot be read is recorded as unmatched; a dispute on another product's charge is ignored the same way as a refund | Ledger `dispute_opened` (`pending`/`customer_unresolved` when unmatched) + `license_hold_placed`; operator alert | Hold built; **revocation policy undecided** |
| 13 | Duplicate webhook delivery | `unique(payment_provider, external_event_id)` makes the claim the idempotency lock | `webhook_events` row count vs. provider delivery count | Built |
| 14 | Out-of-order delivery | Each event only prompts a read of the subscription's current state, so order does not matter; `valid_until` moves forward only; `canceled` and `incomplete_expired` are terminal and remembered | Ledger sequence by `occurred_at`; `ended_subscriptions` | Built |
| 15 | Fee change | Notice 7–30 days before, with cancellation information | Notice send records | **Not built** |
| 16 | Renewal reminder, annual term | Notice 15–45 days before renewal; annual reminder | Notice send records | **Not built** |
| 17 | Plan or cadence change | Not implemented. Proration is not inferred from any existing policy | — | **Not built** |
| 18 | Seat change | Seats are signed into the payload; a change is a re-issue | Ledger `license_issued` | Built (re-issue only) |
| 19 | Operator comp or manual issue | Token-authenticated; 503 when the token is unconfigured | Ledger `license_issued`, actor `operator` | Built |
| 20 | Operator revoke | Same; recorded as `revoked_by = operator`, which a later paid renewal does not undo, including on a licence already revoked for a failed payment (the reason is replaced); only an operator reinstate lifts it | Ledger `license_revoked`, actor `operator`; `license_reinstated`, actor `operator` | Built |
| 21 | Key re-delivery | Re-sends the STORED key; never re-mints | Operator API logs | Built |
| 22 | Provider outage | Honest 503 before the customer commits; tier 3 still works | Ledger gap + tier-3 rows | Built |
| 23 | Currency | Read from the provider's own price; never assumed | Disclosure record | Built |
| 24 | Tax | Checkout asks Stripe Tax what is owed at the billing address before a session is created (`src/tax.ts`); prices are before tax; only a taxed result or an established zero proceeds, and a zero with missing registration, an unresolved obligation, no reason or an unrecognised reason blocks, as does a failed calculation; the address is locked on the customer so Stripe Checkout taxes the same address; checkout refuses while `STRIPE_PRODUCT_TAX_CODE` is unset | Ledger `checkout_tax_decided` (destination, reasons, obligation, tax cents; `confirmed` or `refused`); session metadata `bede_tax_*` | Built; checkout not opened; product tax code, obligations and registrations not yet recorded; staging matrix NOT RUN |
| 25 | Abandoned checkout | No subscription, so nothing issued | Absence of a `webhook_events` row | Built |
| 26 | Paid but no licence | The licence follows Stripe's current state rather than the order of events: every subscription webhook, the operator's `POST /operator/subscriptions/:id/sync` and the hourly reconciliation read the subscription with `subscriptions.retrieve` and set the licence to match. The hourly run finds Bede's subscriptions with Stripe's search (ids only, every page), retrieves each before writing, and then retrieves every active Stripe-linked licence the search did not return; a subscription that cannot be synced or checked is written to the ledger as `subscription_check_failed` with an operation id and the run is `partial`. A webhook for a subscription that already has a licence acts on it even when the plan tag is gone; a subscription with no tag and no licence stores nothing | `reconciliation_runs`; ledger `subscription_check_failed` rows and their `operation_id` (`GET /operator/operations/:id`); operator alerts (counts and operation ids only) | Built |
| 27 | Renewal paid for a revoked licence | The licence stays revoked; the paid term is recorded; the operator is emailed to refund or reinstate | Ledger `license_renewed` with outcome `refused` | Built |
| 28 | Reconciliation cannot reach Stripe, or cannot finish | A mismatched key is `unavailable` (`stripe_mode_mismatch`) and calls nothing; a 401 or 403 is `unavailable` (`stripe_permission_denied`); a failed first request is `error`; a run that did not cover everything is `partial` with its reason (`stripe_request_failed`, `stripe_list_truncated`, `sync_failed`); none is a clean run, and each is alerted once a day for as long as it lasts (keyed on a SENT alert, a `reconciliation_runs` row with scope `stripe_alert`) | `reconciliation_runs` by outcome and `detail_code`; `/v1/health` `info.last_stripe_reconciliation` | Built |
| 29 | Test-mode email from a public staging page | Staging writes only to `EMAIL_RECIPIENT_ALLOWLIST`, and no deployment sends to a reserved domain such as the committed `.invalid` placeholder; a refused send is recorded as `refused`, never as sent. Staging refuses production's signing key, and its data older than 14 days is purged daily (`BEDE_ENVIRONMENT=staging` only). On staging an unset or empty allowlist refuses every send, and `/v1/health` fails (`email_allowlist_restricted`) | `license_deliveries.status = refused`; `/v1/health` | Built |
| 30 | Webhook in an old API version | Refused with a 400 naming the version before anything is written | Provider's delivery log; Worker error log | Built |
| 31 | Stripe mode does not match the deployment | Every Stripe call goes through `src/stripe_client.ts`, which refuses a key in the other mode before anything is sent (production live, staging test), and a source scan keeps it the only place a client is made; the webhook refuses an event in the other mode with 400 `stripe_mode_mismatch` before anything is written; `/v1/health` fails `stripe_key_mode_matches` on a mismatched key | Provider's delivery log; `/v1/health`; `reconciliation_runs` (detail `stripe_mode_mismatch`) | Built |
| 32 | Family manages billing | `POST /v1/billing/portal` takes the licence key, opens a Stripe Customer Portal session for that subscription with the configured portal (`STRIPE_PORTAL_CONFIGURATION`: cancel at period end, no proration refunds, plan switching off), and answers an unknown key exactly as the cancellation routes do | Stripe's portal session and subscription logs; the sync that follows each change | Built |
| 33 | Family asks for its key again | `POST /v1/key/resend` answers at once and does the lookup in the background, emails each active key only to the address on file, at most once per licence every 15 minutes (`key_resends`), and answers the same whether or not the address matched | `license_deliveries` attempts; `key_resends.last_sent_at` | Built |
| 34 | Operator resync | `POST /operator/subscriptions/:id/sync` runs the same sync step, token-authenticated; safe to repeat | Ledger rows with actor `operator` | Built |

## 3. Three promises nobody has decided to make

`license-server/src/promises.ts` exists because an unresolved policy is
dangerous in a particular way: **the friendly thing to write is the promise.**
A customer cancelling wants to hear that they keep their trial, that they will
be refunded, that they drop to Community rather than to nothing. A sentence
saying so reads as good service and gets written — by a person or by a model —
long before anyone rules on whether it is true, and by the time it is noticed
it is in a customer's inbox. For an audit it is worse than a gap, because a
representation that does not match the system is a finding rather than a
to-do.

So each is something that must be **affirmatively recorded** before it can be
made, and the default is that it cannot:

| Promise | What it would say | Authorised |
| --- | --- | --- |
| `community_downgrade` | Access drops to Community rather than to nothing | No |
| `immediate_refund` | Money comes back, now or automatically | No |
| `retained_trial_access` | Trial lessons continue to the original expiry after cancelling | **Yes** (owner ruling 2026-10-12) |

Two halves, because a predicate only helps code that asks it:

- **`mayPromise()`** gates code. `ADOPTED_PROMISES` is the value the product
  runs on: exactly `retained_trial_access` is true. `NOTHING_PROMISED` remains
  the all-false baseline the pure decision layer defaults to.
- **`unresolvedPromisesIn()`** reads rendered text and names which promise it
  found, because when a promise appears it appears in **copy**. The suites run
  it over every email and the storefront.

The refund pattern is deliberately blunt and catches the word at all, which
means it catches the sentence the product genuinely needs — *"cancelling
renewal does not automatically refund your current payment"*. That is resolved
by recognising the negation, not by narrowing the pattern: a narrower one
would also stop catching "we will refund you". Scanning is per sentence, so a
disclaimer cannot shelter a promise in the paragraph beside it.

Two source scans close the route that changes no copy at all: exactly one
shipped file (`billing/subscription.ts`, which reads the per-subscription
`trial_end`) may construct a `continues_until` trial-access policy, and none
may set `refundPolicyApplies: true`. **Declaring** the variant and **constructing** it
are different acts and only the second makes a promise, so the union keeps the
variant — a guard asserts that too, since deleting it would make the policy
unimplementable rather than unmade, and nothing else would notice.

## 4. What is still open, and what each blocks

| Open | Blocks |
| --- | --- |
| The live Stripe prices carrying the lookup keys in `src/pricing.json` | Scenarios 1, 9, 17 |
| Grace period for a failed renewal | Scenario 3 |
| Refund terms | Scenario 11, and the `immediate_refund` authorisation |
| Automatic revocation on a refund or dispute | Scenarios 11 and 12 (today a hold; turning it on is one line) |
| Community eligibility after paid access ends | The `community_downgrade` authorisation |
| Billing-boundary remediation | Scenario 6's operator procedure |
| Where consent records live, and for how long | Scenario 9 |

## 5. Evidence to assemble before the engagement

Beyond `docs/PAYMENTS_AND_CANCELLATION.md` §9's functional list. The licence
state behind every sample is set by one step, `syncSubscription`
(`license-server/src/sync.ts`), from the subscription's state in Stripe as it
is read back, so a sample of licences can be compared directly with Stripe's
subscriptions for the same period.

1. The migration history, showing when each billing table came into being.
   The `fulfilments` table (0008) is kept with its rows as the record of
   purchases fulfilled before the sync model; nothing writes it after 0010.
2. A ledger export for the period, by `action` and by `actor_kind`.
3. Reconciliation of `webhook_events` row count against the provider's own
   delivery count for the period — the test for scenario 13.
3a. Every `subscription_check_failed` ledger row in the period (a subscription
   the reconciliation could not sync or check), with how it was resolved, and the
   `reconciliation_runs` rows for the period (scenarios 26 and 28). A period
   with no `unavailable` or `partial` run is the one to check was really
   exercised (the caution below).
4. Every `pending` ledger row in the period, with how each was resolved.
   An unresolved one is the finding; a resolved one is the control working.
5. The operator-token custody record, and who held it.
6. Change management for this service: every merge is a squash to `main`,
   `main` is the release, and CI must be green — the branch protection
   configuration is the artifact.
7. This document's own git history, which is when each control was designed.

One caution worth stating. **A control is evidenced by its failures as much as
its successes.** A period with no `pending` rows and no refused requests
usually means the paths were never exercised, not that they worked; a sample
drawn from such a period demonstrates design and not operation. Exercising
each path deliberately, and keeping the record, is part of preparing rather
than an afterthought.
