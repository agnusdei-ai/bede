"""
The public demo speaks in Bede's local voice (owner direction 2026-11-30,
docs/DECISIONS.md entry 46): one Render service, bede-demo-api, whose own
image (deploy/demo/Dockerfile) runs the API and the voice as two processes
(deploy/demo/start.sh). Pinned here:

1. render.yaml builds that image for the demo, from the repository root,
   with the local voice selected and the OpenAI voice settings kept so the
   revert is one setting (TTS_PROVIDER=openai).
2. The demo image's API is the product API: every instruction of
   homeschool-api/Dockerfile appears in it, and its start command runs
   uvicorn with exactly the same flags.
3. The voice is a separate program in its own virtual environment, installed
   from its own hash-locked lockfile behind the same hash gate; the product
   API image gains none of it.
4. The voice starts first, on loopback, in the background, and the API never
   waits for it.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
DEMO_DOCKERFILE = REPO / "deploy" / "demo" / "Dockerfile"
START = REPO / "deploy" / "demo" / "start.sh"
API_DOCKERFILE = REPO / "homeschool-api" / "Dockerfile"


def _instructions(path: Path) -> list[str]:
    """Dockerfile instructions, comments dropped, continuation lines joined."""
    out, current = [], ""
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        current = f"{current} {line}".strip() if current else line
        if current.endswith("\\"):
            current = current[:-1].strip()
            continue
        out.append(re.sub(r"\s+", " ", current))
        current = ""
    return out


def _demo_service() -> dict:
    blueprint = yaml.safe_load((REPO / "render.yaml").read_text())
    return next(s for s in blueprint["services"] if s["name"] == "bede-demo-api")


def test_render_builds_the_demo_image_from_the_repository_root():
    svc = _demo_service()
    assert svc["plan"] == "pro" and svc["runtime"] == "docker"
    # A Docker service on Render reads nothing outside its rootDir, and the
    # image needs homeschool-api/ and voice-service/.
    assert "rootDir" not in svc
    assert svc["dockerfilePath"] == "./deploy/demo/Dockerfile" and svc["dockerContext"] == "."
    assert set(svc["buildFilter"]["paths"]) == {"homeschool-api/**", "voice-service/**", "deploy/demo/**"}
    # No other service changed Dockerfile.
    others = [s for s in yaml.safe_load((REPO / "render.yaml").read_text())["services"] if s["name"] != svc["name"]]
    assert all("deploy/demo" not in json.dumps(s) for s in others)


def test_the_demo_selects_the_local_voice_and_keeps_the_openai_voice_for_a_revert():
    env = {e["key"]: e.get("value") for e in _demo_service()["envVars"] if "key" in e}
    assert env["TTS_PROVIDER"] == "local" and env["LOCAL_TTS_URL"] == "http://127.0.0.1:5000"
    assert env["OPENAI_TTS_MODEL"] and env["OPENAI_TTS_VOICE"]
    # Transcription and the text model stay on OpenAI until 2027-01-15.
    assert env["TRANSCRIPTION_PROVIDER"] == "openai"
    assert env["BEDE_ADAPTER_ORDER"].startswith("openai")


def test_the_demo_image_runs_the_product_api_unchanged():
    demo = _instructions(DEMO_DOCKERFILE)
    final = demo[max(i for i, x in enumerate(demo) if x.startswith("FROM ")):]
    product = _instructions(API_DOCKERFILE)
    for ins in product:
        if ins.startswith("CMD "):
            continue
        expected = {"COPY requirements.lock.txt .": "COPY homeschool-api/requirements.lock.txt .",
                    "COPY --chown=sage:sage . .": "COPY --chown=sage:sage homeschool-api/ ."}.get(ins, ins)
        assert expected in final, f"the demo image is missing the API's own step: {ins}"
    cmd = json.loads(next(x for x in product if x.startswith("CMD "))[4:])
    # The product image wraps uvicorn in scripts/api_watchdog.py; the demo
    # (one Render service with its own health check) runs uvicorn directly
    # with the same flags.
    cmd = cmd[cmd.index("--") + 1:] if "--" in cmd else cmd
    start = START.read_text()
    # One difference on purpose: the demo keeps no access log, since it stores
    # nothing about a visitor (docs/DECISIONS.md).
    exec_line = next(x for x in start.splitlines() if x.startswith("exec uvicorn"))
    assert exec_line.replace("--no-access-log ", "") == f"exec {' '.join(cmd)}", \
        "the demo's uvicorn flags differ from the product image's"
    assert 'CMD ["/opt/demo/start.sh"]' in final


def test_the_voice_is_its_own_program_in_its_own_environment():
    demo = _instructions(DEMO_DOCKERFILE)
    voice_stage = demo[:max(i for i, x in enumerate(demo) if x.startswith("FROM "))]
    assert "RUN /opt/voice-venv/bin/pip install --no-cache-dir --require-hashes -r /opt/voice/requirements.lock.txt" in voice_stage
    assert "RUN /opt/voice-venv/bin/python -I /opt/voice/fetch_voice.py /opt/voice/bede-voice.json /opt/voice/voices" in voice_stage
    # The API's own pip never installs the voice, and the product image never
    # names it (espeak-ng/phonemizer are GPL; the programs stay separate).
    final = "\n".join(demo[len(voice_stage):])
    assert "kokoro" not in final.lower() and "voice-service/requirements" not in final
    assert not re.search(r"^RUN pip install .*voice", final, re.M)
    product = API_DOCKERFILE.read_text().lower()
    assert "voice-service" not in product and "kokoro" not in product
    lock = (REPO / "homeschool-api" / "requirements.lock.txt").read_text().lower()
    assert "kokoro" not in lock and "phonemizer" not in lock and "espeakng" not in lock


def test_the_voice_starts_on_loopback_and_never_holds_the_api_up():
    start = START.read_text()
    voice_line = next(l for l in start.splitlines() if "-I /opt/voice/server.py" in l)
    assert voice_line.rstrip().endswith("&"), "the voice must run in the background"
    assert "BEDE_VOICE_HOST=127.0.0.1 BEDE_VOICE_PORT=5000" in start
    assert "nice -n 10" in voice_line
    assert start.index("/opt/voice/server.py") < start.index("exec uvicorn")
    assert "set -e" not in start.replace("set -u", "")


def test_the_build_context_holds_what_the_image_copies():
    ignore = (REPO / "deploy" / "demo" / "Dockerfile.dockerignore").read_text().splitlines()
    for needed in ("!homeschool-api", "!voice-service", "!deploy/demo"):
        assert needed in ignore


def test_an_edit_to_only_the_demo_image_still_runs_this_suite():
    wf = (REPO / ".github" / "workflows" / "test.yml").read_text()
    line = next(l for l in wf.splitlines() if "grep -qE" in l)
    assert "deploy/demo/" in line.split("'")[1].strip("^()").split("|")
