# Phase 3 membership remediation lab

Run `node --test license-server/sandbox/phase3/membership.test.mjs` from the repository root with Node 24.24.0. The isolated run passed 27 tests. Every database is temporary. No Stripe, identity provider, email service, production route or learning record is accessed.

| Finding | Tested behavior | Remaining integration evidence |
| --- | --- | --- |
| Repeat trial | Persist one claim per verified household and benefit. Shared canonical residences prompt review. A changed email cannot restart the clock. | Bind the trial and storefront routes to verified sessions and activation, including legacy history. Validate address normalization and independent review. |
| Zero invoice | Require consent, matching order and positive payment, active subscription and matching price, term, customer and currency. Reject unresolved tax. | Supply authoritative order and expanded Stripe reads to sync. Preserve separate legacy and free plans. The pre-tax fixture is test-only. |
| Refund scope | Match credits to a payment and charge. Queue one renewal stop per fully refunded order. A later failure opens review without restoring lessons. | Wire signed webhook dispatch and fresh reads. Execute and confirm scoped stop requests against test subscriptions. Check pending, partial and disputed cases with operators. |
| Renewal recovery | Derive access from the original renewal due time. Pause after seven days. Protect the founding rate until day 30 and check notice, confirmed failure and faults. | Persist notice evidence and verify device refresh and offline enforcement separately. |

The adapter contract assumes immutable server-side orders, trusted household identifiers, a stable secret, complete snapshots and serialized reads with local revisions. Never accept these inputs from a browser or use Stripe event creation time as a revision. Times use Unix seconds and amounts use cents. A confirmed reservation is an upstream prerequisite. This lab does not allocate inventory, dispatch queued actions or authorize checkout.

Keep the four Worker findings open until route integration and regression tests pass. No deployment, installer change, school pilot or Phase 4 acceptance is included.
