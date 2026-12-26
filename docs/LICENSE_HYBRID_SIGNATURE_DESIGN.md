# Hybrid license signatures: design for review

Status: **DRAFT, 2026-12-20. No license change here is implemented.**

## Summary

- New licenses ("v2") carry two signatures, Ed25519 and ML-DSA-65. Both must verify.
- v2 alone closes nothing. While Bede accepts v1 (Ed25519-only) licenses, someone
  who can forge Ed25519 simply forges a v1. Retiring v1 is the real fix.
- Recommended retirement: ship a fixed list of the v1 licenses already issued,
  and refuse every other v1. Customers on the list do nothing.
- A v2 key is about 4,750 characters, up from about 310. The terminal installer
  and the admin API cannot take that today and must change first.

## Why, and how urgent

On 2 December 2026 the NSA advised moving to post-quantum cryptography at once
and listed EdDSA among algorithms to flag [1]. A respected cryptographer infers
that 256-bit curves, Ed25519 included, are weaker than believed [2]. That is an
inference: no public break of Ed25519 was found as of 20 December 2026.

What a forged license would give an attacker: Bede without paying, or more
seats. It exposes **no student data** and opens no login. `core/licensing.py`
already says licensing is not DRM, since a self-hoster can patch the check out.
This is revenue protection, not an emergency, and need not hold up 1.0.

The model-release signature (`services/model_release.py`) matters more: forging
it would let an attacker put a model on a family's computer. The owner ruled on
2026-12-20 that it is hybrid from the first key, and that is now in the code.

## Format

Still two parts, so existing code that only reads the payload keeps working:

    base64url(payload) + "." + base64url(signature)

| | v1 (today) | v2 |
|---|---|---|
| Payload | current fields | current fields plus `"v": 2` and `"kid"` |
| Signed bytes | payload | `"bede-license-v2\0"` + payload |
| Signature | Ed25519, 64 bytes | Ed25519 (64) then ML-DSA-65 (3,309), 3,373 bytes |

Verifier rules:

1. Signature length selects the version: 64 is v1, 3,373 is v2, anything else is refused.
2. v2: both signatures must verify, `v` must be 2, and `kid` must name an embedded key pair.
3. v1: the payload must not contain `v`, and the license must pass the retirement rule below.
4. Every failure is refused. There is no "one of two is enough" mode.

The v2 Ed25519 key must be **new**, never the v1 key. BSI asks for dedicated
keys in hybrid signatures [3], and the separate key and prefix stop a v2
signature being cut down into a valid v1.

### Why ML-DSA-65

Measured in the current API image (`cryptography` 51.0.1):

| | Signature with Ed25519 | License length | Verify time |
|---|---|---|---|
| ML-DSA-44 | 2,484 bytes | 3,543 chars | 0.09 ms |
| **ML-DSA-65** | 3,373 bytes | about 4,750 chars | 0.08 ms |
| ML-DSA-87 | 4,691 bytes | 6,486 chars | 0.11 ms |

BSI recommends 65 and 87, not 44 [3]. ETSI lists Ed25519 with ML-DSA-65 for
general use [4]. Every size is too long for a terminal paste, so 44 saves
nothing useful. 87 is reasonable if the longest margin is preferred.

This is two plain signatures, not RFC 10073 composite ML-DSA [5]. That RFC
targets X.509 certificates, which Bede licenses are not.

### Prototype result

A throwaway prototype of these rules accepted genuine v1 and v2 licenses. It
refused a v2 stripped to its Ed25519 half, a v2 payload signed with the v1 key,
a v2 with either half signed by the wrong key, and an edited seat count. It
**accepted** a v1 signed with the v1 key and an inflated seat count, as expected.

## Retiring v1: the main decision

A cutoff based on the license's own `issued` date does not work, because a
forger writes that date. The options:

| Option | Forgery closed | Customer effort | Risk |
|---|---|---|---|
| **A. List of issued v1 licenses (recommended)** | When the release is installed | None | A license missing from the list stops working |
| B. Refuse all v1 after a date | On that date | Everyone installs a new key | Missed emails become lockouts |
| C. Let v1 expire | Up to 5 years | None | Open the whole time |

How A works: stop issuing v1, export every v1 license ever issued, and ship the
SHA-256 of each full license string. A v1 is accepted only if its signature
verifies **and** its hash is listed. Hashes of signed strings reveal no
customer names or emails.

The list must include licenses issued by hand with `scripts/issue_license.py`,
which the license server has no record of. If those cannot all be accounted
for, choose B. Trials need no special care: they expire after 30 days.

The online heartbeat does not cover this gap. It is off by default, and the
server answers "unknown" for a license it never issued, which Bede accepts.

## What has to change

| Where | Today | Change |
|---|---|---|
| `setup.sh:418` | `read` from the terminal | Accept a license **file** path. On macOS a pasted line of 1,000 characters worked; 1,100 hung. |
| `routers/admin.py:89` | Refuses keys over 4,096 characters | Raise to 16,384 |
| `routes/runtime.ts` | Refuses bodies over 10,000 characters | Fits v2; correct the "~350 chars" comment |
| License email | Key shown in the body | Attach it as a `.bede-license` file too; ignore whitespace inside a pasted key |
| Parent license screen | Paste only | Add "choose license file" |
| `core/licensing.py` | One key | Keys by `kid`, v2 rules, v1 list |
| `license/sign.ts` | Ed25519 | Both signatures |
| `wrangler.jsonc` | No flags | Add `webcrypto_modern_algorithms` [6] |
| `scripts/issue_license.py`, `generate_license_keypair.py` | Ed25519 | Both keys |
| `production-regression.yml` | Rewrites `PUBLIC_KEY_PEM` in three jobs | Mint v2 test licenses |
| `requirements.in` | `cryptography` arrives indirectly | Done with the model-release change (`cryptography>=50.0.1`) |

`setup_wizard/wizard.py` and `license/encode.ts` only split and read the
payload, so the format does not break them. The wizard's one-line text field
should still be tried with a full v2 key.

## Order of release

Older Bede versions refuse v2 outright, so accepting must ship before issuing.

1. **Accept.** Release a Bede that verifies v1 and v2, with the entry-point
   changes. The server still issues v1.
2. **Issue.** Once the download page serves that release, switch the server to
   v2. Reissue only on request. An existing customer on an older version must
   update before using a v2 key.
3. **Retire.** Export the v1 list and ship it. v1 forgery closes here.

Rolling back step 2 means returning the server to v1. After step 3 that no
longer works, so step 3 waits until v2 sales and trials are shown working.

## Keys

- Two new private keys: Ed25519 and ML-DSA-65. Both must be Worker secrets,
  because the server signs automatically. A stolen server secret forges v2
  licenses whatever the algorithm. Hybrid signing does not help with that.
- Replacing a key means adding a new `kid` to a Bede release, then switching
  the server to it.
- Keep an offline backup of both. The model-release keys stay separate and never
  go on the server.

## Tests before release

- One test vector, signed in the Worker and verified in Python, and the reverse.
- Every refusal in "Prototype result", plus an unlisted v1, an unknown `kid`, a
  truncated signature, and a key containing line breaks.
- Full journeys with a real v2 key: email to file to installer, the wizard, and
  the parent screen.
- A listed v1 customer upgrades and notices nothing.

## Not yet verified

- ML-DSA signing inside the Cloudflare Worker, and loading its private key from
  a secret. Cloudflare documents support behind the flag and says the API may
  change [6]. **Try this first**: if it fails, the signing half needs another home.
- ML-DSA in the mobile build (`requirements-mobile.in` lists `pycryptodome`, and
  the version it resolves to was not checked).
- How many v1 licenses exist, and whether the hand-issued ones are recorded.

## Decisions needed

1. Retire v1 by list (A) or by date (B)?
2. Is there a complete record of hand-issued licenses?
3. Ship after 1.0, or as part of it? Recommended: after.

## Sources

1. NSA, *Immediate Actions to Push Toward Post-Quantum*, December 2026:
   <https://media.defense.gov/2026/Dec/01/2004039413/-1/-1/0/CSA_Immediate_Actions_Push_Toward_PQC.PDF>
2. F. Valsorda, *What to Make of the NSA Advisory*: <https://words.filippo.io/nsa-advisory/>
3. BSI TR-02102-1, version 2026-01, section 5.3.4:
   <https://www.bsi.bund.de/SharedDocs/Downloads/EN/BSI/Publications/TechGuidelines/TG02102/BSI-TR-02102-1.pdf>
4. ETSI TS 119 312 V2.1.1, section 6.4:
   <https://www.etsi.org/deliver/etsi_ts/119300_119399/119312/02.01.01_60/ts_119312v020101p.pdf>
5. RFC 10073, Composite ML-DSA: <https://www.rfc-editor.org/rfc/rfc10073.html>
6. Cloudflare Workers changelog, 28 September 2026:
   <https://developers.cloudflare.com/changelog/post/2026-09-28-webcrypto-modern-algorithms>
