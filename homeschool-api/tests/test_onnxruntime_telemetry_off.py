"""
onnxruntime's telemetry client is off in the API process and in the voice
service.

onnxruntime (pulled into the API by faster-whisper's voice-activity model,
pinned 1.29.0; and into voice-service/ by kokoro-onnx, 1.32.0) carries a 1DS
telemetry client: its binary names a Microsoft collector, and on first use it
writes a device id and an event store under the home directory
(~/.cache/Microsoft/DeveloperTools/.onnxruntime/). Checked by hand on
2026-11-30 for both versions; ORT_DISABLE_TELEMETRY=1 stops it, so main.py
sets it before anything imports onnxruntime and both Dockerfiles set it for
every process in their image.

The behaviour test runs only where onnxruntime is installed (CI's lockfile
install has it); it uses a control run without the variable so a pass cannot
come from onnxruntime simply not writing anything.
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

API = Path(__file__).resolve().parents[1]
REPO = API.parent
DEVICE_ID = Path(".cache/Microsoft/DeveloperTools/.onnxruntime/deviceid")


def test_main_turns_it_off_before_anything_else_is_imported():
    src = (API / "main.py").read_text()
    setting = src.index('os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")')
    first_project_import = src.index("from core.config import settings")
    assert setting < first_project_import


def test_both_images_turn_it_off_for_every_process():
    assert "ENV ORT_DISABLE_TELEMETRY=1" in (API / "Dockerfile").read_text()
    assert "ENV ORT_DISABLE_TELEMETRY=1" in (REPO / "voice-service" / "Dockerfile").read_text()


def test_the_transcription_module_turns_it_off_before_loading_whisper():
    src = (API / "services" / "transcription.py").read_text()
    assert src.index('os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")') < src.index(
        "from faster_whisper import WhisperModel")


def _run(tmp_path: Path, code: str, env_extra: dict) -> bool:
    """Run `code` with a fresh HOME; return whether onnxruntime wrote its
    telemetry device id."""
    home = tmp_path / "home"
    home.mkdir(parents=True)
    env = {k: v for k, v in os.environ.items() if k != "ORT_DISABLE_TELEMETRY"}
    env.update(HOME=str(home), XDG_CACHE_HOME=str(home / ".cache"), **env_extra)
    subprocess.run([sys.executable, "-c", code], cwd=API, env=env, check=True, capture_output=True, timeout=120)
    return (home / DEVICE_ID).exists()


@pytest.mark.skipif(importlib.util.find_spec("onnxruntime") is None, reason="onnxruntime not installed here")
def test_importing_the_api_keeps_onnxruntime_from_writing_telemetry(tmp_path):
    touch = "import onnxruntime as o; o.SessionOptions()"
    # Control: with nothing set, onnxruntime writes its device id on the
    # machine this was checked on. Some CI runners never write it at all
    # (seen on GitHub's ubuntu-24.04), and there the behaviour cannot be
    # proved either way, so skip rather than pass on a run that showed
    # nothing. The source checks above still run everywhere.
    if not _run(tmp_path / "control", touch, {}):
        pytest.skip("onnxruntime wrote no telemetry here even with it on, so this run cannot show it is off")
    # The API process: main.py is imported first, as uvicorn does.
    assert _run(tmp_path / "api", "import main; " + touch, {}) is False
