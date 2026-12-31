import re
import hmac
from pydantic_settings import BaseSettings
from pydantic import Field, field_validator, model_validator
from typing import List

from core.env_secret import is_hashed, matches_env_secret
from core.offline_boundary import offline_problems
from core.scanner_url import ScannerUrlRefused, parse_scanner_url
from core.voice_url import VoiceUrlRefused, parse_voice_url
from core.pin_policy import (
    MIN_PIN_LENGTH,
    PUBLISHED_EXAMPLE_PINS,
    WEAK_PLACEHOLDER_SECRETS,
    pin_is_strong,
)

# Placeholder RESEND_FROM_ADDRESS — example.com can never be a verified
# sending domain in a real Resend account, so a deployment left on this
# default can never actually deliver mail no matter what RESEND_API_KEY is
# set to. services/email_service.py's email_configured() treats this value
# the same as an empty string — see that module for the full explanation.
DEFAULT_RESEND_FROM_ADDRESS = "Bede <bede@example.com>"

# The exact words services/curriculum/flag.py treats as on and off. Kept as a
# copy here, not an import: that package must not be imported at startup
# while it is off (services/curriculum/__init__.py). tests/
# test_installer_feature_choices.py asserts the two copies agree.
CURRICULUM_FLAG_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})
CURRICULUM_FLAG_FALSE_VALUES = frozenset({"", "0", "false", "no", "off"})

# Public (not module-private) since core/parent_credential.py's change-
# password/recovery-reset flow enforces the exact same floor when a parent
# sets a NEW password in-app — one source of truth for both the startup
# validator below and that later-added path.
MIN_SECRET_LENGTH = 32
MIN_PASSWORD_LENGTH = 8

# Single source of truth for which LOCALE values this deployment accepts,
# and the display name services/ai_service.py's _locale_directive uses when
# instructing Bede to converse natively in that language. "en" is the
# implicit default and is deliberately not listed here (it's the absence of
# a locale directive, not a language name to display) — see
# Settings.reject_unsupported_locale below. New languages get added here
# only once their content has actually been drafted and reviewed, per
# docs/LOCALIZATION.md — listing a code here is what turns it on.
SUPPORTED_LOCALES = {
    "es": "Spanish (Español)",
}

# Which speech-to-text backends services/transcription.py knows how to route
# to. See Settings.transcription_provider's own comment for what picking one
# actually means for a deployment (it is a privacy and memory decision, not a
# tuning knob) and Settings.reject_unusable_transcription_provider for why a
# value outside this set fails at boot rather than at the first mic press.
TRANSCRIPTION_PROVIDERS = {"local", "openai"}


# The processes that construct Settings. `api` serves tutoring turns;
# `locuto_ipc` is services/locuto_ipc/'s own listener, which by design may
# only ever resolve a model through resolve_local_only() and is never given
# a commercial provider's credentials at all (docker-compose.yml says so in
# its own block, implementing bede-ipc-spec.md §6).
PROCESS_ROLE_API = "api"
PROCESS_ROLE_LOCUTO_IPC = "locuto_ipc"
PROCESS_ROLES = (PROCESS_ROLE_API, PROCESS_ROLE_LOCUTO_IPC)


# What kind of deployment this is: its deployment profile (owner rulings
# 2026-11-30, docs/DECISIONS.md entries 46 and 49, docs/DEPLOYMENT_PROFILES.md).
#   "product"      a family's own Bede, the default when BEDE_DEPLOYMENT is
#                  unset. Local-only for Bede's voice and for transcription.
#   "public_demo"  the operator's public Render demo. Only render.yaml sets
#                  it; docker-compose.yml, both .env.example files, the setup
#                  wizard, setup.sh and the native installers never do
#                  (tests/test_product_install_local_only.py).
#   "school_pilot" a school's own Bede. DERIVED rather than set: a deployment
#                  is a school pilot when BEDE_LOCATION_ID is set (a campus
#                  key is bound to it, and safeguarding alerts already route
#                  to the school on it) or EDUCATOR_PILOT_ENABLED is true.
#                  Those two settings are what every pilot already has and
#                  what the pilot rules already read, so deriving keeps one
#                  source of truth and no pilot .env needs a new line.
#                  BEDE_DEPLOYMENT may still name it, but only where it agrees.
# "" (unset) means "derive it", which is "product" unless a pilot marker is set.
DEPLOYMENT_UNSET = ""
DEPLOYMENT_PRODUCT = "product"
DEPLOYMENT_PUBLIC_DEMO = "public_demo"
DEPLOYMENT_SCHOOL_PILOT = "school_pilot"
DEPLOYMENT_PROFILES = (DEPLOYMENT_PRODUCT, DEPLOYMENT_PUBLIC_DEMO, DEPLOYMENT_SCHOOL_PILOT)
DEPLOYMENTS = (DEPLOYMENT_UNSET,) + DEPLOYMENT_PROFILES


def role_is_exempt_from_provider_requirement(role: str) -> bool:
    """Whether this process is one the "configure an AI provider" rule does
    not apply to.

    Written as an exact match on the exempt role, NEVER as "anything that is
    not the api role". The difference only shows up for an unrecognised
    value: `!=` hands a typo the exemption, `==` keeps the strict behaviour.
    `reject_unknown_process_role` also refuses a typo outright, but it does
    so only because it happens to be defined first — pydantic runs `after`
    validators in definition order, so that protection would evaporate if
    someone reordered the two methods. This form does not depend on the
    order, which is why it is a separate function with its own guard rather
    than an expression inlined into a validator nothing could test around.
    """
    return role == PROCESS_ROLE_LOCUTO_IPC


_MODEL_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@-]{0,127}$")
_WORKSPACE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,128}$")

# The recommended vLLM model and what it needs (docs/DECISIONS.md entry 43).
# setup.sh offers it as the answer to "Model name" and writes it to .env.
# It is deliberately NOT the default of Settings.local_llm_model below: an
# unset LOCAL_LLM_MODEL is filled from the local server's own model list
# (exactly one model) or is a configuration error, so an existing vLLM
# server is never switched to this model by an update. Stated once here;
# tests/test_local_model_default.py checks that the docs and setup.sh say
# the same thing. The figure is the model card's for the full-precision
# (bf16) weights; Ollama's quantised build of the same model is about 15 GB.
LOCAL_LLM_DEFAULT_MODEL = "mistralai/Mistral-Small-3.2-24B-Instruct-2506"
LOCAL_LLM_DEFAULT_GPU_MEMORY_GB = 55
LOCAL_LLM_DEFAULT_MIN_VLLM = "0.9.1"


# Where Bede's voice may come from; see Settings.tts_provider.
TTS_PROVIDERS = frozenset({"", "local", "openai", "none"})


class Settings(BaseSettings):
    # "Keep everything on this computer" (core/offline_boundary.py): the API
    # reaches only its own parts (local model, database, local voice) and,
    # when email alerts are configured, Resend. Asked by the setup wizard and
    # setup.sh; never the hosted demo. Contradicting settings stop boot
    # (reject_settings_that_leave_this_computer below).
    # Where the API sends every outside connection in the packaged stack: the
    # `egress` service (core/egress_gate.py), its only way out. Empty when the
    # API runs without that stack (development, a hosted deployment).
    bede_egress_proxy: str = ""
    bede_offline_installation: bool = False
    # Which event loop uvicorn runs. uvicorn reads UVICORN_LOOP itself; it is
    # a setting here so compose can pass it and the rule below can check it.
    # "auto" picks uvloop, whose network calls Python's audit hook cannot see,
    # so BEDE_OFFLINE_INSTALLATION=true needs "asyncio" (the wizard writes it).
    uvicorn_loop: str = "auto"
    # The deployment profile, see DEPLOYMENT_PROFILES above: "public_demo" on
    # the operator's public Render demo (render.yaml) and nowhere else; empty
    # (derived: "product", or "school_pilot" on a pilot) everywhere else.
    bede_deployment: str = ""
    # ── AI models ──────────────────────────────────────────────────────────────
    anthropic_api_key: str = ""
    # Only for a key created at the ORGANIZATION level in the Anthropic
    # Console: such a key is refused ("not scoped to a workspace") unless each
    # request names the workspace to bill, sent as the anthropic-workspace-id
    # header. A key created inside a workspace needs nothing here. Not a
    # secret, but it is checked (letters, digits, "_" and "-" only) because it
    # becomes an HTTP header value. See docs/PROVIDER_ADAPTERS.md.
    anthropic_workspace_id: str = ""

    @field_validator("anthropic_workspace_id", mode="before")
    @classmethod
    def _workspace_id_is_a_plain_token(cls, value):
        text = str(value or "").strip()
        if text and not _WORKSPACE_ID_PATTERN.match(text):
            raise ValueError(
                "ANTHROPIC_WORKSPACE_ID may contain only letters, digits, '_' and '-'. "
                "Copy the workspace ID from the Anthropic Console's workspace settings."
            )
        return text
    @field_validator("local_llm_fallback_models", mode="before")
    @classmethod
    def _fallback_models_are_names(cls, value):
        names = [n.strip() for n in str(value or "").split(",") if n.strip()]
        for name in names:
            if not _MODEL_NAME_PATTERN.match(name) or "//" in name:
                raise ValueError(
                    "LOCAL_LLM_FALLBACK_MODELS is a comma separated list of model names "
                    "such as mistral-small3.2:24b,gemma4:26b-a4b-it-qat. "
                    f"{name[:40]!r} is not a model name."
                )
        if len(names) != len(set(names)):
            raise ValueError("LOCAL_LLM_FALLBACK_MODELS names the same model twice. Name each model once.")
        if len(names) > 4:
            raise ValueError("LOCAL_LLM_FALLBACK_MODELS may name at most 4 models.")
        return ",".join(names)

    @property
    def local_llm_fallback_model_list(self) -> list:
        return [n for n in self.local_llm_fallback_models.split(",") if n]

    @model_validator(mode="after")
    def _fallback_models_need_a_main_model(self):
        names = self.local_llm_fallback_model_list
        if names and not self.local_llm_model.strip():
            raise ValueError(
                "LOCAL_LLM_FALLBACK_MODELS needs LOCAL_LLM_MODEL too: the first model to try. "
                "Add LOCAL_LLM_MODEL=<your main model> to .env."
            )
        if names and self.local_llm_model.strip() in names:
            raise ValueError("LOCAL_LLM_FALLBACK_MODELS lists LOCAL_LLM_MODEL again. List only the others.")
        return self

    tutor_model: str = "claude-sonnet-4-6"
    session_model: str = "claude-haiku-4-5-20251001"

    # ── Provider adapters (vendor-agnostic tutor backend) ─────────────────────
    # ai_service.py talks to a provider ADAPTER, not a hardcoded Anthropic
    # client — see services/adapters/ and docs/PROVIDER_ADAPTERS.md. This
    # decouples Bede from any single vendor so an account closure/lockout at one
    # provider can't take the whole tutor offline.
    #
    # BEDE_ADAPTER_ORDER is a comma-separated preference list; the router picks
    # the FIRST adapter that is actually configured (has its credentials set) and
    # skips the rest. The default is deliberately "local,anthropic" rather than
    # "anthropic": the refactor exists for the case where Anthropic access is
    # GONE, so a self-hosted vLLM server (local) is the practical primary and
    # Anthropic is kept only as an optional last resort — the router never
    # requires ANTHROPIC_API_KEY to start or serve. openai/mistral are supported
    # secondaries but kept OUT of the default order on purpose: on the public
    # demo OPENAI_API_KEY also drives OpenAI TTS (services/voice_synthesis.py;
    # never on a product install, owner ruling 2026-11-30), and auto-routing
    # the tutor through OpenAI just because a TTS key exists would be a silent
    # surprise. Enable them explicitly, e.g. BEDE_ADAPTER_ORDER=local,openai,anthropic.
    bede_adapter_order: str = "local,anthropic"
    # Manual override — when set to a single adapter name (local/openai/mistral/
    # anthropic) it pins the tutor to that provider, skipping order/failover
    # entirely. Empty = honor BEDE_ADAPTER_ORDER.
    bede_force_adapter: str = ""

    # ── Which process this is ────────────────────────────────────────────────
    # Bede's compose stack runs core/config.py in TWO processes with different
    # jobs, and one production rule below is true of only one of them. The
    # default is the tutoring API, so a deployment that never sets this is
    # exactly as validated as before.
    #
    # Deliberately a closed vocabulary rather than free text: this value can
    # RELAX a production check, so a typo must fail loudly instead of quietly
    # buying an exemption — see reject_unknown_process_role below, and note
    # that the check it relaxes independently tests for the exact literal, so
    # a misspelling keeps the strict behaviour rather than skipping it.
    bede_process_role: str = PROCESS_ROLE_API

    # ── Local self-hosted LLM (OpenAI-compatible, e.g. vLLM) ──────────────────
    # Points at a vLLM (or any OpenAI-compatible) server's /v1 endpoint. The
    # recommended vLLM model is LOCAL_LLM_DEFAULT_MODEL above (Mistral Small
    # 3.2, Mistral AI, Apache-2.0), which needs about
    # LOCAL_LLM_DEFAULT_GPU_MEMORY_GB of GPU memory and vLLM
    # LOCAL_LLM_DEFAULT_MIN_VLLM or later (docs/PROVIDER_ADAPTERS.md, and
    # docs/DECISIONS.md entry 43 for why it is not a Qwen model). The
    # installers, setup.sh and the wizard all write LOCAL_LLM_MODEL. When it
    # is not set (empty), the local adapter uses the one model the server
    # serves, or fails with an error naming this setting if the server
    # serves several, none, or cannot be reached; it never guesses
    # (services/adapters/openai_compatible_adapter.py). IMPORTANT: this model needs a GPU
    # and CANNOT run inside the Render web service (Render has no GPU
    # instances) — it runs on separate GPU hardware and LOCAL_LLM_BASE_URL
    # points at it over the network. Empty LOCAL_LLM_BASE_URL = the local
    # adapter is treated as unconfigured/skipped.
    local_llm_base_url: str = ""
    # LOCAL_LLM_BASE_URL must be this computer or the home network, in every
    # mode (core/offline_boundary.local_model_url_problem), because the local
    # adapter is reported to the parent as local. true allows a model server
    # the family or school runs elsewhere, such as a GPU machine reached from
    # a hosted backend; /admin/status then reports it as remote. Refused
    # with BEDE_OFFLINE_INSTALLATION=true, which allows only the home network.
    local_llm_allow_remote: bool = False
    # vLLM's OpenAI server has no built-in auth; the SDK still requires a
    # non-empty key, so this placeholder is fine for a private/tunnelled server.
    local_llm_api_key: str = "not-needed"
    local_llm_model: str = ""  # empty = not set; see the comment above
    # Models the local server tries, in this order, when LOCAL_LLM_MODEL fails
    # for a reason about the model (not found, would not load or out of
    # memory, no answer in time, an empty reply). Comma separated names, e.g.
    # "mistral-small3.2:24b,gemma4:26b-a4b-it-qat". Same server, same host,
    # never a cloud provider, never after a reply has begun
    # (services/adapters/openai_compatible_adapter.py, docs/DECISIONS.md
    # entry 59). Empty = today's behaviour exactly. Needs LOCAL_LLM_MODEL.
    local_llm_fallback_models: str = ""
    # A second model on the same local server that can see pictures, for a main
    # model that cannot. Empty: pictures go to the main model, as before.
    local_llm_picture_model: str = ""
    # How hard gpt-oss reasons on the local safety verdict (the child-message
    # classifier): "low" as before, or "none" / "medium". An experiment
    # setting: whether it saves GPU time is not yet measured (the server
    # counted a median of 29 generated tokens per check, 2026-12-17).
    local_verdict_reasoning: str = "low"
    # Forces the reasoning level of every local lesson turn. Empty: the
    # per-turn choice in services/reasoning_policy.py, as before.
    local_lesson_reasoning: str = ""
    # Most lesson replies a local model server generates at once. 0 = no
    # limit, as before. One under the server's slots (OLLAMA_NUM_PARALLEL)
    # leaves a slot free so a safety check never waits behind lessons.
    local_lesson_concurrency: int = Field(default=0, ge=0, le=64)
    # Requests the local model server answers at once; match its own parallel
    # setting (Ollama's OLLAMA_NUM_PARALLEL, 1 by default). Bede queues every
    # call to it here, safety checks before lesson replies, so a child's check
    # never waits behind other children's replies (services/local_model_slots.py).
    # 0 = no queue, the server's own arrival order, as before.
    local_model_slots: int = Field(default=1, ge=0, le=64)
    # How long a private note on a child's work may keep giving up its turn to
    # children who are waiting (services/local_model_slots.py). After that it
    # is finished first. 0 = never gives up its turn.
    local_model_step_aside_seconds: int = Field(default=120, ge=0, le=900)
    # Keep the local model loaded while a child holds a lesson seat, so a snack
    # break does not mean a cold start (services/local_model_residency.py).
    # Off: the model server's own rule, 5 minutes for Ollama.
    local_model_stays_for_lessons: bool = True
    # Most children in a lesson at once (services/lesson_seats.py); the next
    # child is asked to wait a few minutes. 0 = no limit. Four, from the
    # measurement on the Mac mini (M4 Pro, 48 GB, gpt-oss:20b, 2026-12-19): with
    # the same fixed script, 2, 3 and 4 children at once had 78-83% of turns
    # answered (most losses were the safety check waiting behind lessons, which
    # services/local_model_slots.py removes), and six had 28%. A household
    # licence still covers up to six learners; this is how many learn at once.
    max_children_at_once: int = Field(default=4, ge=0, le=64)

    # ── OpenAI chat adapter (secondary; distinct from OpenAI TTS above) ────────
    # Reuses OPENAI_API_KEY (defined below for TTS) as the credential, plus this
    # model. Only used for tutoring when "openai" is added to BEDE_ADAPTER_ORDER.
    openai_model: str = "gpt-4.1-mini"

    # ── Mistral chat adapter (optional secondary) ─────────────────────────────
    mistral_api_key: str = ""
    mistral_model: str = "mistral-large-latest"

    # ── Language / locale (optional) ──────────────────────────────────────────
    # NOT the language every session runs in — it's which single non-English
    # locale this deployment OFFERS as a login-time choice. The actual
    # language a given session runs in is picked at the login screen itself
    # (Login.tsx's English/Español toggle, only rendered when GET
    # /auth/locales reports this value is non-"en") and carried as a JWT
    # claim from that point on — see routers/auth.py's login(), not read
    # globally by services/ai_service.py's _locale_directive anymore (it
    # takes a locale parameter instead). "en" (default) means the toggle
    # never appears at all — every session is English, same as before this
    # feature existed. Setting this to a supported value doesn't force
    # Spanish on anyone; it just makes the choice available. Bede converses
    # natively in whichever language was chosen — generated directly by the
    # model, not machine-translated after the fact, so grade-level reading
    # complexity and Socratic intent survive the language switch.
    #
    # Still deployment-wide in one sense: which locale CAN be offered is
    # fixed at setup (one extra language per deployment, not an arbitrary
    # set) — only the moment-to-moment choice of English-vs-that-language is
    # per-login. This also still gates whether SessionConfig.sex is required
    # for every student (routers/pod.py) — once the toggle exists at all,
    # ANY student could land in a non-English session on any given login, so
    # every student needs sex on file the moment this is non-"en", not just
    # the ones a parent expects to use it.
    locale: str = "en"

    # ── Voice output: Bede's own voice ────────────────────────────────────────
    # Owner decisions 2026-11-18 (docs/DECISIONS.md entry 46): every feature
    # speaks in Bede's voice and never in another one. Bede's voice comes from
    # exactly one of two places, chosen by TTS_PROVIDER. A product install is
    # local-only (owner ruling 2026-11-30): it never uses a cloud voice, so
    # there only "local" can speak; the cloud voice is the public demo's
    # alone (BEDE_DEPLOYMENT=public_demo), and never where the local model is
    # forced (reject_cloud_voice_on_a_product_install, cloud_audio_permitted).
    #   ""       (auto, the default) on the public demo, OpenAI's voice when
    #            OPENAI_API_KEY is set; everywhere else (a product install, a
    #            school pilot, or wherever the local model is forced), Bede's
    #            local voice at LOCAL_TTS_URL when one is named, otherwise no
    #            voice (text first), whatever key is set (owner ruling
    #            2026-11-30: the provisional local voice is on by default).
    #   "local"  the local voice only, and nothing else ever: with no
    #            LOCAL_TTS_URL, or the voice down, Bede is silent. Never a
    #            fallback to the cloud.
    #   "openai" OpenAI's voice only: the public demo's explicit opt-in to a
    #            cloud voice, refused at boot on a product install.
    #   "none"   no voice; Bede is silent.
    # With no voice configured Bede is silent: the browser's own voice is never
    # used, since it is not Bede's (both frontends' useTextToSpeech).
    tts_provider: str = ""
    # Where Bede's local voice is served (voice-service/: Kokoro-82M with the
    # bm_fable voice). docker-compose.yml runs it as the `voice` service and
    # passes `http://voice:5000` by default, so an installed Bede speaks with
    # no .env edit; this code default stays empty because a developer running
    # uvicorn directly has no voice service. It may also name a voice server
    # on this machine or its private network. Refused at boot if it names
    # anything else (core/voice_url.py).
    local_tts_url: str = ""
    # On the public demo, OPENAI_API_KEY also makes OpenAI's TTS API Bede's
    # voice (auto, above, uses it whenever the key is set). On a product
    # install the key serves only the text model, never speech or
    # transcription.
    openai_api_key: str = ""
    # gpt-4o-mini-tts (not the older tts-1/tts-1-hd) is the only OpenAI TTS
    # model that accepts `instructions` below — that's what actually lets us
    # steer character/delivery rather than just picking a fixed preset voice.
    openai_tts_model: str = "gpt-4o-mini-tts"
    # OpenAI's preset voices are fixed timbres, not custom-designed —
    # "fable" (OpenAI's own "British storyteller" description) is the
    # closest preset starting point for Bede and the one real listening
    # feedback has actually confirmed as preferred. A brief switch to
    # "onyx" (deeper/more resonant on paper) was tried and reverted: real
    # listening found it read as higher-pitched and less like Bede than
    # "fable" — a preset's on-paper description doesn't reliably predict
    # how it actually sounds, so don't re-tune this from the docstring
    # alone; test in a real session (docs/VOICE_SETUP.md) first.
    openai_tts_voice: str = "fable"
    # gpt-4o-mini-tts-only: steers delivery style/character in plain
    # English. This is the main lever for actually sounding like "a
    # specific monk," not just a voice — no equivalent exists for
    # tts-1/tts-1-hd. Explicit about PACE specifically (distinct,
    # unhurried, clear) since that was the real complaint that prompted
    # this wording — "warm and unhurried" alone wasn't concrete enough to
    # reliably slow the delivery down; openai_tts_speed below is the
    # harder, API-level lever for the same goal, since instructions is
    # only ever a soft steer.
    openai_tts_instructions: str = (
        "Speak as Bede, an elderly Benedictine monk from Southern England. "
        "Warm and gentle, but speak at a slow, deliberate, unhurried pace with clear, distinct diction — "
        "leave real space between phrases, never rushed or run together. The quiet, measured cadence of "
        "someone used to contemplation and reading aloud, never brisk or robotic. Gentle authority, softly "
        "spoken."
    )
    # OpenAI TTS's own speed parameter (0.25-4.0, API default 1.0) — a hard
    # lever on pacing, unlike `instructions` above which is only ever a
    # soft steer the model can drift from. Slightly under 1.0 is what
    # actually delivers "unhurried and clear" reliably, turn after turn.
    openai_tts_speed: float = 0.9

    # ── Post-session diagnostic email (optional) ─────────────────────────────
    # Lets a parent (or a demo visitor) get Bede's end-of-session notes
    # emailed to them via Resend. The address is used for exactly one send
    # and is never written to the database or the audit log — see
    # services/email_service.py and routers/tutor.py's /email-summary.
    # Leave RESEND_API_KEY unset to disable the feature entirely.
    resend_api_key: str = ""
    # Whether a parent may email the end-of-session notes at all (owner
    # ruling 2026-12-05, docs/DECISIONS.md entry 53). The notes describe a
    # child's lesson and leave this computer for Resend, so they are off
    # unless chosen: a new configuration writes no line and gets False, and
    # a line already in .env is kept by the setup wizard on a re-run.
    # Safety alerts are a separate path (core/audit.py, the safeguarding
    # alert) and do not read this. Forced off under BEDE_OFFLINE_INSTALLATION.
    session_notes_email_enabled: bool = False
    # Must be a verified sending address/domain in your Resend account.
    resend_from_address: str = DEFAULT_RESEND_FROM_ADDRESS
    # Sample qualification ONLY (docs/SAMPLE_QUALIFICATION.md): send the
    # same Resend-shaped request to a mail sink on THIS machine instead of
    # api.resend.com, so the real invite route's email can be captured on
    # sample data. Empty (the default) is Resend, byte for byte. Only a
    # loopback http(s) URL is accepted, and any value is refused when
    # PRODUCTION=true — see reject_mail_endpoint_outside_loopback below.
    resend_api_base_url: str = ""

    # ── The parent's own address (optional) ───────────────────────────────────
    # Where this install sends its security alerts (core/audit.py's anomaly
    # watch), its backend-failure and flagged-file alerts, and an adult's
    # sign-in link. Reuses the Resend setup above; unset sends none of them.
    # It is never used for a child who may be telling Bede about harm: a family
    # gets no safeguarding email (services/safeguarding_alerts.py).
    parent_email: str = ""
    # Added to the crisis reply a child sees. The defaults are United States
    # services and say so, because an install does not know what country it is
    # in. Checked 2026-12-28 on 988lifeline.org, childhelphotline.org and
    # childwelfare.gov (Spanish: press 2, or text AYUDA). An install elsewhere
    # sets its own; empty adds nothing.
    child_helpline: str = (
        "In the United States, you can call or text 988, or call Childhelp at 1-800-422-4453, at any time. "
        "If you are in danger right now, call 911.")
    # The Spanish is Mexican (docs/LOCALIZATION.md) and is read in both
    # countries, so it names both. Línea de la Vida: free, all day, every day,
    # checked 2026-12-28 on gob.mx/conasama and gob.mx/salud; DIF Nacional
    # gives 911 for a child in danger (gob.mx/difnacional).
    child_helpline_es: str = (
        "En México puedes llamar gratis a la Línea de la Vida, al 800 911 2000. En Estados Unidos puedes llamar "
        "al 988 y marcar 2, mandar la palabra AYUDA al 988, o llamar a Childhelp al 1-800-422-4453. Todas "
        "contestan a cualquier hora. En los dos países, si estás en peligro ahora mismo, llama al 911.")
    # Where a possible safety concern goes in SCHOOL MODE: a teacher-led
    # session (the educator role) or any session on a campus-licensed
    # deployment (BEDE_LOCATION_ID set). The school designates this address
    # for its own safeguarding route. Empty (the default) sends no email in
    # school mode; it never falls back to PARENT_EMAIL, which on a school
    # deployment is the operator's address. The concern is always in the
    # audit log either way. The patterns in services/touch_concern.py are only
    # recorded, even with an address set. See services/safeguarding_alerts.py.
    school_safeguarding_email: str = ""

    # ── Beta feedback (optional) ────────────────────────────────────────────────
    # Where CX/UX/content-quality feedback submitted via POST /feedback (any
    # authenticated role — parent, child, or a public demo visitor) is routed.
    # This is the operator's own inbox, deliberately separate from PARENT_EMAIL
    # above (a family's own address) — reuses the same Resend setup. Leave
    # unset to disable the feature entirely (POST /feedback returns 404).
    feedback_email: str = ""
    # Where a "plans" category submission goes instead of feedback_email — a
    # real lead asking about pricing or an onboarding call (site/index.html's
    # #request-a-call form, and the demo's own quota-exceeded "interested in
    # plans" prompt) isn't ordinary product feedback and shouldn't land in
    # the same inbox as a bug report. Leave unset and every category,
    # "plans" included, keeps going to feedback_email like before — this is
    # additive, not a second thing to configure.
    sales_email: str = ""

    # ── Auth ───────────────────────────────────────────────────────────────────
    secret_key: str = "dev-secret-CHANGE-IN-PRODUCTION-must-be-32-chars-min"
    # Optional independent secret for the public demo's identity domain
    # (core/identity.py, P10). Left empty, the demo's signing key is derived
    # from secret_key — domain-separated, so a demo token can never be
    # replayed as a parent token, but not key-isolated. Set this on the
    # public demo instance, where the operator holds third parties' data and
    # a SECRET_KEY compromise should not also reach family deployments.
    demo_secret_key: str = ""
    # Accept tokens issued before identity domains existed (no domain header,
    # signed with raw secret_key). It existed so the 2026-08-03 deploy of P10
    # did not sign families out mid-lesson; every such token expired within
    # 8 hours of that deploy, so it now accepts nothing a normal token would
    # not and only keeps a second verification path alive. Off by default
    # since 2026-11-28; an operator upgrading straight from a pre-August
    # release can set it true for one day.
    legacy_token_grace: bool = False
    # How long a management-plane elevation lasts (core/elevation.py, P8).
    # Absolute from the moment of elevation, not a sliding window on use — a
    # sliding window would let one password entry hold administrator rights
    # for the whole session as long as someone kept clicking.
    elevation_ttl_minutes: int = 10
    # How old the last complete backup may be before Parent Setup and the Bede
    # Installer say so. The family guide asks for one every week, so 14 days is
    # one missed week: a family that keeps to the guide never sees the notice,
    # and one that stopped learns of it before a month of work is at risk.
    # A number that makes no sense is read as 14: a reminder must never be what
    # stops Bede from starting.
    backup_reminder_days: int = 14

    @field_validator("backup_reminder_days", mode="before")
    @classmethod
    def _reminder_days_or_the_default(cls, value):
        text = str(value).strip()
        return int(text) if re.fullmatch(r"[1-9][0-9]{0,2}", text) and int(text) <= 365 else 14

    # Whether this installation's backup action tells Bede about each finished
    # backup (scripts/snapshot/snapshot.sh does; the Windows window does not).
    # Where it does not, Parent Setup says nothing about backups rather than
    # something false. packaging/bundle/start.sh writes it.
    backups_recorded: bool = False
    # Whether the elevation is actually ENFORCED on the management plane.
    #
    # Defaults ON as of 2026-08-04. It shipped OFF for a deliberate, temporary
    # reason — the backend half was complete and tested, but homeschool-
    # tutor's API client called these endpoints from ~30 separate raw
    # fetch() sites with no interceptor, so a parent opening Parent Setup
    # would have gotten an unexplained error on every management action.
    # ElevationPrompt.tsx (mounted once at the app root, next to
    # GlobalAuthInterceptor) closes that gap: it wraps window.fetch, catches
    # the 403 an unelevated call returns, prompts for the password (+ TOTP if
    # enrolled), and retries the original request once — no individual call
    # site needs to know elevation exists. With it on, an operator upgrading
    # an existing self-hosted deployment sees one new prompt the first time
    # they open the audit log or a similar management action, then nothing
    # again for elevation_ttl_minutes. Set this false to opt back out — e.g.
    # a deployment driving the API directly with no frontend at all. GET
    # /admin/status reports the current posture either way.
    elevation_enforced: bool = True
    # Written by setup when it never asked anyone for a password: password
    # sign-in is closed from the first start, and the adult sets up a passkey
    # or PIN from the one-time link instead.
    bede_passwordless_setup: bool = False
    algorithm: str = "HS256"
    # Parent sessions: up to 8h (full school day). Child: 4h (single session).
    access_token_expire_minutes: int = 480
    child_token_expire_minutes: int = 240

    # Single-family credentials (set via env — never hardcoded in code)
    parent_password: str = "change-me-parent"
    child_pin: str = "0000"
    # Explicit operator opt-in. Bede's legacy shared child PIN is NOT safe
    # across unrelated institutional learners. Classroom pilot mode disables
    # child-PIN sessions and requires supervised, MFA-authenticated educators.
    educator_pilot_enabled: bool = False
    # School-owned domain. Blank disables educator passkey invitation delivery.
    educator_institution_email_domain: str = ""
    # Exact owner-approved organizational addresses for sample pilot setup.
    # Comma-separated; empty by default. Not a campus entitlement or login grant.
    educator_bootstrap_emails: str = ""
    # Signed campus entitlement binds this instance to its physical location.
    bede_location_id: str = ""

    # ── Public demo mode (optional) ────────────────────────────────────────────
    # Empty by default: the public demo is entirely disabled unless a
    # deployment deliberately sets DEMO_PIN. Meant only for a dedicated public
    # demo deployment, never a family's real instance. DEMO_PIN is no longer a
    # credential anyone types — it's purely the on/off switch for the whole
    # public demo (POST /auth/demo-code is 404 when this is empty). The
    # visitor's actual login is a self-service, one-time 6-digit code (see
    # core/demo_code_session.py), which issues a short-lived, rights-
    # restricted token against one fixed server-defined student config, never
    # the real parent_password/child_pin. Each generated code is independent,
    # so concurrent visitors never collide with each other.
    demo_pin: str = ""
    demo_student_name: str = "Guest"
    demo_grade: str = "4"
    demo_grade_stage: str = "3-5"
    # Capped by message count instead of a hard session length (see
    # core/demo_code_session.py) — this expiry is just a backstop so a
    # generated token can't be replayed forever if leaked/copied.
    demo_code_token_expire_minutes: int = 120

    # ── Per-IP rate limits (requests per minute per client IP) ────────────────
    # Enforced by core/middleware.py's RateLimitMiddleware. The defaults suit
    # a family LAN and ordinary public-demo traffic. Raise them via env vars
    # (RATE_LIMIT_AUTH_PER_MINUTE, RATE_LIMIT_API_PER_MINUTE,
    # RATE_LIMIT_VOICE_PER_MINUTE) for an event where many visitors share one
    # public IP — a conference room's Wi-Fi looks like a single very chatty
    # client to a per-IP limiter. Takes effect on restart; no code edit.
    # Audit-log retention (core/audit.py's purge_audit_log, COPPA readiness
    # C-18). AUDIT_RETENTION_DAYS: audit rows older than this are deleted.
    # 365 is a placeholder default pending an owner decision, recorded in
    # docs/RETENTION_POLICY.md. AUDIT_IP_TRUNCATE_DAYS: after this many days a
    # row's stored IP is replaced by a keyed pseudonym and its user-agent is
    # cleared; the event itself is kept.
    audit_retention_days: int = Field(default=365, ge=1)
    audit_ip_truncate_days: int = Field(default=30, ge=1)
    rate_limit_auth_per_minute: int = 10
    rate_limit_api_per_minute: int = 120
    rate_limit_voice_per_minute: int = 20
    # Separate, more generous bucket for the mechanics of an ALREADY-started
    # streaming-transcription session (POST /voice/stream/{id}/chunk|finish,
    # GET /voice/stream/{id}/events) — see RateLimitMiddleware's own comment
    # for why these must not share rate_limit_voice_per_minute with new
    # session starts. RATE_LIMIT_VOICE_STREAM_SESSION_PER_MINUTE env var.
    rate_limit_voice_stream_session_per_minute: int = 120
    # Separate bucket for /auth/recovery/* specifically — a locked-out parent
    # who just exhausted rate_limit_auth_per_minute failing their password is
    # exactly the person who needs recovery next; sharing one "auth" bucket
    # meant the login attempts that trip parent_lockout.py also 429'd their
    # very next call to GET /auth/recovery/methods, and the frontend
    # (AccountRecovery.tsx) had no way to tell that transient 429 apart from
    # "recovery isn't configured on this instance" — see docs/SECURITY.md.
    # RATE_LIMIT_ACCOUNT_RECOVERY_PER_MINUTE env var.
    rate_limit_account_recovery_per_minute: int = 10
    # Own bucket for POST /tutor/speak. A reply is now spoken a sentence at a
    # time, while it streams (useTextToSpeech's openSpeechStream), so one
    # long reply can be a dozen speak requests; sharing "api" let a talkative
    # lesson eat the budget its own next turn needed, and the reverse.
    # RATE_LIMIT_SPEAK_PER_MINUTE env var.
    rate_limit_speak_per_minute: int = 240

    # How long the household tutor's moderation check may take before the
    # message counts as UNCHECKED (docs/DECISIONS.md entry 51). An unchecked
    # message never reaches the tutor, so this limit is a limit on how slow the
    # classifier may be before lessons stop. 3 seconds suits a cloud model. A
    # slower local model (a Mac mini running a 14B-24B model) may need more:
    # measure it (docs/PROVIDER_ADAPTERS.md) and raise this. Never a way to
    # skip the check. MODERATION_TIMEOUT_SECONDS env var, 1.0 to 20.0.
    moderation_timeout_seconds: float = Field(default=3.0, ge=1.0, le=20.0)

    # ── Sandbox mode (optional, parent-only) ──────────────────────────────────
    # An extra PIN — same "empty = disabled" pattern and strength rules as
    # DEMO_PIN — that unlocks a direct-answer chat with Bede for testing and
    # exploration (routers/sandbox.py). Unlike DEMO_PIN, this doesn't grant a
    # separate login/role: it's an additional check layered on top of an
    # *already-authenticated parent session* (require_parent), so it reuses
    # all of parent auth's existing security rather than duplicating it.
    # Nothing said in the sandbox is ever written to the database — no
    # narration assessments, no session records, no audit-logged content.
    sandbox_pin: str = ""
    # Written by scripts/check_disk_encryption.sh on the host; shown to the
    # parent in admin status. "on", "off", "unknown" or "" (never checked).
    bede_disk_encryption: str = ""
    bede_encryption_waiver_at: str = ""

    # ── External MCP servers, for the parent sandbox ONLY ─────────────────────
    # Lets a parent connect their own MCP servers (a book library, a file
    # server) so Bede can consult them while the parent is testing ideas in
    # "Ask Bede". OFF by default and deliberately hard to turn on by accident:
    # BOTH the flag and a non-empty server list are required.
    #
    # This is the only place in Bede where content from outside this process
    # can reach model context, which is why it is confined to the parent
    # sandbox and can never reach a child's tutoring session. That confinement
    # is structural, not a setting: TUTOR_TOOLS contains only internal-trust
    # tools (services/tool_registry.py), and stream_sandbox_response takes
    # external tools as an explicit per-call argument that only the
    # parent-authenticated route passes. See services/mcp_client.py and
    # docs/MCP.md.
    mcp_external_enabled: bool = False
    # JSON list of {"name": "...", "url": "..."} — an MCP server speaking the
    # Streamable HTTP transport, reachable from the API container. Bede never
    # spawns a subprocess for this: the API container runs read_only with
    # cap_drop ALL, and launching arbitrary local commands from it would be a
    # far larger change to the deployment's threat model than an outbound HTTP
    # call to an address the parent named.
    mcp_external_servers: str = ""
    mcp_external_timeout_seconds: float = 10.0

    # ── Locuto local-IPC listener (services/locuto_ipc/) ──────────────────────
    # Bede's half of a proposed on-device connector to agnusdei-ai/locuto's
    # own client — see docs/LOCUTO_CONNECTOR_DECISIONS.md and Locuto's
    # docs/bede-ipc-spec.md (the single canonical wire spec; nothing in this
    # codebase duplicates it). ON by default — Bede is meant to interoperate
    # with a paired Locuto installation out of the box, and the listener's
    # own v1 registers zero capabilities (see capabilities.py), so a
    # deployment that never pairs with Locuto is unaffected either way: the
    # socket accepts a handshake but every real capability is refused.
    # Still a real, deliberate switch a deployer can set to `false` at
    # install time (or any time after, restart required — see below) to
    # disable the listener outright. Runs as its own separate process
    # (`python -m services.locuto_ipc`), not inside the main FastAPI app;
    # a False value here means that process never binds the socket, which
    # is also this listener's kill-switch (bede-ipc-spec.md §7) — see
    # services/locuto_ipc/server.py's own docstring for why this is
    # restart-based rather than live, and for why the process stays up
    # (rather than exiting) while disabled.
    # Defaults FALSE. v1's capability registry is empty, so an enabled
    # listener can answer nothing; docker-compose.yml additionally gates the
    # container behind the `locuto` profile, and both must be turned on to
    # run it. See that file's own comment for why this is gated rather than
    # repaired.
    locuto_ipc_enabled: bool = False
    # bede-ipc-spec.md §2: a Unix domain socket, never TCP even on loopback.
    # Default path sits under the api container's one writable location
    # (docker-compose.yml's `/tmp:size=64m,mode=1777` tmpfs) — a real
    # household deployment bind-mounts this directory to a host-visible
    # path so a native Locuto process can reach it; see docker-compose.yml's
    # own comment on the locuto-ipc service for the full reasoning.
    locuto_ipc_socket_path: str = "/tmp/bede-locuto/locuto.sock"

    # ── Parent MFA: FIDO2 security key (YubiKey, etc.) + TOTP ─────────────────
    # Empty rp_id disables WebAuthn entirely (same "empty = disabled" pattern
    # as DEMO_PIN) — a family only needs to set these if they want to enroll a
    # hardware key. Must be the exact domain the tablets/browsers use to reach
    # this deployment (no scheme/port) — WebAuthn refuses to verify otherwise.
    webauthn_rp_id: str = ""
    webauthn_rp_name: str = "Bede"
    webauthn_origin: str = ""
    # TOTP has no domain-binding requirement, so it's always available — no
    # separate enable flag needed, enrollment itself is the opt-in.
    totp_issuer: str = "Bede Homeschool"
    # Short-lived — just long enough for the parent to complete their second
    # factor right after the password check.
    mfa_pending_token_expire_minutes: int = 5

    # COPPA readiness (docs/COPPA_READINESS_CHECKLIST.md, C-22 and C-23).
    # Hosted-deployment profile. Default off: a self-hosted household keeps
    # today's sign-in exactly. When on:
    #   - a parent password alone never opens a session unless a second
    #     factor is enrolled (routers/auth.py refuses, and hands back an
    #     enrollment-only token so the parent can enroll), and
    #   - a child's correct PIN is accepted only from a device a parent has
    #     approved (routers/auth.py's ChildDevicePairing gate).
    # Enabling it is an operator decision; see docs/COPPA_OPERATOR_PROFILE.md.
    hosted_profile: bool = False

    # ── Database ──────────────────────────────────────────────────────────────
    # asyncpg-compatible PostgreSQL URL.
    # Neon example: postgresql+asyncpg://user:pass@host/db?ssl=require
    database_url: str = ""
    # SQLAlchemy connection pool for that database (core/database.py's
    # _build_engine). The engine holds DB_POOL_SIZE connections open and opens
    # up to DB_MAX_OVERFLOW more under load; a request beyond both waits for a
    # free one. Default 20 + 20 (owner decision 2026-11-28): the capacity run
    # (docs/CAPACITY.md) found the old 5 + 5 failing at 10 concurrent learners
    # and 20 + 20 passing. Keep the sum (40) below the server's
    # max_connections; Postgres ships with 100.
    db_pool_size: int = Field(default=20, ge=1, le=100)
    db_max_overflow: int = Field(default=20, ge=0, le=100)
    # True when a separate migrator (core/db_migrate.py, docker-compose.yml's
    # `migrate` service) owns the schema and has already run, so the API runs
    # no DDL at startup and may connect as a runtime role (bede_app) that has
    # no right to. False (the default) keeps the single-user behavior every
    # developer, test and older deployment has: the API creates missing tables
    # itself. docker-compose.yml pins it true for the api service.
    db_schema_managed_by_migrator: bool = False

    # ── Encryption at rest ─────────────────────────────────────────────────────
    # MASTER_SECRET is used to derive the Key Encryption Key.
    # Change this only with a key rotation procedure (see core/encryption.py).
    master_secret: str = "change-me-master-secret-32-chars-min"

    # ── Voice verification thresholds (cosine similarity, 0–1) ───────────────
    # Tune these per deployment. MFCC scores run ~0.05 lower than resemblyzer.
    voice_threshold_high: float = 0.82    # auto-pass
    voice_threshold_medium: float = 0.68  # parent override available

    # ── Speech-to-text backend (services/transcription.py) ───────────────────
    # "local" runs faster-whisper in this process — the default, and the only
    # correct answer for a family's self-hosted instance, where the entire
    # point is that a child's voice never leaves the LAN. "openai" sends the
    # audio to OpenAI's transcription API instead.
    #
    # This is NOT a speed or accuracy knob, it is a deployment-shape one, and
    # it exists because of a measured memory failure. faster-whisper's
    # ctranslate2 backend opportunistically imports torch the moment torch is
    # present in the environment, and torch costs ~480MB of RSS on import
    # alone — measured at 642MB warmed against Render's 512MB free-tier web
    # service cap, which OOM-killed bede-demo-api and took every in-flight
    # voice session down with it (see docs/DEMO_HOSTING.md's memory section
    # and docs/VOICE_SETUP.md). On "openai" nothing here ever imports
    # faster_whisper, so torch never loads and that entire cost disappears.
    #
    # The public demo already sends the conversation to OpenAI and already
    # uses OpenAI for TTS, so on THAT deployment local transcription was
    # buying a privacy property the deployment does not claim. A self-hosted
    # family's instance does claim it, which is why the default stays "local"
    # and, since the owner ruling of 2026-11-30, only the public demo
    # (BEDE_DEPLOYMENT=public_demo) may choose "openai": a product install is
    # refused at boot (reject_unusable_transcription_provider). Switching this
    # is a disclosure change wherever the deployment publishes one — see
    # docs/VENDOR_DATA_FLOW.md.
    transcription_provider: str = "local"
    # Which OpenAI transcription model to use when transcription_provider is
    # "openai". gpt-4o-mini-transcribe is the cheap, fast one and is more than
    # adequate for short child utterances; whisper-1 is the older endpoint.
    openai_transcription_model: str = "gpt-4o-mini-transcribe"

    # ── Speech-to-text concurrency (services/transcription.py) ───────────────
    # faster-whisper's CPU inference is itself internally multi-threaded
    # (CTranslate2 uses all available cores by default for one call) — running
    # more than one transcription pass at a time doesn't parallelize cleanly,
    # it makes every concurrent pass fight the others for the same cores.
    # Each hold-to-talk press opens its own streaming-transcription session
    # (services/streaming_transcription.py), and a rapid press/release/press
    # sequence — or several tablets' turns landing close together — can leave
    # more than one session's worker mid-inference at once with nothing
    # limiting it, so passes pile up and get progressively slower rather than
    # queueing cleanly. VOICE_TRANSCRIPTION_MAX_CONCURRENCY caps how many
    # transcribe_audio() calls run at once app-wide (a semaphore, not a
    # thread-pool size) — extra callers wait their turn instead of competing.
    # 1 is the safe default for the single-vCPU-ish tiers this app typically
    # runs on; a deployment with real CPU headroom (more cores, a bigger
    # instance) can raise it to let genuinely-concurrent turns from different
    # tablets overlap. See docs/VOICE_SETUP.md's transcription-delay section.
    # faster-whisper model size for voice input. "base" is a fine CPU default
    # for English; "small" is materially better for Spanish (and other
    # non-English locales) at roughly 3x the compute. Deployments teaching in
    # Spanish should consider setting WHISPER_MODEL_SIZE=small — see
    # docs/VOICE_SETUP.md. Valid: tiny, base, small, medium, large-v3.
    whisper_model_size: str = "base"
    # Decoding strategy. faster-whisper's own default is 5 (beam search);
    # 1 is greedy and several times faster, which matters because every
    # partial pass re-transcribes the whole buffer (faster-whisper has no
    # incremental mode). Raise it only if accuracy is the complaint and
    # latency is not.
    whisper_beam_size: int = 1
    # Skip silence instead of decoding it. Off by default on purpose: VAD can
    # clip a child who answers quietly, and losing a word is worse than
    # waiting for it. See docs/VOICE_SETUP.md.
    whisper_vad_filter: bool = False
    # Stop computing live partial transcripts once a hold passes this many
    # seconds of audio. Every pass re-transcribes the whole buffer, so
    # partials get quadratically more expensive the longer a child talks,
    # while also getting staler. 0 disables the cap (always compute partials).
    voice_partial_max_seconds: float = 25.0

    voice_transcription_max_concurrency: int = 1

    # ── Practice Coach upload scanner (optional) ──────────────────────────────
    # clamd endpoint, unix:///path/to/clamd.ctl or loopback tcp://127.0.0.1:3310 (any other host is refused at boot). Empty (the
    # default) means no external scan. When set, an unreachable scanner REFUSES
    # the upload rather than skipping the scan. See docs/PRACTICE_COACH.md.
    practice_scanner_url: str = ""

    # Practice Coach may send worksheet page images to the household's CLOUD AI
    # provider when no local model is configured. On by default (owner ruling
    # 2026-11-04): each upload still needs the parent's tick naming that
    # provider, the request is pinned to that one provider, and only the
    # re-encoded page images go (no learner id, roster or file metadata). Set
    # false to keep photo reading local-model only. Enforced in the one routing
    # choke point (services/practice/extract.py), so a direct API request cannot
    # bypass it.
    practice_cloud_reading_enabled: bool = True

    # Whether Practice Coach exists on this installation at all: photographed
    # quizzes, drafted quizzes, teacher quiz keys, and practice delivered to a
    # child. On by default (issue #763). False makes every /practice route
    # answer 403 practice_coach_disabled (routers/practice.py) and hides the
    # cards in the app (GET /practice/status). Turning it off deletes nothing.
    # Turning it on changes no approval, consent or routing rule: each upload
    # still needs its own tick, and a set still reaches a child only after a
    # parent approves it. Asked by the setup wizard and setup.sh.
    practice_coach_enabled: bool = True
    #: Essay Studio (docs/ESSAY_STUDIO.md). When false, drafts are kept only in
    #: this process's memory for the sign-in that wrote them, never in the
    #: database, and the studio says so before writing begins.
    essay_studio_save_drafts: bool = True
    #: The one off-switch for Bede-judged lesson check-ins in evidence engines
    #: added by the learning-evidence coverage work (first: Logic's
    #: record_logic_evidence; History's record_history_evidence, whose Progress
    #: row also hides when off; also picture study, and music's grades 9-12
    #: band). On by default (owner ruling 2026-12-10); off, the check-in note
    #: never reaches the prompt and the tool is refused at dispatch, and
    #: picture study writes nothing and shows no Progress row (its summary
    #: answers area_switched_off). Music for K-8 is not behind it.
    #: Code-checked practice rounds record either way.
    new_evidence_engines_enabled: bool = True
    # One direct verdict on a child's answer before the reply, where code has
    # none (services/answer_judge.py). It costs one more model call a turn.
    answer_judge_enabled: bool = True

    # Curriculum Intelligence (services/curriculum/). Off by default; the
    # installers write CURRICULUM_ENGINE_ENABLED=true only on an explicit
    # opt-in. services/curriculum/flag.py reads the environment itself; this
    # field exists so a value set in .env reaches the container (compose
    # passes it) and so a misspelled value fails at boot instead of quietly
    # meaning off. Turning it on approves no content: every rights and review
    # gate in that package still applies.
    curriculum_engine_enabled: bool = False
    # Accepted original student instruction is available in every delivery.
    # An explicit false remains an operator kill switch. This is independent
    # of institutional corpus promotion and does not select a course for a learner.
    bede_grade8_curriculum_enabled: bool = True
    # Reviewed original Grades 9-12 student instruction, same contract: available
    # by default, an explicit false is an operator kill switch, never corpus promotion.
    bede_upper_curriculum_enabled: bool = True

    @field_validator("curriculum_engine_enabled", mode="before")
    @classmethod
    def _curriculum_flag_words(cls, value):
        if isinstance(value, bool):
            return value
        word = str(value).strip().lower()
        if word in CURRICULUM_FLAG_TRUE_VALUES:
            return True
        if word in CURRICULUM_FLAG_FALSE_VALUES:
            return False
        raise ValueError(
            f"CURRICULUM_ENGINE_ENABLED={value!r} is not understood; use true or false"
        )

    # ── Diagnostic engine (optional) ──────────────────────────────────────────
    # On by default — this is what powers the end-of-session "Math Skill
    # Growth" before/after report (services.diagnostic.get_session_growth,
    # wired into generate_session_summary). Still only ever the derived
    # deltas (skill_id, prior->posterior, probe_id, model_used, timestamp),
    # never a transcript or probe text — same privacy class as
    # NarrationAssessment (docs/diagnostic/DIAGNOSTIC_ENGINE_DESIGN.md §5.3).
    # When False, only the encrypted MasteryProfile vector is written;
    # DiagnosticEvidenceLog stays empty and session summaries fall back to
    # not mentioning skill growth at all (no data to report it from).
    diagnostic_evidence_log_enabled: bool = True

    # Whether a child's mastery estimate is kept between sessions.
    #
    # True (the default, and today's behaviour byte for byte) stores the
    # encrypted vector in MasteryProfile, so the estimate accumulates
    # across weeks and the Progress page can show a term's picture.
    #
    # False runs the same diagnostic and reports the same summary, but
    # holds the estimate in memory for the session only
    # (services/diagnostic_session.py) and never writes it down. Nothing
    # describing the child survives the sitting.
    #
    # This is a deployment-wide privacy posture rather than a per-child
    # setting, deliberately: it should be a property of the software a
    # family installed, not a checkbox to remember for each student, and
    # one sibling having a retained psychological profile while another
    # does not is a hard thing to explain and an easy thing to get wrong.
    #
    # The trade is real and is not hidden: an estimate becomes reliable
    # through accumulation, and a single sitting produces evidence in
    # roughly the same range as CALIBRATION_THRESHOLD itself, so families
    # on this setting will see "still getting to know your learner" more
    # often. See docs/diagnostic/EPHEMERAL_DIAGNOSTIC_SPEC.md.
    retain_mastery_profiles: bool = True

    # ── Install-time custodian acknowledgement (core/consent.py) ──────────────
    # Written by the installers when the person installing Bede reads the
    # family notice and confirms they are the operator and custodian of the
    # children's records. Valid only when the hash equals the current notice
    # hash and the time (ISO-8601 UTC) is not in the future. Hosted or pilot
    # deployments never set these. Wording and sufficiency are for counsel.
    consent_install_ack_hash: str = ""
    consent_install_ack_at: str = ""

    # ── Demo interaction-pattern analysis (optional) ──────────────────────────
    # On by default for demo sessions only (never parent/child production) —
    # structural signals only (which tools fired, turn counts, subject
    # completions), never conversation content. Disclosed in the demo's own
    # consent copy (demo/src/App.tsx). See services/interaction_signals.py.
    interaction_signal_logging_enabled: bool = True

    # ── CORS ──────────────────────────────────────────────────────────────────
    # Explicit whitelist — no wildcards
    cors_origins: str = "http://localhost:5173,http://localhost:80"

    # ── Production flags ───────────────────────────────────────────────────────
    # Set to "true" in production to disable /docs and /redoc
    disable_api_docs: str = "false"
    # Set to "true" in Docker to enforce HTTPS-only cookie flags
    production: str = "false"

    # ── License ─────────────────────────────────────────────────────────────
    # Required once PRODUCTION=true, unless this is the public demo (see
    # is_demo_deployment / reject_missing_or_invalid_license_in_production
    # below) — an offline-verifiable certificate issued by scripts/issue_license.py.
    # See core/licensing.py and docs/PRODUCTION_SETUP.md#licensing.
    license_key: str = ""

    # ── License server (optional) ───────────────────────────────────────────
    # Base URL of the license server (the checkout/issuance service). When
    # set, this instance registers itself once (POST /v1/activate with the
    # applied license key and this install's random install_id) and then
    # revalidates daily (POST /v1/validate) in a background task, so a
    # renewal or revocation reaches a running instance without the family
    # re-pasting a key — see core/license_heartbeat.py. Contact failures are
    # never fatal: the last successful answer is cached (tamper-evidently)
    # and honored for a 30-day offline grace before the instance falls back
    # to the gated mode.
    #
    # Empty (the default) is a permanent opt-out and byte-for-byte today's
    # behavior: licenses verify fully offline against the embedded public
    # key and NOTHING is ever sent anywhere — no activation, no heartbeat,
    # no outbound license traffic of any kind. This is asserted as code in
    # tests/test_license_heartbeat.py (the opt-out path provably issues zero
    # HTTP requests). See docs/PRODUCTION_SETUP.md#licensing.
    license_server_url: str = ""

    # Both sets now live in core/pin_policy.py rather than here, because the
    # setup wizard has to enforce exactly the same rule at the moment a
    # parent types a value, and it cannot import this module (it runs in a
    # pydantic-free container). While these lists lived here alone, the
    # wizard accepted the published example PIN, wrote it to .env, and the
    # API then refused to boot on it — see that module's docstring.
    _WEAK_SECRETS = WEAK_PLACEHOLDER_SECRETS

    # Kept separate from _WEAK_SECRETS (which is also checked against
    # SECRET_KEY/PARENT_PASSWORD/MASTER_SECRET) rather than merged into it:
    # "602656" isn't inherently weak as a general secret — pin_is_strong()
    # alone would happily accept it, since it's a real, non-sequential,
    # non-repeating 6-digit PIN. It's a liability specifically as a PIN,
    # because it was this repo's own published sample value. A shared set
    # would have also rejected it as a perfectly reasonable
    # PARENT_PASSWORD/SECRET_KEY/MASTER_SECRET, which there's no security
    # reason to do.
    _WEAK_CHILD_PINS = PUBLISHED_EXAMPLE_PINS

    # SECRET_KEY/MASTER_SECRET: matches the dev-default placeholders' own
    # "-32-chars-min" naming — SECRET_KEY signs every JWT (core/security.py),
    # MASTER_SECRET derives the encryption key hierarchy (core/encryption.py).
    # PARENT_PASSWORD: the same minimum setup.sh and scripts/setup_wizard/
    # wizard.py already enforce interactively — this is the corresponding
    # boot-time check for a deployment whose .env was hand-edited afterward
    # (e.g. during incident-response containment, docs/INCIDENT_RESPONSE.md)
    # rather than created through either wizard. Both are the module-level
    # MIN_SECRET_LENGTH/MIN_PASSWORD_LENGTH above — also reused by
    # core/parent_credential.py's in-app password change/recovery flow.

    @model_validator(mode="after")
    def reject_unsupported_locale(self) -> "Settings":
        """Fail fast on a typo'd or not-yet-onboarded LOCALE value rather
        than silently falling back to English — a deployment operator
        setting LOCALE=espanol or LOCALE=ES (case mismatch) deserves a clear
        startup error, not a family that thinks they configured Spanish and
        never notices Bede is still speaking English."""
        if self.locale != "en" and self.locale not in SUPPORTED_LOCALES:
            supported = ", ".join(sorted(SUPPORTED_LOCALES))
            raise ValueError(
                f"LOCALE={self.locale!r} is not supported — use 'en' or one of: {supported}"
            )
        return self

    @model_validator(mode="after")
    def reject_demo_pin_reuse(self) -> "Settings":
        """A demo PIN that matches a real credential would let the low-rights
        demo role double as real family access, or vice versa — reject that
        regardless of production mode, since it's a correctness bug, not just
        a weak-default hygiene issue. Same reasoning for SANDBOX_PIN, which
        would otherwise let someone who only knows the child's PIN talk their
        way into the direct-answer sandbox by guessing it matches."""
        if self.demo_pin and (
            matches_env_secret(self.demo_pin, self.parent_password)
            or matches_env_secret(self.demo_pin, self.child_pin)
        ):
            raise ValueError("DEMO_PIN must not match PARENT_PASSWORD or CHILD_PIN")
        if self.sandbox_pin and (
            matches_env_secret(self.sandbox_pin, self.parent_password)
            or matches_env_secret(self.sandbox_pin, self.child_pin)
            or (self.demo_pin and hmac.compare_digest(self.sandbox_pin, self.demo_pin))
        ):
            raise ValueError("SANDBOX_PIN must not match PARENT_PASSWORD, CHILD_PIN, or DEMO_PIN")
        return self

    @model_validator(mode="after")
    def reject_weak_defaults_in_production(self) -> "Settings":
        if not self.is_production:
            return self
        problems = []
        if self.secret_key in self._WEAK_SECRETS:
            problems.append("SECRET_KEY is set to the default dev value")
        elif len(self.secret_key) < MIN_SECRET_LENGTH:
            problems.append(
                f"SECRET_KEY must be at least {MIN_SECRET_LENGTH} characters — "
                "it signs every JWT (core/security.py)"
            )
        if self.parent_password in self._WEAK_SECRETS:
            problems.append("PARENT_PASSWORD is set to the default dev value")
        elif not is_hashed(self.parent_password) and len(self.parent_password) < MIN_PASSWORD_LENGTH:
            problems.append(
                f"PARENT_PASSWORD must be at least {MIN_PASSWORD_LENGTH} characters — "
                "the same minimum setup.sh and the setup wizard already enforce interactively"
            )
        if self.child_pin in self._WEAK_SECRETS or self.child_pin in self._WEAK_CHILD_PINS:
            problems.append("CHILD_PIN is set to the default dev value")
        elif not is_hashed(self.child_pin) and not pin_is_strong(self.child_pin):
            problems.append(
                f"CHILD_PIN must be {MIN_PIN_LENGTH}+ digits and not an easily-guessable pattern "
                "— no sequential run (123456, 654321), repeated block (111111, 123123, 121212), "
                "or palindrome (669966). Repeated digits are fine otherwise, so long as the PIN isn't one of those shapes"
            )
        if self.demo_pin and not pin_is_strong(self.demo_pin):
            problems.append(
                f"DEMO_PIN must be {MIN_PIN_LENGTH}+ digits and not an easily-guessable pattern "
                "— no sequential run (123456, 654321), repeated block (111111, 123123, 121212), "
                "or palindrome (669966). Repeated digits are fine otherwise, so long as the PIN isn't one of those shapes — "
                "it's shared with the public, so it deserves the same bar as CHILD_PIN"
            )
        if self.sandbox_pin and not is_hashed(self.sandbox_pin) and not pin_is_strong(self.sandbox_pin):
            problems.append(
                f"SANDBOX_PIN must be {MIN_PIN_LENGTH}+ digits and not an easily-guessable pattern "
                "— no sequential run (123456, 654321), repeated block (111111, 123123, 121212), "
                "or palindrome (669966). Repeated digits are fine otherwise, so long as the PIN isn't one of those shapes"
            )
        if self.master_secret in self._WEAK_SECRETS:
            problems.append("MASTER_SECRET is set to the default dev value")
        elif len(self.master_secret) < MIN_SECRET_LENGTH:
            problems.append(
                f"MASTER_SECRET must be at least {MIN_SECRET_LENGTH} characters — "
                "it derives the encryption key hierarchy (core/encryption.py)"
            )
        if problems:
            raise ValueError(
                "Production mode is enabled but insecure defaults are in use: "
                + "; ".join(problems)
            )
        return self

    # NOTE — the license is deliberately NOT validated here anymore. It used
    # to be a hard model_validator that refused to construct Settings (and
    # therefore refused to boot) on a missing/invalid/expired LICENSE_KEY.
    # That turned every renewal into a customer-side .env edit, and an
    # expiry bricked the instance until someone edited that file. Licensing
    # is now resolved at startup in main.py's lifespan via
    # core/license_state.py — a valid license stored in the DATABASE (pasted
    # into the parent UI, POST /admin/license) wins over the env key, and an
    # unlicensed production instance boots into a gated "license required"
    # mode (core/middleware.py's LicenseGateMiddleware) where the parent can
    # log in and paste a key, instead of refusing to start. Production
    # non-demo deployments are exactly as licensed as before — just not
    # brickable over an expiry.

    @model_validator(mode="after")
    def reject_unknown_deployment(self) -> "Settings":
        """BEDE_DEPLOYMENT relaxes the local-only rule for voice and
        transcription, so an unrecognised value must not quietly mean either
        kind. Defined before the voice and transcription validators that read
        it, since pydantic runs `after` validators in definition order."""
        value = (self.bede_deployment or "").strip().lower()
        if value not in DEPLOYMENTS:
            raise ValueError(
                f"BEDE_DEPLOYMENT={self.bede_deployment!r} is not known: leave it unset on an "
                f"installed Bede (it is then {DEPLOYMENT_PRODUCT!r}, or {DEPLOYMENT_SCHOOL_PILOT!r} "
                f"on a school pilot); only the public demo sets it, to {DEPLOYMENT_PUBLIC_DEMO!r}"
            )
        self.bede_deployment = value
        # A school pilot is derived from BEDE_LOCATION_ID / EDUCATOR_PILOT_ENABLED
        # (see DEPLOYMENT_PROFILES). Naming a profile that contradicts them
        # would leave the profile saying one thing while the pilot rules,
        # which read those two settings, do another; refuse it instead.
        pilot_markers = bool((self.bede_location_id or "").strip() or self.educator_pilot_enabled)
        if value == DEPLOYMENT_PUBLIC_DEMO and pilot_markers:
            raise ValueError(
                "BEDE_DEPLOYMENT='public_demo' cannot be combined with BEDE_LOCATION_ID or "
                "EDUCATOR_PILOT_ENABLED: the public demo is never a school pilot "
                "(see docs/DEPLOYMENT_PROFILES.md)"
            )
        if value and value != self._derived_profile():
            raise ValueError(
                f"BEDE_DEPLOYMENT={value!r} contradicts this deployment's other settings, which "
                f"make it {self._derived_profile()!r} (a school pilot is one with BEDE_LOCATION_ID "
                f"or EDUCATOR_PILOT_ENABLED set). Remove the BEDE_DEPLOYMENT line "
                f"(see docs/DEPLOYMENT_PROFILES.md)"
            )
        return self

    def _derived_profile(self) -> str:
        if self.bede_deployment == DEPLOYMENT_PUBLIC_DEMO:
            return DEPLOYMENT_PUBLIC_DEMO
        if (self.bede_location_id or "").strip() or self.educator_pilot_enabled:
            return DEPLOYMENT_SCHOOL_PILOT
        return DEPLOYMENT_PRODUCT

    @model_validator(mode="after")
    def reject_unknown_process_role(self) -> "Settings":
        """BEDE_PROCESS_ROLE is set by docker-compose.yml, not by a family,
        and it can relax a production check — so an unrecognised value is a
        deployment mistake worth stopping for rather than defaulting past.
        Runs in every mode, including development: a role typo is equally
        wrong there and is far easier to find at the moment it is written
        than after it has quietly changed what a container validates."""
        if self.bede_process_role not in PROCESS_ROLES:
            raise ValueError(
                f"BEDE_PROCESS_ROLE={self.bede_process_role!r} is not a known process role — "
                f"expected one of {', '.join(PROCESS_ROLES)}. This value is set by "
                "docker-compose.yml per service, not by a deployment's .env."
            )
        return self

    @model_validator(mode="after")
    def reject_settings_that_leave_this_computer(self) -> "Settings":
        """BEDE_OFFLINE_INSTALLATION=true promises the family that Bede's
        server talks only to its own parts on this computer (plus Resend for
        email alerts, when configured). A setting that would reach elsewhere
        contradicts that, so boot stops and names every such setting rather
        than quietly ignoring some of them. The list is
        core/offline_boundary.py's offline_problems, which the setup wizard
        also runs before it writes .env, so the two cannot disagree.

        UVICORN_LOOP is checked only for the `api` process, the one uvicorn
        runs; the locuto-ipc listener runs plain asyncio.

        PRACTICE_CLOUD_READING_ENABLED defaults to true, so it is not a
        contradiction: under this setting it is simply off, and Practice
        Coach reports local reading only."""
        if not self.bede_offline_installation:
            return self
        env = {
            "OPENAI_API_KEY": self.openai_api_key,
            "ANTHROPIC_API_KEY": self.anthropic_api_key,
            "MISTRAL_API_KEY": self.mistral_api_key,
            "TRANSCRIPTION_PROVIDER": self.transcription_provider,
            "TTS_PROVIDER": self.tts_provider,
            "MCP_EXTERNAL_ENABLED": self.mcp_external_enabled,
            "LICENSE_SERVER_URL": self.license_server_url,
            "LOCAL_LLM_BASE_URL": self.local_llm_base_url,
            "LOCAL_LLM_ALLOW_REMOTE": self.local_llm_allow_remote,
            "DATABASE_URL": self.database_url,
            "LOCAL_TTS_URL": self.local_tts_url,
            "UVICORN_LOOP": self.uvicorn_loop,
        }
        problems = offline_problems(
            env, serves_http=self.bede_process_role == PROCESS_ROLE_API,
        )
        if problems:
            raise ValueError(
                "BEDE_OFFLINE_INSTALLATION=true (keep everything on this computer) cannot start "
                "with these settings: " + "; ".join(problems)
                + ". Change them in .env, or run setup again and answer No, then restart."
            )
        self.practice_cloud_reading_enabled = False
        self.session_notes_email_enabled = False
        return self

    @model_validator(mode="after")
    def reject_no_ai_provider_configured_in_production(self) -> "Settings":
        """services/adapters/router.py never REQUIRES any single vendor's
        credentials to be present — an unconfigured adapter is simply
        skipped, and the router still returns something so the app boots
        (see get_default_client's own docstring). That's the right behavior
        at the router layer (never take the whole tutor down over one
        misconfigured entry), but it means a deployment with ZERO providers
        configured at all boots clean and then fails on the first real
        request — a confusing runtime error instead of a clear one at
        startup. This validator is the fail-fast counterpart: at least ONE
        of Anthropic, OpenAI, Mistral, or a local self-hosted model must be
        configured before a real family deployment goes live. Deliberately
        does not care WHICH one — that choice belongs entirely to the family
        (see docs/PROVIDER_ADAPTERS.md and setup.sh's provider picker).

        Asked of the LOCUTO-IPC process, this question has no coherent
        answer, which is why that process is exempt rather than merely
        excused. Its only model path is resolve_local_only(), and
        docker-compose.yml deliberately withholds every commercial key from
        it (bede-ipc-spec.md §6) — so on an ordinary cloud-provider
        household it can never satisfy this check, and demanding it would be
        demanding a credential the process must not be able to use. With no
        local model it starts and answers `Unavailable`, which is already
        what its empty v1 capability registry does anyway.

        That is not hypothetical: PRODUCTION=true is pinned for that service
        and LOCAL_LLM_BASE_URL is unset for every family on a cloud
        provider, so Settings() raised here at IMPORT time, before
        server.py's own LOCUTO_IPC_ENABLED kill-switch could be read — a
        container crash-looping under `restart: unless-stopped` that turning
        the feature off could not stop. It reached CI as a red
        full-stack-boot; it reaches a household as a container that never
        stays up.

        The exemption is decided by role_is_exempt_from_provider_requirement,
        which matches the exact literal so that a typo in BEDE_PROCESS_ROLE
        keeps the STRICT behaviour rather than buying an exemption — see that
        function for why this must not depend on validator ordering."""
        if not self.is_production:
            return self
        if role_is_exempt_from_provider_requirement(self.bede_process_role):
            return self
        if not (
            self.anthropic_api_key
            or self.local_llm_base_url
            or self.openai_api_key
            or self.mistral_api_key
        ):
            raise ValueError(
                "Production mode is enabled but no AI provider is configured — set one of "
                "ANTHROPIC_API_KEY, OPENAI_API_KEY, MISTRAL_API_KEY, or LOCAL_LLM_BASE_URL "
                "(see docs/PROVIDER_ADAPTERS.md)"
            )
        return self

    @model_validator(mode="after")
    def reject_unknown_or_non_local_voice(self) -> "Settings":
        """Bede's voice settings are refused at boot rather than at the first
        line spoken: an unknown TTS_PROVIDER, a LOCAL_TTS_URL that is not this
        machine or its network. TTS_PROVIDER=local with no LOCAL_TTS_URL is
        allowed: that is installed Bede with no voice set up, which is silent."""
        provider = (self.tts_provider or "").strip().lower()
        if provider not in TTS_PROVIDERS:
            raise ValueError(f"TTS_PROVIDER must be one of {sorted(p or '(empty)' for p in TTS_PROVIDERS)}")
        try:
            parse_voice_url(self.local_tts_url)
        except VoiceUrlRefused as exc:
            raise ValueError(f"LOCAL_TTS_URL: {exc}") from exc
        self.tts_provider = provider
        return self

    @model_validator(mode="after")
    def reject_cloud_voice_on_a_product_install(self) -> "Settings":
        """A product install speaks only through a local voice (owner ruling
        2026-11-30, docs/DECISIONS.md entry 46), so TTS_PROVIDER=openai there
        is a contradiction and is refused at boot rather than quietly
        ignored. The same holds anywhere the local model is forced
        (BEDE_FORCE_ADAPTER=local, or BEDE_OFFLINE_INSTALLATION), the public
        demo included: local means local. An OPENAI_API_KEY on its own is
        never refused, since it may still serve the text model; Bede then
        simply does not use it to speak."""
        if (self.tts_provider or "").strip().lower() != "openai":
            return self
        if not self.is_public_demo:
            raise ValueError(
                "TTS_PROVIDER=openai is not allowed on an installed Bede: a product install "
                "speaks only through a local voice (docs/DECISIONS.md entry 46, owner ruling "
                "2026-11-30). Remove the TTS_PROVIDER line from .env so Bede continues with "
                "text, or set TTS_PROVIDER=local with LOCAL_TTS_URL, and restart "
                "(see docs/VOICE_SETUP.md)"
            )
        if self.local_model_forced:
            raise ValueError(
                "TTS_PROVIDER=openai contradicts BEDE_FORCE_ADAPTER=local / "
                "BEDE_OFFLINE_INSTALLATION: when the local model is forced, Bede's speech never "
                "goes to a cloud voice. Remove TTS_PROVIDER, or set TTS_PROVIDER=local with "
                "LOCAL_TTS_URL (see docs/VOICE_SETUP.md)"
            )
        return self

    @model_validator(mode="after")
    def reject_non_local_practice_scanner(self) -> "Settings":
        """The Practice Coach scanner is sent the original worksheet bytes, so
        it must be a unix socket or a loopback address. Refused at boot, like
        the other configuration rules, rather than at the first upload."""
        try:
            parse_scanner_url(self.practice_scanner_url)
        except ScannerUrlRefused as exc:
            raise ValueError(f"PRACTICE_SCANNER_URL: {exc}") from exc
        return self

    @model_validator(mode="after")
    def reject_exposed_docs_and_wildcard_cors_in_production(self) -> "Settings":
        """Fail-fast counterpart to `api_docs_enabled`/`cors_origins_list`.
        setup.sh, scripts/setup_wizard/wizard.py, and render.yaml (for the
        demo) all set DISABLE_API_DOCS=true correctly — but nothing in
        Settings itself stopped a hand-edited production .env from booting
        with the interactive API docs (/docs, /redoc, /openapi.json —
        including the full internal admin/audit/license endpoint shapes)
        publicly reachable. Same reasoning for a CORS wildcard, which would
        defeat the "explicit whitelist, no wildcards" design cors_origins's
        own comment already states as intentional — checked regardless of
        production mode, since allow_credentials=True (main.py's
        CORSMiddleware) makes a "*" origin a misconfiguration at any time,
        not just in production."""
        if "*" in self.cors_origins_list:
            raise ValueError(
                "CORS_ORIGINS must not include '*' — list explicit allowed origins "
                "(comma-separated), never a wildcard, especially with allow_credentials=True"
            )
        if self.is_production and self.api_docs_enabled:
            raise ValueError(
                "Production mode is enabled but API docs are not disabled — set "
                "DISABLE_API_DOCS=true (otherwise /docs, /redoc, and /openapi.json "
                "are publicly reachable, exposing the full internal API schema)"
            )
        return self

    @model_validator(mode="after")
    def reject_mail_endpoint_outside_loopback(self) -> "Settings":
        """RESEND_API_BASE_URL exists so a sample qualification run can
        capture a real outbound email on a loopback sink. It must never be a
        way to redirect a family's mail (a security alert, an invitation) to
        another host, and it must never be live in production at all."""
        url = self.resend_api_base_url.strip()
        if not url:
            return self
        if self.is_production:
            raise ValueError(
                "RESEND_API_BASE_URL is a sample-qualification setting and must be "
                "empty when PRODUCTION=true"
            )
        from urllib.parse import urlparse
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or parsed.hostname not in (
            "127.0.0.1", "localhost", "::1",
        ) or parsed.username or parsed.password:
            raise ValueError(
                "RESEND_API_BASE_URL must be a loopback URL (http://127.0.0.1:<port>, "
                "http://localhost:<port> or http://[::1]:<port>) with no credentials"
            )
        return self

    @model_validator(mode="after")
    def reject_unusable_transcription_provider(self) -> "Settings":
        """Fail fast on a transcription backend that cannot possibly work,
        rather than booting clean and failing on the first child who presses
        the mic. Two ways to get this wrong: a typo in the value (which would
        otherwise silently fall through to whichever branch the code checks
        last), and naming "openai" with no OPENAI_API_KEY set. The second is
        the one that matters — the whole reason to select this backend is
        that the local model is deliberately never loaded on that deployment,
        so there is nothing left to fall back to, and a silent fallback would
        reintroduce the ~480MB import this setting exists to avoid. Checked
        regardless of production mode, since a broken mic is exactly as
        broken on a dev instance."""
        if self.transcription_provider not in TRANSCRIPTION_PROVIDERS:
            raise ValueError(
                f"TRANSCRIPTION_PROVIDER must be one of {sorted(TRANSCRIPTION_PROVIDERS)} "
                f"(got {self.transcription_provider!r})"
            )
        if self.transcription_provider == "openai" and not self.cloud_audio_permitted:
            raise ValueError(
                "TRANSCRIPTION_PROVIDER=openai is not allowed on an installed Bede (or wherever "
                "the local model is forced): a child's voice is transcribed on this computer "
                "only (docs/DECISIONS.md entry 46, owner ruling 2026-11-30). Remove the "
                "TRANSCRIPTION_PROVIDER line from .env, or set TRANSCRIPTION_PROVIDER=local, and "
                "restart (see docs/VOICE_SETUP.md)"
            )
        if self.transcription_provider == "openai" and not self.openai_api_key:
            raise ValueError(
                "TRANSCRIPTION_PROVIDER=openai requires OPENAI_API_KEY — there is no local "
                "model loaded on this setting to fall back to (see docs/VOICE_SETUP.md)"
            )
        return self

    @property
    def cors_origins_list(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def is_production(self) -> bool:
        return self.production.lower() == "true"

    @property
    def is_public_demo(self) -> bool:
        """Whether this is the operator's public Render demo, by its explicit
        marker (BEDE_DEPLOYMENT=public_demo, set only in render.yaml). Every
        other deployment is a product install, local-only for voice and
        transcription. Deliberately not inferred from DEMO_PIN
        (is_demo_deployment below), which .env.example documents and a family
        could set."""
        return (self.bede_deployment or "").strip().lower() == DEPLOYMENT_PUBLIC_DEMO

    @property
    def deployment_profile(self) -> str:
        """"product", "public_demo" or "school_pilot" (DEPLOYMENT_PROFILES;
        docs/DEPLOYMENT_PROFILES.md lists what each may reach)."""
        return self._derived_profile()

    @property
    def local_model_forced(self) -> bool:
        """Whether this installation forces the local text model:
        BEDE_FORCE_ADAPTER=local, or BEDE_OFFLINE_INSTALLATION (which the
        adapter router also treats as local only)."""
        return bool(self.bede_offline_installation) or \
            (self.bede_force_adapter or "").strip().lower() == "local"

    @property
    def cloud_audio_permitted(self) -> bool:
        """Whether Bede's speech or a child's audio may go to a cloud service:
        only on the public demo, and never when the local model is forced."""
        return self.is_public_demo and not self.local_model_forced

    @property
    def is_demo_deployment(self) -> bool:
        """DEMO_PIN is the deliberate, deployment-level on/off switch for the
        whole public demo (see the field's own comment above) — never set on
        a family's real instance, so its presence reliably identifies "this
        is the operator's own public demo," not just "this happens to have a
        PIN configured." """
        return bool(self.demo_pin)

    @property
    def api_docs_enabled(self) -> bool:
        return self.disable_api_docs.lower() != "true"

    class Config:
        env_file = ".env"
        extra = "ignore"
        # A refused setting is named without its value: these errors reach
        # container logs and snapshot.log, and the values are secrets.
        hide_input_in_errors = True


settings = Settings()
