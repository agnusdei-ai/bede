# Bede 1.0 release record

Proposed tag: `bede-operator-v1.0.0`. **Not pushed.** The owner confirms the candidate before any push,
and the release is not published until the tag-produced artifacts are verified (section 4).

This record lives on a later documentation commit; adding it does not change the release candidate.
It holds no credential, token or licence key.

Every result is one of: PASS (with its evidence), FAIL, or PENDING (not yet performed).

## 1. Installer and image release candidate (pinned by the owner, 2026-12-13)

| Item | Value |
|---|---|
| Release-candidate commit | `5238ef9b020e4a0055d7a1123086266bf3c9651a` (main, #1068) |
| Main CI on it | PASS except the site publication check: 36 of 38 checks succeeded, 1 skipped, 1 failed ("Workers Builds: bede", section 2) |
| Pre-tag build of it | PASS: run [49122360812](https://github.com/agnusdei-ai/bede/actions/runs/49122360812), manual dispatch, targets `mac-arm64 mac-amd64 windows-amd64 linux-amd64 linux-arm64 bundles checks`, every job succeeded |
| Public demo API | Render deploy `dep-dcfapinb9u1s73cg44m0` on `5238ef9b`, live 2026-12-13 14:34 UTC |

### Artifacts supplied for Mac acceptance (pre-tag, from run 49122360812)

| Artifact | ID | Bytes | Zip SHA-256 (from the upload log) |
|---|---|---|---|
| `bede-mac-engineering-unnotarized-arm64-5238ef9b020e4a0055d7a1123086266bf3c9651a` | 16679509476 | 1,294,374 | `399a5b0db65df73eb11be9cb5f600b0d724c594365a1aa078d2d7c248063d604` |
| `bede-mac-engineering-unnotarized-amd64-5238ef9b020e4a0055d7a1123086266bf3c9651a` | 16679604973 | 1,297,927 | `c011798e88cfbb6446e984731a108f16b86ff2cc3307ab51cd3dfc9b721695a3` |
| `bede-windows-engineering-unsigned-amd64-5238ef9b020e4a0055d7a1123086266bf3c9651a` | | 2,125,506 | `ce24f988dbe7351be62792778421cb29af190357991e5f9349ede2187ad84d42` |

Source identity of the artifacts accepted on the Mac (read on the Mac, `MAC_ACCEPTANCE_1.0.md` step 1):

| Field | Expected | Observed |
|---|---|---|
| Zip SHA-256 (arm64) | `399a5b0db65df73eb11be9cb5f600b0d724c594365a1aa078d2d7c248063d604` | PENDING |
| `Bede-Engineering-Mac-arm64.dmg` SHA-256 | as in the `.sha256` beside it (`shasum -c` OK) | PENDING |
| `RELEASE_PROVENANCE.json` `source_sha` | `5238ef9b020e4a0055d7a1123086266bf3c9651a` | PENDING |

### Container images

Tag `ghcr.io/agnusdei-ai/bede-<image>:sha-5238ef9b020e4a0055d7a1123086266bf3c9651a-<arch>`. Digests
were read back from the registry after the push (`docker buildx imagetools inspect`, in the build).

| Image | amd64 | arm64 |
|---|---|---|
| bede-api | `sha256:bb520becad97cb0ac1bff142c0b14f5c1441081223d81acd424222e9389b9ea5` | `sha256:02c7ffebe06fceb65c4dc898a809a52b795d9b18786fb5bdb178e789952a327e` |
| bede-ui | `sha256:f85917129a65bb54dbd35f0706dea5a558931b5c0507558b1efa20e6c17be253` | `sha256:7c9800f185f7f1366cbb6f33d7f9ea1cd0c8ba75ba28c46f53f54dfaab7ae44d` |
| bede-trust | `sha256:f21ca5cc857bc0435c0ce6f027ae8993a9d01f42b4a3a767c62f4beeecb72442` | `sha256:3304ec8630235f523a6a58d25fa38f079f2d88dcf86cf1c2d2053066d20862ec` |
| bede-voice | `sha256:267df461b4e02bee0cbccecfafc6ee28d9725e42a3fe9e1a8c280732cf6999fc` | `sha256:7d5b3cfbc8656c28bcff81f0a729493b53b6bc9c100ec81d004daee9201bd76c` |
| bede-wizard | `sha256:c550813aabb0bbd312c19e4299ce60c9afb48aa33f9c78d0934a0154b837e542` | `sha256:ea028b2d0fe3a4f2b9d658c63afa954929ba3972a18ac4a7d54e9f714d8f3577` |

Not verified by the release engineer: an anonymous pull of these images, and the DMG's own hash
(artifact and registry downloads were not reachable from that session). The Run 2 preflight on the Mac
is the first retrieval check.

### Hardware acceptance (owner)

| Run | Result |
|---|---|
| Run 1, Mac mini local-model measurement | PENDING |
| Run 2, physical Mac acceptance on the arm64 DMG above | PENDING |

## 2. Site publication (tracked separately from the installers)

The site and the demo pages are published by Cloudflare Workers Builds from main, behind the FAQ
publication gate (`scripts/faq-browser/publication-gate.mjs`). None of it is in the installers.

| Commit | Change | "Workers Builds: bede" |
|---|---|---|
| `11c7ae9b` | #1065 | FAIL, build `587689ce-bac5-443f-a170-a6f79a938c24` |
| `5238ef9b` | #1068 (the release candidate) | FAIL, build `c7c21bc1-2f03-4836-bbce-40ce5ad6e410`: "GitHub evidence lookup failed (HTTP 403)"; GitHub's unauthenticated rate limit |
| `d17fc6c4` | #1025 | FAIL, build `46cd0728-07ce-47fd-b3da-79380dbcc70e` (log not read; before the gate fix) |
| #1069's merge commit | gate waits out the rate limit; optional read-only `GITHUB_READ_TOKEN` build secret | PENDING |

## 3. Merged after the candidate, excluded from the tagged installers

These are on main but not in `5238ef9b020e4a0055d7a1123086266bf3c9651a`. They are **not** shipped in
the `bede-operator-v1.0.0` installers or images.

| Change | Commit | Files | Reaches people through |
|---|---|---|---|
| #1025 Static Locuto preview in the demo | merged at 15:15 UTC as `d17fc6c4` | `demo/` only | the public demo site, once a site build publishes |
| #1069 FAQ publication gate | PENDING | the gate script, its tests and CI notes | the site build only |
| #1027 Decision 56 (docs) | PENDING; not a release dependency | docs | the repository only |
| This record and the Mac handoff | PENDING | `docs/release/` | the repository only |

## 4. After the approved tag is pushed: release-artifact verification

The tag push builds the release artifacts from the same commit, separately from run 49122360812.

1. Every job of the tag build passes.
2. Record its zip checksums, `IMAGE_DIGESTS` and each `RELEASE_PROVENANCE.json` `source_sha`.
3. Compare with section 1, keeping two questions apart:
   - **Exact identity**: the same bytes (equal checksums and digests).
   - **Material equivalence**: different bytes from the same source, with the same payload and packaging.
     Claimed only with evidence: the same `source_sha`, the same source tree, and a stated reason for the
     difference (for example a build timestamp or image layer metadata), supported by a comparison of the
     contents that differ.
4. Where a difference has no stated, evidenced reason, it is treated as a material difference and the
   affected acceptance is repeated. No acceptance is waived on an unexplained difference.
5. Then publish the GitHub release "Bede 1.0" with the tag-produced artifacts.

| Tag build result | PENDING |
|---|---|
| Identity or equivalence finding | PENDING |
