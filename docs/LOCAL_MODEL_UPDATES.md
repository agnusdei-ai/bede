# Updating the local model without giving anything away

Owner rulings, 2026-12-06: privacy matters most; the owner's accounts are
never used on a family's computer; the local model is built, chosen and
maintained by the owner's private repository; updates take the most private
and least exposed path, on the pattern of a Red Hat Satellite update server.

This document is the design and what has been checked. The code is
`homeschool-api/services/model_release.py` (the rules),
`homeschool-api/scripts/model_update.py` (the family's updater) and
`homeschool-api/scripts/model_release/sign_release.py` (the owner's signing
tool), with `homeschool-api/tests/test_model_release.py`.

## The pattern, and where it departs from Satellite

| Satellite | Bede |
| --- | --- |
| One private server holds the content machines may install | The owner's release server holds signed model releases. It can be any plain HTTPS file host the owner controls; it runs no Bede code |
| Content views move through lifecycle stages (Library, Test, Production) | A release moves from candidate, to tested (the capability check, `scripts/local_model_check`, on the same files), to released. Only released folders are signed |
| Packages are GPG-signed and machines refuse unsigned ones | Every release carries two signatures, Ed25519 and ML-DSA-65 (post-quantum), made with keys kept offline on the owner's own computer. The updater requires both and refuses anything else |
| Disconnected Satellite: export content, carry it in, import | A release folder on a USB stick or disk (`--from-dir`). **No network at all. This is the most private path and the one to use by default** |
| Capsules cache content near the machines | Not built. A school or co-op could later host the same signed folders on its own network |
| Machines register with subscription-manager, hold an entitlement certificate, check in and report their packages | **Deliberately left out.** A family computer never registers, holds no account, certificate or licence key, and reports nothing back |

## What a family computer does

1. Reads a release folder: from a USB stick (`--from-dir`), or downloaded
   from the one release server (`--server`).
2. Checks both signatures first. Nothing unsigned decides what is downloaded.
3. Checks every file's size and SHA-256 against the signed manifest.
4. Refuses anything older than what is installed. Going back to an older
   release needs `--rollback`, chosen on this computer, from a folder.
5. When downloading, refuses an expired release (the manifest's `expires`,
   90 days by default), so an old release cannot be replayed.
6. Hands the checked files to the local Ollama (`POST /api/blobs`, where
   Ollama checks each digest again), then creates the model from those files
   with the release's own chat template and at least 32K of context
   (`POST /api/create`). Ollama fetches nothing.
7. Asks the new model for one token. Only if it answers does the record of
   the installed release change. The family then sets `LOCAL_LLM_MODEL` to
   the name printed and restarts Bede.

Run it as the `egress` service: the Bede api image, which already carries the
signature library, on the one network that can reach Ollama and the release
server.

```bash
docker compose run --rm --no-deps -v /Volumes/BEDE:/release:ro egress \
    python scripts/model_update.py --from-dir /release
```

Nothing runs on a schedule. A family updates when they choose to.

### What the release server can see

On the download path the server sees the computer's IP address, the time,
and requests for the release's public files. The updater sends nothing else:
a fixed User-Agent (`bede-model-update/1`), no account, licence key,
installation ID, cookie or query string, and it follows no redirect to
another host (`test_downloading_sends_nothing_that_identifies_this_computer`,
`test_a_redirect_to_another_host_is_refused`). Anyone who wants the server
to see nothing at all uses the USB path.

## What the owner does

```bash
python scripts/model_release/sign_release.py --new-key ~/bede-release-key.pem   # once
python scripts/model_release/sign_release.py --key ~/bede-release-key.pem \
    --folder ./release-3 --name bede-tutor-small --version 3 \
    --ollama-model bede/tutor-small:3 --template ./template.txt
```

`--new-key` writes one private file holding both keys and prints two public
keys. Both public blocks go into `RELEASE_PUBLIC_KEY_PEM`, in the order
printed; with only one of them every release is refused. Back up the private
file offline: it is the only copy.

The folder holds the model's `.gguf` file or files and its licence and
notice files, which travel with it. The signing tool refuses to sign a
release the updater would refuse. The chat template must be the one the
capability check passed with, since tool calls depend on it.

## Ollama must have no internet access of its own

The single network rule (the updater, to one host, only while it runs) only
holds if Ollama itself reaches nothing. Today's installers do not meet this
yet, and that work is still to do:

- The Mac and Windows installers install Ollama's desktop app
  (`packaging/unix/install.sh` opens `Ollama.app`; `Setup-Bede.ps1` runs
  `OllamaSetup.exe`). Ollama's own source shows the desktop app checks
  `ollama.com/api/update` about hourly, signed with the computer's own key
  ([ollama/ollama#17155](https://github.com/ollama/ollama/issues/17155)).
  The plain server (`ollama serve`, as on Linux) has no updater.
- Neither installer sets `OLLAMA_NO_CLOUD=1`, which turns off Ollama's cloud
  models and web search. It does not turn off the desktop updater.
- `ollama serve` makes an `id_ed25519` key pair on first start even with
  cloud features off (seen in the check below). It is only sent when Ollama
  talks to ollama.com, so with no internet access it never leaves.
- Ollama's local API has no password. It stays reachable only from this
  computer, and on Linux only from Bede's Docker network, never from the
  whole home network.
- The Mac's built-in firewall blocks only incoming connections. Blocking
  outgoing ones needs the packet filter or an outgoing-firewall app. Which
  one works on a family Mac has not been tested yet.

## Checked

- **The rules**, 23 tests, each guard broken on purpose and caught (12
  breaks: the signature, the 32K floor, unsafe file names, allowed settings,
  expiry and its wiring, no going back and its wiring, the file SHA-256, no
  redirects, HTTPS only, and the one-token answer before the record changes).
- **Real Ollama with no network**, 2026-12-06: Ollama 0.40.21 for Linux,
  started with `OLLAMA_NO_CLOUD=1` inside a network namespace with no route
  off the computer. A tiny test model was signed and installed by
  `model_update.py`. Ollama refused a blob with the wrong digest (400) and
  accepted the right one. The created model kept `num_ctx 32768` and the
  template, answered, and a second install of the same version was refused.

- **Two signatures** (owner ruling, 2026-12-20: hybrid before the first key
  exists, so there is nothing to migrate). Tests refuse a release where
  either signature is missing, cut short or from another key, and a public
  key that is half-pasted or out of order.

## Not yet done or decided

- **The owner's release key.** `RELEASE_PUBLIC_KEY_PEM` is empty, so every
  release is refused until the owner makes the key and pastes in the public
  half.
- **The release server** and the first real release (the model, converted
  from its maker's published weights on the owner's machine, with its
  licence).
- **Installers:** install the plain Ollama server rather than the desktop
  app on Mac and Windows, set `OLLAMA_NO_CLOUD=1`, and block Ollama's
  outgoing traffic.
- **Mac and Windows** runs of the updater; only Linux has been checked.
- **Whether to offer the download path at all**, or only USB.
- **If the signing key is ever lost or exposed:** a new Bede release carries
  a new public key. One key is simpler than a full update framework (TUF),
  and this design takes TUF's main protections (signed metadata, expiry,
  no going back) without its separate keys per role.
