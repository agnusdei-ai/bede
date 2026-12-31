# Vendor Data Flow

Which third parties Bede's code can send data to, what specifically goes
to each one, and whether it's required or opt-in. Companion to
`docs/sbom/` (the dependency bill of materials — this document is about
runtime data flow to external services, not library dependencies) and
`docs/SECURITY.md` (AIUC-1 vendor-due-diligence). Like the other docs in
this family, this is a factual description of what the code does, **not a
vendor risk assessment or a substitute for reviewing each vendor's own
terms, DPA, and subprocessor list yourself** before you decide whether
they're acceptable for your family or your deployment.

## AI provider — exactly one of these is required, never a specific one

Bede talks to a provider ADAPTER, not a hardcoded vendor (`services/adapters/`
— see `docs/PROVIDER_ADAPTERS.md`). A deployment picks one of Anthropic,
OpenAI, Mistral, or a self-hosted local model via `BEDE_ADAPTER_ORDER`;
`core/config.py` refuses to start in production unless at least one is
configured, but never requires a specific one. **What's sent is identical
regardless of which adapter is active** — only the destination changes:

**What's sent:** every tutoring turn's full context — the system prompt
(the digest-pinned constitution, Bede's persona/rules, the current
subject's guidance, the processing-style note, any parent-supplied
`lesson_focus`/`faith_emphasis`/`current_unit`), the conversation history
for the current subject, and the child's current message. If the child
used the handwriting canvas, that turn also includes the drawing as a
base64-encoded image (only reaches the model intact with a vision-capable
provider — see `docs/PROVIDER_ADAPTERS.md`'s note on this). If a parent
uses the Practice Coach (`docs/PRACTICE_COACH.md`), the photographed pages
of a graded worksheet are sent the same way, as base64 images, for one
reading call: to the local model when one is configured, and otherwise to the
household's cloud provider **only after the parent confirms it for that upload**,
pinned to that one provider with no failover. Cloud reading is on by default
(owner ruling 2026-11-04; `PRACTICE_CLOUD_READING_ENABLED=false` keeps it
local-only). The pages are re-encoded first, so no EXIF or file metadata goes,
and nothing else rides with them: no learner id, roster detail or typed name.
The pages are never stored by Bede; the provider keeps API data under its own
terms (see "What each vendor's own terms say" below). End-of-session
summaries (`generate_session_summary`) send the session's message history
to produce the parent-facing report. A separate, second call
(`services/moderation.py`'s `classify_child_message`, AIUC-1 B005) sends
just the child's current message — not the system prompt or conversation
history — for content-safety classification before the main tutoring call
proceeds. Both calls go through the same adapter as ordinary tutoring.

**Where it actually goes, per provider:**

- **Anthropic** — `https://api.anthropic.com`. See [Anthropic's Privacy
  Policy and Commercial Terms of Service](https://www.anthropic.com/legal)
  for their retention and training-use commitments.
- **OpenAI** — `https://api.openai.com` (the chat adapter; distinct from
  OpenAI TTS below, a separate feature/use of the same vendor that nothing
  uses today; it is the public demo's one-setting revert). See
  [OpenAI's Privacy Policy and API data usage
  policies](https://openai.com/policies/).
- **Mistral** — `https://api.mistral.ai`. See [Mistral's Privacy
  Policy](https://mistral.ai/terms/).
- **A self-hosted local model — nothing leaves your machine at all.** The
  local adapter (`LOCAL_LLM_BASE_URL`) points at a model server you run
  yourself: Ollama, as the installers set it up, or vLLM (open-weight
  `mistralai/Mistral-Small-3.2-24B-Instruct-2506` recommended; see
  `docs/DECISIONS.md` entry 43 for the lineup and why no Qwen model is the
  default) —
  no vendor, no account, no third-party data flow for tutoring at all. If
  it's reachable over your LAN/VPN only (as `docs/PROVIDER_ADAPTERS.md`
  recommends), this section of vendor exposure is simply zero. The model
  itself is downloaded once, from Ollama's model library, by the installer's
  `ollama pull`; that download is the only step that should reach the
  network. `docs/SECURITY.md`'s "Local model files and network" section has
  the rules (GGUF or safetensors only, no China-hosted AI API, the model
  offline while it runs) and says which Bede enforces and which it only
  recommends.

**What doesn't get sent:** raw encryption key material, other students'
data, voice biometric embeddings, or anything from the parent's own
account credentials — none of that is ever placed in a prompt. Credential-
shaped text a child or parent types is redacted before it reaches this
call (`_redact_credentials`, AIUC-1 A008 — see `docs/SECURITY.md`).

**Your own review:** whichever provider a deployment actually uses, review
that vendor's own privacy policy and terms yourself — this document
describes what Bede sends, not what any given vendor does with it
afterward.

### What each vendor's own terms say (checked 2026-12-03)

Read from each vendor's own published pages on 2026-12-03. Terms change; check
again before relying on any line here. This is what the vendors publish, not
what a given account has been granted: zero data retention and training
opt-outs are per-account settings or approvals, and whether this deployment's
accounts have them is recorded nowhere in this repository
(`docs/COPPA_PROVIDER_NO_TRAINING_GATE.md` keeps those rows UNVERIFIED until
someone checks the accounts themselves).

| Vendor | Trains on API data? | Keeps API data | Zero data retention | Children |
|---|---|---|---|---|
| OpenAI | No, unless the account opts in ([data controls](https://developers.openai.com/api/docs/guides/your-data)) | Up to 30 days for abuse monitoring on chat completions and speech; the transcription endpoint is listed with no retention | Only with OpenAI's prior approval; images flagged as possible child sexual abuse material are kept for review even then | "You should not use OpenAI services to process any personal data of children under 13 … without first implementing zero data retention" ([under-18 guidance](https://developers.openai.com/api/docs/guides/safety-checks/under-18-api-guidance)) |
| Mistral | Pay-as-you-go customers can opt out with an admin switch (Privacy, "Data usage for improving our services"); the pages do not say plainly what the default is ([help](https://help.mistral.ai/en/articles/347617)) | Kept for abuse monitoring; no period is stated ([DPA](https://legal.mistral.ai/terms/data-processing-addendum)) | Pay-as-you-go, stateless calls only, on request and at Mistral's discretion | The customer may not include personal information of children under 13 "or allow minors to use the Mistral AI Products without legally adequate consent" ([commercial terms](https://legal.mistral.ai/terms/commercial-terms-of-service/) §2(c)) |
| Anthropic | No, by default ([privacy center](https://privacy.claude.com/en/articles/7996868)) | Deleted within 30 days; content flagged under the usage policy kept up to 2 years | By separate agreement | Organizations serving minors should use age checks, state COPPA compliance on their website, and disclose that users are talking to an AI ([guidance](https://support.claude.com/en/articles/9307344)) |
| Resend | No, by Resend or its subprocessors ([GDPR page](https://resend.com/security/gdpr)) | Email content and logs 30 days; deleted within 90 days of closing the account; no way to delete a single sent email | Not offered | Its under-18 rule covers Resend's own account holders, not email recipients |

Each vendor offers a data processing addendum: OpenAI's is part of its services
agreement, Mistral's is accepted online, Anthropic's is in its commercial terms,
and Resend's is pre-signed for every account.

**What this means for Bede.** An installed Bede on a local model sends none of
this anywhere. The public demo sends lessons, including any drawing or worksheet
photo a visitor attaches, to OpenAI (primary) and Mistral (backup). OpenAI's and
Mistral's terms above put conditions on processing children's personal data, so
before the demo closes on January 15, 2027 (moved from December 31, 2026), confirm zero data retention and the
Mistral training switch in those accounts, or keep children's data out of the
demo.

**The parent's "Check AI providers" button** sends each configured provider
one fixed sentence, "Reply with the single word OK.", with no system prompt,
conversation, learner or account detail. It runs only when a parent presses it.

## OpenAI — optional, three independent features

All three are gated behind `OPENAI_API_KEY`; leaving it unset disables
all of them. They are worth not conflating, because one of them is a
real network call in every configuration, one never is, and one depends
on a setting:

- **Text-to-speech (`services/voice_synthesis.py`), a real API call.**
  When configured, **Bede's own spoken lines** (not the child's messages)
  are sent to `https://api.openai.com/v1/audio/speech` (model
  `gpt-4o-mini-tts` by default, configurable voice/instructions) to
  synthesize the audio the child hears. Nothing the child said is ever
  part of this payload. **Nothing sends this today.** It can apply only to
  the public demo (`BEDE_DEPLOYMENT=public_demo`, `render.yaml`), which runs
  until its beta ends on January 15, 2027
  (`docs/marketing/PUBLIC_DEMO_CLOSURE.md`), and since 2026-11-30 (owner
  direction, entry 46) the demo speaks in the same local voice as an installed
  Bede, run inside its own Render service (`deploy/demo/`,
  `TTS_PROVIDER=local`), so no line it speaks leaves that server. The demo
  would send its lines to OpenAI again only after its one-setting revert,
  `TTS_PROVIDER=openai` (`docs/VOICE_SETUP.md`), which must change this
  document and the demo's privacy copy in the same change. **An installed
  Bede sends nothing** (owner
  ruling 2026-11-30, entry 46, which superseded the 2026-11-20 direction that
  had installed Bede speak in OpenAI's voice): it is local-only for voice
  whatever key is set and refuses `TTS_PROVIDER=openai` at boot. It speaks in
  its **local voice** instead, on by default since a later 2026-11-30 ruling:
  Kokoro-82M with the `bm_fable` voice (`voice-service/`, the `voice` compose
  service), which keeps every line on the family's own computer, on a
  network with no route to the internet; a failed local line never falls
  back to a cloud voice. Its model files are downloaded once, at image build,
  from the `kokoro-onnx` project's GitHub release (`model-files-v1.0`) and
  checked against pinned SHA-256 hashes; nothing about a family or a child is
  sent in that download, and nothing is downloaded at run time. onnxruntime's
  telemetry is turned off in that service and in the API (onnxruntime's
  client, which would otherwise record a device id for a Microsoft
  collector). The operator bundle carries the voice as its own release
  image.
- **Speech-to-text (`services/transcription.py`) — always local on an
  installed Bede; a real API call only on the public demo.** This is what turns a child's
  microphone audio into the text Bede answers. On the default
  (`TRANSCRIPTION_PROVIDER=local`) it uses the open-source
  `faster-whisper` package (Whisper model weights, CTranslate2 runtime)
  running on your own server: **no audio, and no data at all, leaves your
  machine.** That default is the right one for a self-hosted family and
  is what a `make setup` install gets.

  Setting `TRANSCRIPTION_PROVIDER=openai` changes that materially: the
  recorded audio is POSTed to
  `https://api.openai.com/v1/audio/transcriptions` (model
  `gpt-4o-mini-transcribe` by default) and the child's voice therefore
  leaves your network. It exists because `ctranslate2` imports torch
  (~480MB of RSS on import alone) whenever torch is present, which is
  more memory than a small cloud instance has — see
  `docs/DEMO_HOSTING.md`'s memory section. **The public demo at
  agnusdei.ai runs on this setting** (`render.yaml`), which is why its
  Privacy Notice names OpenAI for microphone transcription (and not for
  Bede's spoken voice, which that service makes itself); a deployment that already sends
  the whole conversation to a cloud model is not buying privacy from
  transcribing locally. A family's own instance cannot be on this setting:
  since the owner ruling of 2026-11-30 (entry 46) a product install refuses
  `TRANSCRIPTION_PROVIDER=openai` at boot and transcribes locally whatever the
  setting says.
- **Chat completions (`services/adapters/openai_compatible_adapter.py`),
  a real API call when OpenAI is in the adapter order.** Covered under
  "the AI provider" above rather than repeated here.

## "Keep everything on this computer" — what still leaves

With `BEDE_OFFLINE_INSTALLATION=true` (asked by setup, see
`docs/PRODUCTION_SETUP.md`), Bede's server sends nothing to any AI, voice,
transcription, license or tool vendor below: the API refuses to start if one
is configured, and `core/offline_boundary.py` refuses any other connection.
Two outside connections remain, both by owner decision:

| Connection | From | When |
|---|---|---|
| Resend (`api.resend.com`) | Bede's server | Only when email is configured (`RESEND_API_KEY` plus a recipient or sending address). The same emails as the Resend section below. |
| Wikimedia | The child's tablet browser | Whenever picture study or a quiz picture is shown, exactly as described in the Wikimedia section below. The server is not involved. |

## Resend — optional, transactional email only

Gated behind `RESEND_API_KEY`. Four independent triggers, each sending an
address plus generated HTML to `https://api.resend.com/emails`
(`services/email_service.py`):

| Trigger | Recipient setting | Content |
|---|---|---|
| Post-session diagnostic notes | typed in by the parent at send time, never stored | Bede's end-of-session notes |
| Safeguarding concern, school mode only (never a family's install) | `SCHOOL_SAFEGUARDING_EMAIL` | A short excerpt of what triggered it, or for a picture the flagged category. The picture is never attached |
| Security anomaly alert (AIUC-1 E009) | `PARENT_EMAIL` | Event type, IP, occurrence count — no message content |
| Beta feedback | `FEEDBACK_EMAIL` (operator's own inbox) | Whatever the submitter wrote |

None of these addresses are ever written to the database or the audit log
(`services/email_service.py`'s module docstring) — each is used for
exactly the one outbound send that triggered it. That is about Bede's own
database: Resend itself keeps each email's content and logs for 30 days, so a
school safeguarding email's short excerpt about a child stays with Resend for that
long (see "What each vendor's own terms say" above).

## Free recording links — the family's own navigation, not a request Bede makes

Art & Music shows a plain "Listen to a free recording" link for the week's
composer work (`ComposerRecordingLink.tsx`, in both apps). It is a link, like
any a family follows: it opens in a new tab (`rel="noopener noreferrer"`), and
Bede embeds nothing, plays nothing, autoplays nothing and fetches nothing from
the host, so no `connect-src`, `img-src` or `frame-src` entry exists or is
needed. The host (Wikimedia Commons, the Internet Archive, Musopen, IMSLP or
the Library of Congress; `RECORDING_HOSTS`) sees the visit, as for any page a
person opens. **Bede sends nothing:** the link's address comes from
`data/composer_catalog.json`, `GET /tutor/composer-recording` takes only a grade
and term and reads nothing about the child, and no click is recorded.
Installations that keep everything on this computer
(`BEDE_OFFLINE_INSTALLATION`) show no link and the prompt does not mention one;
the listening guide stands alone. Disclosed in the demo's two Privacy Notices;
`site/privacy/` waits for the owner's sign-off.

## Wikimedia — the only call made by the CHILD's browser, not the server

Every other flow on this page is server-to-vendor: the family's own
machine talks to Bede, and Bede talks to the provider. Picture study is
the one exception, and the distinction is the whole reason it has its own
section rather than a row in a table above. The Practice Coach makes the same
two requests for an `image` diagram (a named place, event or artwork a quiz
question shows), and only in History & Geography and Art & Music: the server
drops the lookup for every other subject (`diagrams.IMAGE_SUBJECTS`,
`tests/test_outside_picture_boundary.py`). Every other picture in Bede is an
original drawing in the app and fetches nothing (`outsidePictures.test.tsx`).
The image diagram (`Diagram.tsx`, `WIKI_SUMMARY`) holds only the
article title, and only a picture hosted on Wikimedia Commons (freely
licensed) is shown, with a credit line. No quiz text, answer or learner
detail goes with the request; the article title is the only thing sent.

Pages a parent adds to Ask Bede follow the same rules as Practice Coach: the
local model when one is configured, otherwise the one cloud provider the parent
ticks, with no failover. The text copied from those pages goes with each later
message in that conversation to the same place, and is never stored.

`data/visual_aids.json` stores a Wikipedia article title (`wiki_title`),
never an image URL or a copy of the image — deliberately, so the catalog
survives Wikimedia file and path changes and this project hosts no
artwork. `VisualAidCard.tsx` therefore resolves the picture at the moment
it is shown, which is two cross-origin requests **from the tablet
itself**:

| Request | Origin | Directive that permits it |
|---|---|---|
| `GET /api/rest_v1/page/summary/<title>` | `en.wikipedia.org` | `connect-src` |
| The thumbnail that lookup returns | `upload.wikimedia.org` | `img-src` |

**What travels:** the article title, and nothing else. No session data, no
student name, no conversation text, no identifier, no query string. It is
the same public request a browser makes when someone opens the article.

**What is nonetheless true:** because it comes from the child's browser
rather than from Bede, Wikimedia sees that browser's IP address and which
article it asked for. On a LAN deployment that is a request leaving the
LAN, which nothing else here does. It is disclosed on
`site/privacy/index.html` and on the demo's own Privacy Notice, in both
languages, and stated as the different kind of request it is rather than
listed alongside the server-side vendors.

**Turning it off** is deleting those two origins from
`homeschool-tutor/nginx.conf`'s CSP. Picture study then falls back to the
captioned card it already shows when a lookup fails — a real degradation,
not a break. That fallback existing is what makes this an honest choice
rather than a condition of using the product.

## Voice biometrics — never leaves your machine

Worth stating explicitly since it's easy to assume voice data is cloud
data: speaker verification (`services/voice_auth.py`, Resemblyzer + MFCC
similarity scoring) runs entirely locally. No enrollment audio, embedding,
or verification attempt is ever sent to any third party.

## Regenerating the SBOM

```bash
python3 scripts/generate_sbom.py
```

Regenerates both `docs/sbom/backend.cdx.json` and
`docs/sbom/frontend.cdx.json` (CycloneDX 1.5) from the currently committed
`requirements.in`/`requirements-dev.in` and `package-lock.json` — no
`pip install`/`npm install` required, so it works offline and doesn't
depend on matching Python/Node versions locally. Two caveats to know about
before treating either file as authoritative for an audit:

- **Backend versions are declared floors, not exact pins.**
  `requirements.in` uses `>=` with no upper bound, so `backend.cdx.json`
  records the minimum version each dependency is allowed to resolve to,
  not necessarily what's actually running in any given deployment. Run
  `pip freeze` inside your own running container if you need exact
  installed versions. The security-relevant half of this (an unpinned
  install silently resolving to a *vulnerable* transitive version) is
  covered separately from the SBOM: `.github/dependabot.yml` opens a
  weekly update PR for every ecosystem in this repo, and `.github/
  workflows/test.yml`/`frontend-tests.yml` run `pip-audit`/`npm audit`
  against the exact versions each PR would ship, on every push — see
  `docs/SECURITY.md`'s "Closed gaps" for when this was added. The exact,
  hash-verified versions CI actually installs from now live in
  `requirements.lock.txt`/`requirements-dev.lock.txt` (also
  `docs/SECURITY.md`'s Closed gaps) — this SBOM generator deliberately
  keeps reading the floor-pinned `.in` files rather than the lockfile, so
  `backend.cdx.json` stays a declared-scope document rather than
  restating the lockfile's own exact-pin record a second time.
- **Frontend versions are exact**, since `package-lock.json` pins real
  resolved versions — those entries are a genuine, accurate snapshot as of
  whenever the lockfile was last updated.
