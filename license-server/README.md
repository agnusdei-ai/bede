# Bede License Server

A Cloudflare Worker + D1 that owns checkout → issuance for Bede's Family
Membership, so a sale never requires the operator's laptop. Implements
`docs/LICENSE_SERVER_DESIGN.md`, narrowed to launch scope; deployment is
`docs/LICENSE_SERVER_SETUP.md`.

**It emits license keys in exactly the wire format `homeschool-api/core/licensing.py`
verifies.** That equality is asserted two ways, both in CI:

- `../homeschool-api/tests/test_license_server_cross_language.py` — a
  Worker-generated signed vector verified by the unmodified Python verifier.
- `test/runtime-signing.test.ts` — the same vector signed INSIDE the real
  Workers runtime (workerd, via `@cloudflare/vitest-pool-workers` with this
  project's own `wrangler.jsonc`). A Node WebCrypto pass proves nothing about
  what Cloudflare's runtime accepts.

## Layout

```
wrangler.jsonc            Worker config: main + D1 binding `DB` (database `bede-licenses`)
migrations/0001_init.sql  customers / licenses / activations / webhook_events
src/index.ts              fetch handler → route table (404 unknown, 405 wrong method)
src/routes/storefront.ts  GET / (storefront page) + GET /checkout/family-annual
src/routes/trial.ts       POST /v1/trial — self-serve, no-card trial key
src/routes/runtime.ts     POST /v1/activate, POST /v1/validate — the family heartbeat
src/routes/account_flag.ts POST /v1/account-flag — a family's Bede asks for a safety review
src/routes/webhooks.ts    POST /v1/webhooks/stripe — verify, claim, sync the subscription
src/routes/billing.ts     POST /v1/billing/portal, POST /v1/key/resend — a family's own billing
src/routes/operator.ts    /operator/* — Bearer OPERATOR_TOKEN; list / sync / comp / revoke / resend
src/adapters/             PaymentAdapter protocol (base.ts) + Stripe webhook adapter
src/sync.ts               syncSubscription: the licence follows the subscription in Stripe
src/reconcile.ts          the hourly sync of every Bede subscription
src/stripe_client.ts      the only place a Stripe client is made; refuses the wrong mode
src/pricing.json          every price: plan, cadence, amount, currency, children, lookup key
src/license/              encode (canonical JSON) / sign (Ed25519) / issue / entitlements
src/email/resend.ts       Resend HTTP delivery of the license-key email
scripts/generate-cross-language-vector.mjs   regenerates test/vectors/* from one source
```

## Scope

The launch surface is complete in code: a storefront page and one checkout
path, a no-card trial, the verified Stripe webhook that turns a payment into
a signed license row and a delivery email (idempotently), the family
instance's `activate`/`validate` heartbeat, and a Bearer-token operator API
for support. Every subscription event, the hourly reconciliation and the
operator's resync read the subscription back from Stripe and set the licence
to match its status (src/sync.ts), so the order events arrive in does not
matter.

**What is NOT complete is the deployment, and two committed values are
placeholders on purpose**, so a half-configured deploy fails loudly instead
of selling something it cannot fulfil:

- `wrangler.jsonc` → `vars.STRIPE_CHECKOUT_LOOKUP_KEYS` is `""`, so no
  checkout is open: `GET /checkout/family-annual` answers 503 and the
  storefront offers the trial. Set it per environment in `wrangler.jsonc`
  `vars` (for example `bede_family_annual`), never in the Cloudflare
  dashboard: `wrangler deploy` replaces the vars with the file's, so a
  dashboard value is wiped.
- `wrangler.jsonc` → `env.staging` carries placeholders (`database_id`
  `REPLACE-WITH-STAGING-D1-ID`, the `workers.dev` subdomain, and
  `owner@example.invalid` as the only address staging may email; replace it
  with a role address on `@agnusdei.ai` and commit that, since a value kept
  only locally is put back by the next deploy from any other checkout), so
  `wrangler deploy --env staging` fails until they are filled in. Staging
  must keep `"routes": []`: an environment inherits `routes` when it omits
  the key, and staging would take over `licensing.agnusdei.ai`.
  `wrangler deploy` with no `--env` is the production deploy.

Both steps, the six Workers secrets, the staging Worker and the end-to-end
test-mode verification are [`docs/LICENSE_SERVER_SETUP.md`](../docs/LICENSE_SERVER_SETUP.md).

## Development

```sh
npm ci
npm run typecheck                      # Worker source (Workers types)
npx tsc --noEmit -p tsconfig.test.json # Tests (Node types)
npx vitest run                         # node project (real-SQLite D1 fake)
                                       # + workerd project (the runtime proof)
```

The node project's D1 fake executes the actual migration SQL against SQLite,
so unique constraints and `ON CONFLICT` clauses have real semantics.

## Configuration

Prices live in `src/pricing.json`, and the storefront, checkout, the licence a
subscription earns and `/v1/health` all read it. Checkout finds the Stripe price
by the plan's lookup key and writes the plan id into the subscription's
`bede_plan` metadata; the licence is issued from that tag, never from the price.
`STRIPE_CHECKOUT_LOOKUP_KEYS` opens checkout per environment, set in
`wrangler.jsonc` `vars`; it ships empty. Secrets
(`ED25519_PRIVATE_KEY`, `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`,
`RESEND_API_KEY`, `OPERATOR_TOKEN`) are Workers secrets — `wrangler secret
put`, never the repo; see the setup runbook.
