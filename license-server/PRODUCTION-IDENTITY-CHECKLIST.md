# Production household identity and device pairing

**Status:** code and contract review, not a deployed identity service. Keep checkout and production membership routes closed. This checklist covers the identity work that can proceed alongside payment tests.

## What exists

- `src/household.ts` accepts an opaque session, resolves the verified adult and checks the household. It separates permission to start a trial, purchase, manage billing, and bind an installation.
- `src/staging.ts` implements short-lived fictional invitations and host grants. It cannot authorize a real household or purchase.
- `src/routes/membership.ts` restricts membership management and native activation to staging, even when credentials are present. It returns the signed license only to an authorized host.
- `homeschool-api/core/encryption.py` creates the stable installation ID. `homeschool-api/routers/adult_signin.py` authenticates the local parent; `core/license_heartbeat.py` validates licenses, and `routers/admin.py` imports a signed license. Those local credentials do not prove a verified hosted adult or household.
- Agnus Dei Portal uses Supabase Auth and a separate Socure ID+ / DocV adult attestation. Its documented account creation follows a paid consent charge for a child. That flow does not satisfy Bede's no-card trial policy. It is a useful existing verification pattern, not a production Bede identity authority.

## Close the identity work in this order

| Step | Required evidence |
|---|---|
| 1. Confirm the account boundary | Confirm which existing, authorized service will supply Bede's independently verified adult account before payment. If Portal is the service, separate Bede's account entry from Portal's paid child-seat flow. Login, email ownership alone, a successful checkout and local parent sign-in are not adult verification. No learner information belongs in the hosted account. |
| 2. Confirm the data contract | The server verifies session expiry, revocation, email ownership and the adult's current attestation. Return an opaque household ID, first successful activation time in exact UTC milliseconds, separate purchase permission, optional keyed residence token and an independent-review decision. The browser may not supply these authorizations. A change of email or device must not restart a trial. |
| 3. Bind the service | Add the production resolver through a private authenticated boundary using the existing approved service configuration. If the provider is not a Worker, use a reviewed authenticated adapter rather than assuming a direct Cloudflare service binding can reach it. The public licensing Worker must not accept Portal cookies, local parent tokens or self-asserted IDs in place of its own authenticated session. Test the resolver before enabling any sale. |
| 4. Reconcile existing accounts | Rehearse a reversible account-to-household mapping from authoritative review. Never infer the mapping from an email or address. One verified household retains its original trial and paid history, including terminal subscriptions. Review conflicts and unresolved rows before migration. Preserve existing access and prove rollback using a redacted fixture. |
| 5. Pair the local installation | The local Bede service initiates a short-lived pairing request for its stable installation ID; an authenticated, independently verified owner explicitly approves that request. Resolve a one-use or revocable machine credential only to that household and install ID. Keep browser and machine credentials separate, and never put a signed license or machine bearer in a browser response, URL, or log. Reuse the local offline signature check, license persistence and heartbeat after the host obtains the grant. |
| 6. Verify and release | Test two households, two permitted installations and a refused third, wrong household and installation, an unverified adult, expired/revoked/replayed pairing, missing or expired browser session, provider outage, malformed identity response, race, email change, installation replacement and migration. Verify local app restart, billing changes and term expiry before making any production route available. |

The local identity-boundary regression tests use real SQLite with a fake Stripe provider. They prove that a missing, unverified, malformed or unreachable authority cannot issue a trial or open checkout, and production cannot use staging membership credentials. They do not prove identity-provider behavior or physical-device pairing.

## Sign-off

- [ ] Existing identity service, verification method and Bede account boundary confirmed.
- [ ] Production resolver is configured and tested with verified and refused fixture adults.
- [ ] Account mapping rehearsal passes; unresolved accounts are handled without guessing.
- [ ] Native pairing proves one stable installation identity and separate machine authority.
- [ ] Cross-household, expiration, revocation, replay and outage tests pass.
- [ ] Exact release candidate and local installer exercise pass.
- [ ] Owner authorizes the production configuration after the other commerce and release gates pass.

References: `docs/DECISIONS.md`, entry 70; `docs/LICENSE_SERVER_SETUP.md`, Phase 3 integration; [Portal verification gate](https://github.com/agnusdei-ai/portal/blob/c5f65f19193a17c782791cbb686a02a4bf615f6f/src/lib/verification/gate.ts); [Portal verification intake](https://github.com/agnusdei-ai/portal/blob/c5f65f19193a17c782791cbb686a02a4bf615f6f/src/app/portal/verify/actions.ts); [Portal account and seat flow](https://github.com/agnusdei-ai/portal/blob/c5f65f19193a17c782791cbb686a02a4bf615f6f/src/lib/setup/actions.ts).
