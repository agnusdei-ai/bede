# Bede private-install privacy readiness
**Engineering handoff — 2026-12-31 (Central Time)**

## Scope and status

Main examined: `dc5a6f5a8fa2867b55fb6a0e5074239aef4077ab`.
This is a parent-operated household installation on a private computer/LAN.
The owner has approved owner-affiliated acceptance and production integration
of drafted COPPA materials. This does not authorize public distribution,
production checkout, a school pilot, or new hosted child-data collection.
The public demo is a separate, temporary deployment scheduled to close
January 15, 2027.

FTC COPPA FAQ (Third parties, question E.5):
https://www.ftc.gov/business-guidance/resources/complying-coppa-frequently-asked-questions
For genuinely on-device handling, FTC FAQ E.5 explains that interacting
with information stored on the device that is never transmitted does not
itself amount to operator collection. A private LAN or self-hosted label
is not, by itself, a COPPA exemption: establish whether the operator or
anyone acting on its behalf collects, uses, or discloses children's personal
information online, including all enabled external flows. This is a
technical readiness assessment, not legal certification.

## Verified repository baseline

- Installation-time notice, refusal, notice hash and timestamp, consent
  ledger, revocation, pause, review and deletion are implemented.
- Product deployments refuse OpenAI cloud voice/transcription at boot.
- Saved lesson transcripts are opt-in and expire 90 days after saving.
- Per-student cryptographic keys protect record payloads; the student-name
  identifier is not itself field-encrypted.
- Main's exact full backend run passed; wizard job reported 105 passed.
  The deployment regression run, including wizard end-to-end and full-stack
  throwaway boot, passed. All 11 main workflows and the six protected checks
  were successful on the examined revision. No physical-device result was
  inferred from CI.

Evidence:
- https://github.com/agnusdei-ai/bede/pull/752
- https://github.com/agnusdei-ai/bede/actions/runs/53001586198
- https://github.com/agnusdei-ai/bede/actions/runs/53001586209
- https://github.com/agnusdei-ai/bede/rules/19940347
- https://github.com/agnusdei-ai/bede/blob/dc5a6f5a8fa2867b55fb6a0e5074239aef4077ab/docs/PARENTAL_CONSENT.md
- https://github.com/agnusdei-ai/bede/blob/dc5a6f5a8fa2867b55fb6a0e5074239aef4077ab/docs/DEPLOYMENT_PROFILES.md
- https://github.com/agnusdei-ai/bede/blob/dc5a6f5a8fa2867b55fb6a0e5074239aef4077ab/docs/DATA_RETENTION.md

## Narrow assessment consent regression

The assessment-import change adds the existing
per-child consent and pause gate to household parent assessment import.
It tests no consent, consent, pause, resume, revocation, row counts and
read access using the repository's real-app test fixture. Existing educator
and demo routes are unchanged. Static Python parsing, git apply --check on
the retrieved base files, and an isolated four-outcome function smoke test
with simulated dependencies passed. Full real-app regression has NOT run:
this workspace has no authenticated checkout and lacks the repository's
locked test dependencies. Before merging the change, require independent trust-boundary review and
all exact-head hosted checks.

The voice-input routes need their own careful learner-bound consent review.
Do not change the shared voice streaming authentication or unscoped
adult speech capture opportunistically: bind learner-scoped child calls
using authenticated learner context, check consent before audio processing,
and recheck active streams when a parent revokes/pauses consent.
Verify local and demo behavior separately.

## December 31 synthetic rehearsal

The existing installer test bodies passed eight cases using their stubbed
Docker/curl harness, plus one simulated offline configuration. A synthetic
LAN address was injected because the execution sandbox cannot inspect real
network routes. The actual consent module and changed assessment route
function passed twenty synthetic cases with mocked database/audit/encryption
dependencies. Twenty network configuration and socket-audit predicate cases
passed with synthetic settings and no real network connections. These
checks are not full-app integration, actual socket isolation, a physical
installer run, actual VPC, or product-release qualification. The locked
hosted regression suite remains the source of full-app results.

## Next private-build qualification

Use an isolated owner-controlled Mac mini M4 Pro (48 GB) and a scratch
database. Use fictional learner data for reproducible checks; do not
expose names, photos, voice samples, consent forms or keys in CI artifacts.
Retain a redacted evidence record with source SHA, installer SHA-256,
device model, operating system, configuration profile, test date, and
pass/fail results. A parent-signed notice/receipt can be retained securely
by its authorized custodian. Never treat a checkbox as independent
verification; if VPC is required by the actual deployment or owner policy,
record the actual verified method and completion before use.

Where COPPA requires verifiable parental consent (VPC), obtain it before
covered online collection, use or disclosure, except where a Rule exception
applies. An installation acknowledgment or owner-affiliated synthetic test
is not itself VPC for an actual child. A signed consent form returned to the
operator by an accepted method can qualify; the signed notice is not a waiver
of statutory duties. Where applicable, obtain separate VPC for non-integral
third-party disclosure and renewed notice/consent upon material changes.
FTC six-step compliance plan:
https://www.ftc.gov/business-guidance/resources/childrens-online-privacy-protection-rule-six-step-compliance-plan-your-business

The revised notice version changes its hash. Existing acknowledgments and
consent records for the previous version do not automatically carry forward.
The parent must review the updated notice and record renewed consent; never
copy an old acknowledgment hash forward or regrant consent on their behalf.

- [ ] Verify exact installer and image provenance; confirm packaging and
  physical qualification cannot be inferred from a source-code merge.
- [ ] Verify decline cancels setup and does not start the product even with
  a stale .env; accept only after presenting the current notice.
- [ ] Verify notice hash/time and per-child consent; stale/revoked consent
  cannot be restored by the install acknowledgement. Prove pause, resume,
  read/export and delete on a synthetic child.
- [ ] Qualify the local model, database and voice on the intended home
  network. Select the existing offline installation option for this profile.
  Do not assume that a setting named "offline" guarantees no egress.
- [ ] Verify cloud text, cloud transcription, cloud TTS, external MCP,
  cloud page reading and optional licensing connections are absent/disabled
  for this qualification. Inspect configuration without printing secrets.
  Confirm external email credentials/recipients are absent for this test.
- [ ] Verify DNS/egress from API, model, voice, DB, and child browser.
  Existing app-level offline enforcement permits configured Resend and
  direct Wikimedia browser requests; block or exclude those paths for the
  strict no-external-child-data test. Use network-level isolation and
  record metadata only, never capture learner content. If picture/quiz
  media requires internet, explicitly mark that path unqualified rather
  than claiming all functionality works offline.
- [ ] Confirm no Agnus Dei or other vendor receives synthetic learner
  content, identifiers, or recordings; assess any adult-only licensing
  channel separately if required later.
- [ ] Confirm storage and backup access; use an isolated restore of a
  synthetic pre-deletion backup to prove the operator re-deletes records
  before reopening it. Document the parent's retained backup responsibilities.
- [ ] Run the actual tutoring and parent journeys after the candidate
  changes, including voice, transcript opt-in, session pause, review and
  deletion. Check that the new restrictions don't break normal local use.
- [ ] Capture owner-affiliated acceptance, and separate counsel review of
  any legal applicability or independent verification determination.

## Promotion limits

Before pushing, isolate the dedicated branch from preview triggers and
verify configuration without exposing secret values. Main remains protected
by ruleset 19940347; use a pull request and exact-revision hosted checks.
No direct main push, no protections changed, no installers or releases.
PR #1138 remains on hold; R6 is unchanged. The separate website deployment
configuration is not a private-install acceptance result.

Run the locked repository test environment's affected suites
(`test_consent_gate.py`, `test_consent_household.py`,
`test_assessment_interop.py`, `test_installer_consent.py`,
`test_install_ack_end_to_end.py`, `test_private_install_boundary.py`,
`test_product_install_local_only.py`) and all applicable hosted gates.
Any subsequent production or distribution decision requires its own
authorization and actual device acceptance.
