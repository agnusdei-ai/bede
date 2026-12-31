# Windows installer (Bede Setup.exe)

A native Windows installer for families who'd rather double-click an `.exe`
than clone a repo and run a setup script by hand. Source lives in
`packaging/windows/`; built by `.github/workflows/build-windows-installer.yml`
on a `windows-latest` GitHub Actions runner (Inno Setup's compiler,
`ISCC.exe`, is Windows-native). See [docs/UNIX_INSTALLER.md](UNIX_INSTALLER.md)
for the Linux/macOS counterpart, `install.sh` — same job, same overall
shape (chain-install Docker, optionally set up local AI, hand off to the
existing browser wizard), adapted to each platform's own tools.

Built with **Inno Setup**, not an MSI — chosen specifically for its default
wizard UI (License → Destination → Start Menu Folder → Additional Tasks →
Install progress, the familiar shape most commercial Windows installers
use) and because Bede's actual audience (a family, not an IT department)
has no use for MSI's enterprise-oriented features (GPO deployment,
SCCM/Intune management) that would have been the main reason to pick MSI
over a plain installer `.exe` in the first place.

## What it actually does

The installer itself is intentionally small. It installs exactly two
things, for the CURRENT USER only (no admin rights needed for the
installer itself — `PrivilegesRequired=lowest` in `BedeSetup.iss`):

**No batch files and no commands.** `BedeControl.ps1` is the one window a
family sees: set up, open Bede, and **Help me sign in**. It runs every
container step hidden, asks in dialogs (English or Spanish) and writes errors
to `%LOCALAPPDATA%\Bede\logs\bede-window.log`. Start menu shortcuts open it
with no console. `BedeRelease.iss` installs the same window.

1. `Setup-Bede.ps1` → `%LOCALAPPDATA%\Bede\Setup-Bede.ps1` (default install
   location — changeable on the wizard's Destination page like any Inno
   Setup install, though there's rarely a reason to)
2. A **Bede Setup** shortcut in the Start Menu (and, if the optional
   "Create a desktop shortcut" task is checked, one on the Desktop too)

Everything else — downloading Bede, optionally setting up a local AI model, and running the setup wizard —
happens inside `Setup-Bede.ps1` when the parent runs that shortcut:

1. **The app.** `git clone`s (or `git pull`s, on a re-run) `agnusdei-ai/bede`
   into `%LOCALAPPDATA%\Bede\app`. Requires Git for Windows — if it's
   missing, the script says so and opens the download page rather than
   silently chain-installing a second prerequisite.
2. **The one question this installer asks.** "Run AI on this computer, or
   use a cloud account you already have?" — see "Local AI (Ollama)" below.
   Everything past this single choice is automatic; no further prompts.
3. **The wizard.** `BedeControl.ps1` runs the same browser-based setup form
   macOS and Linux use (`setup-gui.command`/`setup-gui.sh`, see
   `docs/PRODUCTION_SETUP.md`), starts Bede's engine and Bede, and opens the first sign-in page.
   If step 2 chose local AI, the wizard shows it already selected.

## Parental Notice and Consent

The first screen of the browser wizard this installer hands off to is the
Parental Notice and Consent. Declining ("I Do Not Consent") ends setup: the
wizard exits non-zero, no `.env` is written and Bede is not started (`BedeControl.ps1`
stops on the wizard's exit status). Bede's engine and, if chosen, Ollama are
put in place before the wizard runs, because the wizard itself runs on the engine;
they hold no child information. The wording is a draft for counsel. See
`docs/PRODUCTION_SETUP.md`.

## Local AI (Ollama)

The one thing this installer decides FOR the family, once they've said
"run AI on this computer": which model. `Setup-Bede.ps1`'s
`Get-RecommendedOllamaModel` checks GPU VRAM via `nvidia-smi` (falling back
to system RAM as a rough proxy when there's no usable NVIDIA GPU) and picks
from `$OllamaModelTiers` accordingly:

**Default lineup** (docs/DECISIONS.md entry 63: one model for each hardware
size, no model families):

| VRAM (or RAM, no GPU) | Model | Developer, licence | Approximate download |
|---|---|---|---|
| ≥20GB VRAM | `gpt-oss:20b` | OpenAI, Apache-2.0 plus its gpt-oss usage policy | ~14GB |
| ≥10GB VRAM | `ministral-3:14b` | Mistral AI, Apache-2.0 | ~9.1GB |
| ≥5GB VRAM | `granite3.3:8b` | IBM, Apache-2.0 | ~4.9GB |
| GPU present but <5GB VRAM | `ministral-3:3b` | Mistral AI, Apache-2.0 | ~3.0GB |
| No usable GPU, ≥16GB RAM | `ministral-3:3b` | Mistral AI, Apache-2.0 | ~3.0GB |
| No usable GPU, <16GB RAM | `granite3.3:2b` | IBM, Apache-2.0 | ~1.5GB |

Download sizes are Ollama's quantised builds as of this writing, not
pinned: Ollama's library can update a tag's actual weights over time, and
the installer pulls whatever the tag currently resolves to. The
`ministral-3` models need Ollama 0.13.1 or later. A fresh install gets the
current Ollama; on an older Ollama the download stops with Ollama's own
"needs a newer version" message, and the installer tells you to update
Ollama and run it again.

**Spanish.** Nobody has yet checked every model here through Bede's Spanish
tutoring prompts: `homeschool-api/scripts/spanish_local_model_probe.py` is the
check for that. `gpt-oss:20b` has only been sampled in the measurements in
`docs/release/RELEASE_RECORD_1.0.md`, where it did not pass Run 1.

**An existing installation keeps its model.** Running the installer again
(to update Bede, or after changing your mind) does not switch a family to the
new lineup. If `.env` already names a `LOCAL_LLM_MODEL` that Ollama still has,
the installer keeps it, pulls nothing and deletes nothing. Updating Bede
(`git pull`, `make update`) never touches the model either.

**How the choice reaches the wizard without asking twice:** `Set-LocalAI`
installs Ollama if needed (Ollama's own Windows installer happens to also
be Inno Setup-based — unrelated coincidence, `/VERYSILENT /SUPPRESSMSGBOXES`
are Inno's own silent-install switches, no admin prompt since Ollama
installs per-user too), pulls the chosen model, then writes
`%LOCALAPPDATA%\Bede\app\local-ai.json`:

```json
{"base_url": "http://host.docker.internal:11434/v1", "model": "granite3.3:8b"}
```

`host.docker.internal` is this computer as Bede's parts see it — Bede's actual FastAPI container (started later by the wizard's
`docker compose up`) reaches Ollama through that, not `localhost` (which
inside a container means the container itself). `scripts/setup_wizard/
wizard.py` checks for this file on every page render: if present, it shows
"Run AI on this computer (recommended)" as a pre-selected provider option
with no fields to fill in — `LOCAL_LLM_BASE_URL`/`LOCAL_LLM_MODEL` are read
straight from the marker, not typed by the family — and deletes the marker
once `.env` is written (whether they kept that choice or switched to a
cloud provider instead). This is entirely additive: on every OTHER launch
path (`setup.sh`, `setup-gui.command`/`.sh`, or this installer when the
family picks the cloud option), no marker file ever exists, so the wizard's
provider picker is byte-for-byte what it was before this feature.

**Cleanup.** The downloaded `OllamaSetup.exe` is deleted from `%TEMP%`
immediately after it installs, and `Setup-Bede.ps1`'s handoff step sweeps for it
plus the marker file again afterward as a belt-and-suspenders pass (in case
the browser tab was closed before the wizard could clean up after itself) —
a family should never find installer leftovers to clean up themselves.

## Bede's own engine (a new Bede doesn't use Docker Desktop)

Bede runs on Docker Engine, which comes inside the installer (about 115 MB)
and is run by WSL, a part of Windows. `BedeEngine.ps1` puts it in place the
first time and starts it; `packaging/windows/engine/` builds it from the
official Docker Engine image, pinned by digest, and the installer checks its
SHA-256 before using it.

- **What a parent sees.** Usually nothing. If WSL is off, Windows asks for
  approval once and may need a restart. Windows also asks once before home
  tablets are let through its firewall; saying No leaves Bede on this
  computer only, and Windows isn't asked again until setup is run again.
- **What it needs.** 64-bit Windows 10 version 2004 or later, or Windows 11,
  with virtualization on. Bede says so plainly when it is off.
- **What it can see.** One folder, `%LOCALAPPDATA%\Bede`. It has no other
  Windows drive, cannot start Windows programs, and takes commands from
  no network.
- **Where the records are.** On the engine's own disk,
  `%LOCALAPPDATA%\BedeEngine\disk`. **Never run `wsl --unregister bede-engine`
  or delete that folder**: that deletes the records. Uninstalling Bede leaves
  both alone.
- **Starting with Windows.** A hidden keeper starts when the parent signs in
  to Windows. It keeps the engine awake and carries two things over a local
  pipe: this computer's Ollama, which stays on its own address, and home
  devices, on the computer's one home address, ports 80 and 443. The
  firewall rule admits the local network only. Bede is not up until someone
  signs in to Windows. Once a minute the keeper checks that Docker and both
  doors still answer, and starts Docker again if it stopped. A brief network
  change doesn't close the pipe, so a lesson isn't cut off; a new home
  address is picked up in about a minute.
- **An earlier Bede stays on Docker Desktop.** Its records are inside Docker
  Desktop, so opening, backing up, restoring, signing in and setting up again
  all keep running there, and Bede opens Docker Desktop when it is closed. A
  finished setup without the file `.bede-engine` in its folder is such a Bede.
  Its files are never marked or moved, and the new engine is never started
  for it. **Do not uninstall Docker Desktop from such a computer**: that
  deletes the records. Moving them is not built. If its settings file is lost
  but its records are still in Docker Desktop, setup stops and says so.
- **Updating it.** Installing a newer Bede updates Bede, not the engine already
  on the computer. Replacing that is not built (docs/DECISIONS.md entry 75).
- **What it is made of** is in `engine-licenses.txt`, installed beside Bede.
- **When it does not start**, the reason is in
  `%LOCALAPPDATA%\BedeEngine\engine.log` (one older file is kept) and
  `tunnel.log`. If WSL itself stops answering, Bede gives up after a few
  minutes and says to restart the computer.

`build-windows-installer.yml` starts the real engine on a throwaway Windows
computer (`packaging/tests/windows_engine_boot.ps1`). It has not yet been run
on a family's own computer.

## Building it locally

Needs a Windows machine (or VM) with [Inno Setup](https://jrsoftware.org/isinfo.php)
installed:

```powershell
# First build the engine, on any computer with Docker:
#   bash packaging/windows/engine/build.sh packaging/windows/engine-build
& "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" packaging\windows\BedeSetup.iss
# → packaging\windows\Output\BedeSetup.exe
```

## Code signing — Azure Artifact Signing (Basic tier)

Chosen over a traditional CA certificate because Microsoft holds the
signing key in their own HSM — there's no PFX file or USB token that could
leak from a compromised build machine or a mishandled CI secret, which is
the actual highest-risk failure mode for code signing in practice. Note:
this service was renamed from "Azure Trusted Signing" to **"Azure Artifact
Signing"** in 2026 — same service, same pricing, new name; you may still
see the old name in some Microsoft docs and search results.

`build-windows-installer.yml` already has the signing step wired in
(`azure/login` + `azure/artifact-signing-action@v2`, both gated on the
config below being present) — it's a no-op, graceful fallback to an
unsigned `.exe` until the Azure-side setup is done. Signing only runs on
pushes to `main`, never on a pull request or a workflow_dispatch off a
feature branch — the federated credential below is deliberately scoped to
just `main`, so no PR's code can ever authenticate to sign anything.

**One-time setup (only a human with real identity/billing can do this —
not something that can be automated in a PR):**

1. **Confirm eligibility first, before anything else.** Start the identity
   validation step in the [Azure Portal](https://portal.azure.com) (search
   "Artifact Signing" → create an account) — Public Trust certs currently
   require organizations in the USA/Canada/EU/UK, or individual developers
   in the USA/Canada specifically. This step is free to attempt even if it
   ends up rejected, so verify it before relying on the rest of this plan.
2. **Azure subscription**: needs to be pay-as-you-go or an enterprise
   agreement — free/trial/sponsored-credit subscriptions are explicitly
   rejected by this service.
3. **Create the Artifact Signing Account** — **Basic** SKU ($9.99/month, up
   to 5,000 signatures — far more than this project's release cadence
   needs). This is what triggers identity validation from step 1 for real.
4. **Create a Certificate Profile** under that account, type **Public
   Trust** (not Private Trust — Private Trust doesn't get public SmartScreen
   trust, which defeats the purpose here).
5. **Create a Microsoft Entra app registration** (or a user-assigned
   managed identity) for GitHub Actions to authenticate as, with:
   - A **federated credential** trusting GitHub's OIDC issuer, scoped to
     `repo:agnusdei-ai/bede:ref:refs/heads/main` specifically — not the
     whole repo, not other branches. This is what makes the workflow's
     `github.ref == 'refs/heads/main'` gate actually enforceable at the
     Azure side too, not just in the YAML.
   - The **"Artifact Signing Certificate Profile Signer"** RBAC role,
     scoped to the certificate profile from step 4.
6. **Add to this repo's GitHub settings** (Settings → Secrets and
   variables → Actions):
   - Secrets: `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`
     (the app registration's IDs — not passwords; OIDC means no client
     secret ever needs to exist).
   - Variables: `TRUSTED_SIGNING_ENDPOINT` (the region-specific endpoint
     shown on the Artifact Signing Account, e.g.
     `https://eus.codesigning.azure.net/`), `TRUSTED_SIGNING_ACCOUNT`
     (the account name from step 3), `TRUSTED_SIGNING_CERT_PROFILE` (the
     profile name from step 4). These aren't secret, hence `vars` not
     `secrets` — easier to read back in logs when debugging.

Once all six secrets/vars exist, the very next push to `main` that touches
`packaging/windows/**` signs automatically — nothing else to change in this
repo. Until then, `build-windows-installer.yml` keeps producing (and this
doc keeps describing) an unsigned `.exe`, exactly as it does today.

## Screen size and display scaling

The installer is Inno Setup's own wizard with `WizardStyle=modern` and
`WizardResizable=yes`. Inno Setup is DPI aware and scales its controls with
Windows display scaling. At its default size (about 596 x 463 at 100%) it fits
at every scaling level Windows offers for a 1280 x 720 or larger screen: on a
1366 x 768 laptop at 125% there is about 1093 x 574 to work with. A 200% custom
scale on a 1366 x 768 screen leaves 683 x 384, which no installer window fits;
Windows does not offer that level for that screen. The browser setup wizard it
opens adapts to any window size (see docs/DEVELOPMENT.md, "One build for every
screen"). These settings are pinned by
`packaging/tests/test_installer_window_fits_the_screen.py`; the real windows
have not been opened on Windows from this repository's CI.

## Branding assets

`packaging/windows/assets/bede.ico` (the installer's own icon, shown in
Explorer/the taskbar/Add-or-Remove-Programs) and `bede-wizard-small.bmp`
(the small image shown top-right on every wizard page, `WizardStyle=modern`)
are both generated from `site/assets/favicon.png` — a placeholder, not
purpose-made installer artwork (the favicon is only 64×64, so the `.ico`'s
larger sizes are upscaled and will look soft). Regenerate from a proper
source image whenever one exists:

```python
from PIL import Image
src = Image.open("site/assets/favicon.png").convert("RGBA")
src.save("packaging/windows/assets/bede.ico", sizes=[(s, s) for s in (16, 32, 48, 64, 128, 256)])
small = src.resize((96, 96), Image.LANCZOS)
bg = Image.new("RGB", small.size, (255, 255, 255))
bg.paste(small, mask=small.split()[3])
bg.save("packaging/windows/assets/bede-wizard-small.bmp")
```

## Scope cuts in this first version (follow-ups, not blockers)

- **Private-repo cloning.** `Setup-Bede.ps1` clones `agnusdei-ai/bede` over
  plain HTTPS. If that repository is or becomes private, `git clone` will
  prompt for credentials (or fail non-interactively) — not currently handled
  with, say, an embedded token prompt.
- **Uninstalling** removes only the launcher script and shortcuts —
  deliberately NOT the downloaded `%LOCALAPPDATA%\Bede\app` folder, Bede's
  engine, Ollama, or any pulled model, so a family doesn't lose their
  running deployment or its data by uninstalling the installer.
- **`Setup-Bede.ps1` itself is not executed by CI.** `build-windows-installer.yml`
  builds and verifies the installer `.exe` itself, but nothing in this
  repo's CI actually runs the PowerShell script end to end on a real Windows
  machine — the Ollama install, hardware detection, and the
  wizard handoff are reviewed carefully but not exercised by an automated
  test. The one exception is the script's `local-model-tiers` region (the
  model table, hardware tiers and keep-the-existing-model logic), which
  `homeschool-api/tests/test_local_model_default.py` runs under `pwsh` on
  Linux. If you're the first to run this for real, please report back
  anything that doesn't match this doc.
- **Ollama model tag names.** `granite3.3:8b` etc. are current Ollama library
  tags as of this writing — if Ollama's library renames or retires a tag,
  `ollama pull` will just fail with their own error message (surfaced
  as-is by `Set-LocalAI`'s exit-code check) rather than silently doing
  nothing; update `$OllamaModelTiers` (and `install.sh`'s
  `ollama_model_for_tier`, plus the tables above) if that happens.
  `homeschool-api/tests/test_local_model_default.py` fails until they agree.
- **Branding assets are placeholders** — see "Branding assets" above.

## Relationship to the existing installers

On Windows this installer is the only graphical entry point: there is no
batch file to double-click. macOS and Linux keep `setup-gui.command`/`.sh`.
