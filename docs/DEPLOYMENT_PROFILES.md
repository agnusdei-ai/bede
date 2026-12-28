# Deployment profiles

Every running Bede is one of three **deployment profiles** (owner ruling
2026-11-30, `docs/DECISIONS.md` entry 49). The profile decides what that
deployment may reach outside the computer it runs on. `core/config.py` holds
it as `Settings.deployment_profile`.

| Profile | What it is | How it is set |
| --- | --- | --- |
| `product` | A family's own installed Bede. | The default: `BEDE_DEPLOYMENT` unset. |
| `public_demo` | The operator's public Render demo, until its beta ends on December 31, 2026 (`docs/marketing/PUBLIC_DEMO_CLOSURE.md`). | `BEDE_DEPLOYMENT=public_demo` in `render.yaml`, and nowhere else. |
| `school_pilot` | A school's own Bede, run for a pilot campus. | Derived: `BEDE_LOCATION_ID` set (a campus key is bound to it) or `EDUCATOR_PILOT_ENABLED=true`. |

**Why `school_pilot` is derived rather than set.** A pilot is already
identified by `BEDE_LOCATION_ID` and `EDUCATOR_PILOT_ENABLED`, and the pilot
rules already read those two settings (safeguarding alerts route to the school
when `BEDE_LOCATION_ID` is set; the educator routes need
`EDUCATOR_PILOT_ENABLED`). Requiring a third setting would let a pilot that
forgot it be called a `product` while behaving as a pilot. Deriving keeps one
source of truth and needs no new line in any pilot's `.env`.
`BEDE_DEPLOYMENT` may still name a profile, but only one that agrees with
those settings; a contradiction stops Bede at startup.

No installer, `.env.example` or `docker-compose.yml` sets `BEDE_DEPLOYMENT`
(`tests/test_product_install_local_only.py`).

## What each profile may reach

"allowed" means the code lets that deployment reach it once its operator has
configured it (a key, an address); nothing is reached that was not
configured. "never" means the code refuses it whatever is configured.
`tests/test_deployment_profiles.py` reads this table and checks each answer
against the code, one test per profile, so the two cannot drift apart.

| Reach | What it is | product | public_demo | school_pilot |
| --- | --- | --- | --- | --- |
| `cloud_text_model` | A cloud text model (Anthropic, OpenAI or Mistral) for tutoring turns | allowed | allowed | allowed |
| `cloud_voice` | OpenAI's text-to-speech, sent every line Bede speaks | never | allowed | never |
| `cloud_transcription` | OpenAI's speech-to-text, sent a child's recorded voice | never | allowed | never |
| `local_voice` | Bede's local voice (`voice-service/`), on this computer or its private network | allowed | allowed | allowed |
| `email` | Resend, for the parent's session notes, security alerts, a school's safeguarding contact and feedback | allowed | allowed | allowed |
| `license_server` | Agnus Dei's license server, for the optional daily license check | allowed | never | allowed |
| `wikimedia_images` | Wikipedia and Wikimedia, reached from the child's browser for picture study | allowed | allowed | allowed |

Notes on the rows:

- **`cloud_text_model`** is the family's or school's own choice of tutoring
  provider (`docs/PROVIDER_ADAPTERS.md`). Forcing the local model
  (`BEDE_FORCE_ADAPTER=local` or `BEDE_OFFLINE_INSTALLATION`) turns it, the
  cloud voice and cloud transcription off on every profile. Some pilot paths
  are local-only regardless: a teacher's Practice Coach uploads and teacher
  quizzes (`docs/PRACTICE_COACH.md`).
- **`cloud_voice` and `cloud_transcription`** are the public demo's alone
  (owner ruling 2026-11-30, `docs/DECISIONS.md` entry 46): on any other
  profile `TTS_PROVIDER=openai` or `TRANSCRIPTION_PROVIDER=openai` stops Bede
  at startup, and an `OPENAI_API_KEY` serves only the text model.
- **`local_voice`** is on by default for `product` and `school_pilot`:
  `docker-compose.yml` runs the `voice` service and names it in
  `LOCAL_TTS_URL`. The public demo is not run from compose: it runs the same
  voice inside its own service (`deploy/demo/`) and selects it with
  `TTS_PROVIDER=local` in `render.yaml` (owner direction 2026-11-30). Its
  `cloud_voice` stays `allowed` because that is the demo's one-setting revert,
  `TTS_PROVIDER=openai` (`docs/VOICE_SETUP.md`).
- **`license_server`** is off unless `LICENSE_SERVER_URL` is set. The public
  demo also sets `DEMO_PIN`, which keeps it license-exempt with no license
  channel at all (`core/license_heartbeat.py`).
- **`wikimedia_images`** is the one request made from the child's own device
  rather than from the server: a public article title, no session data
  (`docs/VENDOR_DATA_FLOW.md`). Both content security policies permit it
  (`homeschool-tutor/nginx.conf` for an installed Bede, `site/_headers` for
  the demo).

See also `docs/VENDOR_DATA_FLOW.md` for what each vendor receives, and
`docs/VOICE_SETUP.md` for the voice.
