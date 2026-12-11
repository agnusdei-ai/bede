# Bede

A self-hosted, LAN-deployed, Charlotte Mason-inspired classical homeschool AI tutor. A parent
configures each student's daily plan; students connect from their own tablets.
Claude (the Bede persona) tutors via Socratic dialogue, agentic tools, and
subject-specific personas. All student data is AES-256-GCM encrypted at rest;
voice biometrics authenticate children at session start.

## Install Bede (no developer commands required)

Use the **Bede Setup** installer for your operating system. The normal
operator journey is: launch the installer, complete the browser wizard,
verify HTTPS and system health, then enroll the administrator.

- **Windows:** launch the built `Bede Setup.exe` release and choose
  **Bede Setup** in the Start Menu.
- **macOS:** launch `setup-gui.command` from an extracted Bede checkout
  (or use the signed/notarized installer when one is published).
- **Linux:** use the reviewed `packaging/unix/install.sh` installer;
  desktop packaging remains a release task.

Bede checks Docker availability, starts its browser-based configuration
wizard, and confirms the application health check. A failed check is
**not** a successful installation. The wizard is available only on local
loopback while configuring secrets.

For controlled Valor owner enrollment, use a **dedicated test host** with
sample learner data. Do not enroll real school learners before
institutional tenant isolation and educator WebAuthn qualification pass.
See [production setup](docs/PRODUCTION_SETUP.md) for operating guidance.

Developer commands such as `make setup` or direct Compose invocation are
**advanced support paths only**, not the default customer experience.

For iPhone/iPad native development installation with a free Apple Account, see
[the Mac-to-iPhone guide](docs/release/IPHONE_PERSONAL_INSTALL.md). The native
candidate remains on HOLD pending backend/passkey integration and device tests;
it is not a downloadable, working iPhone release.

## Where to go next

| I want to... | Read |
|---|---|
| **Understand what mastery means here, before anything else** | **[docs/MASTERY.md](docs/MASTERY.md)** — the short foundations: what is measured, what deliberately isn't, and how to read the first month. Ten minutes, and the rest makes sense after it |
| Understand who Bede is and what governs his character | [docs/CONSTITUTION.md](docs/CONSTITUTION.md) — the immutable, tamper-evident foundation behind every lesson |
| Set up Bede for my family to actually use | [docs/PARENT_SETUP.md](docs/PARENT_SETUP.md) — the full non-technical walkthrough, including the security model to understand before handing a tablet to your child |
| Know what hardware I need (can a Raspberry Pi run this?) | [docs/PARENT_SETUP.md](docs/PARENT_SETUP.md#choosing-your-server-machine) — "Choosing your server machine": what a modest always-on box does and doesn't change, and which AI provider options each rules in or out |
| Install with one command instead of `git clone` + typing | [docs/WINDOWS_INSTALLER.md](docs/WINDOWS_INSTALLER.md) (`.exe`) or [docs/UNIX_INSTALLER.md](docs/UNIX_INSTALLER.md) (`install.sh` — Linux x86_64/arm64 including Raspberry Pi, and macOS Apple Silicon/Intel) |
| See what's retained and how to delete it | [docs/DATA_RETENTION.md](docs/DATA_RETENTION.md) — per-table retention policy and how to permanently delete a student's data |
| See how strongly each kind of data is protected | [docs/DATA_CLASSIFICATION.md](docs/DATA_CLASSIFICATION.md) — sensitivity tiers, per-tier key strategy and deletion mechanism, and every encrypted column's assignment |
| ...the technical/ops reference for that | [docs/PRODUCTION_SETUP.md](docs/PRODUCTION_SETUP.md) — `make setup`, day-to-day commands, database options |
| Show my child how to use it | [docs/CHILD_GUIDE.md](docs/CHILD_GUIDE.md) — written directly to the child |
| Understand and join in the Socratic method myself | [docs/SOCRATIC_METHOD.md](docs/SOCRATIC_METHOD.md) — what Bede actually does, and how to ask the same kind of question yourself |
| Set up Bede's spoken voice | [docs/VOICE_SETUP.md](docs/VOICE_SETUP.md) — Bede's local voice, on by default and local only on an installed Bede |
| Host the public demo | [docs/DEMO_HOSTING.md](docs/DEMO_HOSTING.md) — a Render Blueprint is included |
| Work on the codebase itself | [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) — local dev for each app, project layout |
| Understand the architecture in depth | [CLAUDE.md](CLAUDE.md) — request flow, prompt structure, streaming state machine |
| Check security/compliance posture, or prep for an audit or pentest | [docs/SECURITY.md](docs/SECURITY.md) (detailed gap log), [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md) (adversary classes and explicit non-goals), and [docs/PENTEST_AIUC1_READINESS.md](docs/PENTEST_AIUC1_READINESS.md) (executive status + prioritized punch list) |
| Understand *why* the security gaps are shaped the way they are, architecturally | [docs/ARCHITECTURE_ASSESSMENT.md](docs/ARCHITECTURE_ASSESSMENT.md) — a TOGAF-aligned current-state/gap/target-state assessment across data, application, technology, and identity architecture |
| Know exactly what each role is allowed to do | [docs/AUTHORIZATION_POLICY.md](docs/AUTHORIZATION_POLICY.md) — the full role × action decision table, the authn/authz/enforcement/audit layer split, and what's deliberately still open |
| Know what principles govern security design decisions | [docs/ARCHITECTURE_PRINCIPLES.md](docs/ARCHITECTURE_PRINCIPLES.md) — 22 principles on the CISSP domains (self-hosted) and CCSP domains (cloud-resident surfaces), cross-mapped to AIUC-1, NIST AI RMF, ISO/IEC 42001, OWASP LLM/Agentic Top 10, and MITRE ATLAS, each with a conformance status |
| Know whether Bede needs Kubernetes/Rancher, and what breaks if it's replicated | [docs/DEPLOYMENT_TOPOLOGY.md](docs/DEPLOYMENT_TOPOLOGY.md) — why single-node is the right shape, when a co-op deployment would change that, and the controls that fail silently under horizontal scaling |
| Run or design a pentest against my own instance | [docs/environment-pentests/README.md](docs/environment-pentests/README.md) — isolated redteam setup (`docker-compose.redteam.yml`), authorization model, and a test plan for both a device already on your LAN and a tester starting with zero prior access |
| Reuse Bede's governance layer in my own agent | [agent-governance/README.md](agent-governance/README.md) — the constitution pattern, action-safety fork, and code backstops, extracted generically and licensed to everyone under Apache-2.0. The one part of this repository that is open source |

Production (self-hosted, your family's real data) and the public demo
(stateless, cloud-hosted) are deliberately different setups with different
security models. Don't mix the two up.

## License

Copyright (c) 2026 Agnus Dei Technologies, LLC. All rights reserved.

Bede is proprietary software, not open source. It's made available for
self-hosted use by your own household or homeschool community: see
[LICENSE](LICENSE) for the full terms. Resale, redistribution, and
commercial use are not permitted without written permission from Agnus
Dei Technologies, LLC.

**One directory is an exception.** [`agent-governance/`](agent-governance/)
is a generic extraction of Bede's governance layer — no product name,
persona, trademark, or curriculum — published by Agnus Dei Technologies,
LLC and licensed to everyone under the Apache License, Version 2.0,
including for commercial use and redistribution. The
carve-out is stated in [LICENSE](LICENSE) section 6 and the reasoning in
[docs/DECISIONS.md](docs/DECISIONS.md) entry 18. It grants no trademark
rights.

Bede™ and the Bede name, logo, and persona are trademarks of Agnus Dei
Technologies, LLC.
