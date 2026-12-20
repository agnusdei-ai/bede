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
annual Family Membership ($1,999/year, up to six children) and a free 30-day
no-card trial, self-serve; monthly, Co-op, and Network keep selling through
the manual runbook in [`SELLING_BEDE.md`](SELLING_BEDE.md).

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

1. **Product + price.** In the Stripe dashboard, create one product —
   "Bede Annual Family Membership" — with one recurring price:
   **$1,999 USD per year** (DECISIONS.md entry 67). Monthly, Co-op, and Network are **not** Stripe
   prices at launch; they keep selling through the manual runbook
   ([`SELLING_BEDE.md`](SELLING_BEDE.md)). Copy the price ID
   (`price_...`) and set it as `STRIPE_PRICE_ID_ANNUAL` (section 4, "Two
   values that are NOT secrets"). The Worker's configuration maps exactly one price ID to
   the entitlement `{tier: "core", seats: 6}` (with `max_activations` 2).
   That mapping is configuration, never user input — the explicit-mapping
   rule of [`DECISIONS.md`](DECISIONS.md) entry 28. A price ID the Worker
   does not know produces no license and a logged error.

   **If you ever add a second row** (entry 26 rules monthly in, pending a
   `contract_version` agreed with `agnusdei-ai/locuto`), every row must state
   its own `cadence`. The annual checkout resolves its row **by cadence, not
   by list position** — it used to take `configuredEntitlements()[0]`, which
   agreed with the page's annual price only while one row existed, so a
   monthly row listed first would have charged the monthly price under annual
   copy. Two rows claiming `cadence: "annual"` is refused rather than
   resolved: `GET /checkout/family-annual` answers 503 until exactly one is
   configured, because a checkout that charges the wrong price is worse than
   one that is honestly unavailable.
2. **Optional: Stripe Tax (a dashboard follow-up, not built here).** The seller of record — the operator — is
   responsible for sales tax / VAT on these sales. Stripe Tax can
   calculate and collect it at checkout automatically. Enable it in Stripe
   (Settings → Tax) if you want Stripe to handle registration-driven
   calculation; whether and where you are obligated to collect is a legal
   question this runbook does not answer. Stripe Tax is an operator
   choice, not a build step — checkout works with it on or off. The Stripe
   customer portal (where a family updates a card) is likewise dashboard work
   still to do; the Worker has its own cancellation routes and needs neither.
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
   | `checkout.session.completed` | A checkout finished. If it is paid (`payment_status` `paid`, or `no_payment_required` when nothing was owed), issue the license, store the row, email the key. If the money has not arrived yet (`unpaid`, from a delayed method such as a bank debit), issue nothing |
   | `checkout.session.async_payment_succeeded` | A delayed payment cleared — issue the license exactly as for a paid checkout. A delayed payment that fails never produces a licence. Subscribe to it even if only cards are switched on: it costs nothing, and a payment method switched on later in the dashboard is then handled |
   | `invoice.paid` | A renewal payment succeeded — extend the license's `valid_until` by one term. A licence revoked for a failed payment comes back; one an operator, a refund or a dispute revoked stays revoked, the payment is recorded and the operator is emailed |
   | `invoice.payment_failed` | A renewal payment failed — Stripe's own retry schedule (Smart Retries) takes over; the licence is revoked only once Stripe stops retrying |
   | `customer.subscription.deleted` | Stripe gave up dunning, or the family cancelled — revoke the license |
   | `charge.refunded` | Money went back to the customer — the licence is put **on hold** (recorded, flagged for the operator, operator emailed), not revoked |
   | `charge.dispute.created` | The customer disputed a charge — the same hold |

   **Refunds and disputes never revoke automatically, for now.** That is an
   owner decision still pending. Turning automatic revocation on is one line,
   `REFUND_AND_DISPUTE_POLICY` in `license-server/src/billing/refund_policy.ts`.
   `customer.subscription.updated` (for example a family choosing to cancel at
   the end of the period) is not subscribed and is not a revocation: access
   runs to the end of what was paid, and `customer.subscription.deleted`
   arrives then.

   **Restricted keys.** A restricted key (`rk_...`) is safer than the full
   secret key. These are every Stripe call the Worker makes, and the
   permission each needs:

   | Call | Used by | Permission |
   |---|---|---|
   | `checkout.sessions.create` | `GET /checkout/family-annual`, and the staging-only test-clock route | Checkout Sessions: write |
   | `subscriptions.list` | Refunds and disputes for a customer Bede has no record of (is this one of Bede's subscribers, or another product's customer?) | Subscriptions: read |
   | `checkout.sessions.list` | The same question, by the storefront's `bede_checkout` marker on the customer's checkouts (asked even while no price is configured) | Checkout Sessions: read |
   | `subscriptions.retrieve` | Cancellation (reading the state back), reconciliation (is the subscription still live) | Subscriptions: read |
   | `subscriptions.update` | Cancellation (`cancel_at_period_end`) | Subscriptions: write |
   | `invoices.list` | Cancellation (open invoices), reconciliation (recently paid invoices) | Invoices: read |
   | price expansion on `subscriptions.retrieve` | Cancellation (the plan shown to the family) | Prices: read |
   | `charges.retrieve` | Disputes (a dispute names its charge, not its customer) | Charges: read |
   | `customers.retrieve` | The staging-only test-clock route | Customers: read (test mode only) |

   Without Invoices or Subscriptions read, the hourly reconciliation against
   Stripe records `unavailable` and emails the operator once a day for as
   long as it keeps failing (a send that fails is retried on the next run),
   never "all clear". Without Charges read, a dispute is recorded as unmatched and
   emailed, and no licence is held. Without Subscriptions or Checkout Sessions read, a refund
   or dispute for a customer Bede has no record of is recorded and alerted
   anyway, since Bede cannot tell whether it is one of its own. An empty
   price does not mean nothing was sold: a purchase made while the price was
   set, whose webhook was lost, is recovered once the price is set again. So
   while no price is configured Stripe is still asked, by the `bede_checkout`
   marker on the customer's checkouts; a customer with none is another
   product's and is ignored, and one with a Bede checkout is recorded, so the
   licence the recovery issues later is held.

   Configure the retry schedule in the Stripe dashboard's subscription
   settings; revocation happens when Stripe finally cancels an unpaid
   subscription, which is when `customer.subscription.deleted` fires.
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
   subdomain into `PUBLIC_BASE_URL`, and a **test-mode** `price_...` into
   `STRIPE_PRICE_ID_ANNUAL`. Replace `owner@example.invalid` in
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
attaches only to a customer created on it, and the storefront's checkout
passes no customer, so staging has one extra operator route,
`POST /operator/test-clock-checkout`. It answers 404 unless
`STRIPE_TEST_CLOCK_CHECKOUT` is `enabled` (set only in the staging block) and
`BEDE_ENVIRONMENT` is `staging`, and 403 for a live key.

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
   end. `invoice.paid` arrives and the licence's `valid_until` moves to the new
   period end (`GET /operator/licenses`).
5. **Declined renewal:** after subscribing, attach card
   `4000 0000 0000 0341` to the customer and make it the default, then advance
   the clock. `invoice.payment_failed` arrives with a next attempt set: nothing
   is revoked. Keep advancing through Smart Retries; the final failure revokes
   the licence (`revoked_by` `provider_dunning`), or the subscription is
   deleted, depending on your dashboard's settings. Pay the open invoice and
   the licence comes back.
6. Cancelling at the end of the period (`customer.subscription.updated` with
   `cancel_at_period_end`) is not a revocation: the licence stays active until
   `customer.subscription.deleted`.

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
by the next deploy. A wiped price closes checkout, and a payment already in
flight is recorded as `failed` with `unmapped_price`; once the price is back in
the file and deployed, the 15-minute reconciliation issues it, however long
the price was missing (an `unmapped_price` row is not subject to the retry
cap).

**`STRIPE_PRICE_ID_ANNUAL`** is the Stripe price ID (`price_...`) of the
annual Family Membership from section 1: a test-mode price in `env.staging`,
the live one at the top level, committed when production sells. Do not edit
the source for it.

Until it is set, it maps to nothing: `GET /checkout/family-annual` answers 503,
the storefront shows no Subscribe button, and a payment webhook issues no
license and logs an error. A value that does not start with `price_` (a
product ID, an amount) is treated the same way, with a logged error, rather
than sending families to a checkout Stripe would reject.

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
amount or Stripe id. Alerts are sent when a paid purchase is stuck or failed,
a key was issued but not delivered, a refund or dispute placed a hold, a
renewal was paid for a revoked licence, or the hourly check against Stripe
could not run. Unset, alerts are logged as errors and not sent, and once a
price is configured `GET /v1/health` answers 503 until it is set. A trial-only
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
rows that hang off them (deliveries, activations, fulfilments, cancellation
requests, reminders). **Staging data is disposable**: anyone who finds the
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
(`wrangler d1 execute bede-licenses --remote --command "DELETE FROM licenses; DELETE FROM customers; DELETE FROM activations; DELETE FROM webhook_events; DELETE FROM fulfilments;"`),
so no test purchase appears in the production database.

## 5. Deploy

Apply migrations first (section 3), then deploy. The order matters: the code
reads migration 0008's columns and 0009's table, so deploying it before the
migrations fails trial delivery and refund handling and turns `/v1/health` red.

```bash
cd license-server
npx wrangler d1 migrations apply bede-licenses --remote
npx wrangler deploy            # production: the top-level block (same as --env="")
```

Wrangler prints the Worker's URL (`https://<your-worker-subdomain>.workers.dev`).
Opening it in a browser renders the storefront page: the Annual Family card
and the trial card, carrying the published figures verbatim — $1,999/year,
up to six children; 30-day trial, no card to start — and one path into checkout, no
processor choice. If the page shows figures that do not match
`demo/public/launch.html` and [`DECISIONS.md`](DECISIONS.md) entry 10, stop
and fix the page before selling anything: the storefront never invents
prices the marketing pages do not already state.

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
`0009_customer_billing_flags.sql`) before the first request.

**Check the deployment is complete.** `GET /v1/health` answers 200 only when
the database, the delivery ledger (migration 0007), migrations 0008 and 0009,
the signing key, the email key and the sender are all present and usable, and
503 with the failing check named otherwise. Once a price is configured it also
requires `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET` and
`OPERATOR_ALERT_EMAIL` (presence only). With `BEDE_ENVIRONMENT` set it also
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
reconciliation against Stripe went (`partial` means the check did not cover
everything: Stripe had more paid invoices than one run reads, more needed work
than one run handles, the check had been failing for longer than it can look
back, or no price is set; the alert says which). The endpoint is public, so anyone can read this
block; that is accepted, because it never contains a value.

**Knowing a payment became a licence.** Every paid purchase and renewal gets a
row in `fulfilments`, with an opaque operation id that is also written on its
delivery row and its billing-ledger rows. It moves `claimed`, `issued`,
`delivered`, or `failed` with a fixed error code. If issuing fails inside the
webhook, the Worker releases its claim on the event and answers 500, so Stripe
retries. The 15-minute cron retries any row stuck short of `issued` for more
than 30 minutes, and once an hour it asks Stripe for invoices on the Bede
price paid since 48 hours before its last completed check (so a payment made
while the check was failing is still found once it works again; listed over
the last 35 days of creation, so a renewal paid late in dunning is found) and
checks each has a licence. Invoices for other products on the same Stripe
account are dropped before any database read, and at most 25 invoices that
need work are handled per run; the rest are handled on the next runs, and the
run is alerted as `partial` meanwhile. If the check had been failing for longer
than those 35 days, the first run that completes is `partial` and the alert
names the span it could never check, so compare Stripe's paid invoices for
those dates by hand. If `STRIPE_PRICE_ID_ANNUAL` is empty (a deploy wiped it)
while Bede holds licences, the check still extends paid renewals for those
subscriptions, and alerts that new purchases cannot be found until the price
is set and deployed. It
never issues a second licence for one subscription, and before it retries a
purchase it asks Stripe whether the subscription is still live: one that is
not (cancelled, often refunded) is marked `subscription_not_live` and never
retried again (that row stays for the alert, and is a refund to check, not a
licence to send), and a check that cannot run (no key, Stripe refused or
failed) is recorded as `subscription_check_unavailable`, issues nothing and is
tried again next tick. A purchase waiting for a missing price does not use up
its retries while it waits. A row that has failed 20 times is not given up on:
it is retried once a day for as long as it stays short of issued, and the
alert says how many are on that slower schedule, so retry it by hand sooner if
you have fixed the cause. A renewal paid for a licence revoked after a failed
payment brings it back only once Stripe says the subscription is still live;
if it has been cancelled, the paid term is recorded, the licence stays revoked
and you are alerted to refund or reinstate it. A cancellation that arrives while a purchase is still
waiting for its retry, or is being issued at that moment, marks it
`subscription_not_live` too: a licence inserted during that moment is revoked
and never emailed, and a late redelivery of the checkout event does not
re-open it. A cancellation that arrives before the checkout at all (Stripe
delivering out of order after an outage, or a first checkout delivery that
failed before its row was written) leaves a tombstone row
(`ended_before_checkout`, never alerted on its own, since it is often another
product's subscription); a checkout or paid first invoice that arrives later
for it issues nothing and turns the row into `subscription_not_live`, which
the alert names. A refund or dispute is remembered against the Stripe
customer (`customer_billing_flags`), so a licence issued for that customer
later (a stranded purchase recovered by the reconciliation) is held and the
operator is told; it is a hold, not a revocation. A refund or dispute on
another product's charge is ignored: when Bede holds no licence and no
purchase for the customer, it asks Stripe whether the customer has a
subscription to a Bede price, and when the answer is no (or the charge has no
customer at all, which a Bede subscription never does) nothing is stored, no
ledger row is written and no one is emailed, so a later Bede purchase by that
customer is not held for it. When Stripe cannot answer, it is recorded and
alerted as before. A checkout on a price
that is not ours (another product on the same Stripe account, or a payment
with no subscription) stores nothing at all: no row, no address. Our own
storefront marks its sessions (`bede_checkout` metadata), so a purchase made
while the price was missing from a deploy is still recovered; its row keeps no
address until the price maps, when the address is read back from Stripe.
Invoices for other products are ignored the same way, both by the hourly
check and by the `invoice.paid` webhook: a renewal on a price we do not sell,
for a subscription with no Bede licence or purchase row, opens no row and
raises no alert. A final failed payment
for an invoice that was in fact paid (its renewal already applied, or a period
the licence already covers) does not revoke, and is recorded in the billing
ledger as a refused revocation. Anything still stuck is emailed to `OPERATOR_ALERT_EMAIL`
with counts and operation ids (one stranded family is enough to alert), at
most once a day per purchase; look them up with
`GET /operator/fulfilments?state=stuck`.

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
   the signature, maps the configured price ID to `{tier: core, seats: 6}`,
   signs the license in the exact wire format
   `core/licensing.py` verifies, stores the row, and emails the key.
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

1. On the storefront, enter an email on the trial card — no card, no
   checkout, same page.
2. A `trial` license signed with a 30-day baked-in expiry arrives by email
   immediately. One active trial per email: a second request for the same
   email issues no new key and answers `already_active`. If the first key's
   email has not gone out, that request re-tries the same key instead, at
   most once every two minutes (section 5b).
3. Paste into a family instance as above.

Deliver the family the key and a pointer to
[`PRODUCTION_SETUP.md`](PRODUCTION_SETUP.md). Nothing about the key is
secret in transit the way a password is — it authorizes one household's
install and carries their own name.

**Renewal and revocation need no family action, ever.** A renewal is
`invoice.paid` extending the row's `valid_until` (a licence an operator, a
refund or a dispute revoked stays revoked; see section 7); the family's instance
picks the extension up on its daily heartbeat — nobody re-pastes a key.
A cancellation or exhausted dunning revokes the row, and the instance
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
  so repeating it is safe. An operator revoke is administrative: a later paid
  renewal keeps it revoked, records the payment and emails you, so you can
  refund it or reinstate.
- **Reinstate** — `POST /operator/licenses/<id>/reinstate` lifts an
  administrative revocation (operator, refund, dispute, a cancelled
  subscription, or a licence revoked before this was recorded). It is the only
  way out of one; a renewal reactivates a licence on its own only when it was
  revoked for a failed payment.
- **Holds** — `GET /operator/licenses?hold=1` lists licences a refund or a
  dispute put on hold; `POST /operator/licenses/<id>/release-hold` clears one.
  A hold does not change what a family's install sees.
- **Fulfilments** — `GET /operator/fulfilments?state=stuck|failed|all` lists
  paid purchases by operation id (the id an alert names), with no customer
  email.
- **Comp** — mint a complimentary annual license for an email: the paid
  shape (tier `core`, six seats, full term) with no Stripe identity, and
  the key delivered to that email like any purchase.
- **Resend the delivery email** — a family that lost the original email
  gets the same key re-delivered; no re-issue, no new row.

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
- [`SELLING_BEDE.md`](SELLING_BEDE.md) — the manual runbook monthly, Co-op,
  and Network sales keep using
- [`PRODUCTION_SETUP.md`](PRODUCTION_SETUP.md) — the family's install and
  the License card
- [`DECISIONS.md`](DECISIONS.md) — entries 28 (explicit tier mapping), 29
  (trials are signed-tier only), 31 (key lifecycle), 35 (launch catalog)
- `homeschool-api/core/licensing.py` — the verification side, unmodified
- `homeschool-api/scripts/issue_license.py`,
  `homeschool-api/scripts/generate_license_keypair.py` — the pairing proof
  and new keypairs
