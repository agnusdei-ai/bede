# Phase 4 family billing and activation

December 23, 2026. Stacked on #1139 at 8de7748. Test mode only. The physical installer and production release remain on hold.

## What ran

| Boundary | Result |
| --- | --- |
| Stripe hosted Checkout | A separate pre-tax simulation used the sandbox annual catalog price. Stripe reported one payment for USD 2,599.00, a paid invoice, an active subscription and a completed Checkout Session. The return went to test documentation. No school offer or live checkout was opened. |
| Stripe hosted billing | The fictional family viewed one paid invoice, canceled renewal, reactivated the plan, changed the customer and subscription payment method from test Visa to test Mastercard and canceled renewal again. Stripe confirmed one subscription and one payment on the original invoice. Canceling renewal retained the invoice and access until December 23, 2027 for this fixture. Stripe returned an explicit cancellation timestamp equal to the item period end with the boolean flag false. The fixture was left with renewal off. |
| Worker replay | Stripe test events and provider readbacks were retrieved separately. A temporary test used the sandbox session and quote in SQLite, re-signed the notifications locally, and supplied provider responses to the Worker. Both the reordered event path and staging invitation path passed. The redirect alone granted nothing. Repeated notifications created a single license. The first computer could retry, a second could join and a third was refused. The portal redirect in this replay used a mock. |
| App verification and migration | A temporary Python test verified the issued grant with the test public key and confirmed rejection under the production public key. A fresh SQLite store had no learner records. A separate Bede encrypted snapshot restored two fictional learners after removing the source fixture. An incorrect recovery code did not restore data. No packaged PostgreSQL migration or hardware claim follows. |
| Repeatable regression | Both TypeScript projects passed, 736 licensing tests passed, and the isolated staging entry point bundled in a Wrangler dry run. The checked-in tests use mock provider responses and block external traffic. No raw event, session URL, token, customer record or key is in this report. |

## Reproduce offline

From the license-server directory with locked dependencies installed, run:

```sh
npm run typecheck
npx --no-install tsc -p tsconfig.test.json
npm test
npx --no-install wrangler deploy src/staging.ts --env staging --dry-run
```

The new route tests cover order binding, identity separation, the installation limit, portal eligibility and exact cancellation dates. The separate staging access test covers a one-use invitation, logout, wrong-origin requests, live-key rejection and closed checkout. The tests in checkout_tax.test.ts retain the existing tax gate.

## Hosted verification still required

No direct Stripe delivery to Cloudflare was verified. The Stripe sandbox had no webhook destination and Cloudflare had no staging licensing database or Worker. The hosted tests above used Stripe directly. Tax settings were pending. A commercial checkout remains blocked.

Use only a separately authorized staging D1 database with the license migrations and scripts/staging-access.sql. Use the staging entry point explicitly, with its own workers.dev address, no custom routes, an independent signing key, a restricted test key (full test keys are rejected) and the corresponding sandbox endpoint secret. Mail stays disabled until a single controlled adult inbox, a dedicated staging sender and a send-only staging credential are present. Verify mailbox receipt separately from provider acceptance. Do not point the sandbox at the production database. Limit subscribed events to the test journey. Verify the staging environment and test-mode health before exercising it.

Only a test operator may prepare a fictional household and matching pre-tax test order. Record the exact approved quote, customer, operation, price and session before the test payment. Never infer a household from an email, an address or the return page. Issue independent random 32-byte hex invitation and installation credentials, storing only SHA-256 digests with short expiry in sandbox_access. Scope the host grant to one installation ID. Use /membership/sign-in for the invitation and a separate bearer credential from the installed service for POST /v1/membership/activate. No browser should receive the signed license. Expire test grants and remove fixture data after verification.

The sandbox invitation models an already verified adult. A production identity provider, native account pairing, independent security review and a decision to enable sales remain separate. The sandbox entry point supplies no purchase permission and does not alter tax settings.

## Staging preflight

Use only the Agnus Dei account and the standalone bede-license-server-staging Worker, with bede-licenses-staging bound as DB. Use no custom domains, production bindings, scheduled jobs or deployment previews. The staging entry point keeps public checkout and direct cancellation routes closed. Stripe billing management runs through the test portal. After signature verification, the staging webhook ignores events outside the pre-recorded family annual order. Use a newly created sandbox customer with no other subscriptions.

Provision STRIPE_SECRET_KEY, STRIPE_WEBHOOK_SECRET, ED25519_PRIVATE_KEY, RESEND_API_KEY, RESEND_FROM_ADDRESS and STAGING_ADULT_INBOX directly through protected staging settings. Never log or commit values. Verify the inbox is controlled before enabling delivery. Leave the endpoint disabled until the isolated signing key, restricted sandbox permissions, dedicated webhook secret and inbox controls have been checked. No hosted delivery or email receipt is claimed here.
