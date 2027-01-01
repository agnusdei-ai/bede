# Bede Mac and Windows source-pinned release candidates

This document describes the **engineering packaging** path. It does not
authorize launch, real learner data, commercial distribution, or Pilot GO.
The owner and participating school administrator approve Pilot GO separately.

## Before anyone with an older Bede opens a new one

**They make a backup with the older version first.** Every release note,
download page and support reply for 1.0 says so. A new Bede never updates an
older one: it stops, says nothing was changed, and leaves the older one running.
On a Mac or Windows the older Bede can no longer be opened or backed up from the
new one's window.

- **With that backup:** it restores on a computer that has no Bede yet.
- **On the same computer:** not self-service. The family writes to
  bede@agnusdei.ai. Nobody deletes or uninstalls anything first.

Family wording: docs/PROTECTING_YOUR_BEDE.md, "Newer versions".

## Native candidates on a single source commit

Run `.github/workflows/build-bede-operator.yml` on the exact reviewed source
SHA. It builds the source-free operator images and uploads an immutable
`IMAGE_DIGESTS` manifest. The two native packaging jobs depend on those
same source-SHA-pinned images:

| Platform | Engineering artifact | Runtime architecture | Candidate status |
| --- | --- | --- | --- |
| Apple Silicon macOS | `bede-mac-engineering-unnotarized-arm64-<sha>` containing `Bede-Engineering-Mac-arm64.dmg`, checksum and `NOT_FOR_DISTRIBUTION.txt` | Linux arm64 containers in macOS installer | Ad hoc signed, **not** notarized or approved for distribution |
| Windows x64 | `bede-windows-engineering-unsigned-amd64-<sha>` containing `Bede-Engineering-Windows-amd64.exe`, checksum, provenance, digest manifest and `NOT_FOR_DISTRIBUTION.txt` | Linux amd64 containers using a compatible Windows container engine | Inno Setup native GUI EXE, **unsigned** and not approved for distribution |

Both installers ship the source-free, fixed-SHA operator manifest and use
digest-verified images. No installation downloads a moving `main` branch or
executes a Git checkout. Both require the installed container runtime to be
ready, check host architecture, and require a verified HTTPS application
health result. The Windows EXE's own script takes the operator through
Campus or Homeschool setup, reusing the existing Bede browser wizard; it
does not sidestep passkey enrollment or learner consent.

**Windows Standard** uses digest-pinned registry pulls, not an offline
payload. **Mac Standard** uses the same pinned registry model. Native **offline** Mac/Windows deliverables, Windows ARM64, and Intel Mac
**distribution** are **NOT QUALIFIED** by this pipeline. An Intel Mac native
engineering DMG has a build path, but that is not evidence of signed and
notarized external distribution. The existing Linux Offline archives are
not substitutes for verified native offline installers.

## Additional native engineering candidates: Linux and Intel Mac

The common workflow now packages `bede-standard-linux-<arch>-<sha>` as native
**Standard** Linux installer packages for both `amd64` and `arm64`:
`Bede-Engineering-Linux-<arch>.deb` and
`Bede-Engineering-Linux-<arch>.rpm`. The OS package manager installs a
native Bede desktop application entry; launching it starts the existing
authenticated browser setup wizard using a user-private Campus or Homeschool
data directory. The package installs **no root service**, triggers no Docker
operations during package installation, and does not automatically install
unverified third-party prerequisites. Bede's actual service runtime remains
containerized; Linux-native inference without containers is **not qualified**.

The `package-mac-intel` job likewise packages an **Intel x86_64 native
SwiftUI DMG** from the source-SHA-pinned `amd64` operator. It is ad hoc
signed and **not notarized**. Its presence does not establish a verified
Intel physical-device installation or supported production release.

| Platform | Same-SHA engineering artifact | Distribution status |
| --- | --- | --- |
| Apple Silicon Mac | `bede-mac-engineering-unnotarized-arm64-<sha>` (DMG) | Existing protected Developer ID/notary path; physical-device verification pending |
| Intel Mac | `bede-mac-engineering-unnotarized-amd64-<sha>` (DMG) | Engineering only; manual Intel Developer ID/notarization path configured, actual signing and physical verification pending |
| Linux x86_64 | `bede-linux-native-standard-amd64-<sha>` (DEB + RPM) | Engineering only; package installation, security and recovery qualification pending |
| Linux AArch64 | `bede-linux-native-standard-arm64-<sha>` (DEB + RPM) | Engineering only; native ARM hardware verification pending |
| Windows x64 | `bede-windows-engineering-unsigned-amd64-<sha>` (EXE) | Protected Azure signing path; Windows hardware and passkey verification pending |

The native Linux packages and Intel DMG are **not** substitutes for signed
production deliverables. Offline Linux `.deb`/`.rpm`, offline native DMGs,
Windows offline EXEs and container-free native Mac/Linux app runtimes still
require distinct implementation and qualification.

## Each installer is used for real before anyone relies on it

The same run then uses what it built, with sample data, on GitHub's own
computers: it leaves an older Bede exactly as it was (Mac and Windows), opens
Bede, opens it again, backs up and restores.

| Computer | Job | What is not covered |
| --- | --- | --- |
| Ubuntu 24.04, DEB | `package-linux-native` | Fedora, Arch and ARM |
| Intel Mac, DMG | `mac-opens` | Pressing the app's buttons; an Apple silicon Mac |
| Windows Server 2025, EXE | `windows-opens` | Windows 10 and 11 themselves; Windows' own message and file boxes are answered by the check |

A pass there is not a check on a family's or school's own computer.

## Target and artifact accounting

There are **five target platforms/architectures and seven native package files**:
macOS ARM64 DMG, macOS Intel DMG, Windows x64 EXE, Linux AMD64 DEB and RPM,
and Linux ARM64 DEB and RPM. A successful workflow path is not evidence
of a downloadable or installed artifact. The two Linux Standard `.tar.gz`
and two Linux Offline `.tar.gz` **operator bundles** are additional, distinct
outputs. Their image payloads remain containerized.

Preserve the difference between an OS-native installer and a Docker-free
runtime. The latter is experimental, unqualified and excluded from stable
artifact claims. For each target, record final main SHA, workflow run ID,
binary checksum, signing/notarization result, matching runtime architecture,
real installation/launch evidence, clean install, cancellation, interruption,
supported upgrade behavior, and data preservation on uninstall. Unknown
cross-SHA in-place upgrade paths currently fail closed; never imply automatic,
non-destructive cross-version migration has been qualified.

## Trusted distribution is separate and manual

1. Finish the scope PRs, separate agent-led content/security reviews,
   exact-head CI, and merged `main` qualification. Before advertising the **full five-target
   matrix**, require device installation and launch evidence for Apple Silicon
   Mac, Intel Mac, Windows x64, Linux AMD64, and Linux ARM64 (including the
   declared DEB/RPM distributions). A physical test on only one machine does
   **not** qualify the other platforms.
2. Record an explicitly approved immutable source SHA. Run the common Bede
   operator workflow **on main** at that exact SHA; verify that every required
   native candidate and the relevant security/test jobs succeeded. Do not
   substitute a PR-branch or earlier SHA's artifacts.
3. For both Mac architectures, dispatch `macos-trusted-distribution.yml`
   from protected main with that source run ID/SHA and the selected
   `architecture` (arm64 or amd64). It works in this order, and stops at the
   first failure:
   - **Check:** the source commit must be in main's history, the build must
     be a successful run of the operator workflow and match the digest GitHub
     recorded, and every file in the app, its program included, must match a
     fresh rebuild from that commit.
   - **Scan:** the seven container images are fetched by digest and scanned
     with ClamAV. This finds known malware only.
   - **Owner approves signing** (`mac-trusted-distribution` environment).
     Only this step can read the Apple credentials. The app and the DMG are
     both signed, notarized and stapled. Output: `bede-trusted-mac-arm64-<sha>`.
   - **Owner approves publishing,** only when `publish` was chosen with a
     `version` the app itself reports. The installer goes to a GitHub release
     as `Bede-Installer-Mac.dmg`, at one address that always serves the
     newest version. A published version is never replaced. The address
     works only while the repository is public.

   Builds made before the program was compiled by its short name cannot pass
   the check. Neither can one made with a different Xcode: build again. When
   publishing a commit that is not main's newest, workflow files must not
   have changed since. None of this proves
   software free of malware. As of December 29, 2026 the signing steps have
   not yet completed a run: the Apple credentials were not set up.
4. For Windows, dispatch `windows-trusted-distribution.yml` from protected
   main with the **same** source run ID/SHA. Its protected
   `windows-trusted-distribution` environment requires configured
   Azure Artifact Signing identity, exact main-branch source-run verification,
   a matching unsigned artifact checksum, a valid Authenticode signature,
   the expected publisher and a final signed-file checksum. Output:
   `bede-trusted-windows-amd64-<sha>`.
5. For any platform being advertised, require verified final artifact
   integrity and appropriate signature/notarization or repository trust,
   plus actual OS installation/launch, data-preserving rollback and the
   applicable sample G1–G3 tests. The Linux DEB/RPM publishing trust and
   signed repository/package verification path is **not yet implemented**.
   The existing two Mac/Windows trusted distribution workflows do not sign
   the Linux outputs. Public distribution requires the owner's separate
   authorization; unqualified targets remain unreleased. A success in signing is *not* a Pilot GO.

The older `.github/workflows/build-windows-installer.yml` compiles a legacy
Windows EXE whose `Setup-Bede.ps1` clones the moving Git branch. It **must
not** be treated as a Bede release artifact. This dedicated source-free
workflow is the qualifying Windows candidate path.

## Evidence and acceptance

For each candidate record source SHA, GitHub run ID, artifact name and SHA-256,
OS/architecture, installer type, signing/notarization status, local health,
manual device test, sample G1/G2/G3, separate agent reviewer role plus
task/session/model identities when exposed, and dated owner release decision.
Agent review is not human certification. Keep `NOT RUN` where hardware or
operational checks were not performed.

No release page or public link is created automatically by either workflow.
There is not yet an immutable tag-driven `make update` install process.
A tag alone does not pin existing consumer installs; source-SHA delivery
must remain explicit until an approved update mechanism replaces `git pull`.
