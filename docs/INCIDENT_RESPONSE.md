# Incident Response Plan

This documents what to actually do if something looks wrong on a Bede
deployment, or if you've found a security problem in Bede's code itself —
the accountability documentation referenced from `docs/SECURITY.md`. Like
that file and `docs/DATA_RETENTION.md`, this is a factual, practical guide
for this specific codebase, **not legal advice** — breach-notification
obligations vary by jurisdiction and by what data is involved; if you
suspect a real exposure, get real legal advice for your situation rather
than relying on anything below.

## Two different operators, two different plans

Same split `docs/DATA_RETENTION.md` draws, and it matters here too:

- **Your family's own self-hosted instance** (`docs/PRODUCTION_SETUP.md`) —
  you are the operator, the administrator, and the only "incident response
  team" there is. There's no separate company to call; the steps below are
  things you do yourself, on your own server.
- **The public demo** (`docs/DEMO_HOSTING.md`) — a real operator running a
  cloud-hosted, shared instance for pseudonymous strangers. Closer to a
  conventional incident-response situation: real (if pseudonymous) third
  parties, a real inbox to route reports to.

## Detection: what already tells you something's wrong

Bede doesn't wait for you to notice — several mechanisms already watch for
trouble and (where configured) email `PARENT_EMAIL`:

| Signal | Where it comes from | Real-time alert? |
|---|---|---|
| A child expresses distress/danger, or sends a picture flagged as possibly showing self-harm or sexual content | `check_safeguarding()` / `content_screen`, `AuditEvent.SAFEGUARDING` | No — a family is never emailed about it; audit log only. In school mode `SCHOOL_SAFEGUARDING_EMAIL` is, if set (`services/safeguarding_alerts.py`), except for the patterns in `services/touch_concern.py`, which are recorded and not emailed (see "Safety matches" below) |
| Repeated failed logins, JWT fingerprint mismatches, access-denied hits, or a blocked exfiltration attempt from one address | `core/audit.py`'s anomaly watch, `AuditEvent.ANOMALY_ALERT` — see `docs/SECURITY.md`'s E009 entry for exact thresholds | Yes, if `PARENT_EMAIL` is set (`send_security_alert`) |
| Rate limiting kicking in | `RateLimitMiddleware`, `AuditEvent.RATE_LIMITED` | No — audit log only |
| A blocked endpoint or response containing key material | `ExfiltrationGuard`, `AuditEvent.SUSPICIOUS_REQUEST` | Yes, if `PARENT_EMAIL` is set — this alone crosses the anomaly threshold on its own. `BEDE_SECURITY_ALERT_EMAIL`, unset by default, names a second person to tell; nothing is sent to Agnus Dei |
| Bede's AI backend itself failing or stalling repeatedly *(reliability, not a security signal — see below)* | `core/audit.py`'s anomaly watch, `AuditEvent.AI_BACKEND_FAILURE` — pooled across every device, not per-address | Yes, if `PARENT_EMAIL` is set (`send_backend_failure_alert`) |

**Reading the full audit log today is API-only** — there's no dedicated
page in the parent UI yet (a real gap, tracked here rather than silently
assumed away). As a logged-in parent:

```bash
curl -H "Authorization: Bearer <your parent access_token>" \
  "https://<your-server>/api/admin/audit?limit=200"
```

Every entry is decrypted server-side and returned as plain JSON (`ts`,
`event`, `ip`, `ua`, `success`, `role`, `student`, `detail`) — see
`core/audit.py`'s `read_audit_log` for exactly which fields are ever
exposed this way (never raw key material). In a family install, protected
safety entries are left out ([RETENTION_POLICY.md](RETENTION_POLICY.md)).

**If you get a "Bede is having trouble responding" email:** this is the
one row in the table above that isn't about security — nobody's
attacking your instance, its AI backend (a local model server, or a
cloud provider) is failing or timing out. If you're running a local/
self-hosted model, check that its server process is still running and
reachable. If you're on a cloud provider (Anthropic/OpenAI/Mistral),
check that its API key is still valid and that the provider isn't
reporting an outage of its own. The **Agentic Loop Insights** and **AI
Provider** cards (parent login → Setup) show which provider is
currently primary and whether it's actually usable.

## Safety matches: what is recorded, and who hears

**A logged entry does not mean any adult was told.** Bede has no human monitoring,
and nothing below contacts police, child-protection services or Agnus Dei.

The fixed rules in `services/touch_concern.py` recognize unwanted touch, private
parts being touched or shown, and secret contact (someone asking for secrecy from
the family, for pictures, or to meet; English and Mexican Spanish). They miss many
wordings.

On a family or school install, a match writes a `safeguarding.alert` entry: time, the
learner's name, the role and the kind of check (`pattern`), with no words from the child.
The entry does not say which of the three rules matched. The classroom tutor's entry has no learner name.
The child gets the supportive reply, and end-of-lesson notes and resume points are
held back. The child's words can still be in the AI model, a saved conversation
(off by default), an essay draft, backups and exports.

| Where | Who can see the entry | Who is notified | Unmonitored |
|---|---|---|---|
| Family install | Only someone with access to the computer's database and keys; `GET /admin/audit` leaves it out | Nobody | Every workflow |
| School install | The school's administrator, through `GET /admin/audit` | Older rules email `SCHOOL_SAFEGUARDING_EMAIL` if set; these three do not (`not_emailed`) | No queue or review step for any entry; the classroom tutor emails nobody |
| Public demo | No entry is written, and the demo stores nothing ([RETENTION_POLICY.md](RETENTION_POLICY.md)). Safety entries from before December 31, 2026 are still in its old database and have not been deleted; whoever administers it can see them | Nobody, including the visitor's parent | Every workflow |

## Severity

| Level | Examples | 
|---|---|
| **Critical** | Suspected compromise of `MASTER_SECRET` or the database's encrypted contents; a stranger has parent-level access to your instance |
| **High** | A sustained anomaly-alert pattern (brute-force, probing) that doesn't stop on its own |
| **Medium** | An isolated anomaly alert with an obvious benign explanation (e.g., you mistyped your own password five times); a single rate-limit hit |
| **Low** | A one-off `SUSPICIOUS_REQUEST` you can attribute to a scanner/bot with no follow-through |

## Response — your family's self-hosted instance

1. **Identify.** Pull the audit log (above) around the time of the alert.
   Look for the same `ip`/pattern recurring, and whether it's plausibly you
   or your family (a forgotten device, a mistyped PIN) versus genuinely
   unfamiliar.
2. **Contain.**
   - **Suspect a stolen or leaked `PARENT_PASSWORD` specifically?** Use the
     in-app path first — Settings → Security → Change password (or, if
     you're the one locked out, the login screen's "Forgot password?"
     flow, which needs any 2 of a recovery code/authenticator app/
     security key). Either way, this immediately invalidates every
     outstanding parent session — including whatever token an attacker
     might be holding — without touching `CHILD_PIN` or logging out the
     kids mid-lesson. Prefer this over the `SECRET_KEY` option below
     whenever the suspected exposure is the parent password specifically;
     it's the more targeted tool now that it exists (see
     `docs/SECURITY.md`'s "Closed gaps").
   - Rotating `SECRET_KEY` in `.env` and running `make restart` immediately
     invalidates **every** issued JWT — every parent and child session gets
     logged out, not just parent. Safe, reversible, no data loss. Still the
     right call for anything broader than a single leaked parent password
     — a suspected `CHILD_PIN` leak, a compromised device, or any doubt
     about the blast radius.
   - Change `PARENT_PASSWORD`/`CHILD_PIN` in `.env` and `make restart` if
     you'd rather not use the in-app change-password path above (e.g. you
     suspect the app itself, not just the credential) — note `.env`'s
     `PARENT_PASSWORD` is only the *fallback* once an in-app change has
     ever been made; from that point on, changing it here alone won't
     take effect until the in-app override is also cleared (Settings →
     Security), or you rotate `SECRET_KEY` above to force everyone back to
     a fresh login regardless.
   - **Suspect `MASTER_SECRET` itself leaked?** Rotate it with
     `python -m scripts.rotate_master_secret` (run from `homeschool-api/`,
     with `DATABASE_URL` pointing at this deployment's database). It
     prompts for the current secret and a newly generated one
     (`openssl rand -hex 32`), re-wraps the stored `DATA_KEY` under the new
     secret, and leaves `DATA_KEY` itself — and every row already
     encrypted under it — untouched, so no data is destroyed and nothing
     needs re-encrypting. Then update `MASTER_SECRET` in `.env` (or your
     secrets store) to the value it generated and `make restart`. Once that
     restart completes, the old `MASTER_SECRET` no longer unwraps anything
     — this is the actual containment step for this class of leak, not
     just a housekeeping rotation.

     This used to be actively discouraged here: an earlier revision of
     both this document and `core/encryption.py`'s own docstring said not
     to rotate `MASTER_SECRET` at all, because restarting with a new one
     and no matching wrapper meant either a boot failure or (on a
     from-scratch deployment) a brand-new `DATA_KEY` that silently
     abandoned everything encrypted under the old one — i.e., rotating
     used to mean destroying the evidence and the data both, which is why
     it was framed as a last resort. `rotate_master_secret()` closes that
     gap by re-wrapping the *existing* `DATA_KEY` instead of replacing it,
     so the accountability story for this specific "Critical" severity
     item (see the table above) no longer has a dead end.
3. **Eradicate.** `make update` to pull the latest code (in case the
   incident involved a since-patched vulnerability) and rebuild. If you
   suspect the host itself (not just Bede) is compromised, that's outside
   Bede's scope — treat it as you would any other compromised machine on
   your network.
4. **Recover.** `make status` to confirm the stack is healthy again;
   re-enable tablets/devices one at a time rather than all at once, so a
   repeat incident is easier to isolate.
5. **Review.** No formal postmortem process is expected for a one-family
   deployment, but it's worth a few minutes: what did the audit log show,
   what did you change, would you notice faster next time? `make db-backup`
   regularly (see `docs/PRODUCTION_SETUP.md`) so "restore to before this
   happened" is always an option.

**If the incident is a child-safety concern rather than a technical
one** — the safeguarding check did its job and stopped tutoring, or you're
worried about something a child said — this isn't a "redeploy and rotate
keys" situation. Follow up with your child directly and, if warranted,
appropriate real-world resources; nothing in this document substitutes for
that judgment call.

## Response — the public demo

If you operate `docs/DEMO_HOSTING.md`'s shared instance:

1. Reports usually arrive via `FEEDBACK_EMAIL` (`routers/feedback.py`) —
   the same inbox already configured for beta feedback, deliberately
   separate from any individual family's `PARENT_EMAIL`.
2. If you suspect the demo itself is being abused (credential stuffing
   against `DEMO_PIN`, scraping, cost abuse against your
   `ANTHROPIC_API_KEY`) — rotate `DEMO_PIN` and/or `ANTHROPIC_API_KEY`
   immediately; both are cheap, non-destructive rotations (unlike
   `MASTER_SECRET` above).
3. Taking the demo fully offline is a platform-level action (stop/remove
   the deployment per whatever hosting method `docs/DEMO_HOSTING.md`
   describes) — there's no in-app "pause" switch.
4. The demo's data model is pseudonymous by design (`docs/DATA_RETENTION.md`
   — short-lived demo codes, no account, no email required to use it),
   which limits what there is to actually expose. That's a design property,
   not a substitute for actually checking what happened.

## Compromised license signing key

**This one has no good answer, and the section exists to say so plainly rather
than to leave a reader searching for a procedure that was never written.**

**It fits neither operator above.** The split at the top of this document is
your family's own instance against the public demo. A leaked signing key is
neither: it is an incident belonging to whoever holds the key that signs every
Bede license, and the blast radius is every deployment that has ever been
issued one. Nothing else in this plan has that shape.

**Detection trigger.** Exposure of the Ed25519 private signing key is suspected
or confirmed — it appeared in a repository, a backup, a chat log, a shared
drive, a laptop that was lost or seized, or anywhere other than the offline
medium it is supposed to live on. Treat suspicion as the trigger. There is no
telemetry that would confirm it for you: `core/licensing.py` verifies offline
against the embedded `PUBLIC_KEY_PEM` and no deployment ever reports back, so a
stolen key in active use produces no signal anywhere you can see.

**What the key is worth.** It mints licenses at any tier, any seat count, any
expiry, indefinitely. `.github/workflows/production-regression.yml` records why
even a single *issued license string* is not committed to this repository; the
private key is the authority that produces them without limit.

**Immediate action: there is none that does not invalidate every issued license
at once.** The only lever the design offers is replacing `PUBLIC_KEY_PEM` and
shipping a new build. Because verification is offline, embedded, and carries no
revocation list, no expiry override and no fallback key, that single act
invalidates **every already-issued customer license simultaneously** — every
family, every co-op, valid and paid-for licenses included, at the moment they
next restart. There is no partial, staged, or targeted revocation, and there is
no mechanism to distinguish a stolen license from a legitimate one, because
nothing in the system was built to tell them apart.

**No revocation, by design.** `core/licensing.py`'s own threat model says this
is a trust-and-verify gate for honest self-hosters rather than DRM. That choice
bought a real property — a family's server never needs outbound network access
to prove it is licensed, and never reports back — and this is its cost, paid in
full at exactly the wrong moment.

**No migration plan exists, and this section does not invent one.** What a
rotation would require — reissuing every outstanding license, reaching every
deployment, sequencing the new build against those reissues so nobody is locked
out mid-term, and deciding what happens to a family who cannot be reached — is
unwritten. Writing it here from first principles, under no incident, would
produce a procedure nobody has tested and that would read afterwards as
approved. **If this fires, the first action is to stop and design the
migration, not to follow steps that do not exist.** Decision register entry 31
records the lifecycle position this gap sits inside.

---
## Breach notification

- **Self-hosted family instance:** there is no one else to notify — you
  are both the operator and the data subject's guardian. This section
  exists for completeness, not because a self-hosted single-family
  deployment has third-party notification obligations in the way a SaaS
  product would.
- **Public demo:** if you believe demo visitors' pseudonymous data was
  actually exposed, whether and how you're obligated to notify anyone
  depends on your jurisdiction and what was actually exposed — get real
  legal advice rather than treating this document as sufficient. What Bede
  itself can tell you: exactly what tables exist and what they hold is in
  `docs/DATA_RETENTION.md`; nothing here collects government ID, precise
  location, or payment information by design, which narrows (but doesn't
  eliminate) what there is to assess.

## Reporting a security vulnerability in Bede's code

Found a genuine vulnerability in the codebase itself (not an incident on
your own running instance)? Use GitHub's private vulnerability reporting
on this repository rather than a public issue — it goes directly to the
maintainers without disclosing the details publicly first.

> **Setup note for maintainers:** private vulnerability reporting has to be
> turned on per-repository (GitHub repo → Settings → Security → "Private
> vulnerability reporting") — this document assumes it's enabled, but
> that's a one-time manual step outside anything a codebase change can do.
> A root-level `SECURITY.md` pointing here is the other half of making this
> channel discoverable — GitHub surfaces it under the repo's "Security" tab
> automatically once one exists.

## Accountability

| Area | Who | Channel |
|---|---|---|
| A specific family's self-hosted instance | That family (the parent) | Their own `PARENT_EMAIL` alerts + audit log |
| The public demo | Whoever deploys/operates it | `FEEDBACK_EMAIL` |
| A vulnerability in Bede's code | Project maintainers | GitHub private vulnerability reporting (see above) |

This mirrors `docs/CONSTITUTION.md`'s change-control section for a
different kind of change (the constitution's *substance*, not a security
incident) — see that document if what you're dealing with is a proposed
change to Bede's persona or ethical rules rather than a security event.
