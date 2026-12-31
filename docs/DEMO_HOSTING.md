# Hosting the public demo's backend

The public demo is open through January 15, 2027 (US Central); see
[marketing/PUBLIC_DEMO_CLOSURE.md](marketing/PUBLIC_DEMO_CLOSURE.md).

The demo's self-service "Get your own code" flow (see `demo/README.md`)
needs a real `homeschool-api` backend to talk to. There's no fully-static,
key-in-the-browser path anymore; the operator's Anthropic key always stays
server-side.

This backend is **only** for the public demo — a family's real production
instance should stay self-hosted on a LAN per the main `README.md` and
`CLAUDE.md`'s security model (voice biometrics, encrypted student data,
tablet-only network exposure). The demo role persists nothing (`db=None` in
`routers/tutor.py`), so it doesn't need that LAN-only posture — a managed
cloud platform is a better fit: no server to SSH into, no `make update`,
just push to `main` and it redeploys itself.

## One-time setup (Render)

1. Create an account at [render.com](https://render.com) if you don't have
   one, and connect your GitHub account so it can see `agnusdei-ai/bede`.
2. **New → Blueprint**, select this repo. Render reads `render.yaml` at the
   repo root and proposes a web service (`bede-demo-api`) plus a free
   Postgres database (`bede-demo-db`).
3. Render will pause on every env var marked `sync: false` in `render.yaml`
   and ask you to fill it in — these are the actual secrets (never
   committed):
   - `ANTHROPIC_API_KEY` — your real Claude key (same one your production
     instance uses, or a separate one if you want the demo's usage billed
     separately).
   - `OPENAI_API_KEY` — for the text model and microphone transcription
     (see `docs/VOICE_SETUP.md`); Bede's spoken voice runs inside the
     service itself (see "Bede's voice on the demo" below), and the key voices
     Bede only after the one-setting revert there. It transcribes the mic only
     because `render.yaml` also
     sets `BEDE_DEPLOYMENT=public_demo`; without that line the API treats the
     deployment as a product install, which is local-only for voice and
     transcription and refuses `TRANSCRIPTION_PROVIDER=openai` at boot (owner
     ruling 2026-11-30, `docs/DECISIONS.md` entry 46). If the service is
     managed in the dashboard rather than by Blueprint sync, add that variable
     there before deploying this change.
   - `CHILD_PIN` — must satisfy `pin_is_strong()` (6+ digits, no sequential
     run/repeated block/palindrome, and not one of Bede's own published example PINs). Unused in
     practice (this instance's parent/child roles aren't advertised), but
     the app still validates it at startup.
   - `DEMO_PIN` — not a credential anyone types; purely the on/off switch for
     the whole public demo (empty = disabled). Must still satisfy
     `pin_is_strong()` (same rules as `CHILD_PIN`) since `core/config.py`
     validates it the same way regardless.
   - `RESEND_API_KEY` and `RESEND_FROM_ADDRESS` — optional, but every
     email-sending feature (the post-session summary email, security alerts
     and the beta feedback form) silently no-ops without
     them. `RESEND_FROM_ADDRESS` must be a sender verified against a domain
     you've added in [Resend](https://resend.com)'s dashboard, not just any
     address. `FEEDBACK_EMAIL` (where beta feedback is routed) is already set
     as a plain, non-secret value in `render.yaml` — it just does nothing
     until these two are filled in.
   - `LICENSE_KEY` — leave this **unset**. `core/config.py`'s
     `Settings.is_demo_deployment` exempts any deployment with `DEMO_PIN` set
     (this one) from the license-validity check that a real family instance
     must pass under `PRODUCTION=true` — the public demo is meant to be
     zero-friction for prospective customers to try, not gated behind the
     same paid-license check it exists to sell. See **Licensing** below.
     Pasting something into this field anyway (a stray API key, a copy-paste
     mistake) fails startup with `LICENSE_KEY is invalid: signature
     verification failed`, not anything CORS- or Anthropic-key-shaped, even
     though the resulting Render deploy failure can look similar at a
     glance — the fix there is simply to clear the field, not to hunt for a
     valid license.
4. Everything else in `render.yaml` is either auto-generated
   (`SECRET_KEY`, `MASTER_SECRET`, `PARENT_PASSWORD` — random, nobody needs
   to remember them) or a fixed non-secret value, including `CORS_ORIGINS`
   (already lists `https://agnusdei-ai.github.io` and
   `https://bede.agnusdei.workers.dev` — a browser's CORS `Origin` header is
   always just `scheme://host[:port]`, never a path, so listing the origin
   is correct even though the demo itself is actually at
   `https://bede.agnusdei.workers.dev/bede/`; `agnusdei-ai.github.io` no
   longer needs it — see "GitHub Pages now redirects" below — but leaving an
   unused origin here is inert, not worth a separate cleanup).
5. Click deploy. First build takes a few minutes (installing
   `faster-whisper`, `librosa`, etc., and pre-downloading the fallback-STT
   model weights into the image — see docs/VOICE_SETUP.md). Once it's up,
   copy the service URL Render gives you — looks like
   `https://bede-demo-api-XXXX.onrender.com`.

## Licensing

`bede-demo-api` runs `PRODUCTION=true` (see `render.yaml`), but it is
**exempt** from the `LICENSE_KEY` requirement a real family instance must
satisfy: `core/config.py`'s `reject_missing_or_invalid_license_in_production`
validator skips the check entirely whenever `Settings.is_demo_deployment`
is true, which it is for any deployment with `DEMO_PIN` set (this one). The
demo is a stateless, zero-seat instance meant to be frictionless for
prospective customers to try — gating it behind the same paid-license check
it exists to sell would be self-defeating, and there's no per-family seat
count to enforce here in the first place. Just leave `LICENSE_KEY` unset in
Render.

A real family's self-hosted instance is not exempt — see
`docs/PRODUCTION_SETUP.md#licensing` for how to issue one of those (requires
the Ed25519 private key from `scripts/generate_license_keypair.py`, which is
deliberately never stored in this repo).

## Spanish beta testing

`render.yaml` sets `LOCALE: es` as a fixed (non-secret) value on
`bede-demo-api`, so a fresh Blueprint deploy — or a synced redeploy of an
existing one — offers the English/Español toggle on the demo's `CodeScreen`
out of the box, exactly the same per-login mechanism documented in
`docs/LOCALIZATION.md`. Nothing else needs configuring: `POST /auth/login`
already embeds whatever locale was chosen into every role's JWT, `demo_code`
included, and `_locale_directive` (`services/ai_service.py`) has Bede
converse with the visitor natively in Spanish from that point on, not a
translated-after-the-fact reply.

**If your `bede-demo-api` predates this**, Render's Blueprint sync applies
`render.yaml` changes to fixed-value env vars automatically on the next
deploy triggered by a push to `main` — no dashboard step needed. If you want
to confirm sooner, or your Render dashboard has auto-sync turned off for
this service, check the **Environment** tab for `LOCALE=es` and add it by
hand if it's missing.

**To verify:** open the deployed demo, confirm an English/Español toggle
renders above the "Generate my code" form, click **Español**, and confirm
the whole screen re-renders live (title, field labels, privacy notice,
button text — not just the toggle labels themselves). Generate a code and
confirm Bede's own replies come back in Spanish, not English.

**What beta testers will and won't see in Spanish**, per
`docs/LOCALIZATION.md`'s disclosed scope: `CodeScreen` (the entry screen)
and Bede's own conversational replies are localized; `ChatScreen`'s chrome,
parent controls, and the sandbox/diagnostic previews past login stay
English regardless of which language was picked at the code screen — a
known, disclosed gap, not something to file as a bug during this round of
testing.

**One more expected quirk worth flagging to testers up front:** the demo
never collects a student's sex (see `_demo_session_config` in
`routers/tutor.py` — it's a zero-friction, name/grade-only flow by design),
so Bede will use gender-neutral Spanish phrasing with every demo visitor
rather than the grammatically-agreeing "bienvenido"/"bienvenida" a real
family's session produces once `SessionConfig.sex` is on file (see
`docs/LOCALIZATION.md`'s "Sex, not gender-neutral hedging" section). That's
correct, intended behavior for the demo specifically, not a regression.

The Spanish strings shipped so far are AI-drafted and reviewed for
naturalness across multiple passes, not yet reviewed by a native speaker —
treat this beta round as a chance to surface exactly that kind of feedback
(phrasing that reads as awkward or overly literal, register that feels off)
via the beta feedback form (`FEEDBACK_EMAIL`, `routers/feedback.py`) rather
than assuming the translation is launch-final.

To turn Spanish back off for this deployment — say, to isolate whether an
issue is locale-specific — set `LOCALE=en` (or delete the var entirely,
same effect) on `bede-demo-api` in Render's dashboard and let it redeploy;
no code change required either way.

## Wiring the demo frontend to it

The live deployment is the Cloudflare Worker (`bede.agnusdei.workers.dev`),
built via Git integration rather than the GitHub Actions workflow — GitHub
Pages only redirects to it now (see "GitHub Pages now redirects" below) and
never runs the demo's own build, so `VITE_DEMO_API_BASE` has to be set on
the Cloudflare side:

1. **Workers & Pages → `bede` → Settings**, scroll to the **Build** section
   → its own **Variables and secrets** (a `+` button, currently showing
   "None") — this is a *build-time* variable, distinct from the runtime
   "Variables and secrets" section higher up the page, which is disabled
   entirely for this Worker ("Variables cannot be added to a Worker that
   only has static assets") since there's no `main` script to read them at
   request time.
2. Add `VITE_DEMO_API_BASE` = the Render URL from step 5 above (no trailing
   slash).
3. Trigger a new deployment (Deployments tab → retry, or push any commit) —
   Vite bakes this in at build time, so the existing deployment won't pick
   it up on its own.
4. Open `https://bede.agnusdei.workers.dev/bede/`, click **"Generate my
   code"**, and confirm Bede's voice comes through.

`agnusdei.io` is live on this same Worker as of the 2026-07 beta launch (see
"Interim beta domain: agnusdei.io" below), and once `agnusdei.ai` is added
too (see the custom domain setup below), these steps and the resulting
variable apply there as well — it's the same Worker answering on every
hostname, not a separate deployment to wire up per domain.

## GitHub Pages now redirects

The canonical live deployment is a **Cloudflare Worker**
(`bede.agnusdei.workers.dev`), built by `scripts/build_pages_site.sh`: `site/`
(the company's own home page — a small, hand-written static page,
`site/index.html`, no build step, no framework, with a "Meet Bede →" link to
`/bede/`) at the root, and the interactive demo nested under `/bede/`
beneath it, matching that link. So `bede.agnusdei.workers.dev` shows the
marketing page and `bede.agnusdei.workers.dev/bede/` shows the demo.

GitHub Pages (`.github/workflows/deploy-demo.yml`) no longer serves a live
copy of that build — it publishes one tiny redirect stub instead
(`scripts/build_github_pages_redirect.sh`), forwarding to
`bede.agnusdei.workers.dev/bede/` (the demo — the URL actually shared
throughout this project's beta).

**This repo's GitHub Pages URL is permanently
`https://agnusdei-ai.github.io/bede/`** — GitHub derives the path from the
repo name ("bede"), the same way it would for any project-page repo not
literally named `<owner>.github.io`. Confirmed directly from a real
`deploy-pages` run's own log line: `Evaluated environment url:
https://agnusdei-ai.github.io/bede/`. The bare `https://agnusdei-ai.github.io/`
root is **not reachable at all for this repo** — it 404s, and nothing this
repo publishes can change that (only a custom domain, or a separate repo
literally named `agnusdei-ai.github.io`, could claim that root). An earlier
version of this script tried to publish two files — one at the artifact
root, one nested under `publish/bede/`, assuming the nested one would land
at `/bede/` — but since the artifact's own root already **is** `/bede/`,
that nested file was actually unreachable at `/bede/bede/`, and the
top-level file (a redirect to the marketing page, not the demo) was what
`agnusdei-ai.github.io/bede/` actually served. That silently broke the one
URL this project had been sharing, until a real 404 report caught it —
worth remembering if this ever needs touching again: there is exactly one
reachable path here, not two.

This keeps the one link already shared or bookmarked landing somewhere
real, without this repo having to keep two independently live copies from
drifting apart. GitHub Pages has no server-side redirect support (no
`_redirects` file, no rewrite rules), so this is client-side
(`<meta http-equiv="refresh">` + a JS `location.replace()`, with a plain
link as a no-JS fallback) — the standard workaround for a GitHub Pages
redirect.

Once `agnusdei.ai`'s nameservers are pointed at Cloudflare and the custom
domain is attached to this same Worker (see the one-time setup below), that
domain serves the identical build directly — no redirect needed between
`bede.agnusdei.workers.dev` and `agnusdei.ai`, since Cloudflare's Custom
Domains feature lets one Worker answer on both hostnames at once.

**Why a Cloudflare Worker and not a GitHub Pages custom domain** (the
originally-planned approach): a first attempt at exactly this apex/subpath
split on GitHub Pages caused a real near-outage. **GitHub Pages
auto-detects a `CNAME` file anywhere in the published artifact and silently
turns on the custom-domain setting from it** — no visit to Settings → Pages
required. Publishing `site/CNAME` (which held `agnusdei.ai`) as part of the
artifact quietly pointed the whole deployment at that domain, and since DNS
was never pointed at GitHub Pages for it, the result wasn't "shows the
wrong page," it was the site becoming unreachable entirely — on top of a
*second*, independent bug in the same attempt (the demo itself moving to a
doubled `/bede/bede/` path). A Cloudflare Worker's Custom Domains have no
equivalent auto-detection footgun: a custom domain is attached explicitly,
in the dashboard (Workers & Pages → `bede` → Settings → Domains & Routes)
or via API, never inferred from a file in the build output. The old
`site/CNAME` file has been removed from the repo entirely rather than
carried forward inert — Cloudflare doesn't read it, and leaving a
GitHub-Pages-specific trigger file lying around after deliberately moving
away from GitHub Pages custom domains is exactly the kind of thing that
causes this same class of mistake again later.

`scripts/build_pages_site.sh` does the assembly (`site/` at the output
root, a fresh `demo/dist` build nested under `<output>/bede/`) — a plain
shell script rather than logic duplicated per platform, so it runs
identically whether GitHub Actions invokes it (`deploy-demo.yml`),
Cloudflare invokes it, or you run it locally to preview.

The repository root `.nvmrc` pins Node `24.22.2` for this build; the demo
package declares Node `>=22` as its supported minimum. `npm ci` in the
script uses `demo/package-lock.json`. The static Worker config can be
validated without a deployment using Wrangler `4.149.0`, also pinned by
`license-server/package-lock.json`:

```bash
npx --yes --package wrangler@4.149.0 wrangler deploy --dry-run --config wrangler.jsonc
```

The dry run does not publish assets or change Worker settings. A local
assembly can be checked with:

```bash
bash scripts/build_pages_site.sh
test -f publish/index.html
test -f publish/bede/index.html
test -f publish/bede/tour/index.html
```

**One-time Cloudflare Worker custom domain setup** (there is no separate
Cloudflare Pages project involved — a domain is attached directly to the
existing, already-Git-connected `bede` Worker described in "Wiring the demo
frontend to it" above, the same way `agnusdei.io` already was):

1. Create a Cloudflare account if you don't have one, and add `agnusdei.ai`
   as a site (**Add a site** → enter the domain). Cloudflare will show you
   two nameservers to set at your domain registrar — this is the one step
   only you can do (registrar access, not something scriptable from here).
   DNS propagation after the nameserver change can take anywhere from
   minutes to about 24 hours.
2. **Workers & Pages → `bede` → Settings → Domains & Routes → Add → Custom
   Domain**, enter `agnusdei.ai` (and `www.agnusdei.ai` if you want that to
   resolve too — Cloudflare offers a one-click redirect rule for it).
   Cloudflare issues and manages the TLS certificate automatically once the
   domain's nameservers are actually pointed at Cloudflare from step 1. No
   new build configuration is needed — it's the same Worker, same Git
   integration, same `bash scripts/build_pages_site.sh` build already
   wired up for `agnusdei.io`, just answering on one more hostname.
3. `VITE_DEMO_API_BASE` needs no new step either — it's the build-time
   variable set once on the `bede` Worker's own Build → Variables and
   secrets (see "Wiring the demo frontend to it" above), and applies to
   every hostname the Worker answers on, `agnusdei.ai` included.
4. **While you're already touching DNS for this domain**, add Resend's
   domain-verification records (TXT/DKIM, from Resend's dashboard → your
   domain → DNS records) for `agnusdei.ai` too, if you haven't — this is
   what `RESEND_FROM_ADDRESS` needs to actually be able to send mail (see
   "Wiring the demo frontend to it" above and `services/email_service.py`'s
   `email_configured()`), and doing it in the same DNS session avoids a
   second round of propagation waiting later.
5. **Backend CORS** — `render.yaml`'s `CORS_ORIGINS` already lists
   `agnusdei.ai` and `bede.ai` (plus `www` variants) ahead of time, so this
   needs no backend redeploy. Trim it back to just whichever domain is
   actually in use once settled, and drop the `agnusdei-ai.github.io`
   fallback once the custom domain is confirmed working end to end.
6. **Confirm** — open `agnusdei.ai` (the home page) and `agnusdei.ai/bede/`
   (the demo), generate a code, and confirm the chat works. A CORS mismatch
   here shows up as every `/tutor/chat` request silently failing in the
   browser console, not a visible error banner. TLS on a freshly-attached
   Custom Domain can take a few minutes to provision — a certificate error
   right after attaching isn't necessarily a misconfiguration, give it a
   short while before troubleshooting further.
7. GitHub Pages doesn't need retiring the way an earlier version of this
   plan assumed — it's already just a redirect to
   `bede.agnusdei.workers.dev/bede/` (see "GitHub Pages now redirects"
   above), not a second live copy. Once `agnusdei.ai` is confirmed working
   and a canonical domain is decided (see "Interim beta domain: agnusdei.io"
   below), update `scripts/build_github_pages_redirect.sh`'s `DEMO_URL` to
   point at that domain instead, so the old GitHub Pages link forwards to
   the final domain rather than the workers.dev one.

## Interim beta domain: agnusdei.io

At beta launch (2026-07), `agnusdei.ai`'s domain transfer was mid-flight,
and most registrars (plus ICANN's post-transfer lock) freeze nameserver
changes at the losing registrar for the duration — so the steps above
couldn't be run against `.ai` yet. `agnusdei.io`, not being mid-transfer,
went through the identical one-time Cloudflare Worker custom domain setup
instead and became the live beta domain:

- Cloudflare zone added for `agnusdei.io`, nameservers switched at the
  registrar (GoDaddy), DNSSEC confirmed off first (leaving it on during an
  NS switch can break resolution outright, not just delay it).
- `agnusdei.io` and `www.agnusdei.io` attached as Custom Domains on the
  same `bede` Worker described above — no separate deployment.
- `render.yaml`'s `CORS_ORIGINS` includes `https://agnusdei.io` and
  `https://www.agnusdei.io` alongside the `.ai`/`bede.ai` candidates (see
  that file's own comment on the full list and why unused entries are left
  in rather than trimmed early).

**Update (2026-08-04):** `agnusdei.ai`'s transfer has cleared. Its
nameservers are now pointed at Cloudflare and it's been attached as a
Custom Domain on the same `bede` Worker, the same way `agnusdei.io` was —
not a separate Cloudflare Pages project (see "One-time Cloudflare Worker
custom domain setup" above, which previously described the wrong,
superseded Pages-based process and has since been corrected to match).
Both domains now answer on the identical Worker, build, and (once
`site/_headers` ships) security-header policy — TLS on `agnusdei.ai`
confirmed working.

**Decision (2026-08-04, revised): both domains stay live — no redirect.**
An earlier version of this section decided to redirect `agnusdei.io` to
`agnusdei.ai` via a Cloudflare zone-level Redirect Rule. That's been
reversed, deliberately, on the same day, before the rule was ever created:
both domains currently sit on the **same** `bede` Worker (one origin, two
hostnames), and a 301 redirect from `.io` would have made `.io` stop
serving its own content entirely — every visitor forwarded straight to
`.ai`. That's fine for SEO but it quietly destroys the one thing having a
second live domain was actually buying: **if `agnusdei.ai` alone becomes
unreachable** (its zone breaks, its cert lapses, it gets suspended,
anything scoped to that specific domain rather than the shared Worker),
a redirect sends every visitor *into* that failure instead of around it.
Keeping `.io` genuinely, independently live is what preserves it as a real
fallback rather than a decorative one.

`agnusdei.ai` is still the intended long-term brand domain — that part of
the original decision stands — so instead of a redirect, each static page
gets a `<link rel="canonical" href="https://agnusdei.ai/...">` tag pointing
search engines at `.ai` as the authoritative URL, while `.io` keeps
resolving and serving the identical build. This is the standard fix for
the mild duplicate-content SEO cost of two live domains, with none of a
redirect's downside.

**Stated future direction, not yet built:** the real gap this leaves open
is that both domains still share **one Worker** — an attack or failure
that takes out the Worker itself (a compromised deploy, a compromised
Cloudflare account, the project being "completely whacked") takes both
domains down together regardless of the DNS-level independence above. The
architecture this decision is deliberately leaving room for is a **second,
fully independent Worker** — its own deployment, potentially its own
Cloudflare account for real blast-radius isolation — with `agnusdei.io`
repointed to serve *from* it instead of merely resolving alongside it, so
a compromise of one Worker doesn't take the other's domain with it. That
is real engineering effort (a duplicate build/deploy pipeline, keeping two
Workers' content in sync or accepting them diverging) and is out of scope
for now — not something this repo builds today, just the reason "keep
both domains genuinely live" was chosen over "redirect one into the
other": a redirect would have made that future move impossible without
first undoing it, since a domain that only forwards elsewhere has nothing
of its own left to repoint.

`render.yaml`'s `CORS_ORIGINS` needs no change under this decision —
both `.io` and `.ai` entries stay live and reachable, exactly as already
listed. `scripts/build_github_pages_redirect.sh`'s `DEMO_URL` stays
pointed at `https://agnusdei.ai/bede/`, matching the canonical-brand
choice above (the GitHub Pages stub only needs to pick *a* working URL to
forward old links to, and `.ai` is it) — this is independent of whether
`.io` also stays live, so it needs no further change either.

## Cold starts

`bede-demo-api` runs on Render's paid `pro` plan (`render.yaml`), which does
not spin a service down when it is idle, so there is no cold start to keep
warm. On the free plan it used to sleep after 15 minutes without traffic,
and `.github/workflows/keep-demo-warm.yml` pinged `/health` every 10 minutes
in a daytime window to hide that. That workflow was removed on 2026-11-30:
the plan made it pointless, and `demo-watchdog.yml` already checks the demo
every 30 minutes with a real browser, which a `curl /health` never could
(see `docs/DIAGNOSTICS.md`). `bede-demo-db` is no longer part of that shared pool — it runs on a
paid plan (Pro-4gb as of 2026-08-04; see `render.yaml`'s own comment on
`databases[0].plan` for why the file and the dashboard must agree), which
also means it doesn't expire and need periodic recreation the way Render's
free Postgres tier does.

**As of 2026-08-04 `bede-demo-api` itself is on Render's Pro plan**, so the
spin-down this whole section describes no longer applies to it: there is no
15-minute idle shutdown and no shared free-hours cap. The keep-alive
workflow is now belt-and-braces rather than load-bearing. Two consequences
worth knowing, because both bit during the outage that day:

- **"It may be waking up after being idle" is no longer a safe assumption.**
  That is what the demo tells a visitor on any connection-level failure
  (`friendlyErrorMessage` in `demo/src/App.tsx`), and on the free plan it
  was usually true. On Pro it is usually *false* — a request that fails now
  is far more likely to be a real fault than a cold start, so treat that
  message as a symptom to investigate rather than as an explanation.
- **Keep `render.yaml`'s `services[0].plan` in step with the dashboard.**
  Unlike the database plan, Render applies a web-service plan exactly as
  written, so a stale `free` there silently downgrades a running Pro
  instance on the next successful Blueprint sync. See that key's own
  comment.

It starts working automatically once `VITE_DEMO_API_BASE` (see below) is
set — no separate setup. If demo traffic falls outside 12:00-23:50 UTC,
widen the hour range in that workflow's cron expression. If you want true
24/7 zero-cold-start coverage instead, skip the keep-alive workflow
entirely and upgrade `bede-demo-api` to Render's paid Starter plan (~$7/mo)
in the dashboard — it isn't subject to spin-down or the shared free-hours
cap at all.

The demo page also helps itself: the moment it loads, it fires a
fire-and-forget ping to `/health` (`warmDemoBackend` in `demo/src/api.ts`),
so a sleeping backend starts waking while the visitor is still reading the
consent notice and typing a name. And if "Generate my code" still runs
long, the form says plainly that Bede is waking up rather than leaving an
unexplained spinner. Neither replaces the keep-alive above — they just
soften the one cold start it doesn't cover.

## The health check, and what "Deployed ✓" does and doesn't mean

`render.yaml`'s `healthCheckPath` points at `/health`, and **that endpoint
verifies the database, not just the process.** It runs a `SELECT 1` behind a
3-second timeout and returns:

- `200 {"status": "ok", "database": "ok"}` — this instance can serve.
- `503 {"status": "degraded", "database": "unreachable"}` — it cannot.

This is deliberately a *readiness* check rather than a liveness one, and it
is a change from the original, which returned `{"status": "ok"}`
unconditionally. That version could not fail. Every real endpoint in this
API needs Postgres — there is no in-memory fallback, by design (see
`core/database.py`) — so an instance that cannot reach the database cannot
answer a single request, yet it passed its own health check, stayed marked
healthy, kept receiving traffic, and never alerted.

That is not hypothetical. On 2026-08-04 the demo was down for over an hour
while the Render dashboard read **Deployed ✓** the entire time, and the
green badge actively misled the investigation: it was taken as evidence the
database was fine, which is exactly what it was not. The lesson is the
general one — *a check that cannot fail is indistinguishable from a check
that passes.*

**The tradeoff, stated plainly:** while the database is unreachable, Render
sees a failing health check and may restart the instance or stop routing to
it, and if the fault is at the database end a restart will not fix it. That
is intended. A service that can answer nothing should fail loudly rather
than sit green absorbing requests it can only drop.

**When triaging, read the logs, not the badge.** A failed probe writes
`Health check FAILED — database unreachable: <ExceptionType>: <detail>` —
the exception type is the part that distinguishes a DNS failure from a
refused connection from an auth error, and Render's own UI records only
that the check failed. Startup failures now log a single greppable
`FATAL: <ExceptionType>: <detail>` line too; previously a database that was
unreachable *at boot* escaped `main.py`'s error handling entirely (it
catches `RuntimeError`, but SQLAlchemy raises `OperationalError`) and
produced an unhandled traceback instead of that line.

## Memory limits (free plan)

Distinct from the cold-start problem above: Render's free web-service plan
caps RAM at **512MB**, and `bede-demo-api`'s own dependencies sit close to
that ceiling from imports alone, before a single request is served —
`resemblyzer`'s speaker-verification model pulls in the full PyTorch
runtime (~480MB just to import), and `services/transcription.py`'s
faster-whisper fallback STT (`ctranslate2`) opportunistically imports torch
itself the moment it's installed in the environment, regardless of whether
`resemblyzer` ever runs. A real incident confirmed this: Render's
"exceeded its memory limit" alert fired for `bede-demo-api`, triggering an
automatic restart that made the demo briefly unreachable.

**First attempt (partial).** `main.py`'s `_warm_voice_models()` skips
preloading `resemblyzer` on a demo deployment
(`settings.is_demo_deployment`) — voice biometric auth (`/voice/enroll`,
`/voice/verify`, `/voice/override`) is parent-only and structurally
unreachable by the demo's `demo_code` role either way, so preloading it was
pure waste on this deployment shape. Measured directly, that alone only
trimmed ~30MB of live RSS. The dominant cost (torch, ~480MB) still loaded,
because faster-whisper was still being loaded for the demo's own STT and
`ctranslate2` pulls torch in the moment it's present in the environment.

**The actual fix (2026-08-04): stop loading a local Whisper model on this
deployment at all.** `TRANSCRIPTION_PROVIDER=openai` (`render.yaml`, see
`core/config.py`) routes speech-to-text to OpenAI's transcription API, and
nothing on that path imports `faster_whisper` — so `ctranslate2` never
runs, torch never imports, and the ~480MB simply is not paid. Both
`main.py`'s warm-up and `services/transcription.py`'s `preload()` check
before touching the model, deliberately twice, so the saving never depends
on one call site staying correct.

Why this is the right trade **for the demo specifically and nowhere else**:
this deployment already sends the whole conversation to OpenAI's chat
models (and, when this was decided, used OpenAI for TTS; it no longer does,
see "Bede's voice on the demo"), so transcribing locally was buying
a privacy property it does not claim. A family's self-hosted instance does
claim it — a child's voice staying on their own LAN is the entire premise
— so `core/config.py`'s default stays `local` and a deployment has to opt
in by name. It is also a disclosure change: `demo/public/privacy.html` and
`privacy.es.html`, `docs/RETENTION_POLICY.md`, and
`docs/INFORMATION_SECURITY_POLICY.md` §5 were all updated in the same
change, since a new category of a visitor's data now reaches a third party.

**Why this mattered beyond uptime.** `services/streaming_transcription.py`
keeps its sessions in memory in a single process, so each OOM restart
destroyed every in-flight child's voice turn. From the tablet that arrives
as `startVoiceStream failed: Load failed` and a mic that appears broken —
so the memory limit was showing up in bug reports as a voice bug, and
being chased as one. See `docs/VOICE_SETUP.md`.

If OOM restarts recur even so, the remaining fix is more RAM, not just
no-spin-down: confirm current specs on Render's pricing page before
upgrading — the Starter plan historically matches the free plan's RAM (it
buys no spin-down, not more memory), so that would need whichever tier
actually raises the memory allocation, not just the next plan up.

## Expecting a crowd? (public events, ~100 simultaneous users)

The frontend is static files on Cloudflare's edge network — it scales to
any audience without you doing anything, and its first load is small
(roughly 100 KB of compressed code plus under 100 KB of images). The
backend is the part to prepare:

1. **Upgrade `bede-demo-api` off the free plan for the event window**
   (Starter or above). The free instance is small and spins down when
   idle; a paid instance is always on and meaningfully faster. You can
   downgrade again afterward.
2. **Mind the per-IP rate limits**: 10 auth requests and 120 API calls
   per minute *per IP address* by default. A hundred visitors on their
   own homes/phones are nowhere near this. But a single venue where
   everyone shares one Wi-Fi (one public IP) WILL trip the auth bucket at
   the "Generate my code" step. For that scenario, raise the limits from
   Render's dashboard — set `RATE_LIMIT_AUTH_PER_MINUTE` (and, for a
   large room, `RATE_LIMIT_API_PER_MINUTE`) as environment variables on
   `bede-demo-api` and let it restart; no code change involved. Or have
   attendees use cellular data.
3. **Your AI provider's rate limits are the real concurrency ceiling**
   for chat: each active conversation is a streaming request against your
   API key's tier. For this deployment that is OpenAI first, with the
   configured backup behind it (`BEDE_ADAPTER_ORDER` in `render.yaml` —
   not Anthropic unless you have selected it, see
   docs/PROVIDER_ADAPTERS.md). Check your organization's limits before the
   event; the demo persists nothing, so the backend itself (async FastAPI,
   SSE) is not the bottleneck.

### What simultaneous microphone users actually cost

Worth its own note, because the intuition ("20 kids talking at once = 20
transcriptions at once") is wrong in a way that matters.

**They do not overlap the way they appear to.** With
`TRANSCRIPTION_PROVIDER=openai`, live partial passes are skipped entirely
(see `services/transcription.py`'s `partial_passes_are_affordable`), so a
session makes exactly **one** transcription request, at the moment the
child releases the mic. While twenty children are holding the button, the
server is only appending uploaded bytes to a buffer. The requests fire as
each child finishes, and children do not release in lockstep.

**Even if they did**, `services/transcription.py`'s pooled client caps this
process at 10 concurrent requests to OpenAI (`max_connections`), and an
eleventh **waits for a free connection rather than failing** — bounded by
the 30-second request timeout. Twenty simultaneous releases means ten go
out and ten wait roughly one extra request's worth of time.

**Memory per session** is 16kHz 16-bit mono PCM: ~32KB per second of audio
held. A typical 10-second answer is ~320KB; the 120-second safety cap
(`HOLD_SAFETY_TIMEOUT_MS`) is ~3.8MB. Twenty concurrent sessions is
therefore ~6MB realistically and ~77MB in the pathological case where every
one of them runs to the cap. That is comfortable against the headroom this
deployment now has — and was **not** comfortable before, when torch was
consuming it (see the memory section above). Skipping partials also removes
the per-tick buffer copy that used to accompany them, so the growing buffer
is now wrapped into a WAV once per turn rather than once every four
seconds per session.

**The ceiling you will actually hit first is the per-IP rate limit**, and
only in one specific situation. `RATE_LIMIT_VOICE_PER_MINUTE` (default 20)
governs *starting* a stream and `RATE_LIMIT_VOICE_STREAM_SESSION_PER_MINUTE`
(default 120) governs the chunk/finish/events traffic of an already-started
one — both **per IP address**. Twenty visitors on their own phones and home
networks are twenty different IPs and nowhere near either. Twenty visitors
sharing one venue's Wi-Fi are **one** IP: their first turn alone consumes
the entire 20/minute start budget, and their chunk traffic runs at roughly
80/minute against the 120 ceiling. For a shared-network event, raise both
from Render's dashboard alongside the auth limits in point 2 — same
mechanism, no code change.

**On a self-hosted family instance the answer is different**, because
`local` transcription is CPU-bound and `VOICE_TRANSCRIPTION_MAX_CONCURRENCY`
defaults to 1: simultaneous holds queue and each pass re-transcribes the
whole buffer, which is the compounding stall documented in
docs/VOICE_SETUP.md's transcription-delay section. That default is right for
one family at one kitchen table; a co-op running many tablets at once should
raise it on hardware with real cores to spare, or accept that voice turns
serialize.

## Bede's voice on the demo

Since 2026-11-30 (owner direction, `docs/DECISIONS.md` entry 46) the demo
speaks in Bede's own local voice, Kokoro-82M with `bm_fable` at speed 0.8, the
same voice an installed Bede uses, and no line it speaks leaves the service.
It runs **inside the existing `bede-demo-api` service**, not as a second Render
service:

- **One image, two programs.** `render.yaml` builds `deploy/demo/Dockerfile`
  from the repository root (`dockerContext: .`, no `rootDir`, since a Docker
  service on Render reads nothing outside its root and the image needs both
  `homeschool-api/` and `voice-service/`). Its final stage is the product API
  image step for step (`tests/test_demo_voice_image.py` checks every
  instruction of `homeschool-api/Dockerfile` appears in it); a first stage
  installs the voice into its own virtual environment (`/opt/voice-venv`) from
  `voice-service/requirements.lock.txt` with `--require-hashes`, and fetches
  the pinned voice files behind the same hash check as the product's voice
  image. The product API image gains none of it: espeak-ng and phonemizer are
  GPL, and the voice stays a separate program reached only over HTTP.
- **Start order.** `deploy/demo/start.sh` starts the voice in the background
  on `127.0.0.1:5000` at `nice 10` (so a long line never slows the API's own
  turns), then `exec`s uvicorn with exactly the product image's flags. It never
  waits for the voice: if the voice program is missing or fails to load, the
  API starts anyway and the demo is text-first (`GET /tutor/voice` reports the
  voice not available, and the app sends no line to it).
- **Settings.** `TTS_PROVIDER=local`, `LOCAL_TTS_URL=http://127.0.0.1:5000`,
  and `BEDE_VOICE_THREADS=1` (2 when the plan had two CPUs; see "A small
  server falls behind" in `docs/VOICE_SETUP.md`).
- **Memory and threads.** Measured with the real voice files and the real
  `start.sh` against the demo's own settings: the voice process peaked at
  656 MiB through a 1,531-character reply spoken in ten pieces, and the API at
  232 MiB, well inside the Pro plan's 4 GB. The voice speaks a long line a
  sentence at a time, so its memory stays bounded however long a reply is.
  `BEDE_VOICE_THREADS` caps the voice's threads so the API keeps CPU (1 on the
  one-CPU plan the dashboard has used since 2026-12-09; 2 was right on two
  CPUs); a short line takes a few seconds to make, and the app fetches
  the next piece while the current one plays, so the gaps measured between
  pieces were 7 to 16 ms.
- **Loudness and size on the wire** (2026-11-30, after a mobile test found
  Bede "barely audible or decipherable"). The voice levels every line to
  -18 dBFS with no peak above -1 dBFS, as it does for every install, and on
  the demo the API asks it for AAC instead of WAV: about 7.7 KB a second of
  speech instead of 48 KB (a 15-second line, 720 KB as WAV, is 115 KB). The
  encoder is PyAV, installed by `deploy/demo/Dockerfile` into the voice's own
  environment from `voice-service/requirements-demo.lock.txt` (about 127 MB
  installed, measured in a venv; the image build itself was not run from the
  sandbox), so the product voice image and the API's own environment gain
  nothing. Without the encoder the voice answers WAV, never silence.
- **Speaking while the reply streams.** Both apps now send Bede's reply to the
  voice a sentence at a time while it is still streaming, rather than once at
  the end, so the first sound comes after the first sentence, and no sentence
  is split across two clips (see `docs/VOICE_SETUP.md`, "Keeping Bede's voice
  smooth on a slow connection"). One reply can be a dozen `POST /tutor/speak`
  requests, so speech has its own rate-limit bucket,
  `RATE_LIMIT_SPEAK_PER_MINUTE` (default 240 a minute per IP), separate from
  the general `api` bucket the lesson's own turns use.
- **Transcription and the text model are unchanged**: both stay on OpenAI
  until the demo's beta ends on January 15, 2027.

**Reverting the demo's voice is one setting.** Set `TTS_PROVIDER=openai` on
`bede-demo-api` (in `render.yaml` or the dashboard's **Environment** tab) and
redeploy: the demo then speaks in OpenAI's voice again with the `OPENAI_TTS_*`
settings `render.yaml` still carries, and the voice process goes unused. Change
the privacy copy back in the same change, since the voice would again leave
the service (`demo/public/privacy.html`, `privacy.es.html`,
`site/privacy/index.html`, `docs/VENDOR_DATA_FLOW.md`). To drop the voice
instead, set `TTS_PROVIDER=none`; the demo is then text-first.

## Staying up to date

Render auto-deploys on every push to `main` by default — once this is set
up, there's no `make update`/SSH step for the demo backend specifically;
pushing code is enough. `.env`-only
changes (the voice revert above, say) are edited directly in Render's
dashboard under the service's **Environment** tab, which redeploys
automatically on save.

## If you'd rather self-host this instead

Nothing above is required — you can point `VITE_DEMO_API_BASE` at any
publicly-reachable `homeschool-api` deployment, including a self-hosted one
following the main `README.md`'s Docker Compose instructions, with
`DEMO_PIN` set in its `.env`. Render is a recommendation for the demo
specifically because it removes server-maintenance overhead for a
public-facing, stateless service — not a requirement.
