# Phase 4 family billing and activation

December 23, 2026. Stacked on #1139 at 8de7748. Test mode only. The physical installer and production release remain on hold.

## What ran

| Boundary | Result |
| --- | --- |
| Stripe hosted Checkout | A separate pre-tax simulation used the sandbox annual catalog price. Stripe reported one payment for USD 2,599.00, a paid invoice, an active subscription and a completed Checkout Session. The return went to test documentation. No school offer or live checkout was opened. |
| Stripe hosted billing | The fictional family viewed one paid invoice, canceled renewal, reactivated the plan, changed the customer and subscription payment method from test Visa to test Mastercard and canceled renewal again. Stripe confirmed one subscription and one payment on the original invoice. Canceling renewal retained the invoice and access until December 23, 2027 for this fixture. Stripe returned an explicit cancellation timestamp equal to the item period end with the boolean flag false. The fixture was left with renewal off. |
| Worker replay | Stripe test events and provider readbacks were retrieved separately. A temporary test used the sandbox session and quote in SQLite, re-signed the notifications locally, and supplied provider responses to the Worker. Both the reordered event path and staging invitation path passed. The redirect alone granted nothing. Repeated notifications created a single license. The first computer could retry, a second could join and a third was refused. The portal redirect in this replay used a mock. |
| App verification and migration | A temporary Python test verified the issued grant with the test public key and confirmed rejection under the production public key. A fresh SQLite store had no learner records. A separate Bede encrypted snapshot restored two fictional learners after removing the source fixture. An incorrect recovery code did not restore data. No packaged PostgreSQL migration or hardware claim follows. |
| Repeatable regression | Both TypeScript projects passed, 738 licensing tests passed, and the isolated staging entry point bundled in a Wrangler dry run. The checked-in tests use mock provider responses and block external traffic. No raw event, session URL, token, customer record or key is in this report. |

## Reproduce offline

From the license-server directory with locked dependencies installed, run:

```sh
npm run typecheck
npx --no-install tsc -p tsconfig.test.json
npm test
npx --no-install wrangler deploy src/staging.ts --env staging --dry-run
```

The route tests cover order binding, identity separation, the installation limit, portal eligibility and exact cancellation dates. The separate staging access test covers a one-use invitation, logout, wrong-origin requests, live-key rejection and closed checkout. The tests in checkout_tax.test.ts retain the existing tax gate.

## Hosted verification still required

No direct Stripe delivery to Cloudflare was verified. The Stripe sandbox had no webhook destination and Cloudflare now has the isolated staging database with 11 migrations and the access schema, but no staging licensing Worker. The hosted tests above used Stripe directly. Tax settings were pending. A commercial checkout remains blocked.

Use only a separately authorized staging D1 database with the license migrations and scripts/staging-access.sql. Use the staging entry point explicitly, with its own workers.dev address, no custom routes, an independent signing key, a restricted test key (full test keys are rejected) and the corresponding sandbox endpoint secret. Mail stays disabled until a single controlled adult inbox, a dedicated staging sender and a send-only staging credential are present. Verify mailbox receipt separately from provider acceptance. Do not point the sandbox at the production database. Limit subscribed events to the test journey. Verify the staging environment and test-mode health before exercising it.

Only a test operator may prepare a fictional household and matching pre-tax test order. Record the exact approved quote, customer, operation, price and session before the test payment. Never infer a household from an email, an address or the return page. Issue independent random 32-byte hex invitation and installation credentials, storing only SHA-256 digests with short expiry in sandbox_access. Scope the host grant to one installation ID. Use /membership/sign-in for the invitation and a separate bearer credential from the installed service for POST /v1/membership/activate. No browser should receive the signed license. Expire test grants and remove fixture data after verification.

The sandbox invitation models an already verified adult. A production identity provider, native account pairing, independent security review and a decision to enable sales remain separate. The sandbox entry point supplies no purchase permission and does not alter tax settings.

## Staging preflight

Use only the Agnus Dei account and the standalone bede-license-server-staging Worker, with bede-licenses-staging bound as DB. Use no custom domains, production bindings, scheduled jobs or deployment previews. The staging entry point keeps public checkout and direct cancellation routes closed. Stripe billing management runs through the test portal. After signature verification, the staging webhook ignores events outside the pre-recorded family annual order. Use a newly created sandbox customer with no other subscriptions.

Provision STRIPE_SECRET_KEY, STRIPE_WEBHOOK_SECRET, ED25519_PRIVATE_KEY, RESEND_API_KEY, RESEND_FROM_ADDRESS and STAGING_ADULT_INBOX directly through protected staging settings. Never log or commit values. Verify the inbox is controlled before enabling delivery. Leave the endpoint disabled until the isolated signing key, restricted sandbox permissions, dedicated webhook secret and inbox controls have been checked. No hosted delivery or email receipt is claimed here.

## Review follow-up

- The isolated family flow uses one membership confirmation for first delivery and retries. HTML and plain text link to the membership page without a license key or installation instructions. The retry test invokes the retry handler directly. No staging schedule is enabled.
- An eligible unpaid renewal extends access for seven days from its recorded due time. Existing validation, authorized host activation and the membership page use the same deadline. The page distinguishes recovery from paid access. The tests cover missing recovery, the open window and its exact end.
- If the portal cannot open, a signed-in owner with one reconciled purchase can submit a same-origin cancellation request. The staging database records a pending receipt, deduplicates retries and logs the request. An operator must still resolve it. It makes no Stripe change. The generic cancellation endpoints remain closed on the isolated Worker.
- These are local results. The staging webhook accepts subscription changes only. No hosted reversal, delivery, purchase or activation result follows.

## Manage membership sign-in code (staging only)

The membership confirmation stays free of credentials. Its **Manage membership** link selects the reconciled license by opaque reference; reference possession does not authorize billing. On the isolated staging sign-in page, requesting a code sends a separate, 10-minute, one-use authorization code only to the configured controlled adult inbox, and only for a pre-recorded settled fictional order. It uses the existing digest-only `sandbox_access` invitation and authenticated browser session; a host activation credential remains separate. Requests for unknown or ineligible references receive the same response, and D1 prevents concurrent issuance while an invitation or session is outstanding. Rate limits and same-origin checks apply. The code is never in a URL or the original confirmation, never printed, and never grants a device license. A mail failure releases only that invitation for another request. This requires no new D1 migration or new secret.

This does not implement or authorize real household identity. Production must still obtain verified adult authority from the private `HOUSEHOLDS` service, bind the session and pair native devices. Previously delivered staging confirmation emails lack the reference and must be superseded by a fresh confirmation before the self-service request path can be exercised. No production routes or sales gates are opened.

## Secure Stripe handoff

Keep deployment on hold. Record owner approval for the exact reviewed commit, Agnus Dei account and isolated target before publishing any Worker or enabling a webhook. Never use the default production configuration. The generic staging block has placeholders and schedules. The isolated build uses src/staging.ts, no custom routes, no previews, no schedules, a separate rate limiter, closed checkout and only the staging database.

1. In [Stripe API keys](https://dashboard.stripe.com/apikeys), confirm the Agnus Dei Technologies sandbox. Create a dedicated account-level restricted key for Bede's own integration with custom permissions. Start with none. Grant read access for Customers, Subscriptions, Invoices including Invoice Payments, Checkout Sessions, Payment Intents and Charges. Grant write for portal sessions only via the customer portal permission. This is the requested API scope, pending a sandbox permissions test. If a scope is unavailable or grouped with broader writes, stop and review the mapping. Never enable subscription writes or use a full key as a fallback.
2. Keep the restricted test key in an approved encrypted vault under STRIPE_SECRET_KEY. Do not share a key with an agent. Do not place values in commands, files, tickets, clips with history enabled, screenshots or build output.
3. After approval and isolated target setup, open [Workbench webhooks](https://dashboard.stripe.com/webhooks) in the same sandbox. Choose Create an event destination, Your account, Snapshot, and the tested API version 2025-09-30.clover if available. If unavailable, verify payload compatibility before enabling delivery. Use checkout.session.completed, invoice.paid and customer.subscription.updated for the bounded card exercise. Select Webhook endpoint and enter https://bede-license-server-staging.agnusdei.workers.dev/v1/webhooks/stripe. Use a fresh sandbox destination. Keep it disabled during preparation. If creation enables delivery, defer creation until authorized and ready. Store that destination's signing secret under STRIPE_WEBHOOK_SECRET. A CLI forwarding secret is different.
4. After explicit staging deployment approval, use Cloudflare Workers & Pages, bede-license-server-staging, Settings, Variables and Secrets, Add, Secret. Enter the two named secrets directly using protected vault transfer. Check the target again before applying. The dashboard Deploy action publishes a version. Never use it during the hold. Keep the separate test signing key, mail sender, send-only mail credential and controlled adult inbox isolated as described above.
5. Verify names and test-mode health only. Use the approved new sandbox household and test order. Confirm signed delivery, exactly one entitlement, key-free inbox receipt and authenticated activation. Keep evidence free of secrets and customer information. Disable the destination and expire test access after the exercise.

References: [Stripe keys](https://docs.stripe.com/keys), [Stripe webhooks](https://docs.stripe.com/webhooks), [Cloudflare Worker secrets](https://developers.cloudflare.com/workers/configuration/secrets/).
