# License Server Setup — the operator's runbook

One-time setup for the self-serve storefront: a family pays (or starts a
trial) with no human in the loop — Stripe checkout, a signed license issued
and emailed automatically, the key pasted once into the app. After this
runbook, the operator's role is support, not fulfillment.

This covers the **operator side**: one Cloudflare Worker with a D1 database
(the License Server), living in this repo at `license-server/`, plus the
Stripe, Resend, and keypair accounts it drives. The family's side —
installing, pasting the key, what the License card shows — is
[`PRODUCTION_SETUP.md`](PRODUCTION_SETUP.md). Why the service exists and the
architecture decisions behind it: [`LICENSE_SERVER_DESIGN.md`](LICENSE_SERVER_DESIGN.md).
What is for sale at launch: [`DECISIONS.md`](DECISIONS.md) entry 35 — the
annual Family Membership ($4,849.20 a year, before tax, up to six children; the
first 100 founding families keep their price while they renew;
[`DECISIONS.md`](DECISIONS.md) entry 79) and a free 30-day
no-card trial, self-serve; the published $449 monthly price has no checkout; Co-op and Network
keep selling through the manual runbook in [`SELLING_BEDE.md`](SELLING_BEDE.md).

## Inspect the deployed production version

`license-server/wrangler.jsonc` identifies `licensing.agnusdei.ai` as the
custom domain of the Cloudflare Worker `bede-license-server`, not a Pages
project. To inspect it without deploying, an existing unattended runner can
inject these values at runtime:

- `BEDE_CF_ACCOUNT_ID`: the Cloudflare account ID containing the Worker.
- `BEDE_CF_INSPECTION_TOKEN`: an existing Cloudflare API token with **read-only**
  access to Worker custom-domain and deployment metadata in that account.

The repository's GitHub Actions convention injects credentials from GitHub
Actions secrets into environment variables; no inspection workflow or secret
is provisioned here. An operator must verify that a suitably scoped read-only
token and the account ID are available before arranging injection. Do not use
a deployment token or any other write-capable credential. Do not put either
value in a committed file, command argument, log, or evidence artifact.

With those variables already injected, run from the repository root:

```bash
python3 scripts/inspect_license_deployment.py
```

The script makes only Cloudflare API GET requests, refuses redirects, verifies
the enabled production domain belongs to the expected Worker, and reports
the deployment Cloudflare identifies as actively serving traffic. Its
allowlisted JSON contains the Worker, domain, deployment ID, deployment time
and status. The deployments API does not expose a structured source commit;
`source_sha` is null and provenance is `unavailable`, not inferred from the
repository or a deployment message. This status is not a health check, release
approval, or proof of a particular source revision. Missing configuration,
insufficient permissions, an unexpected domain, or an API error returns only
`credential_or_configuration_unavailable` and a nonzero exit status. No
production inspection has been run by adding this script.

## Open the $4,849.20 checkout

The standard family plan is built and ships closed ([`DECISIONS.md`](DECISIONS.md)
entry 74). A family buys, gets its key, renews, changes a card, pays a failed
renewal, finds a lost key, cancels and is refunded with no one at Bede
involved. The founding price and the deposit stay closed whatever is set.

| Page | What a family does there |
|---|---|
| `/checkout/family-annual` | Enters an emailed code, checks the adult box, gives a billing address, sees the total with tax, goes to Stripe |
| `/account` | Sees the key and the paid-through date, changes a card, turns renewal back on, pays an overdue renewal, stops an overdue membership, takes back a payment or renewal that could not be matched, retries a refund that failed |
| `/cancel` | Cancels for a refund in the first 30 days, or stops renewal after that |

**Do these in order, first on staging with test keys, then live.** Each row is
one setting.

| # | Where | Set |
|---|---|---|
| 1 | D1 | Apply every migration, through `0015_family_checkout.sql`, before the code is deployed |
| 2 | Stripe, Products | One yearly price at $4,849.20 with lookup key `bede_family_annual`, tax behavior "exclusive", and the product's tax code |
| 3 | Stripe, Tax | Active, with a registration in each state where tax must be collected |
| 4 | Stripe, Customer portal | A configuration with card update and invoice history on, cancellation at the end of the period, no proration, no plan switching (section 1) |
| 5 | Stripe, Webhooks | The endpoint and every event in section 1's table |
| 6 | Stripe, Billing, failed payments | Retry for at least 7 days, then cancel the subscription. Stripe's own customer emails may stay off, because Bede sends its own |
| 7 | Secrets | `STRIPE_SECRET_KEY` (live, with section 1's permissions), `STRIPE_WEBHOOK_SECRET`, `RESEND_API_KEY`, `RESEND_FROM_ADDRESS`, `ED25519_PRIVATE_KEY` |
| 8 | `vars` | `PUBLIC_BASE_URL`, `OPERATOR_ALERT_EMAIL`, `STRIPE_PRODUCT_TAX_CODE`, `STRIPE_PORTAL_CONFIGURATION` (`bpc_...`) |
| 9 | `vars` | `TAX_COLLECTION_REQUIRED_STATES` and `TAX_NO_OBLIGATION_STATES`. A state in neither list cannot buy |
| 10 | `.github/workflows/license-server-deploy.yml` | Its preflight and smoke check refuse a deploy that opens checkout. Change them in the same pull request as step 11 |
| 11 | `vars` | `STRIPE_CHECKOUT_LOOKUP_KEYS` to exactly `bede_family_annual`. **This opens sales.** With a second family key listed too, nothing is sold |

Then open `GET /v1/health`. It must answer 200, with `stripe_prices`,
`stripe_tax_active`, `product_tax_code`, `portal_configuration` and
`schema_0015` all true.

**To close sales,** empty `STRIPE_CHECKOUT_LOOKUP_KEYS` and deploy. No one can
buy, and every member keeps `/account`, `/cancel`, renewals and keys.

`license-server/test/family_journey.test.ts` walks the whole path against a
mock Stripe and mail. It has not been run against Stripe itself. Do one
purchase, one declined renewal and one refund on staging before step 11.
Staging runs `/account` and `/cancel` too, and sells what its own
`STRIPE_CHECKOUT_LOOKUP_KEYS` names.

**What still reaches the operator** is one alert each for: a payment that does
not match its order, a finished checkout whose payment cannot be read back, a
key email that failed six times, a renewal email that failed 12 times (it is
still being tried), a refund Stripe could not complete, and a refund the
cancellation form cannot decide (entry 73). In all but the second and the last
the family already has a way forward on `/account`.

**Do the sections in order.** The keypair handover (next section) is first
because everything downstream signs with it, and it is the one step that
gets more expensive the longer it waits.

## Before anything: which private key pairs with the embedded public key?

Licenses are Ed25519-signed. Every Bede install verifies against
`PUBLIC_KEY_PEM`, embedded in `homeschool-api/core/licensing.py`; the
matching **private** key is what signs every license this server issues.
The public key is not a secret; the private key mints licenses at any tier,
seat count, and expiry, without limit. **Setting up the server means moving
that private key from wherever it lives today (an offline medium on the
operator's machine) into a Workers Secret.** That custody change is the
deliberate trade this whole service makes for automation — see
`LICENSE_SERVER_DESIGN.md` §8.

First, prove you still hold the private half that matches the embedded
public key — with the same procedure
[`SELLING_BEDE.md`](SELLING_BEDE.md) uses before a first sale:

```bash
cd homeschool-api
python scripts/issue_license.py --tier trial --licensee "keypair check" \
    --seats 1 --days 1 --private-key /path/to/your/private.pem
```

Then verify the printed `LICENSE_KEY` string with the unmodified verifier:

```python
from core.licensing import verify_license
verify_license("<paste the LICENSE_KEY string>")
```

- **If it verifies** — that key file is the production signing key. Use it
  for `ED25519_PRIVATE_KEY` in section 4. Pairing is proven by this
  sign-and-verify check, not by a filename; a key file whose lineage you
  cannot reconstruct is worthless if it fails this test, and trustworthy if
  it passes.
- **If it does not verify** — the embedded public key belongs to a keypair
  you no longer hold. Generate a new one
  (`python scripts/generate_license_keypair.py`, which prints both halves
  once and stores neither), paste the printed public key into
  `PUBLIC_KEY_PEM`, and ship that change like any other. **Shipping a new
  public key invalidates every license signed by the old one.** With no
  licenses issued, that costs nothing. With licenses already in the field,
  that is the migration described in [Rotation](#rotation-event-driven-not-scheduled)
  below — do it deliberately, not as a side effect of this setup.

The key `generate_license_keypair.py` prints is a PKCS#8 PEM
(`-----BEGIN PRIVATE KEY-----`). That exact format is what the Worker's
`ED25519_PRIVATE_KEY` secret expects — the Worker imports it via WebCrypto
(the one port detail [`LICENSE_SERVER_DESIGN.md`](LICENSE_SERVER_DESIGN.md)
§5 flags, proven by a committed cross-language test vector in the Worker's
own tests: a string the Worker signs must verify under the unmodified
`core/licensing.py`).

## 1. Stripe: product, price, webhook

Stripe is the only configured payment rail at launch — checkout is one
path, never a processor picker (`LICENSE_SERVER_DESIGN.md` §6.1). **Do all
of this in Stripe test mode first, against the staging Worker** (section 3a),
verify end to end in section 6, then repeat the same steps in live mode for
production. Staging and production are separate Workers with separate
databases, so no test purchase ever lands in the production database.

**The mode must match.** A test-mode price only works with a test-mode key
(`sk_test_` or `rk_test_`), and a live price only with a live key. Bede cannot
check the price's mode offline: a mismatch shows up only when Stripe refuses
the checkout at the moment a family is paying. It does check the key against
`BEDE_ENVIRONMENT`: `GET /v1/health` answers 503 with
`stripe_key_mode_matches: false` when production holds a test key or staging a
live one, and the webhook refuses (400 `stripe_mode_mismatch`) any event in
the other mode, so a test-card checkout cannot mint a production licence.
With a key in the wrong mode the storefront offers no checkout and the
reconciliation does not call Stripe at all (its hourly run is recorded
`unavailable` with `stripe_mode_mismatch` and alerted), so a test key on
production cannot issue licences for test-card invoices by that route either.
After every deploy, open `GET /v1/health` and check it answers 200 and that
`info.stripe_key_mode` says `test` on staging and `live` on production.

1. **Product + prices.** Every Bede price lives in one file,
   `license-server/src/pricing.json`: plan id, label, cadence, amount in
   cents, currency, children, Stripe lookup key, and whether checkout may sell
   it. Checkout has two yearly Family plans and no monthly one (DECISIONS.md
   entry 79): the **founding** plan, **$4,849.20 USD per year**, kept
   while a founding household renews continuously, and the **standard**
   plan, **$4,849.20 USD per year**, for every household after the first 100.
   Every price is before tax. School plans are sold by inquiry and have no
   Stripe price. In the Stripe dashboard, create one product, "Bede Family
   Membership", with a recurring yearly price for each plan, each with
   **tax behavior "exclusive"** (before tax), and give each price the
   **lookup key** pricing.json names for it: `bede_family_founding_annual`
   for the founding price ($4,849.20, every year), `bede_family_annual` for the
   standard price ($4,849.20). **There is no coupon.** The founding price is its
   own recurring price, so a founding household's renewals stay at $4,849.20
   without a discount being reapplied (entry 70; that this behaves as
   intended across renewals is subject to engineering verification in Stripe
   test mode, which has not been run). `GET /v1/health` fails while the
   founding checkout is listed and its price is missing, a different
   amount, or not yearly (`founding_price`). If the account still has the
   `bede_family_first_year` coupon from the earlier introductory model,
   nothing reads it; archive it.
   **Existing subscriptions are never re-priced**: nothing in the Worker
   updates a subscription's price, and a subscription bought before this
   change keeps its own terms. Nothing about a price id goes into this repository: checkout
   finds the price by its lookup key. To change a price, create the new price
   in Stripe, move the lookup key to it ("transfer lookup key" in the
   dashboard), and change the amount in pricing.json in the same release.
   `GET /v1/health` fails while the live price for an open lookup key differs
   from pricing.json in amount, currency, cadence, tax behavior or product tax
   code, and names the lookup key, and checkout refuses (503) to open a
   session on such a price.

   **What a licence carries comes from the plan, never from the price.**
   Checkout writes the plan id into the subscription's metadata as
   `bede_plan`. The licence is issued from that tag, so a family who bought
   on an older price is still issued and renewed. A subscription with no
   `bede_plan` tag belongs to another product on the same Stripe account and
   nothing is stored for it. That mapping is code reviewed with the rest of
   the Worker, never user input: the explicit-mapping rule of
   [`DECISIONS.md`](DECISIONS.md) entry 28.
2. **Stripe Tax (required before checkout opens).** See "Tax at checkout"
   below. Checkout works out tax at the family's billing address before it
   sends them to Stripe, and refuses while the setup is incomplete.
3. **Webhook endpoint.** In the Stripe dashboard (Developers → Webhooks),
   add an endpoint pointing at the deployed Worker:
   `https://<your-worker-subdomain>.workers.dev/v1/webhooks/stripe`
   (use the URL printed by section 5's deploy; if you deploy a custom
   domain, use it). **Set the endpoint's API version to `2025-03-31.basil` or
   later.** From that version an invoice names its subscription under
   `parent.subscription_details`; the Worker refuses an older payload with a
   400 naming its version (and Stripe keeps retrying, so the dashboard shows
   it) rather than reading it as an empty subscription and issuing nothing.
   Subscribe it to these events:

   | Stripe event | What the server does with it |
   |---|---|
   | `checkout.session.completed` | Sync the checkout's subscription |
   | `checkout.session.async_payment_succeeded` | Sync the subscription once a delayed payment (a bank debit) clears. Subscribe to it even if only cards are switched on |
   | `invoice.paid` | Sync the invoice's subscription |
   | `invoice.payment_failed` | Sync the invoice's subscription |
   | `customer.subscription.created` | Sync the subscription |
   | `customer.subscription.updated` | Sync the subscription |
   | `customer.subscription.deleted` | Sync the subscription |
   | `charge.refunded`, `refund.created`, `refund.updated` | Read the charge, payment, invoice and refunds. A confirmed full refund ends only that current subscription and its license. Partial or pending refunds require review. |
   | `refund.failed` | Reopen the case for review without charging again or automatically restoring access. |
   | `charge.dispute.created` | Review the affected charge. Never hold a different subscription on the same customer. |
   | `invoice.created` | A renewal invoice was drafted (billing reason `subscription_cycle`) for a subscription sold with tax at checkout (it carries the `bede_tax_*` record; one sold before is not judged): its tax is checked with the checkout rules, using the state Stripe reports for a line where it reports one and the invoice's address otherwise; one that does not pass is recorded (`renewal_tax_flagged`) and the operator is alerted. Nothing is changed automatically. Any other drafted invoice is acknowledged and ignored |

   The first `invoice.paid` (billing reason `subscription_create`) also
   compares the tax Stripe charged, and the state of the invoice's address
   (the customer's locked address), with the tax the family was shown
   (`bede_tax_cents`, `bede_tax_destination` in the metadata). It is done
   once, there, and not on the completed session, which may carry no state
   when Checkout collects only what the card needs. A missing state counts as
   a mismatch and holds the licence; it never skips the check. Each invoice
   raises at most one flag and one alert, however often or in whatever order
   its events arrive. A mismatch holds the licence
   (`hold_reason` `tax_mismatch`, also remembered against the customer so a
   licence issued later is held), records `checkout_tax_mismatch` and alerts
   the operator with an operation id only. A subscription with no recorded
   tax (bought before tax at checkout) is not judged.

   **A sync reads the subscription from Stripe as it is now and sets the
   licence to match**, so the order events arrive in, a duplicate, or an
   event that never arrives does not change the result. The hourly
   reconciliation syncs every Bede subscription the same way.

   | Subscription status | Licence |
   |---|---|
   | `active` | Issue or extend only after a positive paid invoice. New orders also require matching household checkout, amount, price, currency and settled Stripe payment. |
   | `trialing` | No paid license |
   | `past_due` | A verified failed renewal keeps online lessons available for seven days from the original renewal due time. Other failures do not extend access. |
   | `canceled`, `incomplete_expired` | Revoked for good (`provider_cancelled`). Both are terminal in Stripe, so the subscription is recorded in `ended_subscriptions` and a later read that says otherwise never issues or reactivates |
   | `unpaid` | Same recovery window for a verified failed renewal. Otherwise revoked for the failed payment (`provider_dunning`); it comes back only when Stripe reads `active` and the latest invoice is paid |
   | `incomplete` | Nothing issued |

   `valid_until` only moves forward, so a stale read never shortens access.
   A licence the operator revoked, or one revoked for a refund or a dispute,
   stays revoked: the paid term is recorded and the operator is emailed. An
   operator or policy revoke replaces a provider reason, so no later sync
   undoes it. A webhook for a subscription that already has a licence acts on
   that licence even if its `bede_plan` tag was removed.

   **Free trials and the founding plan only.** The private
   `HOUSEHOLDS` binding must resolve the `__Host-bede` session and verify the
   requested email against an adult household. Return stable opaque household
   IDs, activation and purchase authority. For residence review, return a
   keyed token of the normalized, unit-specific residence and an independent
   review decision. Never send an address to the trial endpoint. Without
   verified identity, trials and the founding checkout fail closed. The
   standard checkout never uses this binding, and signing in to buy never
   makes anyone eligible for a trial (entry 74). Map legacy
   households to their existing license IDs before enabling issuance.
   No production identity binding is included in this draft.

   Recovery is keyed by failed invoice. After successful final notice, an
   authenticated operator records evidence with
   `POST /operator/subscriptions/<id>/recovery` using JSON fields `invoice`,
   `noticeSent` (Unix seconds) and `faultClear` (true only after ruling out
   provider and Bede faults). An unresolved fault protects the founding rate.
   A later sync must still see failure at or beyond day 30 to release it.
   This records eligibility locally. It never changes the Stripe price.

   **Restricted keys.** A restricted key (`rk_...`) is safer than the full
   secret key. These are every Stripe call the Worker makes, and the
   permission each needs:

   | Call | Used by | Permission |
   |---|---|---|
   | `subscriptions.retrieve` (customer expanded) | Every sync: webhooks, the operator's resync, cancellation | Subscriptions: read, Customers: read |
   | `subscriptions.search` | The hourly reconciliation (`metadata["bede_plan"]`) | Subscriptions: read |
   | `subscriptions.list` | Refunds and disputes for a customer Bede has no licence for (is this one of Bede's subscribers?) | Subscriptions: read |
   | `subscriptions.update` | Cancellation (`cancel_at_period_end`) | Subscriptions: write |
   | `invoices.list` | Cancellation (open invoices) | Invoices: read |
   | price expansion on `subscriptions.retrieve` | Cancellation (the plan shown to the family) | Prices: read |
   | `prices.list` (by lookup key, product expanded) | Checkout, the test-clock route, and `GET /v1/health`'s price check | Prices: read, Products: read |
   | `tax.calculations.create` | `POST /checkout/family-annual` (tax before payment) | Tax calculations and transactions: write |
   | `tax.settings.retrieve` | `GET /v1/health`'s `stripe_tax_active` | Tax settings: read |
   | `customers.list` (by email) | `POST /checkout/family-annual` (the pre-entry-70 founding eligibility check, below) | Customers: read |
   | `subscriptions.list` (status all) | The same check | Subscriptions: read |
   | `customers.create` | `POST /checkout/family-annual`, only after the tax decision passes | Customers: write |
   | `checkout.sessions.create` | `POST /checkout/family-annual`, and the staging-only test-clock route | Checkout Sessions: write |
   | `billingPortal.sessions.create` | `POST /v1/billing/portal` and `/account` | Customer portal: write |
   | `charges.retrieve`, `refunds.retrieve`, `refunds.list` | Verify reversal status and totals | Charges and refunds read |
   | `invoicePayments.list`, `invoices.retrieve`, `paymentIntents.retrieve` | Verify settlement and scope | Invoice and payment read |
   | `checkout.sessions.retrieve`, `checkout.sessions.expire` | Verify orders and close duplicate sessions | Checkout Sessions read and write |
   | `refunds.create` | The signed first-30-days cancellation, and a payment that matches no order or gave no new year | Charges and refunds: write |
   | `invoices.finalizeInvoice`, `invoices.voidInvoice` | Ending an unpaid membership, so no bill for it can still be paid. Stripe voids only a finalized bill | Invoices: write |
   | `invoices.list` (all statuses) | The same form: the first payment and its date | Invoices: read |
   | `subscriptions.cancel` | Stop renewal of the fully refunded current term without proration or invoicing | Subscriptions write |
   | `customers.retrieve` | The staging-only test-clock route | Customers: read (test mode only) |

   Every call goes through `license-server/src/stripe_client.ts`, which
   refuses a key in the other mode from `BEDE_ENVIRONMENT` before anything is
   sent. Without Subscriptions read, the hourly reconciliation records
   `unavailable` and emails the operator once a day for as long as it keeps
   failing, never "all clear". Failed reversal reads release the webhook claim for retry.
   Keep the provider retry schedule compatible with the recovery window.
   A terminal cancellation cannot be undone by the recovery timer.

   **Customer portal.** `POST /v1/billing/portal` with a family's licence key
   opens a Stripe Customer Portal session for that subscription. Create a
   portal configuration (Settings → Billing → Customer portal, or the
   `billing_portal/configurations` API) with exactly these settings:

   - **Cancellation: on, at the end of the billing period.** Never
     immediately: the family keeps what they paid for, and the subscription
     stays `active` until the period ends.
   - **Proration and refunds on cancellation: off.** No proration credit, no
     refund from the portal; a refund is the operator's decision.
   - **Plan switching (subscription update): off.** A family changes plan by
     cancelling and buying again, so a licence's plan never changes under it.
   - **Payment method update and invoice history: on.**

   Put its id (`bpc_...`) into `STRIPE_PORTAL_CONFIGURATION` (section 4). The
   portal session is created with that configuration; left empty, Stripe's
   default portal for the account opens, which must then carry the same
   settings.
4. **Signing secret.** Each webhook endpoint has a signing secret
   (`whsec_...`) — click "Reveal" on the endpoint you just created. That
   is `STRIPE_WEBHOOK_SECRET` in section 4. The Worker refuses any delivery
   whose signature does not verify against it (400, nothing written) —
   without that check the webhook URL would be an unauthenticated
   "issue me a free license" endpoint, which is the single
   highest-severity risk in this whole component
   (`LICENSE_SERVER_DESIGN.md` §8).

For local verification before the Worker is deployed, the Stripe CLI can
forward events to a dev Worker: `stripe listen --forward-to localhost:8787/v1/webhooks/stripe`
— it prints the test-mode `whsec_...` to use.

### Tax at checkout

Tax at checkout is in 1.0 under `Freeze exception: checkout tax`
([`DECISIONS.md`](DECISIONS.md) entry 69). What the Worker does:

1. `GET /checkout/family-annual` asks for an emailed code, then shows a
   billing-address form (street, city, state, ZIP) with the adult box. Addresses in the 50 states and D.C. only.
2. `POST /checkout/family-annual` checks the live price and the product tax
   code, then asks Stripe Tax (`tax.calculations.create`) what is owed on one
   year of the plan at that address. It decides from Stripe's answer
   (`src/tax.ts`) and writes the decision to the billing ledger
   (`checkout_tax_decided`, with destination, Stripe's taxability reasons,
   the recorded obligation and the tax in cents).
3. **The route sells the standard plan** (entry 74), once its key is listed.
   The founding price belongs to the first 100 qualifying households and
   nothing counts them yet, so it stays closed. The route sells the one Family plan a deployment
   opens in `STRIPE_CHECKOUT_LOOKUP_KEYS`, and answers `checkout_not_configured`
   when none or both are open. The restriction gate below refuses the
   founding plan. For the founding plan the code still applies the eligibility check
   written for the earlier once-only discount (`introductory_already_used`:
   an email, compared in lower case, with a non-trial licence here or a
   Stripe customer with any subscription in any status). That check
   **predates entry 70 and needs an owner-approved redesign**: under entry 70
   a founding place is reserved by a successful deposit, and as written a
   household whose card trial was cancelled would be refused.
4. If the sale may go on, it creates the Stripe customer with that address
   (only now, so a refused sale leaves no customer behind) and a
   subscription-mode Checkout Session with automatic tax on, the customer's
   address locked (`customer_update.address = never`), billing address
   collection `auto` (only what the card needs) and the plan's own price, with
   no coupon. The family sees a page with the year's price, the tax line and
   the total, and a link to Stripe's payment page.
5. Renewals are taxed by Stripe at renewal. Each drafted renewal invoice is
   checked with the same rules (the webhook table above).

**The address lock is UNVERIFIED.** Stripe's documentation says Checkout taxes
the existing customer's address when `customer_update.address` is `never`,
and `billing_address_collection: auto` asks only for what the card needs. That
Stripe Checkout cannot be made to tax another address this way has not been
checked against Stripe; the mock tests cannot show it. The staging matrix
compares each session's tax with the Worker's, and the webhook's
charged-against-shown check holds any licence where they differ.

**The decision uses the state Stripe says it taxed**, from the calculation's
breakdown and address, not the state chosen in the form. A ZIP code in one
state with another state chosen blocks (`jurisdiction_mismatch`), and so does
an answer that names no state (`jurisdiction_missing`).

**A zero is never taken as "nothing owed" on its own.** Only an established
zero proceeds: Stripe says the sale is not subject to tax, product exempt,
or zero rated, or Stripe is not collecting in a state the owner has recorded
as having no obligation. The sale blocks when Stripe is not collecting in a
state recorded as requiring collection (registration missing), when Stripe
cannot calculate there, when the state has no recorded obligation either way,
when a zero comes with no reason or an unrecognised one, when the answer is
tax-inclusive, and when the calculation fails. Nothing falls back to zero
tax, and no rate or state table is written in code.

What the owner configures (all `vars`, all empty until decided, so every
sale blocks today):

- **`STRIPE_PRODUCT_TAX_CODE`**: the product's Stripe tax code (`txcd_` and
  eight digits), set on the Stripe product too. Checkout and
  `GET /v1/health` refuse while it is unset or malformed, and checkout
  refuses a price whose product carries a different code.
- **`TAX_COLLECTION_REQUIRED_STATES`**: comma-separated state codes where
  the owner has recorded that Bede must collect.
- **`TAX_NO_OBLIGATION_STATES`**: comma-separated state codes where the owner
  has recorded that Bede has no collection obligation. A state in both lists
  counts as unresolved. `GET /v1/health`'s `info.tax_obligations` counts
  each kind.
- In Stripe: Stripe Tax settings active (head office, defaults), and a
  registration in each state recorded as requiring collection.
  `GET /v1/health`'s `stripe_tax_active` reads the settings status.

**Approved offer restrictions** (owner, recorded with entry 69): the
founding price is for the **first 100 qualifying households**, a place is
reserved by **a successful deposit before January 15, 2027, Central time**
(entry 70), with **onboarding beginning January 22, 2027**.
`src/pricing.json` records both on the founding plan. Still open, and **not
yet enforced** by the code:

- how founding places are counted, and what qualifies a household;
- how the limit and the deadline are enforced;
- the deadline's exact boundary (entry 70 leaves it to the owner).

No Stripe setting enforces either restriction: the founding price is an
ordinary recurring price, with no redemption limit or deadline.

**The code keeps the founding price closed while enforcement is missing.** While
`pricing.json` has an approved restriction with `enforced: false`, or
`eligibility_rules_decided: false` (below), checkout refuses the **founding
plan** (`offer_restrictions_not_enforced`) and `GET /v1/health` fails
(`offer_restrictions_enforced`) if its key is listed. The standard plan
carries no such restriction (entry 74). This gate stops
the offer opening; it does not itself enforce the first-100 limit or the
deadline. The deposit path stays closed too.

**Owner decisions still open** (recorded here, not decided by code):

- **Product tax classification.** What is to be classified: the annual
  Family Membership, which is a licence for software that runs on the
  family's own computer plus an online licence service, sold to households.
  Evidence it rests on: the product as `docs/LICENSE_SERVER_DESIGN.md` and
  this runbook describe it, and Stripe's published tax code catalogue. Open
  questions: whether it is classed as downloadable software, software as a
  service, or another category, and whether that differs by state. The
  owner records the decision and its evidence; the code reads only the
  resulting code.
- **Collection obligations and registrations** per state, which fill the two
  lists above.
- **Deposit treatment**, below.
- **Who qualifies for the founding price: not decided.** Entry 70 reserves a
  place by a successful deposit, not by applying or by trial sign-up.
  - Free trial: a trial alone reserves nothing and should not disqualify a
    household (entry 70). How the code tells them apart is not built.
  - Complimentary licence: it must NOT count automatically. A short
    evaluation licence and a complimentary full-year membership are
    different cases; which of them, if either, affects the founding price is
    for the owner to decide.
  - Until both are recorded, `pricing.json`'s `eligibility_rules_decided` is
    false and checkout stays shut through the gate above. The reuse check in
    the code (a trial is skipped; any other licence, and any Stripe
    subscription in any status for the same email, counts) is not a policy,
    and it cannot sell anything while the gate is shut.
  - Emails are compared in lower case. That closes a bypass based on letter
    case; it does not prove who a household is (a second email address is
    still a different customer to the code).
- **Membership start and licence start.** What the code does today: the
  licence is issued when the payment has arrived and is valid to Stripe's
  current period end, so a membership year runs from the purchase date. Nothing
  reads the onboarding date (January 22, 2027) yet. Whether the membership,
  and the licence, should start at onboarding instead is open.

Checking it: `test/checkout_tax.test.ts` drives the real checkout and tax
code through all 51 jurisdictions against mock Stripe answers and writes
`license-server/test-output/tax-matrix.json`. That shows how the application
behaves for each kind of answer; it is not a Stripe integration test and says
nothing about the tax actually owed anywhere. The same matrix against a
staging Worker in Stripe test mode is
`license-server/scripts/tax-matrix-staging.mjs` (needs `STAGING_URL` and
`STRIPE_TEST_KEY`, refuses a live key, about five hours at the checkout rate
limit). **It has not been run**: no staging Worker or test keys exist yet.
Run it, and review its output, before production checkout opens.

### Deposit

The 1.0 offer includes an optional **$999 deposit**, with the **$3,850.20
balance** (the founding price less the deposit) **due seven days before the
confirmed onboarding date**. `src/pricing.json` records the deposit, the
balance, the due date and the lookup key `bede_family_deposit` (a one-time,
tax-exclusive price), and refuses to load if the deposit and the balance do
not add up to the founding price.

**The deposit purchase path is closed.** `GET|POST /checkout/family-deposit`
answers 503 whatever **`FAMILY_DEPOSIT_CHECKOUT`** says
(`deposit_not_open`, or `deposit_mechanics_unresolved` when it is
`enabled`), because `DEPOSIT_PURCHASE_OPEN` in `src/pricing.ts` is false. It
never calls Stripe. The storefront does not mention the deposit until a
deposit can be paid. A one-time payment issues no licence, so a deposit and
a balance can never make two licences. The due date is not a permission to
charge a saved payment method: nothing in the Worker charges off-session or
on a schedule.

Decisions still needed before it opens:

1. How the balance is requested or charged (an invoice, a second checkout,
   or another way), and what happens if it is not paid by the due date.
2. How the deposit and the tax on it are credited against the founding
   membership.
3. Refund and rescheduling treatment for the deposit and the balance.
4. When the membership, and so the licence, starts (see "Membership start
   and licence start" above).

## 2. Resend

License keys are delivered by email, sent through [Resend](https://resend.com)'s
plain HTTP API — the same vendor `homeschool-api/services/email_service.py`
already uses, called from the Worker via `fetch`.

1. Create (or reuse) a Resend account and **verify the sending domain** you
   want keys delivered from, per Resend's own dashboard.
2. Create an API key — that is `RESEND_API_KEY` in section 4.

The Worker keeps two delivery templates — one for purchases, one for
trials — both showing the license key on its own line, under "Your
license key:" (no `LICENSE_KEY=` prefix; the app still accepts a key pasted
with it), with the download link and the support address. The family's own AI-email features
(`RESEND_API_KEY` in the family's `.env`) are a different key on a
different account; nothing is shared between a family's Resend usage and
the operator's delivery key.

## 3. Cloudflare: the Worker and its D1 database

The License Server is a **second, separate Cloudflare Worker** — not part
of the static-assets Worker that serves the marketing site and demo
(`wrangler.jsonc` at the repo root). Its code and its own
`license-server/wrangler.jsonc` live in this repo at `license-server/`,
following the same in-repo small-service precedent as
`scripts/trust_service/`. Runtime and database are locked decisions
(`LICENSE_SERVER_DESIGN.md` §5): Workers + D1.

1. **Create the database.** The name is not free text: it must be the
   `database_name` the Worker's own D1 binding declares
   (`license-server/wrangler.jsonc`), or the deployed Worker binds to
   nothing and every route that touches storage fails at runtime.

   ```bash
   cd license-server
   npx wrangler d1 create bede-licenses
   ```

   Copy the `database_id` from the output into `license-server/wrangler.jsonc`
   (the D1 binding's `database_id` field, which ships as an all-zeros
   placeholder).

2. **Apply the schema.** The schema is the numbered files in
   `license-server/migrations/`, applied in order. The binding declares
   `migrations_dir`, so wrangler applies them by migration rather than by
   file path, and records each one in its own `d1_migrations` table:

   | File | Adds |
   |---|---|
   | `0001_init.sql` | `customers`, `licenses`, `activations`, `webhook_events` |
   | `0002_trial_unique.sql` | the one-active-trial-per-customer index |
   | `0003_trial_reminders.sql` | `trial_reminders` |
   | `0004_cancellation.sql` | `cancel_tokens`, `cancellation_requests` |
   | `0005_billing_events.sql` | `billing_events` |
   | `0006_cancellation_email.sql` | a column on `cancellation_requests` |
   | `0007_license_deliveries.sql` | `license_deliveries`, the delivery ledger `GET /v1/health` checks |
   | `0008_fulfilment_and_holds.sql` | `fulfilments`, `reconciliation_runs`; `revoked_by` and the hold columns on `licenses`; `operation_id` on `billing_events` and `license_deliveries` |
   | `0009_customer_billing_flags.sql` | `customer_billing_flags`: refunds and disputes remembered per Stripe customer, so a licence issued later is held |
   | `0011_membership.sql` | Household eligibility, purchase orders, renewal recovery and scoped review records. Requires a verified identity service before enabling new trials or sales. |
   | `0012_checkout_release.sql` | Preserve pending orders until Stripe confirms an expired, unpaid session. Apply after 0011. |
   | `0013_founding_reservations.sql` | Founding capacity and replay protection ledger. No checkout or Stripe handler uses it yet; applying it does not open sales. |
   | `0014_contract_cancellations.sql` | `contract_cancellations`: the signed first-30-days cancellation, one per license, and its one refund. Apply before deploying the code. |
   | `0015_family_checkout.sql` | Buyer sign-in codes and sessions, what a buyer confirmed, every key a license has had, renewal state, member notices, ended memberships and refunds of payments that bought nothing. Additive. Apply before deploying the code. |
   | `0010_sync_from_stripe.sql` | `ended_subscriptions` (subscriptions Stripe reported cancelled, never issued again) and `key_resends` (the family resend cooldown). The `fulfilments` table from 0008 is kept with its rows, unused: the licence now follows the subscription's state in Stripe |

   ```bash
   npx wrangler d1 migrations apply bede-licenses --remote
   ```

   Re-running is safe: wrangler skips every migration its ledger already
   records.
   A schema change is a **new** numbered file in `migrations/` — `0001` is
   immutable once applied, which is the one way this differs from the family
   instance's `CREATE TABLE IF NOT EXISTS`-at-boot discipline
   (`core/database.py`), where there is no migration ledger at all. Drop
   `--remote` for a local test database; it is created the same way and is
   entirely separate from the production one.

## 3a. Staging: a separate Worker for test mode

`license-server/wrangler.jsonc` holds two environments. `npx wrangler deploy`
with no `--env` (or `--env=""`) deploys the top-level block, which is
production: the `licensing.agnusdei.ai` route, the `bede-licenses` database and
rate-limit namespace `20261217`, exactly as before. `npx wrangler deploy --env
staging` deploys `env.staging`: its own Worker name
(`bede-license-server-staging`), its own database (`bede-licenses-staging`), an
explicitly empty `routes` list (it is reached only on its `workers.dev`
address), its own rate-limit namespace (`20261218`) and its own `vars`.

**Why `"routes": []` must stay.** A wrangler environment does not inherit
`vars`, `d1_databases` or `ratelimits`, but it DOES inherit `routes`,
`triggers` and `workers_dev` when it leaves them out. A staging block with no
`routes` key would inherit production's custom domain, and the first staging
deploy would move `licensing.agnusdei.ai` to the staging Worker: families
would reach the staging database and the test-mode checkout. `npx wrangler
deploy --dry-run --env staging` prints a warning if that ever comes back;
`license-server/test/wrangler-environments.test.ts` fails on it. Staging also runs the crons, so
reminders, delivery retries and reconciliation can be tried; its
`EMAIL_RECIPIENT_ALLOWLIST` means they can only ever write to the owner.

The staging block is committed with placeholders that make a staging deploy
fail until they are replaced. Set it up once:

1. Create its database and put the printed id into `env.staging`'s
   `database_id` (replacing `REPLACE-WITH-STAGING-D1-ID`):

   ```bash
   cd license-server
   npx wrangler d1 create bede-licenses-staging
   npx wrangler d1 migrations apply bede-licenses-staging --remote --env staging
   ```

2. In the staging block's `vars`: put your account's `workers.dev`
   subdomain into `PUBLIC_BASE_URL`, and, once the test-mode prices exist
   with their lookup keys, `bede_family_annual` into
   `STRIPE_CHECKOUT_LOOKUP_KEYS`. Replace `owner@example.invalid` in
   `OPERATOR_ALERT_EMAIL` and `EMAIL_RECIPIENT_ALLOWLIST` with a **role
   address on `@agnusdei.ai`** (a shared operations mailbox, not a person's
   own address) and **commit it**. A value kept only in your local copy is
   put back to the placeholder by the next deploy from any other checkout,
   which is the same "a deploy replaces vars" problem this file exists to
   avoid. Never commit a personal address (the environments test allows only
   `@agnusdei.ai` and `.invalid`). Left as the placeholder, staging can email
   nobody, operator alerts included, and `/v1/health` reports
   `info.placeholder_address: true`.
3. **Staging signs with its own keypair, never the production key.** Run
   `python homeschool-api/scripts/generate_license_keypair.py`, keep the
   printed public half (for example as `staging-public.pem` outside the
   repository), and use the private half for staging's
   `ED25519_PRIVATE_KEY`. A key staging mints then does not unlock any real
   install, so a test purchase, a test-clock checkout or a comp on staging
   hands out nothing usable, and the production signing key stays in one
   Worker. This is enforced: staging's `BEDE_ENVIRONMENT` is `staging`, and
   with it the Worker derives the public half of `ED25519_PRIVATE_KEY` and,
   if it is production's (the `PUBLIC_KEY_PEM` in
   `homeschool-api/core/licensing.py`), signs nothing and fails
   `/v1/health`'s `signing_key` check. The cost: section 6's "paste the key into a family instance" step
   is replaced on staging by checking the signature against the staging
   public half (section 6, step 5).

   Put the staging secrets, test-mode values only (each command also takes
   `--env staging`):

   ```bash
   npx wrangler secret put ED25519_PRIVATE_KEY --env staging
   npx wrangler secret put STRIPE_SECRET_KEY --env staging      # sk_test_ or rk_test_
   npx wrangler secret put STRIPE_WEBHOOK_SECRET --env staging  # the staging endpoint's whsec_
   npx wrangler secret put RESEND_API_KEY --env staging
   npx wrangler secret put RESEND_FROM_ADDRESS --env staging
   npx wrangler secret put OPERATOR_TOKEN --env staging
   ```

4. Deploy: `npx wrangler deploy --env staging`. In the Stripe dashboard, in
   test mode, add a webhook endpoint at
   `https://bede-license-server-staging.<subdomain>.workers.dev/v1/webhooks/stripe`
   with the events and API version from section 1.
5. Open `/v1/health` on the staging address: it should answer 200 with
   `info.stripe_key_mode` `test`, `info.email_allowlist` `restricted` and
   `info.placeholder_address` `false`. On staging an unset or empty
   `EMAIL_RECIPIENT_ALLOWLIST` fails the check (`email_allowlist_restricted`)
   and the mail client sends nothing at all, rather than to anyone.

**Renewals and declined renewals, with a test clock.** A Stripe test clock
attaches only to a customer created on the clock, and the storefront's
checkout creates its own customer, so staging has one extra operator route,
`POST /operator/test-clock-checkout`. It answers 404 unless
`STRIPE_TEST_CLOCK_CHECKOUT` is `enabled` (set only in the staging block) and
`BEDE_ENVIRONMENT` is `staging`, and 403 for a live key. It uses the same
price and product tax code checks as the storefront (no coupon), with
automatic tax on, but makes no tax decision before payment (Checkout collects
the test-clock customer's address). **It is evidence for renewal and dunning
mechanics only, never for the purchase flow**, which only the storefront's
`POST /checkout/family-annual` and `scripts/tax-matrix-staging.mjs` exercise.

1. In the Stripe dashboard (test mode), Billing, Test clocks: create a clock,
   and on it create a customer with your allowlisted address.
2. Start a checkout for that customer and open the `url` it returns:

   ```bash
   curl -s -X POST "$STAGING/operator/test-clock-checkout" \
     -H "authorization: Bearer $OPERATOR_TOKEN" -H 'content-type: application/json' \
     -d '{"customer_id":"cus_..."}'
   ```

3. Pay with `4242 4242 4242 4242`. The key email arrives.
4. **Renewal:** advance the clock past the subscription's current period
   end. The sync after `invoice.paid` moves the licence's `valid_until` to the
   new period end (`GET /operator/licenses`).
5. **Declined renewal:** after subscribing, attach card
   `4000 0000 0000 0341` to the customer and make it the default, then advance
   the clock. The subscription goes `past_due`: nothing is revoked. Keep
   advancing through Smart Retries; when Stripe gives up the subscription goes
   `unpaid` (the licence is revoked, `revoked_by` `provider_dunning`) or
   `canceled` (revoked, `provider_cancelled`), depending on your dashboard's
   settings. Pay the open invoice of an `unpaid` subscription and the licence
   comes back.
6. Cancelling at the end of the period (`cancel_at_period_end`) is not a
   revocation: the subscription stays `active`, and so does the licence, until
   the period ends and Stripe cancels it.

## 4. Secrets — all six, via `wrangler secret put`

Every credential below is a **Workers Secret**, set from the
`license-server/` directory:

```bash
cd license-server

npx wrangler secret put ED25519_PRIVATE_KEY
npx wrangler secret put STRIPE_SECRET_KEY
npx wrangler secret put STRIPE_WEBHOOK_SECRET
npx wrangler secret put RESEND_API_KEY
npx wrangler secret put RESEND_FROM_ADDRESS
npx wrangler secret put OPERATOR_TOKEN
```

### Values that are NOT secrets, set in `wrangler.jsonc`

These live in `wrangler.jsonc`'s `vars`, once per environment block (the top
level for production, `env.staging` for staging), and are committed. **Never
set them in the Cloudflare dashboard**: `wrangler deploy` replaces the
Worker's variables with the file's, so a value set in the dashboard is wiped
by the next deploy. A wiped value closes checkout and changes nothing for a
family already subscribed: their licence follows their subscription in Stripe.

**`STRIPE_CHECKOUT_LOOKUP_KEYS`** lists the Stripe price lookup keys this
deployment sells by checkout, comma separated, for example
`bede_family_annual`. Each must be a plan in `src/pricing.json` that allows
checkout; any other is ignored with a logged error. The prices themselves are
never set here: they live in `src/pricing.json`, and the Stripe price is found
by its lookup key. Production ships it empty, so `/checkout/family-annual`
answers 503, the storefront shows no Subscribe button and offers the trial.
Once a lookup key is listed, `GET /v1/health` checks that the live Stripe
price with that key matches `src/pricing.json`.

**`STRIPE_PORTAL_CONFIGURATION`** is the Customer Portal configuration id
(`bpc_...`) from section 1, a test-mode one in `env.staging` and the live one
at the top level. A value that does not start with `bpc_` is ignored with a
logged error, and the account's default portal opens.

**`PUBLIC_BASE_URL`**: set it in `wrangler.jsonc`'s `vars` to this Worker's own public origin, e.g.
`https://licensing.agnusdei.ai`. It is a plain configuration value, not a
credential, and it exists because email sent from the daily cron has no
inbound request whose origin it could borrow. The trial emails use it to link
a family to where the plans and their full terms are shown.

Leaving it empty is supported — the emails fall back to `https://agnusdei.ai`,
where the plans are published anyway, rather than carrying a dead link at the
one moment a family is deciding whether to continue. Set it so the link is
specific.

**`OPERATOR_ALERT_EMAIL`**: where operator alerts go. An alert names counts
and opaque operation ids only, never a customer's email, name, licence key,
amount or Stripe id. Alerts are sent when the hourly sync against Stripe could
not run or could not sync a subscription, a refund or dispute placed a hold,
or a subscription is paid for a revoked licence. Each alert names what to do
next. Unset, alerts are logged as errors and not sent, and once a Stripe key
is set `GET /v1/health` answers 503 until it is set. A trial-only
deployment does not need it.

**`EMAIL_RECIPIENT_ALLOWLIST`**: comma-separated addresses this deployment may
email. Empty (production) means no restriction. Staging sets it to the owner,
so a public test page and its crons can never write to a stranger from the
production sending domain. A refused email is recorded as `refused` in the
delivery ledger, never as sent, and is not retried; the licence itself is
issued exactly as it would be otherwise.

**`STRIPE_TEST_CLOCK_CHECKOUT`**: `enabled` only in the staging block (section
3a). It is never set at the top level, and a test asserts that.

**`BEDE_ENVIRONMENT`**: `production` at the top level, `staging` in the
staging block; a test asserts both. On `staging` (that exact word, nothing
else) the Worker refuses to sign with production's private key, and the daily
14:00 cron deletes every customer and licence older than 14 days, with the
rows that hang off them (deliveries, activations, cancellation requests,
reminders). **Staging data is disposable**: anyone who finds the
staging page can leave an address there by asking for a trial, and nothing on
staging is a real customer. The append-only billing ledger is not purged; it
holds masked addresses only. Production never runs the purge.

**Addresses that can receive nothing are never sent to.** Whatever the
allowlist says, the mail client refuses a recipient on a reserved domain
(`.invalid`, `.example`, `.test`, `.localhost`, `example.com`, `example.net`,
`example.org`) before any request is made, and records a licence email to one
as `refused` with `recipient_reserved_domain`. So staging's committed
`owner@example.invalid` is never posted to Resend.

### After any schema change

A new migration file means running `wrangler d1 migrations apply` again
before deploying the code that needs it; it applies only the files not yet
recorded. Until it does, the routes that need the new table fail on it rather
than silently doing nothing (for example `POST /v1/cancel/*` without 0004, or
the health check and every key delivery without 0007) — which is the right
direction, but it is a step worth not skipping.

Each command prompts for the value interactively (or reads it from stdin
— see the caveat on process histories in
[`LICENSE_SERVER_DESIGN.md`](LICENSE_SERVER_DESIGN.md) §8's custody notes;
interactive prompts avoid shell history entirely).

| Secret | Value | Where it comes from |
|---|---|---|
| `ED25519_PRIVATE_KEY` | The PKCS#8 PEM private key | The pairing proof above — the key whose public half is embedded in `core/licensing.py`'s `PUBLIC_KEY_PEM` |
| `STRIPE_SECRET_KEY` | `sk_test_...` first, then `sk_live_...` | Stripe dashboard → Developers → API keys |
| `STRIPE_WEBHOOK_SECRET` | `whsec_...` | The webhook endpoint created in section 1 (test and live endpoints have different secrets) |
| `RESEND_API_KEY` | `re_...` | Resend dashboard → API keys |
| `RESEND_FROM_ADDRESS` | A verified sender on that domain: `Bede <bede@agnusdei.ai>` (replies go to `bede@agnusdei.ai`, set in code as `SUPPORT_EMAIL`) | The domain verified in section 2. **Not optional**: every delivery path passes this straight to Resend's `from`, so leaving it unset makes a paid purchase issue a license row and send no email — the sale succeeds and the customer gets nothing |
| `OPERATOR_TOKEN` | A long random string you generate, e.g. `openssl rand -hex 32` | You invent it now; it authenticates the operator API in section 7 |

Handling rules, same as every credential in this repo: **never committed,
never logged, never displayed in any admin UI.** `OPERATOR_TOKEN` grants
revocation and re-delivery powers over every customer's license — treat it
like the signing key's lesser sibling and store it in the password manager
alongside the offline private-key backup.

Test mode belongs on the staging Worker (section 3a), whose secrets and
database are its own; production gets only live values. If you ever did test
production in test mode, clear those rows before going live
(`wrangler d1 execute bede-licenses --remote --command "DELETE FROM licenses; DELETE FROM customers; DELETE FROM activations; DELETE FROM webhook_events;"`),
so no test purchase appears in the production database.

## 5. Deploy

**Repository defaults do not prove a deployed environment's settings.**
`wrangler.jsonc` ships every sales setting empty, but a secret or a var can
still be set on the deployed Worker. Before any licence-server deploy, inspect
the target environment's effective configuration before deploying: run
`npx wrangler secret list` (and `--env staging` for staging) for the
secrets, and `npx wrangler deploy --dry-run` (and `--env staging`) for the
vars the deploy would set, or read them in the Cloudflare dashboard (Workers,
the Worker, Settings, Variables and Secrets; read only, never set there).
After the deploy, open
`GET /v1/health` and `GET /checkout/family-annual`. Confirm that checkout
still answers 503 and that `info.product_tax_code`, `info.tax_obligations`
and `info.deposit_checkout` say what you expect.

Apply migrations first (section 3), then deploy. The order matters: the code
reads migration 0008's columns and 0009's table, so deploying it before the
migrations fails trial delivery and refund handling and turns `/v1/health` red.

```bash
cd license-server
npx wrangler d1 migrations apply bede-licenses --remote
npx wrangler deploy            # production: the top-level block (same as --env="")
```

Wrangler prints the Worker's URL (`https://<your-worker-subdomain>.workers.dev`).
Opening it in a browser renders the storefront page: the Family Membership
card and, only where `FAMILY_TRIALS` is `enabled`, the trial form, with the figures from `src/pricing.json` (founding
$449 a month, or $4,849.20 a year paid in advance, and the same yearly
amount for the first 100 founding families, kept while they renew; before tax, up to six children) and, once checkout is open, one
path into it, no processor choice. The storefront test checks those figures
against `docs/marketing/membership-pricing.html` and
[`DECISIONS.md`](DECISIONS.md) entry 79.

**Free trials.** `FAMILY_TRIALS` in `wrangler.jsonc` decides whether a family
can start one. It is empty in production, so the page says sign-up is not open
and links to the inquiry form, and `POST /v1/trial` answers 503
`trials_not_open`. A trial already issued keeps working. Staging sets it to
`enabled` so the trial can be tested. The website's own pages
(`site/index.html`, `site/homeschool/index.html`) say the same in plain text;
change them together with this setting. `/v1/health` reports it as
`info.trials`.

### Deploying with the manual workflow

`.github/workflows/license-server-deploy.yml` runs the steps above from
GitHub Actions instead of a laptop. **It only ever runs when a person starts
it** (Actions, "License server deploy (manual)", Run workflow, from `main`).
Manual-only is the interim policy, not the unattended deployment discussed
earlier: deploying on every merge or on a schedule would need a separate,
explicit owner decision, and `homeschool-api/tests/test_license_deploy_workflow.py`
fails if the workflow gains any other trigger.

You give it a full 40-character commit SHA on `main` and choose `deploy` or
`rollback`. A deploy then:

1. checks the commit is on `main`, and runs the licence server's tests and
   both type checks at that exact commit, with no credential;
2. preflight refuses unless checkout stays shut: `STRIPE_CHECKOUT_LOOKUP_KEYS`
   and `FAMILY_DEPOSIT_CHECKOUT` empty in `wrangler.jsonc`, no top-level
   `STRIPE_TEST_CLOCK_CHECKOUT`, `keep_vars` not set (so the deploy replaces
   every var with the file's), `DEPOSIT_PURCHASE_OPEN` false, and founding
   eligibility still undecided. It runs `wrangler deploy --dry-run` and checks
   the Worker's secret **names**: `ED25519_PRIVATE_KEY`, `RESEND_API_KEY` and
   `RESEND_FROM_ADDRESS` must exist, and no secret may be named
   `STRIPE_CHECKOUT_LOOKUP_KEYS`, `FAMILY_DEPOSIT_CHECKOUT` or
   `STRIPE_TEST_CLOCK_CHECKOUT`, since a secret survives every deploy and would
   override the var. No value is ever read. It records the version serving now
   as the rollback target, and **fails** if it cannot read one (production is
   serving, so one must exist). It lists the unapplied migrations;
3. with no further approval: `wrangler d1 migrations apply bede-licenses --remote`,
   then `wrangler deploy`, then a check that the serving version is no longer
   the rollback target, then a smoke check of `https://licensing.agnusdei.ai/`
   (200, "Founding families", "Paid membership is not open yet",
   `/checkout/family-annual` answering 503, and `/v1/health` reporting the
   database, delivery ledger, signing key, email key and sender, and migrations
   0008 through 0012 as healthy). The health response must return HTTP 200 and
   `ok: true`, with annual and deposit checkout closed. A Stripe key may be
   unset while checkout is closed; a test-mode or unknown key is not allowed
   on production. A failed smoke check fails the run and prints the rollback
   to run. This checks email configuration, not actual inbox delivery.

The deployment applies outstanding additive migrations before the new code
serves. The membership schema requires migrations 0011 and 0012.

**Rolling back.** Use the rollback target a deploy run's preflight summary
recorded. The workflow checks that the version id belongs to this Worker, but
it cannot check that version's own settings before rolling back, so **the
person starting the rollback must check the id against that preflight
summary.** After `wrangler rollback <version id>`, the job checks the live
site: the page answers, checkout answers 503, and the same membership health
checks as deployment pass. A fresh health response must return HTTP 200 and
report a healthy database, delivery ledger, signing key, email configuration,
and membership schema, with annual and deposit checkout closed. If a check
fails or the health response cannot be read, the job reports "Rollback health
verification failed. Recovery unverified." A version that predates membership
health checks may restore the old storefront, but it cannot establish
membership recovery. Record that as unverified and investigate before sales
or access are restored.

**Migrations are not reversed.** They only add tables and columns. That is not
the same as harmless: code from before migration 0008 (the holds feature) does
not read `hold_reason`, so after rolling back to such a version a licence held
for a refund or dispute acts as active until the newer code is deployed again.

**Prerequisites.** The workflow needs all of these, set by the owner in
Cloudflare and GitHub. Check them there before the first run. The names must
match exactly: GitHub creates a missing environment by itself, with no
protection on it:

- **A scoped Cloudflare API token**, limited to the Agnus Dei account, with an
  expiry date, and only these permissions: Account, Workers Scripts, Edit;
  Account, D1, Edit; Zone `agnusdei.ai`, Workers Routes, Edit.
- **A GitHub environment named `bede-licensing-production`** holding
  the secret `CLOUDFLARE_LIC_API_TOKEN` (that token) and
  the variable `CLOUDFLARE_ACCOUNT_ID` (the Agnus Dei account id). It has no
  required reviewer (owner decision 2026-12-22): starting the workflow is the
  approval, so anyone with write access to the repository can deploy.
- **REQUIRED: that environment's "Deployment branches and tags" set to
  "Selected branches", `main` only.** This, not the `refs/heads/main` check in
  the workflow file, is the control that keeps other branches out. A dispatch
  from another branch runs that branch's copy of the workflow, which can delete
  any check written in it, and still reaches the environment unless the
  environment itself refuses the branch.

That token is the only credential the workflow ever sees. The licence server's
own secrets (Stripe, Resend, the Ed25519 signing key, the operator token) stay
in Cloudflare, set with `wrangler secret put` as in section 4, and are never
given to the workflow.

### Check the edge guards after a deploy

`wrangler deploy` prints `env.EMAIL_SEND_LIMITER (5 requests/60s) Rate Limit`
among the bindings; no namespace is created by hand (the `namespace_id` in
`wrangler.jsonc` is an account-wide number, so give no other Worker in the
account the same one). Then, against the deployed URL:

```bash
BASE=https://licensing.agnusdei.ai
# A cross-site trial request is refused before it can email anyone: 403.
curl -s -o /dev/null -w '%{http_code}\n' -X POST "$BASE/v1/trial" \
  -H 'content-type: application/json' -H 'sec-fetch-site: cross-site' \
  -d '{"email":"nobody@example.com"}'
# A plain-text body is refused: 415.
curl -s -o /dev/null -w '%{http_code}\n' -X POST "$BASE/v1/trial" \
  -H 'content-type: text/plain' -d '{"email":"nobody@example.com"}'
# Every response carries the security headers.
curl -sI "$BASE/v1/health" | grep -iE 'strict-transport|x-content-type|x-frame|referrer-policy|content-security'
```

Neither refused request reaches the trial route, so neither sends an email
or writes a row. Then open the storefront and a cancel page in a browser and
submit each form once with a test address you own, to confirm the browser's
own requests still go through (`src/http_guards.ts` explains why the cancel
pages' `Origin: null` is let through).

## 5a. The trial reminder runs itself

`wrangler deploy` also registers the daily cron trigger in
`license-server/wrangler.jsonc` (14:00 UTC). It emails any trial once, a week before it ends (day 23 of
a 30-day trial) — see `src/reminders.ts` — using the same `RESEND_API_KEY` and
`RESEND_FROM_ADDRESS` secrets section 4 already set. There is nothing further
to configure.

**It cannot extend a trial, by construction.** A trial's 30 days are signed
into the key, and the family's own instance enforces that offline. So if this
job never runs, or Resend is down for a week, the trial still ends on time and
the only thing lost is the courtesy email. Verify it with
`npx wrangler tail` around 14:00 UTC, or trigger it directly:

```bash
npx wrangler dev --test-scheduled    # then: curl "http://localhost:8787/__scheduled"
```

The job is idempotent per licence (migration `0003`'s `trial_reminders` table
is keyed on the licence id), so running it twice, or two invocations
overlapping, sends one email.

## 5b. Trial-only deploy, and knowing a key went out

A deployment that only offers the free trial needs three secrets, not six:
`ED25519_PRIVATE_KEY`, `RESEND_API_KEY` and `RESEND_FROM_ADDRESS`. The Stripe
secrets are read only by checkout and the payment webhook, and the operator API
answers 503 until `OPERATOR_TOKEN` is set. Apply every migration (through
`0010_sync_from_stripe.sql`) before the first request.

**Check the deployment is complete.** `GET /v1/health` answers 200 only when
the database, the delivery ledger (migration 0007), migrations 0008, 0009 and
0010 (`schema_0010`: `ended_subscriptions` and `key_resends`),
the signing key, the email key and the sender are all present and usable, and
503 with the failing check named otherwise. Once a Stripe key is set or a
checkout is open it also requires `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`
and `OPERATOR_ALERT_EMAIL` (presence only), and for each lookup key in
`STRIPE_CHECKOUT_LOOKUP_KEYS` a live Stripe price whose amount, currency and
cadence match `src/pricing.json` (`stripe_prices`; a mismatch is named in
`info.stripe_price_mismatches`), and a `bpc_` id in
`STRIPE_PORTAL_CONFIGURATION` (`portal_configuration`). With checkout closed
the portal setting is reported in `info.portal_configuration` (`set`,
`unset` or `invalid`) and does not fail the check. With `BEDE_ENVIRONMENT` set it also
requires the Stripe key's mode to match it (`stripe_key_mode_matches`:
production a live key, staging a test key, read from the prefix only), and on
staging a recipient allowlist (`email_allowlist_restricted`; staging's mail
client also refuses every send without one). The webhook enforces the same
mode on every event: production refuses a test-mode event (`livemode: false`
or missing) and staging a live-mode one, with 400 `stripe_mode_mismatch` and
nothing written, so a test-card checkout can never mint a production licence. It never returns a value. Its `info`
block, which never fails the check, says which kind of Stripe key is set
(`test`, `live`, `unknown` for a value with neither prefix, or `unset`; from
the prefix only), whether email is restricted to an allowlist, whether a
committed placeholder on a reserved domain (`.invalid`, `example.com` and the
like) is still in place, and how the last
hourly sync against Stripe went (`partial` means a page could not be read, the
list was longer than one run reads, or a subscription could not be synced; the
alert says which and what to do). The endpoint is public, so anyone can read this
block; that is accepted, because it never contains a value.

**Knowing a payment became a licence.** A licence follows its Stripe
subscription. Every webhook about a subscription, the operator's
`POST /operator/subscriptions/<id>/sync`, and the hourly reconciliation all
take the same step: read the subscription from Stripe as it is now and set the
licence to match (section 1's status table). So a lost, late, duplicated or
out-of-order event does not leave a family with the wrong licence: the next
event or the next hourly run puts it right. If a sync fails inside the
webhook, the Worker releases its claim on the event and answers 500, so Stripe
retries.

Once an hour the reconciliation lists every subscription tagged with a Bede
plan (Stripe's subscription search on `metadata["bede_plan"]`, every page).
Search is eventually consistent, so it is used only to find ids: each
subscription is read with `subscriptions.retrieve` before anything is
written. Then every active Stripe-linked licence the search did not return is
retrieved and synced too, and the run is `partial` if any cannot be checked. That is how a purchase whose webhook never arrived is issued, and a
cancellation whose webhook never arrived is applied. Another product's
subscriptions on the same Stripe account are never read. Each run is recorded
(`ok`, `partial`, `unavailable`, `error`, `not_configured`) and anything but
`ok` is emailed to `OPERATOR_ALERT_EMAIL` once a day while it lasts, naming
what to do. A subscription that could not be synced (no email on the Stripe
customer, for example) is written to the billing ledger with an operation id;
`GET /operator/operations/<id>` shows which subscription it is, and after the
cause is fixed `POST /operator/subscriptions/<subscription id>/sync` or the
next hourly run syncs it. These rows carry the action
`subscription_check_failed`.

Two syncs of one new subscription cannot make two licences: the insert relies
on the unique index on `(payment_provider, external_subscription_id)`, and only
the sync whose insert lands emails the key. A cancellation synced at the same
time cannot leave a licence active either: the cancelling sync records the
subscription in `ended_subscriptions` first and then revokes by subscription id;
the insert happens only while no such row exists; and the issuing sync checks
again after its insert, revoking the licence and sending nothing if the
subscription has ended meanwhile. A licence whose sync stopped after the
insert and before its email began is emailed by the next sync, once; a send
that failed is retried by the 15-minute delivery cron. Neither mints a second
licence.

New refund and dispute notifications resolve the specific invoice. A full
confirmed reversal of the current term revokes its license and stops future
renewal. A pending or partial refund, a dispute, or a later failure goes to
review. Earlier terms and ambiguous matches cannot revoke the current term.
Legacy customer flags remain on file.

**What happens when an email does not go out.** Every key is sent through the
delivery ledger (`license_deliveries`), so a provider failure is recorded
instead of lost:

- The trial request still answers 200, with `trial_created_email_delayed`, and
  the page says so. The key is stored.
- The 15-minute cron re-tries, backing off 5 minutes, 15 minutes, 1 hour,
  6 hours and 1 day, six attempts in all, then stops and waits for the operator.
- The customer can press the button again two minutes after a failed attempt;
  that re-tries the same key. A key the provider **accepted** is never re-sent
  by a repeat request, so the endpoint cannot be used to mail someone else.
- The operator sees what is stuck with `GET /operator/deliveries` (emails
  masked), and resends any key, even one marked sent, with
  `POST /operator/licenses/<id>/resend`.

"Sent" means the provider accepted the message and returned its id, which is
stored. It does not prove the mailbox received it; bounces are reported in the
Resend dashboard.

## 6. Verify: both registration flows, end to end

**Do this in test mode before going live.** These are the two flows a
family runs with no operator in the loop — the whole point of the service.

**The purchase path:**

1. On the storefront, pick the Annual Family Membership and Subscribe —
   Stripe's hosted checkout opens (test card `4242 4242 4242 4242`, any
   future expiry, any CVC).
2. Pay. The `checkout.session.completed` webhook fires; the Worker verifies
   the signature, reads the subscription back from Stripe, maps its
   `bede_plan` tag to `{tier: core, seats: 6}`, signs the license in the exact
   wire format `core/licensing.py` verifies, stores the row, and emails the
   key.
3. Confirm in D1 —
   one row, `active`, `valid_until` one year out. On staging (where this
   check is meant to run first):

   ```bash
   npx wrangler d1 execute bede-licenses-staging --remote --env staging \
     --command "SELECT id, tier, seats, status, valid_until FROM licenses;"
   ```

   On production:

   ```bash
   npx wrangler d1 execute bede-licenses --remote \
     --command "SELECT id, tier, seats, status, valid_until FROM licenses;"
   ```
4. Confirm the email arrived, showing the license key on its own line under
   "Your license key:" (no `LICENSE_KEY=` prefix).
5. **Production:** paste the key into a running family instance's License
   card (or `.env`). It verifies and the gate lifts — the same act as every
   hand-issued sale before this service existed.
   **Staging:** its keys are signed with the staging keypair (section 3a), so
   a real install rejects them, on purpose. Check the signature with the
   unmodified verifier pointed at the staging public half instead:

   ```bash
   cd homeschool-api
   python - <<'PY'
   import core.licensing as lic
   lic.PUBLIC_KEY_PEM = open("/path/to/staging-public.pem").read()
   print(lic.verify_license("<paste the key from the email>"))
   PY
   ```

**The trial path:**

1. After verified household activation, enter the verified email on the trial card — no card, no
   checkout, same page.
2. A `trial` license signed with a 30-day baked-in expiry arrives by email
   immediately. One trial per household: a second request for the same
   email issues no new key and answers `already_active`. If the first key's
   email has not gone out, that request re-tries the same key instead, at
   most once every two minutes (section 5b).
3. Paste into a family instance as above.

Deliver the family the key and a pointer to
[`PRODUCTION_SETUP.md`](PRODUCTION_SETUP.md). Nothing about the key is
secret in transit the way a password is — it authorizes one household's
install and carries their own name.

**Renewal and revocation need no family action, ever.** A renewal moves the
subscription's period end, and the sync moves the row's `valid_until` with it
(a licence an operator, a refund or a dispute revoked stays revoked; see
section 7); the family's instance
picks the extension up on its daily heartbeat — nobody re-pastes a key.
A cancelled or unpaid subscription revokes the row, and the instance
reverts to the gated mode a family already knows from an expired license.
The heartbeat only runs where the family opted in, by setting
`LICENSE_SERVER_URL` (the setting itself is in
[`PRODUCTION_SETUP.md`](PRODUCTION_SETUP.md); what the family sees when it is
on is [`PARENT_SETUP.md`](PARENT_SETUP.md) §9); unset, an
instance keeps today's fully-offline behavior forever.

## 7. The operator API (support, not fulfillment)

Token-authenticated with `OPERATOR_TOKEN` — every request carries
`Authorization: Bearer $OPERATOR_TOKEN`; a missing or wrong token answers
401. If the secret was never put, the whole API answers 503 — disabled,
never open. It exists so support never means querying D1 by hand:

- **List licenses** — find a customer's row, see its status,
  `valid_until`, and activations used against `max_activations`.
- **Revoke** — manually (a refund, a chargeback, a leaked key); idempotent,
  so repeating it is safe. An operator revoke is administrative: a sync never
  undoes it. If the subscription stays paid, the sync records the paid term
  and emails you, so you can refund it or reinstate.
- **Reinstate** — `POST /operator/licenses/<id>/reinstate` lifts an
  administrative revocation (operator, refund, dispute, a cancelled
  subscription, or a licence revoked before this was recorded). It is the only
  way out of one; a sync reactivates a licence on its own only when the
  provider revoked it and Stripe says the subscription is active again.
- **Holds** — `GET /operator/licenses?hold=1` lists licences a refund or a
  dispute put on hold; `POST /operator/licenses/<id>/release-hold` clears one.
  A hold does not change what a family's install sees.
- **Resync** — `POST /operator/subscriptions/<sub_id>/sync` sets the licence
  from the subscription's current state in Stripe, the same step webhooks and
  the hourly run take. Safe to repeat: once the licence matches, it changes
  nothing.
- **Operations** — `GET /operator/operations/<op_id>` lists the billing-ledger
  rows of one operation (the id an alert names): which licence and which
  subscription it concerned, and what happened.
- **Comp** — mint a complimentary annual license for an email: the paid
  shape (tier `core`, six seats, full term) with no Stripe identity, and
  the key delivered to that email like any purchase. Refused (409
  `has_paid_subscription`) when that email already has an active paid Bede
  licence.
- **Resend the delivery email** — a family that lost the original email
  gets the same key re-delivered; no re-issue, no new row.

A family can do two of these themselves, with no operator:

- **Send my key again** — `POST /v1/key/resend` with `{"email": ...}` emails
  each active key on that address to that address and nowhere else, at most
  once per licence every 15 minutes. It answers at once and does the lookup in
  the background, so neither the answer nor its timing says whether the
  address matched.
- **Manage billing** — `POST /v1/billing/portal` with `{"license_key": ...}`
  answers a Stripe Customer Portal link for that subscription (update a card,
  see invoices, cancel). A key that matches no subscription answers exactly
  as the cancellation routes do. The three cancellation routes stay as they
  are.

The concrete routes are defined and tested in `license-server/`. Revoking
takes effect at the customer's next heartbeat (daily, jittered) or their
next activation attempt — bounded by the 30-day offline grace window an
offline install is owed.

## Rotation (event-driven, not scheduled)

**There is no rotation calendar for the signing key, by decision.**
[`DECISIONS.md`](DECISIONS.md) entry 31 rules the lifecycle of an
offline-verified credential: a bounded lifetime, fail-closed detection, and
a named owner — not an interval. The server-tracked model this service
introduces changes *renewal*, not that ruling: the Worker's
`ED25519_PRIVATE_KEY` is still the minting authority for every license,
and rotation remains what it is today — an event-driven response to
suspected or confirmed exposure.

If the key is (or may be) exposed — it appeared anywhere other than the
Workers Secret and your offline backup — the sequence is:

1. Generate a new keypair (`scripts/generate_license_keypair.py`).
2. `wrangler secret put ED25519_PRIVATE_KEY` with the new private key.
3. Paste the new public key into `core/licensing.py`'s `PUBLIC_KEY_PEM`
   and ship it — every deployment verifies against the embedded key, so
   the new public key reaches families with `make update` like any other
   release.
4. Re-issue every active license and re-deliver: server-issued licenses
   are re-signed from their stored rows and re-emailed (the operator API's
   resend); hand-issued licenses come from your own ledger — which is why
   [`SELLING_BEDE.md`](SELLING_BEDE.md) says start the ledger from the
   first sale.
5. The old key is dead once no deployment verifies against it any longer.

Steps 3–4 invalidate every issued license simultaneously — that is the
honest cost, and under an active incident
[`INCIDENT_RESPONSE.md`](INCIDENT_RESPONSE.md)'s "Compromised license
signing key" section governs: it records that there is no migration plan
to invent under incident conditions, and this runbook is the planned,
deliberate version of the same operation.

## Related

- [`LICENSE_SERVER_DESIGN.md`](LICENSE_SERVER_DESIGN.md) — the architecture
  this runbook deploys
- [`SELLING_BEDE.md`](SELLING_BEDE.md) — the manual runbook Co-op and Network
  sales keep using
- [`PRODUCTION_SETUP.md`](PRODUCTION_SETUP.md) — the family's install and
  the License card
- [`DECISIONS.md`](DECISIONS.md) — entries 28 (explicit tier mapping), 29
  (trials are signed-tier only), 31 (key lifecycle), 35 (launch catalog)
- `homeschool-api/core/licensing.py` — the verification side, unmodified
- `homeschool-api/scripts/issue_license.py`,
  `homeschool-api/scripts/generate_license_keypair.py` — the pairing proof
  and new keypairs
