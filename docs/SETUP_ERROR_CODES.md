# Setup error codes

When Bede's setup pauses, it shows the family one plain sentence and a code,
and a one-line summary marked "For a Bede engineer". This table is what each
code means and what to check. It is kept identical to
`homeschool-api/core/private_inference.py`'s `CODES` by
`homeschool-api/tests/test_private_inference.py`; a code is never reused for
another cause.

Setup pauses because Bede's family and school releases require a qualified
private AI configuration and never fall back to an online provider (owner
ruling 2026-12-06; `docs/PRODUCTION_SETUP.md`, "Bede's AI").

| Code | Reason | What the family sees | What a Bede engineer checks |
|---|---|---|---|
| BEDE-S101 | `not_yet_tested` | No configuration has been qualified yet for this kind of install. | qualified-configurations.json has no entry for this profile; expected until the first qualification. |
| BEDE-S102 | `not_yet_tested` | No configuration has been qualified yet for this kind of computer. | No entry for this platform and processor; compare the summary's computer line with the list. |
| BEDE-S103 | `not_yet_tested` | No AI software was found running on this computer. | Nothing answered at 127.0.0.1:11434; is Ollama installed and running, or blocked by a firewall? |
| BEDE-S104 | `unsupported_runtime` | The AI software on this computer is not one Bede has qualified. | A runtime other than the qualified one answered; see the summary's AI software line. |
| BEDE-S105 | `unsupported_runtime` | The AI software on this computer is a version Bede has not qualified. | Runtime version differs from the entry's runtime_versions; update or pin the runtime. |
| BEDE-S106 | `not_yet_tested` | The qualified AI model is not installed on this computer. | The entry's model name is absent from the runtime's model list; install it from the signed release. |
| BEDE-S107 | `not_yet_tested` | A different build of the qualified AI model is installed. | Model name present but digest differs from model_digest; reinstall from the signed release. |
| BEDE-S108 | `insufficient_memory_for_model` | This computer has less memory than the qualified AI model needs. | Installed memory is below the entry's min_memory_gb. |
| BEDE-S109 | `insufficient_memory_for_model` | Setup could not read how much memory this computer has. | HOST_MEMORY_GB was empty; check the launcher's detect-ai script on this platform. |
| BEDE-S110 | `cloud_provider_not_permitted` | Bede's setup does not send lessons to an online AI provider. | A cloud provider or key was submitted; family and school releases refuse it by design. |
| BEDE-S201 | `lan_server_not_qualified` | That address is not on your home or school network. | The server address resolved to a public address; only private addresses are asked. |
| BEDE-S202 | `lan_server_not_qualified` | No Bede server answered at that address. | Nothing answered on port 11434 at the resolved private address, or the name did not resolve. |
| BEDE-S203 | `lan_server_not_qualified` | The Bede server answered, but it does not run a qualified configuration. | Runtime version or model digest differs from every lan_server entry. |
| BEDE-S204 | `lan_server_not_qualified` | No Bede server configuration has been qualified yet. | qualified-configurations.json has no lan_server entry for this profile. |

## The summary line

The paused page, `setup.sh` and the paused record show one line such as:

```
BEDE-S106 | profile=home | computer=macos/arm64/24GB | ai=ollama 0.40.21 | models=1 (ministral-3:3b) | qualified_entries=2 | 2026-12-06T18:00:00Z
```

It holds the code, the profile (home or school), the computer's system,
processor and memory, the AI software and version, how many models it lists
(and up to three names), how many qualified configurations this copy of Bede
knows, and the time. It never holds a name, an address, a network name, a
password, a key or anything typed into setup, so a family can paste it into
an email safely.

## Where else a pause is recorded

`.bede-setup-paused.json` in the Bede folder keeps when setup first paused,
when it last checked, how many times, the reason, the code and the summary.
It is deleted when setup completes or the family chooses Remove Bede setup.
