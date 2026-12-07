# Running Bede for your family (production)

This is the self-hosted, LAN-only deployment for actually tutoring your
children — see `docs/PARENT_SETUP.md` for the non-technical walkthrough
(including the security model you should understand before handing a
tablet to your child) and `docs/CHILD_GUIDE.md` for the child-facing guide.
This page is the technical/ops reference.

**Looking for the public demo instead?** That's a separate, lighter-weight
setup — see `docs/DEMO_HOSTING.md`. Don't use the steps below for a public
demo; don't use the demo's approach (a cloud platform) for your family's
real instance — the two have different security models on purpose.

## Bede Mac mini classroom and campus bundles

The separate-purchase Apple Silicon appliance configurations are documented
in [Mac mini bundles](MAC_MINI_BUNDLES.md). The current targets are an
M6 Mac mini with 32 GB / 1 TB for smaller teaching groups and an M5 Pro
Mac mini with 64 GB / 4 TB for campus-managed deployments.

These hardware specifications alone do NOT establish how many simultaneous
Bede tutors the device can run. The exact local macOS model runtime,
safety-moderation behavior, latency, background load, and recovery must
pass measured, target-device checks before a campus capacity is promised.
The existing signed seat license remains authoritative; a separate
purchase never enables unlimited seats by itself.

How many children one backend serves at once is measured, not assumed: the
capacity run ([CAPACITY.md](CAPACITY.md)) steps real browser sessions up to 10
against one stack and reports the curve, the limit that binds first and a
PASS/FAIL at 10. It runs on a CI runner with a model stub, so read the shape
and the binding limit rather than the absolute count, and measure on the
target device before promising a number.

## Parental Notice and Consent at install

Every installation path begins with the **Parental Notice and Consent**
(`homeschool-api/data/consent_notice.txt`, the single source of truth). The
person installing Bede reads it and confirms they are the parent or legal
guardian of each child who will use Bede and accept the responsibilities of
custodian. Nothing is collected, written or started before that.

- **Browser wizard** (`setup-gui.*`, the Windows and Linux/macOS installers,
  the operator bundle): the first page is the Notice, a consent checkbox and
  the buttons "I Consent and Continue" and "I Do Not Consent". Declining, or
  leaving the box unticked, does not proceed. A decline shows "Installation
  not completed", the wizard exits non-zero and no `.env` is written; the
  launchers stop on that exit status and do not start Bede.
- **Terminal wizard** (`setup.sh`): prints the Notice and asks `[y/N]`
  (default no). For automation, `bash setup.sh --accept-consent-notice` is the
  explicit non-interactive form of that consent. A run with no input and
  without the flag stops with a message; it never skips consent silently.
- On consent the installer adds two lines to `.env`:
  `CONSENT_INSTALL_ACK_HASH` (hex SHA-256 of the exact bytes of the notice
  file) and `CONSENT_INSTALL_ACK_AT` (UTC, ISO-8601). The API honours the
  acknowledgement only while the hash equals the current notice's hash, so a
  revised Notice asks again.

The wording is a draft prepared for review by counsel and is not legal advice.

## First-time setup

Three ways to do this — same result, different experience:

**Terminal wizard** (`setup.sh`) — for anyone comfortable typing in a
terminal:
```bash
make setup        # or: bash setup.sh
```
An interactive wizard: it checks for a qualified private AI configuration
(see below; setup pauses without one), asks your database choice (see below), a
parent password, and a child PIN, generates the cryptographic secrets,
writes `.env`, and starts everything.

**Browser wizard** — no terminal typing at all, for anyone who isn't
comfortable with the above. Requires [Docker Desktop](https://docker.com/products/docker-desktop)
already installed and running (that part still needs its own installer —
this doesn't replace installing Docker itself, just everything after):

- **macOS**: double-click `setup-gui.command` in the repo folder.
- **Windows**: double-click `setup-gui.bat`.
- **Linux**: run `./setup-gui.sh` (or `make setup-gui`).

A browser tab opens with a form — fill it in, click the button, close the
tab when it says Bede is starting. It asks the exact same questions as the
terminal wizard, just as text fields and clickable choices instead of typed
answers, and produces the identical `.env`/Docker setup underneath.

**Nothing is saved until you confirm.** **Check my answers** shows every
answer on one page (the password as its length only, never the password) and,
when tablets are turned on, the network check below. **Confirm and set up
Bede** is the only button that writes `.env`; **Change my answers** brings
the form back filled in (leave the password blank to keep the one already
typed). The answers wait in the wizard's memory, not in the page: the page
carries only a one-time random token, used once. Every answer is checked
again on Confirm, since the network can change in between. An unattended
install posts to `/submit`, reads `review_token` from the reply, and posts it
to `/confirm` (`production-regression.yml`, `scripts/mac/collect-g3-evidence.sh`).

**Tablets: found and checked, not typed.** Before the form opens, the
launcher reads this computer's network (`scripts/setup_wizard/detect-network.sh`
on macOS and Linux, `detect-network.ps1` on Windows): its address, the
router, whether the router hands out the address (DHCP), the DNS servers and
the router's domain. It only reads; it sends nothing and changes nothing.
The wizard then asks the router's own DNS (the one tablets use, and only a
DNS server at a private address, never a public resolver) what name it has
for this computer, and fills in the address and a name it checked leads back
here. Turning tablets on stays a choice: it is off by default. On Check my
answers it reports:

- the address is on the same network as the router;
- the router's DNS finds the name at this computer's address. If it points
  somewhere else, or the router does not know the name, setup stops there and
  says which name the router does know;
- when the router hands out the address, a reminder to reserve it for this
  computer in the router's settings (a "DHCP reservation"), with the
  router's address to open.

**Which connection tablets use.** The launcher also lists every connection
with an address (`HOST_LINKS`): wired Ethernet with its speed (1, 2.5, 5 or
10 Gbit/s and so on), and Wi-Fi with its band (2.4, 5 or 6 GHz), generation
(Wi-Fi 4, 5, 6, 6E or 7) and signal strength, read from `ifconfig`,
`networksetup` and `system_profiler` on macOS, `/sys/class/net` and `iw` on
Linux, and `Get-NetAdapter` and `netsh wlan` on Windows. Containers, bridges
and VPNs are left out. The wizard recommends one (wired before Wi-Fi, the
faster wire first, then 5 or 6 GHz over 2.4 GHz and the stronger signal),
fills in its address, and lets the parent pick another or type an address.
The chosen address is what Bede listens on and gives tablets
(`BEDE_LAN_BIND_IP`). Check my answers names the connection and gives advice:
use a cable when the computer has one, avoid 2.4 GHz when 5 GHz is offered,
move closer below a -67 dBm signal.

No other Bede setting changes with the connection, on purpose. Measured from
the code that sends the audio, a tablet uses about 0.26 Mbit/s while a child
speaks (16 kHz, 16-bit) and about 0.38 Mbit/s while Bede speaks (24 kHz,
16-bit), so ten tablets at once need about 6 Mbit/s, which every Wi-Fi band
and wired speed carries. What limits Bede is the AI model, not the network,
so tuning by link speed would change nothing a family would notice.

If the router's DNS cannot be asked, setup continues and says to check the
name on a tablet. After Bede starts, the launcher opens
`http://<name>/trust/` itself, the same way a tablet would; that proves the
name and Bede, not this computer's firewall, so a tablet is still the real
test.

**Optional features, asked by both wizards.** Both setups ask two
questions together, near the end:

| Choice | Default | Written to `.env` only when |
| --- | --- | --- |
| **Practice Coach** (photographed quizzes, drafted quizzes, teacher answer keys, approved practice for a child) | On | turned off: `PRACTICE_COACH_ENABLED=false` |
| **Curriculum Intelligence** (`services/curriculum/`, still in testing) | Off | turned on: `CURRICULUM_ENGINE_ENABLED=true` |

Off for Practice Coach hides its cards and makes every `/practice` route
answer 403 `practice_coach_disabled`; nothing saved is deleted. On changes
no approval or consent rule: each upload still needs its own tick, and a set
reaches a child only after a parent approves it. Curriculum Intelligence on
approves no content by itself; its rights and review gates still apply.
Neither choice sends anything anywhere.

Running setup again (browser wizard, or `setup.sh` and answering "y" to
replace your settings) starts from the choices already in `.env`, so pressing
Enter or submitting unchanged keeps them. It also keeps `SECRET_KEY`,
`MASTER_SECRET` and `POSTGRES_PASSWORD` (replacing them would leave the
existing encrypted records and database volume unreadable), an OpenAI key
(which on an installed Bede serves only the text model), and a deliberate
`TTS_PROVIDER=none`. Other settings you added (a mail key, a sandbox PIN, a
custom port) are carried over too; only what you answer again in setup is
replaced. The previous file is saved as `.env.backup`. Bede's local voice
needs no setup question: it runs by default (see `docs/VOICE_SETUP.md`). `make update` leaves these settings alone; the one change made to `.env` before a start is adding a missing database user, described under "Database users" below. To
change either later without rerunning setup, edit the line in `.env` and run
`make start` (or `docker compose up -d`). `CURRICULUM_ENGINE_ENABLED` must be
`true` or `false`: a misspelling stops the API at startup rather than quietly
meaning off. The native installers (Windows, macOS, Linux, the operator
bundle) all hand off to the browser wizard and ask these the same way.

**Windows installer** (`Bede Setup.exe`) — no Docker Desktop pre-install
step either: double-click the installer, run "Bede Setup" from the Start Menu
it adds, and it installs Docker Desktop for you if needed before handing off
to the same browser wizard above. It also asks one question of its own —
run Bede's AI on this computer (it installs Ollama and picks a model sized
to your hardware automatically) or use a cloud account you already have —
and cleans up its own temporary installer files when it's done. Currently
unsigned (expect a Windows SmartScreen warning) — see
`docs/WINDOWS_INSTALLER.md` for the full design and how to build it.

The browser wizard greets you (and confirms when it's done) in Bede's own
voice — if `scripts/setup_wizard/audio/` has been populated by running
`make generate-wizard-narration` (see that target's help text; needs an
`OPENAI_API_KEY` once, at build/release time, never at install time). If
those clips were never generated, the wizard works identically, just
silently without narration. On the form page only, you can also turn on
"🎤 Voice commands" to say things like *"on this computer"*, *"cloud
database"*, or *"submit"* instead of clicking — this needs a
Chrome/Edge-family browser (Web Speech API) and is entirely opt-in per
visit. It only ever selects choices or submits the form; your password,
PIN, and API key always have to be typed, never spoken.

> **Status: proven end-to-end, on an ongoing basis.** A scheduled CI job
> (`.github/workflows/production-regression.yml`, weekly plus on every
> relevant change) builds the wizard image, submits the form exactly as a
> parent would, confirms the generated `.env` and file permissions, then
> boots the *entire* real stack from that `.env` — Caddy, nginx, FastAPI,
> local Postgres — and confirms `https://.../api/health` actually answers
> through the full TLS→proxy→API path, plus that `make db-backup`/
> `make db-restore` genuinely recovers from real data loss, not just that
> Postgres accepts the SQL and the API process comes back up afterward:
> the schema is wiped first (simulating the actual disaster-recovery
> scenario a family would hit — data is gone, restore it), then a
> data-only snapshot taken right before the wipe is compared against one
> taken right after restore, proving every table's data — including the
> encrypted BYTEA columns holding a real family's actual data — survives
> the round trip intact, not just one hand-picked record. This is a real
> Docker daemon doing
> a real `docker build`/`docker run`/`docker compose up`, not a dry run.
> What CI can't cover: the double-click launchers themselves
> (`setup-gui.command`/`setup-gui.bat`) run on a Linux runner under the
> hood, so a literal double-click on macOS/Windows hasn't been observed —
> if that differs for you, please report back.

## Bede's AI: a qualified private configuration, never an online provider

Owner ruling 2026-12-06: Bede's family and school releases require a
qualified local inference configuration. An unqualified configuration is
never rescued by sending learner content to a cloud provider, so neither
setup offers Anthropic, OpenAI or Mistral's online service any more.

Before anything is written, both setups (the browser wizard and `setup.sh`)
read this computer's kind, memory and the AI software running on it
(`scripts/setup_wizard/detect-ai.sh`, `detect-ai.ps1` on Windows; read only,
from this computer alone) and compare them with
`packaging/local-ai/qualified-configurations.json`, through one set of rules,
`homeschool-api/core/private_inference.py`. An entry names the profile (home
or school), the computer it was measured on, the AI runtime and versions, the
exact model build (its digest), the context setting and the memory it needs,
with the decision-register entry and evidence that qualified it. Eligibility
comes from that match, never from a memory number alone.

- **A match:** setup shows the model in use and writes
  `BEDE_FORCE_ADAPTER=local`, so there is no fallback to any other provider.
- **No match:** setup shows **Setup paused** in the owner's words, with the
  specific reason under "Why setup stopped" (not tested yet, not enough
  memory for the qualified model, an unqualified AI software version, or a
  network server that does not match). "No learner content has been sent to
  an AI provider during this check" appears only on a fresh setup, where it
  can be verified. Nothing is written.
- **Connect to a Bede server:** a qualified AI server on the home or school
  network (a private address, or a name your router's DNS finds) can serve
  instead. Setup asks it what runtime version and model it runs and continues
  only on a match. That it is the machine that was qualified is a trust
  assumption about your own network.
- **View supported configurations** lists every qualified configuration.

**When setup pauses.** Each cause has a stable error code
(`BEDE-S101` to `BEDE-S110` for this computer, `BEDE-S201` to `BEDE-S204` for
a network server), shown with one plain sentence and, under "For a Bede
engineer", a one-line summary of what setup found: the code, profile,
computer, memory, AI software and version, its models and the time, never a
name, address, password or anything typed. `docs/SETUP_ERROR_CODES.md` is the
troubleshooting table. A pause is never left hanging:

- a small record, `.bede-setup-paused.json` in the Bede folder, keeps when
  setup first paused, when it last checked, how many times, and the code and
  summary. The next run says "Checking again from where it stopped" and
  deletes the record once setup completes;
- **Check again** asks this computer's AI software once more (after it is
  installed or started); **Exit setup** keeps the record (exit code 4);
  **Remove Bede setup** deletes the record and the setup program's own image
  and nothing else (exit 0), and says what stays (Docker, any AI software,
  this folder);
- left untouched for 24 hours, setup closes by itself and keeps the record
  (exit code 5). `setup.sh` offers the same choices and the same 24-hour
  limit (`PAUSE_WAIT_SECONDS`).

**The list starts empty**, so until the first configuration is qualified,
every new setup pauses. An entry is added only after its qualification run,
with its register entry and evidence (`tests/test_private_inference.py`
checks both). Re-running setup over an older `.env` does not carry an online
AI key forward; the earlier file is kept as `.env.backup`. The API itself
still accepts the provider settings below if someone edits `.env` by hand;
switching those off in the family and school profiles is the next step of
the privacy plan, not done here.

## Keep everything on this computer

Setup asks **"Keep everything on this computer?"** (the browser wizard and
`setup.sh`; the Windows, Linux and Mac installers hand off to the wizard,
which defaults it to yes when they installed the model). Yes writes two lines:

```
BEDE_OFFLINE_INSTALLATION=true
UVICORN_LOOP=asyncio
```

The API then installs `homeschool-api/core/offline_boundary.py` before any
network client is imported. Bede's server reaches only:

- loopback and unix sockets;
- its own parts, by the names `.env` gives them: the model
  (`LOCAL_LLM_BASE_URL`, usually `host.docker.internal`), the database
  (`DATABASE_URL`, usually `db`) and the voice (`LOCAL_TTS_URL`, `voice`).
  A connection is allowed only to an address one of those names resolved
  to, never to a whole private network range;
- the model may instead run **on another computer in the home**. Then
  `LOCAL_LLM_BASE_URL` names a private home-network address (10/8,
  172.16/12, 192.168/16, 169.254/16, fc00::/7 or fe80::/10) or a name such
  as `gpu-box.lan`, `studio.local` or `gpu.home.arpa` that resolves only to
  such addresses. Only that one host is allowed, and only at the private
  addresses it resolves to: Bede refuses to start if the name resolves to a
  public address, and refuses any connection to a public address it
  resolves to later. Nothing leaves the home network. The database and
  voice stay on this computer;
- `api.resend.com`, **only if email is configured** (`RESEND_API_KEY` plus
  a recipient or a real sending address), so safeguarding and security
  alerts still reach you.

Everything else is refused, DNS lookups included. The browser on a child's
tablet still loads picture-study and quiz images from Wikimedia directly
(`docs/VENDOR_DATA_FLOW.md`); that request never passes through the server
and is not affected.

Boot stops, naming each setting, if any of these is set with it: an
`OPENAI_API_KEY`, `ANTHROPIC_API_KEY` or `MISTRAL_API_KEY` (Mistral's hosted
service; the local Mistral model needs no key), `TRANSCRIPTION_PROVIDER=openai`,
a cloud `TTS_PROVIDER`, `MCP_EXTERNAL_ENABLED`, `LICENSE_SERVER_URL`, a
`DATABASE_URL` or `LOCAL_TTS_URL` that is not on this computer (only
`localhost`, a loopback address, `host.docker.internal` or a compose service
name count), a `LOCAL_LLM_BASE_URL` that is neither on this computer nor in
the home (a public address, a name resolving to one, or a password in the
address), or a `UVICORN_LOOP` other than `asyncio`.
`PRACTICE_CLOUD_READING_ENABLED` is simply treated as off.

**Why `UVICORN_LOOP=asyncio`.** The boundary is a Python audit hook, so it
sees Python's own socket calls. uvicorn's default loop, uvloop, resolves
names and connects in C and raises no audit event at all, so under it the
boundary would see nothing. The API refuses to start on uvloop with this
setting, and the wizard writes the loop line for you.

**What it is not.** It covers Bede's API process, not Ollama, vLLM, the
voice container or Postgres, and it is not an operating-system sandbox. For
a hard guarantee also block outbound traffic at a firewall. Models are
never downloaded with it on: the transcription model is baked into the API
image and loaded with `local_files_only`, and Ollama's model is pulled by
the installer beforehand.

## Choosing a database

`make setup` asks which of these you want:

1. **Local Postgres (recommended for most people)** — runs alongside Bede
   in its own Docker container. No external account, nothing leaves this
   machine. You're responsible for backups yourself — see `make db-backup`
   below, and actually run it regularly.
2. **Managed Postgres** (Neon's free tier, Supabase, Railway, Render, etc.)
   — automatic backups handled by the provider, but it's an extra account
   to create, and your encrypted data leaves this machine for their cloud
   (still AES-256-GCM encrypted at rest either way — the provider only ever
   sees ciphertext — but it's an extra party in the chain).

Both are fully supported; `make setup` wires up whichever you pick. See the
"Storage model" comment at the top of `docker-compose.yml` if you want to
switch later by hand.

### Database users

With local Postgres, Bede uses three database users, each for one job, and
neither the API nor a backup ever holds the one that can change the
database's structure. You never type, choose or see any of their passwords:
the setup wizard (and `setup.sh`) generates them into `.env`.

- **`sage`** is the database's owner (the user the Postgres container creates
  on first start). Only the one-shot `migrate` service uses it, through
  `MIGRATOR_DATABASE_URL`. On every start, before the API, it creates any
  table a new release added and then creates or updates the other two users.
- **`bede_app`** is what the API connects as (`DATABASE_URL`). It can log in
  and read, add, change and delete rows, and nothing else: it is not a
  superuser, cannot create databases or roles, owns no tables, and cannot
  create, alter or drop a table, an index, a function or a temporary table.
  Its password is `BEDE_APP_DB_PASSWORD`.
- **`bede_backup`** is what backups connect as. It can read every table and
  nothing else: it cannot add, change or delete a row, advance a sequence,
  create a table, schema or temporary table, or create or change a large
  object, it owns nothing and is a member of no other role, and tables a
  later release adds are readable by it automatically. `make db-backup` runs
  `pg_dump` in its own short-lived container (the `backup` service) that
  receives this user's password (`BEDE_BACKUP_DB_PASSWORD`) and no other. If
  the migrator ever finds that this user could change something (say a
  table was granted to everyone by hand), it stops and says which, rather
  than starting Bede with a backup user that can write.

  An install that has no backup user (one whose `DATABASE_URL` or
  `MIGRATOR_DATABASE_URL` you edited by hand, which the update leaves
  alone) is still backed up: `make db-backup` then takes the dump as `sage`,
  as it always did before, and prints one note saying so. The same happens
  if the migrator cannot finish.

Why not a fourth, separate owner user? The migrator has to hold `sage`'s
credentials on every start anyway, since it is what creates and resets the
other two users and what converts an older install, so moving the tables to
another owner would add a user and a password without taking `sage`'s
credentials out of any process. `sage` stays limited to the one-shot
migrator; no long-running service has it.

**Updating needs no step of yours.** An install made before one of these
users existed is brought up to date before its next start: `make start`,
`make restart`, `make update`, `make db-backup`, `make db-restore` and the
operator bundle's launcher all run `scripts/db_runtime_role_env.sh` first,
and running the setup wizard again (what the Windows, Mac and Linux
installers do) writes the current settings directly. That script adds the
missing password lines and points `DATABASE_URL` at `bede_app`, keeps every
password that already exists, and changes nothing else. No data is touched:
the existing tables stay owned by `sage` and the migrator grants the two
users their access. One case still takes a second start: a copy so old that
its Makefile predates these users (before 2026-11-29) runs its own, older
`make update` steps, so that one start comes up as before (the API connected
as `sage`, which the `migrate` log says); whatever starts it next switches it
over.

`make db-restore` replays the backup as `sage` (a restore has to write) and
then runs the migrator, so the restored tables get both users' access back.
A backup made on another install may grant access to a user this install
does not have (for example `bede_backup`, on an install without one); those
grant lines are left out of the replay, since they would only fail, and the
migrator gives this install's own users their access.

A managed database keeps one user unless you set up the second one yourself:
if your provider lets you create roles, set `MIGRATOR_DATABASE_URL` to the
owner's connection, `BEDE_APP_DB_PASSWORD` to a new password, and
`DATABASE_URL` to the `bede_app` connection, and the migrator creates the role
on the next start. The API's no-DDL setting (`DB_SCHEMA_MANAGED_BY_MIGRATOR`)
is fixed on in `docker-compose.yml` either way, because the `migrate` service
always runs first.

## Running on a Raspberry Pi

`packaging/unix/install.sh` already supports Raspberry Pi (arm64) as a
target — this section is about running it **reliably**, not just getting it
installed, and covers two failure modes that are real and well-documented in
the Pi community, not theoretical.

**Storage medium: boot from a USB SSD, not the SD card, if you're running
local Postgres.** This is the single highest-leverage decision here. A
database doing constant WAL fsyncs is close to the worst-case write pattern
for an SD card — the community consensus is blunt about it ("please, for
the love of god, do not use Postgres on a SD card, you'll corrupt it"), and
SD cards fail after roughly 1,000-3,000 full rewrites versus 100-600+ TBW
for an entry-level USB SSD. The Raspberry Pi 4 and 5 both natively boot from
USB, and it's a one-time setup cost, not an ongoing one. If you must stay on
SD card (cost, simplicity), at minimum use a genuine high-endurance card
(not a standard consumer one) and pair it with a real power supply — a
brownout mid-write is the other half of this failure mode, and the
[official Raspberry Pi USB-C supply](https://www.raspberrypi.com/products/type-c-power-supply/)
or an equivalent-rated one matters more than it sounds like it should.
Choosing **managed Postgres** instead of local (see "Choosing a database"
above) sidesteps this specific risk entirely, at the cost of your data
leaving the Pi for the provider's cloud.

**Memory: every service in `docker-compose.yml` now carries an explicit
`mem_limit`**, overridable per service (`API_MEM_LIMIT`, `DB_MEM_LIMIT`,
`LOCUTO_IPC_MEM_LIMIT`, `UI_MEM_LIMIT`, `TRUST_MEM_LIMIT`,
`CADDY_MEM_LIMIT`, `VOICE_MEM_LIMIT` — defaults
`1024m`/`384m`/`256m`/`128m`/`128m`/`256m`/`1536m`, roughly 3.7GB combined
worst case with every service running; the two one-shot services,
`MIGRATE_MEM_LIMIT` and `BACKUP_MEM_LIMIT`, `256m` each, run only briefly at
start and during a backup). `VOICE_MEM_LIMIT` is Bede's local
voice (`voice-service/`, Kokoro-82M, which runs by default since 2026-11-30)
and was set from a measurement on 2026-11-30 (4-core x86-64, the image run
read-only with `cap_drop: ALL` as compose runs it): about 0.43GB idle with the
voice loaded, about 0.6GB speaking an ordinary line, and a peak of about
0.87GB (0.97GB measured outside a container) on the longest line Bede speaks,
2000 characters, which the server speaks a sentence at a time. Given that
line in one piece, Kokoro peaked near 1.9GB, which is why it does not. The
voice image is about 0.35GB of voice files plus Python and onnxruntime.
To drop the voice on a small machine and run text-first, set
`TTS_PROVIDER=none` in `.env` and stop the service
(`docker compose stop voice`), or remove it from your compose override. This exists
because of how the Linux kernel behaves under memory pressure, not as
general-purpose tuning: without an explicit limit, the OOM killer picks
*any* process to SIGKILL when memory runs out — on a Pi that could just as
easily be `db` (mid-write, the exact corruption risk above) as it could be
`api`. A limit confines an out-of-memory event to "this one container
restarts" (`restart: unless-stopped` already handles that), which is a
predictable, recoverable failure instead of an arbitrary one.

Two things to check on the Pi itself, not just in this repo, before that
limit actually does anything:

1. **cgroup memory accounting must be enabled in the kernel.** Some
   Raspberry Pi OS configurations ship with it off, which shows up as
   `docker info` printing `WARNING: No memory limit support` — when that's
   the case, `mem_limit` above is silently unenforced (the exact "looks
   configured but isn't" failure this repo tries hard to avoid elsewhere).
   Check with `docker info 2>&1 | grep -i "memory limit"`. If it warns, add
   `cgroup_memory=1 cgroup_enable=memory` to the kernel command line —
   `/boot/firmware/cmdline.txt` on current Raspberry Pi OS, `/boot/cmdline.txt`
   on older releases — and reboot. **Back up that file before editing it**;
   a malformed `cmdline.txt` can prevent the Pi from booting at all, which
   is a worse outcome than the OOM killer this is meant to guard against.
   This repo's installer does not edit this file automatically, on purpose
   — it's boot-critical configuration on hardware the installer cannot
   verify recovers cleanly if the edit is wrong.
2. **Give the OOM killer some room before it needs to act at all**, via
   swap. Raspberry Pi OS ships with `dphys-swapfile` and a small (often
   100MB) default swap, which is thin for this stack. Check current swap
   with `free -h`; increase it by editing `/etc/dphys-swapfile`'s
   `CONF_SWAPSIZE` (1-2GB is reasonable for a 2-4GB Pi) and running
   `sudo systemctl restart dphys-swapfile`. Swap on an SD card carries the
   same write-wear consideration as the database above — another reason a
   USB SSD is the more durable choice if local Postgres is in the picture.

**A 4GB (or larger) Pi is the realistic baseline for the full stack** —
`api`'s default 1024m limit reflects real measured usage (this codebase has
already observed ~642MB RSS for a similarly-heavy environment, see
`services/transcription.py`'s own docstring on why cloud transcription
exists partly for this reason). A 2GB Pi is tight for local Postgres plus
every other service; consider managed Postgres instead of local, and see
`homeschool-api/requirements-mobile.in` (full write-up in
`docs/MOBILE_HOSTING_DECISIONS.md`) for a reduced-dependency profile (drops
`torch`/`resemblyzer`/`faster-whisper` in favor of cloud STT/TTS and the
built-in MFCC voice-auth fallback) if you need the footprint smaller still
— that profile is proposed, not yet wired into this Docker image, but the
numbers behind it are real and verified against the actual test suite.

## Day-to-day commands

```bash
make start        # docker compose up -d
make stop         # docker compose down
make restart      # pick up .env changes only (no code changes)
make update       # git pull + rebuild + restart — use this after pulling new commits
make logs         # all services
make logs-api     # FastAPI only
make status       # container health + /api/health check

# Local Postgres only (skip if you chose managed Postgres):
make backup-setup # (or double-click backup-setup) encrypted backup to a drive or folder you pick, then a restore check
make db-backup    # dump the local database to backups/ as the read-only bede_backup user — do this regularly
make db-restore FILE=backups/bede-....sql   # restore from a backup (then re-grants bede_app and bede_backup)

# Install Caddy's local CA on each tablet (run once per device) — or skip
# the terminal entirely: open http://<server-ip>/trust on the tablet itself
# (or scan the QR code it shows), no CLI required either way.
make caddy-trust

# iPad/iPad Pro shortcut: one profile install instead of the manual steps above
# (trusts the cert AND adds a Home Screen icon in a single tap)
make ipad-profile
```

`make restart` vs. `make update`: if you only changed a value in `.env`
(like adding `OPENAI_API_KEY`), `make restart` is enough and is faster. If
you pulled new code (a new feature, a bug fix), you need `make update` —
it rebuilds the Docker image; `make restart` alone will NOT pick up code
changes, only `.env` changes.

The stack is: **Caddy (TLS/443) → nginx (UI/80) → FastAPI (API/8000)**,
plus an optional local Postgres. Caddy generates a local CA for LAN HTTPS —
tablets need its root cert installed once.

For iPhones and iPads, `make ipad-profile` generates `bede-ipad.mobileconfig`,
which bundles the CA trust and a "Bede" Home Screen icon into one installable
profile — AirDrop it to the device (or host it and open the link in Safari),
then **Settings → Profile Downloaded → Install**. iOS still requires one
manual step no matter how the cert is delivered: **Settings → General →
About → Certificate Trust Settings** → enable full trust for "Bede LAN Root
CA". After that, tapping the Home Screen icon opens Bede directly over
HTTPS with no browser chrome.

## Required environment variables

All from `.env` (gitignored — never commit). See `.env.example` for the
full list, with comments: `SECRET_KEY`, `MASTER_SECRET`,
`PARENT_PASSWORD`, `CHILD_PIN`, `DATABASE_URL`, `CORS_ORIGINS`,
`LICENSE_KEY` (see **Licensing** below), and at least one of
`ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `MISTRAL_API_KEY` /
`LOCAL_LLM_BASE_URL` (see **Choosing an AI provider** above and
`docs/PROVIDER_ADAPTERS.md`) — `core/config.py` rejects startup in
production if none of the four is set. Optional:
`OPENAI_API_KEY` serves only the text model on an installed Bede: since the
owner ruling of 2026-11-30 an installed Bede is local-only for its voice and
for transcription, so the key never voices Bede and never transcribes a child
(see `docs/VOICE_SETUP.md`).
`RESEND_API_KEY`
for the post-session diagnostic email, `PARENT_EMAIL` for an urgent alert
when Bede detects a child in distress or danger (reuses `RESEND_API_KEY`),
`SANDBOX_PIN` to unlock a direct-answer "Ask Bede" chat for you to
test/explore Bede's behavior (see the Pod Dashboard's **Sandbox** button —
requires being logged in as parent plus this PIN; nothing said there is
ever saved), `WEBAUTHN_RP_ID`/TOTP settings for parent MFA.

`core/config.py` also rejects production startup outright if `SECRET_KEY`/
`MASTER_SECRET` is under 32 characters, `PARENT_PASSWORD` is under 8, any
PIN (`CHILD_PIN`/`DEMO_PIN`/`SANDBOX_PIN`) isn't a strong pattern, or
`DISABLE_API_DOCS` isn't `true` — the setup wizard and `setup.sh` already
generate/collect values that satisfy all of these, so this only bites a
`.env` edited by hand afterward (e.g. during incident-response
containment, `docs/INCIDENT_RESPONSE.md`) with a weak replacement value.

## Security posture settings

Five optional settings control how strict this deployment is. All have safe
defaults, none is required to boot, and **the API logs each one's state at
startup** — so if you'd rather not read this section, start the stack and
read the log. `GET /admin/status` reports the same facts.

| Setting | Default | What it does |
|---|---|---|
| `ELEVATION_ENFORCED` | `true` | Require a password step-up for management-plane actions — audit log, AI provider, MFA/recovery changes, permanent student deletion. |
| `ELEVATION_TTL_MINUTES` | `10` | How long a step-up lasts, absolute from the moment of elevation. |
| `LEGACY_TOKEN_GRACE` | `false` | Accept JWTs issued before identity domains existed. |
| `DEMO_SECRET_KEY` | unset | Independent signing key for the public demo's identity domain. |
| `LOCUTO_IPC_ENABLED` | `false` | Run the local-IPC listener that lets a paired `agnusdei-ai/locuto` installation on the same machine talk to Bede. Off by default, and also needs `COMPOSE_PROFILES=locuto`. See below. |

Two of these want your attention rather than being left alone:

**`ELEVATION_ENFORCED` defaults on**, so without doing anything a parent
opening the audit log, switching AI provider, changing a security key, or
deleting a student sees a one-time password prompt (plus a TOTP code, if
one is enrolled) before the action goes through — a tablet left open on the
kitchen table is logged in but not administrator. The prompt appears once
per `ELEVATION_TTL_MINUTES`, not on every management action. Set it to
`false` only if you drive the API directly rather than through the web UI,
or on an existing deployment you've upgraded and want to defer this for
now.

**`LEGACY_TOKEN_GRACE` is off by default** (since 2026-11-28). It exists only
so an upgrade from a release older than 2026-08-03 doesn't sign your family
out mid-lesson; if that is your upgrade, set it to `true` for the first day
and back to `false` the next. Once every pre-upgrade token has expired (8
hours at most) it accepts nothing a normal token wouldn't, and it keeps an
alternate signature-verification path alive for no reason.

`DEMO_SECRET_KEY` is only meaningful where the public demo role is reachable
— a family instance has no demo token to isolate, and `render.yaml` already
generates one for the hosted demo. `docker-compose.yml` passes all four of
`ELEVATION_ENFORCED`/`ELEVATION_TTL_MINUTES`/`LEGACY_TOKEN_GRACE`/
`DEMO_SECRET_KEY` through to the `api` service; note that it enumerates
environment variables explicitly, so a setting you add to `.env` without
also naming it there is silently ignored.

**`LOCUTO_IPC_ENABLED` defaults off, and the listener does not run.** You
should see no `locuto-ipc` container and no `./locuto-ipc` directory on an
ordinary `docker compose up`/`make start`. Nothing is missing: the connector
ships with no capabilities implemented, so running it did nothing except
occupy memory — see
[docs/LOCUTO_CONNECTOR_DECISIONS.md](LOCUTO_CONNECTOR_DECISIONS.md). An
earlier version of Bede did start it; if you are upgrading and still see that
container or directory, both are safe to ignore, and the directory is safe to
delete once the container is gone.

If you are pairing with a Locuto installation on the same machine, turn on
both — the profile decides whether the container exists, the flag is the
listener's own switch:

```
COMPOSE_PROFILES=locuto        # comma-separate to combine, e.g. local-db,locuto
LOCUTO_IPC_ENABLED=true
```

then restart the stack.

## Campus location licensing (manual organizational pilot)

The institution-neutral campus offer is $3,500/month **per physical
school location**, unlimited *enrolled learner* seats at that location;
hardware and inference capacity are distinct. A signed
`campus_location` key carries its explicit unlimited-at-location
entitlement and an expiring term, not an arbitrarily high numeric
seat count. The receiving deployment MUST set `BEDE_LOCATION_ID`
to the exact identifier signed into the key. A mismatch is rejected
rather than provisioned at another location.

See [Campus Location Pricing](CAMPUS_LOCATION_PRICING.md) and
[Mac mini Bundles](MAC_MINI_BUNDLES.md) for operator commands,
separately invoiced hardware, service boundaries, and the required
capacity/security qualification. Stripe checkout for this SKU is not
yet integrated.

## Licensing

Once `PRODUCTION=true`, Bede requires a valid license. A license is a
compact, **offline-verifiable** certificate — verification happens entirely
against a public key embedded in `homeschool-api/core/licensing.py`. By
default there is no phone-home: with no license server configured, your
server never needs outbound network access to prove it's licensed, and it
never reports back to us. (The optional license-server check-in below is
the one exception, and only when you turn it on.)

**Getting one:** if you purchased Bede or started a trial, you were given a
license key. The setup wizards (terminal and browser) prompt for it at
install time. After that, you never edit a file again: renewals and
upgrades are pasted straight into the app — log in as the parent, open
Setup, and use the **License** card. The new key is verified and takes
effect immediately, no restart.

**When an expiry takes effect, and the warning before it.** Bede
re-evaluates your license once a day while it runs, so a key that lapses
stops working without needing a restart. Before that, you get notice in the
same **License** card: it shows how many days are left, and in the last few
days it opens itself instead of waiting to be clicked. How early the warning
starts depends on the length of your license — about a week's notice on a
short trial, up to a month on an annual one — so the warning means something
whichever you have. If a license does lapse, nothing is lost: pasting a new
key in that same card brings everything straight back.

**What happens without a valid license:** the instance still boots, but
into a gated "license required" mode (`core/license_state.py` +
`LicenseGateMiddleware`): tutoring and every other endpoint answer with a
clear message, while parent login and the License card keep working — so
an expired license is fixed by pasting the renewal into the UI, never by
SSH-ing into the server. The key applied in-app is stored in the database
and wins over the `.env` key.

**Optional: checking in with the license server (`LICENSE_SERVER_URL`).**
By default this variable is empty and everything above is the whole story:
Bede verifies licenses fully offline and makes no license-related network
connections of any kind. This is a supported, permanent configuration —
nothing requires the license server.

If the variable is set (e.g. `LICENSE_SERVER_URL=https://license-server.agnusdei.workers.dev`),
the instance additionally checks in with that license server
(`core/license_heartbeat.py`): shortly after boot it activates once,
revalidating daily thereafter with a little jitter, in the background —
it never blocks or fails a request, and a check-in that can't reach the
server is logged and retried. What the check-in changes:

- **Renewals apply themselves.** The server tracks your paid term, so a
  renewal extends the license without pasting a new key; the signed
  certificate's own expiry becomes a long-dated backstop rather than the
  operative date.
- **Revocation takes effect.** A refund or cancellation is reported back
  on a daily check-in, and the instance returns to the gated mode above
  — bounded by the grace window below, not by the certificate's printed
  expiry.
- **Outages are invisible for 30 days.** The last successful answer is
  cached locally, tamper-evidently (HMAC-sealed with the instance's
  `SECRET_KEY`), and honored for up to 30 days of failed check-ins. Past
  that window the instance returns to the gated mode with a
  "reconnect to revalidate" message; the first successful check-in
  restores everything.
- **Unknown keys change nothing.** A signature-valid license the server
  has no record of (e.g. one issued by hand before the server existed)
  keeps working exactly as it does today, governed by its signed expiry
  — the server only overrules licenses it actually knows.
- **Activation count.** Each installation that checks in binds a random,
  self-generated `install_id` (a first-boot UUID persisted next to the
  encryption salt — never derived from hardware). A license allows a
  small number of distinct installations (2 by default); the License
  card shows how many are in use. Rebuilding the container on the same
  data volume re-activates the same install — it doesn't consume a slot.

The License card (`GET /admin/license`) reports the server-tracked status
alongside the certificate fields, including `activations_used` and
`max_activations`. To revoke the check-in later, empty
`LICENSE_SERVER_URL` and restart: offline verification resumes unchanged.

**What it controls today:**
- The gate above — an unlicensed production instance can't tutor until a
  valid key is applied (in-app or in `.env`).
- The pod's seat cap — `POST /pod/configs` (`routers/pod.py`) rejects
  adding a student past the effective license's `seats` count.
- The parent dashboard's status strip and the License card show your tier,
  licensee, seats, and days remaining (`GET /admin/status`,
  `GET /admin/license`).

**Tiers:** `trial` (must carry an expiry — a fully-featured, time-limited
evaluation), `core` (a single household, up to `seats` students), `coop`
(a co-op/parish school license covering multiple households under one
`seats` count).

**Issuing a license (operator-only):** this is for whoever runs the Bede
business, not something a family does. One-time: generate the signing
keypair with `python homeschool-api/scripts/generate_license_keypair.py`
— keep the private key offline and out of every repo; paste the public key
into `core/licensing.py`. Per sale/trial: `python
homeschool-api/scripts/issue_license.py --tier core --licensee "The Smith
Family" --seats 10 --private-key /path/to/private.pem` prints the
`LICENSE_KEY=` line to send the customer. See both scripts' docstrings for
the full flag reference (trial expiry via `--days`, co-op seat counts,
etc.).

**The CI test license** (workflow housekeeping): `production-regression`
boots the real stack under `PRODUCTION=true`, so it still needs a genuine
license — but it now **mints its own short-lived trial license inside each
job** rather than storing a long-lived `CI_TEST_LICENSE_KEY` repository
secret. Each job generates a throwaway Ed25519 keypair, rewrites the
checked-out `core/licensing.py` to trust that public key for the duration of
the run, then signs a one-job `trial` license against the matching private
key. Nothing long-lived is committed, and nothing needs manual rotation when
the old workflow credential would have gone stale.

**The honest trade-off:** this no longer proves the shipped
`core/licensing.py` `PUBLIC_KEY_PEM` matches the operator's offline private
signing key. What it still proves is the full licensed production path —
wizard, `.env`, boot, gate-lift — against a real signed license in a real
stack. Keep that narrower scope in mind when using this workflow as evidence.

**That step blocks.** If the workflow-minted license fails to verify, fails
to reach the app, or otherwise leaves the gate up, the step fails, the job
fails, and `main` goes red. That is deliberate: an entitlement check that
cannot fail the build is not a check, and this step spent two revisions
proving it — `continue-on-error: true` with an `::error::` annotation, then
that annotation re-emitted at the end of the job, both of which left the job
green while the gate went unverified.

**The steps after it still run**, so a license-gate failure no longer costs
you unrelated coverage: the tablet-trust page and Postgres backup/restore
checks carry `if: success() || steps.license_check.conclusion == 'failure'`
and execute when the license step is the only failure.

**Threat model, honestly:** this is a trust-and-verify gate for legitimate
self-hosters, not DRM — anyone with the source (which every self-hosted
deployer has) could patch the check out. It exists to make honest use easy
and accidental/casual misuse visible, not to withstand a determined bypass.

**The public demo is exempt.** `Settings.is_demo_deployment` (true whenever
`DEMO_PIN` is set — see `core/config.py`) skips this check entirely: the
demo is a stateless, zero-seat instance meant to be frictionless for
prospective customers, not gated behind the same license it exists to sell.
See `docs/DEMO_HOSTING.md#licensing`. A family's real instance is never
exempt — it should never set `DEMO_PIN`.

**Never commit a real LICENSE_KEY, even a "test" one.** A valid license is
worth real money to whoever holds it — this repo has no revocation
mechanism, so a key exposed in a public commit, PR description, or issue
is usable forever by anyone who finds it, not just embarrassing. Treat it
with the same handling as any other credential in this repo (`.env`, a
platform's secret store) — never a plaintext file. `production-regression.yml`
now avoids a long-lived CI license entirely by minting a per-job throwaway
license inside the runner and patching the checked-out `PUBLIC_KEY_PEM`
before the build; nothing license-shaped needs to live in GitHub Actions
secrets for that workflow anymore.


## Backups with a recovery key (`backup-setup`)

A plain-language walk-through of these steps, and of setup, is in
`docs/user-guide/` (HTML and a printable PDF); each wizard page links to its
own section of it.

`backup-setup.command` (macOS, double-click) or `./backup-setup.sh` (Linux),
or `make backup-setup`, opens four short pages in the browser. Local Postgres
only (`COMPOSE_PROFILES` includes `local-db`); with a managed database the
provider keeps the backups. Bede must be running. Windows has no launcher yet.

1. **Introduction.** Set up backups, or Set up later. Choosing later records
   "Backup setup incomplete", which the parent page's **Backups** card shows
   until a checked backup exists.
2. **Recovery key.** A random key (`bede-xxxxx-xxxxx-xxxxx-xxxxx-xxxxx`, 125
   bits) is shown once, to print or save. Bede never writes it anywhere and it
   has nothing to do with any login password. The adult then types two parts
   of it back from their copy (shown in lowercase; either case is accepted); the step is not complete until they match. Back,
   and Show the key again, keep the same key. If setup is interrupted before
   the key is confirmed, the next run says so and makes a new key; after it is
   confirmed, a resumed run asks the adult to type the key when the backup is
   made, and refuses any other key.
3. **Where to keep it.** Drives and folders on this computer: removable
   drives (looked for every few seconds while the page is open, so one plugged
   in then appears by itself, with a spoken announcement; capitalised drive
   names are shown in sentence case), mounted network shares, and folders the person's own cloud app
   already syncs (iCloud Drive, Google Drive). Bede writes into a
   `Bede backups` folder there and never signs in to, links or turns on any
   service; a cloud folder needs its own tick saying the person's app will
   upload it. Each choice is checked for being connected, writable and having
   room (with how much each has free), and a saved recovery key found beside
   the backups is pointed out. One place is marked **Suggested** for the
   situation: for a home, a removable drive, to keep in another room or house;
   for a school, its network drive, whose own IT should include the folder in
   its backups; a cloud folder only when nothing else is ready; never this
   computer. With nothing separate ready it says what size of USB drive to
   plug in.
   **This computer only** is offered and labelled limited: it is never counted
   as disaster recovery. With nothing separate ready, the adult can keep a copy
   here or set up later. `./backup-setup.sh --folder /path` offers another folder.
4. **Create and check.** Bede dumps the database through the read-only
   `bede_backup` user (inside one exported snapshot, with a row count of every
   table taken in the same snapshot) and writes two files, renamed into place
   only once complete:

   - `bede-backup-<time>.enc` (or its parts): the database, gzip-compressed,
     in `scripts/campus_backup.py`'s existing encrypted format (AES-256-GCM,
     key from the recovery key by scrypt);
   - `bede-backup-<time>.settings.enc`: `MASTER_SECRET` and `SECRET_KEY` in
     the same format, which a database restored onto a new computer needs.

   **How it backs up, and why.** Every backup is a full copy, compressed,
   encrypted, and cut into parts of at most 256 MB (`bede-backup-<time>.enc`
   when it fits in one, else `.part01.enc`, `.part02.enc` and so on), each part
   its own authenticated file. Not incremental backups: Bede's records are
   small rows of text, and a chain of partial backups makes every restore
   depend on every earlier link, so one lost link loses them all. Parts keep
   any one file small: a USB drive formatted FAT32 refuses files over 4 GB,
   cloud apps restart a big upload on any hiccup, and a failure costs only the
   part being written. A missing or cut-short part is named, never restored.

   Then it checks, and reports each check separately:

   | Check | What it proves |
   | --- | --- |
   | Written | both files read back from the destination in full |
   | Decrypted | both open with the recovery key and their tags verify |
   | Restored | the database loads into a separate temporary Postgres (its own directory, no network listener, deleted afterwards) and every table holds the rows the live database held at the moment of the backup |
   | Readable | the saved `MASTER_SECRET` opens the restored data key, so the learner records in it could be read |

   The live database is never changed. A backup that fails any check is renamed
   to end in `.check-failed` and is not counted. Not checked: restoring onto a
   different computer, that the saved key is complete beyond the two parts
   typed, and (for a cloud folder) whether the upload finished.

**Recovering.** With the key in `BEDE_BACKUP_PASSPHRASE` (type it as printed):

```bash
python3 scripts/campus_backup.py verify  "Bede backups/bede-backup-<time>.enc"
python3 scripts/campus_backup.py restore-settings "Bede backups/bede-backup-<time>.settings.enc" --ack-replace-settings   # new computer: puts the two settings into .env (the old .env is kept as .env.before-restore)
python3 scripts/campus_backup.py restore "Bede backups/bede-backup-<time>.enc" --ack-replace-local-db
make restart
```

These need Python 3 and PyCryptodome on the computer. Older campus backups
made with your own passphrase open exactly as before; only a key starting
with `BEDE` is read in its printed form.

**What it keeps and where.** Nothing in this flow keeps the recovery key.
`backups/.backup-setup.json` (owner-only) holds when the key was confirmed, a
salted scrypt digest of it (so a resumed run can tell the right key from any
other; a 125-bit random key cannot be recovered from it), the destination's
kind and name, and the last backup's time. The `backup_setup_status` table
holds the state for the parent page and no path, key or learner data. Anyone
who holds a backup and its recovery key can read everything in it, including
a learner deleted after that backup was made, until the backup itself is
destroyed. Encryption does not protect a running computer someone else
controls.

**Not built yet.** No schedule (run it again for a newer backup), no
rotation or pruning of old backups, no Windows launcher, no way to replace a
key once a backup was made with it.

**When something goes wrong.** Every problem says what happened, what to do,
and what else to try: reconnect the drive or choose another place, free some
space, start Bede, try again. A backup that fails its check offers **Try
again** and **Choose another place**. Only a serious problem shows the
contact address, bede@agnusdei.ai, with a one-line summary to paste
(`BEDE-B200`: the error, check level, destination kind, table and row
counts, number of files and size, the first 16 characters of the first
part's SHA-256, the time; never a key, path or learner data). Serious means
Bede's settings are missing `MASTER_SECRET` or `SECRET_KEY`, or the copy, the
temporary database, the restore or the settings check fails a second time.
