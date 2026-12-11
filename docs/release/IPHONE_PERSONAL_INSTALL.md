# Install the Bede engineering candidate on your iPhone

**Status: HOLD — not yet a working native release.** The bundled app still needs
native HTTPS API and passkey integration. Installing the shell does not complete
that work. See [the RC1 acceptance gates](IOS_IPADOS_RC1.md).

## Your free Apple Account installation route

GitHub supplies the source to your **Mac**. Xcode signs it for your Apple Account
and installs it onto your connected iPhone. Downloading an IPA from GitHub in
Safari does **not** install it. Free Personal Team signing expires after seven
days; rebuild and reinstall to renew it. A shareable Ad Hoc IPA or TestFlight
release requires paid Apple Developer Program membership and a separate release
process.

This is a client for an existing Bede server. It does not run the Bede server or
AI model on the phone. For current browser use, open your existing Bede HTTPS
server in Safari and choose **Share → Add to Home Screen**. That browser client
is separate from the frozen native candidate.

## Prepare the Mac and iPhone

1. Install a current Xcode compatible with your iPhone's iOS version. Open it
   once to finish installing its components. Under **Xcode → Settings →
   Accounts**, add your Apple Account. Credentials stay in Xcode.
2. Select that Xcode installation in **Settings → Locations → Command Line
   Tools**. The scripted install uses `devicectl`, available with Xcode 15+.
3. Install Node.js 22 or newer and Python 3 on the Mac.
4. Connect and unlock the iPhone, trust the Mac when prompted, and enable
   **Settings → Privacy & Security → Developer Mode** if required. Pair it in
   **Xcode → Window → Devices and Simulators**.
5. Obtain your Personal Team ID from Xcode and the connected phone's Identifier
   from Devices and Simulators. Keep these local; do not post them in GitHub
   issues, public CI logs, or chat. A development signing error must be resolved
   in Xcode; the script cannot bypass Apple's provisioning limits.

## Build and install a reviewed source revision

Use a Git checkout, not GitHub's **Download ZIP**, because the build verifies
its source commit and clean working tree. Obtain the full 40-character commit
from the reviewed GitHub change. In Terminal:

```bash
git clone https://github.com/agnusdei-ai/bede.git bede-iphone
cd bede-iphone
read -r -p 'Reviewed 40-character source commit: ' BEDE_RC1_SOURCE_SHA
export BEDE_RC1_SOURCE_SHA
git checkout --detach "$BEDE_RC1_SOURCE_SHA"
read -r -p 'Personal Team ID from Xcode: ' BEDE_APPLE_TEAM_ID
export BEDE_APPLE_TEAM_ID
read -r -p 'Connected iPhone Identifier from Xcode: ' BEDE_IOS_DEVICE_ID
export BEDE_IOS_DEVICE_ID
bash scripts/ios/build-rc1-personal.sh --install
```

Run these commands in Bash (`/bin/bash`) if your Terminal defaults to zsh.
Omit `--install` to build and verify the signed app without installing it.
The script requests automatic development provisioning and device registration
through the account already configured in Xcode. If iOS asks you to trust the
developer, follow its prompt under **Settings → General → VPN & Device
Management**. Do not disable device security protections.

Each attempt creates a private directory under `~/Library/Developer/Bede/`.
`BUILD-METADATA.txt` identifies the source commit, app path, and release HOLD;
`installation=installed-on-connected-device` is written only after Apple's
install command succeeds. It is not evidence that login or tutoring works.
Do not upload signed app bundles or provisioning profiles to the public repo.
`BEDE_RC1_OUTPUT_DIR` can select another output parent outside the checkout.

Capacitor synchronization may update generated tracked files. To rebuild the
same revision next week without discarding local work, create a fresh checkout
or a detached Git worktree at that revision and rerun the steps. The script
rejects dirty checkouts and never resets source changes automatically.

## What remains before a usable native release

- Select the real Bede HTTPS backend and implement the native API transport,
  streaming, and passkey path for that domain. Preserve TLS, MFA, authorization,
  and origin restrictions; do not replace the frozen UI with `server.url`.
- Independently review changes to the authentication trust boundary.
- Build and sign on the Mac, then record physical iPhone/iPad acceptance against
  the exact artifact as required by the RC1 document.
- Record the release decision. Only then publish an appropriate distribution
  artifact. Free Personal Team builds remain a local development route.

## Automated orchestration checks

```bash
python3 -m unittest discover -s scripts/ios/tests -v
bash -n scripts/ios/build-rc1-personal.sh
```

These tests simulate Apple commands to exercise build-only mode, verification
before install, installation failure, dirty source rejection, and private output
placement. They are not Xcode compilation or physical-device evidence.
