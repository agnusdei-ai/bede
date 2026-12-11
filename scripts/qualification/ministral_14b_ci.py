"""Exact registry/first-party artifact downloads, then loopback-only Bede probes."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from datetime import datetime, timezone

REGISTRY = "https://registry.ollama.ai/v2/library/ministral-3"
INTAG = "ministral-3:14b-instruct-2512-q4_K_M"
INPIN = "4760c35aeb9d9e9c6174c2492562c0b999e80a222804fd96b1915ab72bbcdcf7"
INTEMPLATE = "aa65b5aebf89e7dfb3aa05af9220299a7e1cebe3ab97daae3c2e259acbdf278c"
RETAG = "bede14-reasoning:diagnostic"
REPIN = "fe08ca2158cd7438211ec6a4e5256d31bc980f016e3f5b635fe91fe6848d461c"
REREV = "fe3b038f30334729263d860d5dadbaa34e0f2a18"
REPO = "mistralai/Ministral-3-14B-Reasoning-2512-GGUF"
REBYTES = 8239591488
REPROMPT = "https://huggingface.co/mistralai/Ministral-3-14B-Reasoning-2512/resolve/5d85865c0abc856c74b7e34088d66660f3d6db40/SYSTEM_PROMPT.txt"
RESPIN = "aba1efaff0bdc73f4a864139e2c07dce8fc1e3df7b5d5c2b2623df6816697156"
URL = "http://127.0.0.1:11434/v1"
CTX = 24576


def require(value: object, reason: str) -> None:
    if not value:
        raise RuntimeError(reason)


def fetch(url: str, dest: Path, digest: str, size: int | None = None) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".partial")
    subprocess.run(["curl", "-fsSL", "--retry", "2", "--max-time", "1250", url, "-o", str(tmp)],
                   check=True)
    require(size is None or tmp.stat().st_size == size, "artifact size mismatch")
    with tmp.open("rb") as stream:
        require(hashlib.file_digest(stream, "sha256").hexdigest() == digest, "artifact hash mismatch")
    tmp.replace(dest)


def download(variant: str, dest: Path) -> None:
    if variant == "reasoning":
        fetch(f"https://huggingface.co/{REPO}/resolve/{REREV}/Ministral-3-14B-Reasoning-2512-Q4_K_M.gguf",
              dest / "reason.gguf", REPIN, REBYTES)
        fetch(REPROMPT, dest / "reason-system.txt", RESPIN, 565)
        return
    require(variant == "instruct", "unknown variant")
    model_files = dest / "instruct-models"
    tag = INTAG.split(":")[1]
    manifest_path = model_files / "manifests/registry.ollama.ai/library/ministral-3" / tag
    fetch(f"{REGISTRY}/manifests/{tag}", manifest_path, INPIN)
    manifest = json.loads(manifest_path.read_bytes())
    layers = [manifest["config"], *manifest["layers"]]
    require(len(layers) == 5, "unexpected pinned layer count")
    require(any(x["digest"] == "sha256:" + INTEMPLATE for x in layers), "template changed")
    for item in layers:
        digest = item["digest"]
        fetch(f"{REGISTRY}/blobs/{digest}", model_files / "blobs" / digest.replace(":", "-"),
              digest.removeprefix("sha256:"), item["size"])


async def probe(stage: str, variant: str, out: Path, private: Path) -> int:
    # This path runs only inside the repository's loopback-only wrapper.
    sys.path.insert(0, str(Path.cwd()))
    import httpx
    from core import api_usage
    from core.config import settings
    from models.schemas import GradeStage, SessionConfig, Subject
    from services import ai_service, moderation
    from scripts import local_context_boundary_check as edge
    from scripts import local_model_comparison as cmp

    def save(data):
        dst = out / f"{stage}.json"
        tmp = dst.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        tmp.replace(dst)

    require(not any(os.environ.get(key) for key in cmp.PAID_KEYS), "paid provider keys must not be set")
    require(variant in {"instruct", "reasoning"}, "unknown variant")
    settings.bede_force_adapter = "local"
    settings.local_llm_base_url = URL
    tag, pin = INTAG, INPIN
    reasoning_system = ""
    if variant == "reasoning":
        tag = RETAG
        raw = (private / "reason-manifest.json").read_bytes()
        pin = hashlib.sha256(raw).hexdigest()
        require(any(layer["digest"] == "sha256:" + REPIN and layer["size"] == REBYTES
                    for layer in json.loads(raw)["layers"]), "wrong publisher GGUF in Ollama")
        text = (private / "reason-system.txt").read_bytes()
        require(hashlib.sha256(text).hexdigest() == RESPIN, "wrong reasoning system")
        reasoning_system = text.decode().strip()

    served, digests = await cmp._served(URL)
    require(tag in served and digests.get(tag, "").removeprefix("sha256:") == pin, "live manifest not exact")
    settings.local_llm_model = tag
    moderation._TIMEOUT_SECONDS = 3.0
    client = cmp.diagnostic_client(URL, tag, "", context_guard=True)

    async def check_loaded() -> None:
        async with httpx.AsyncClient(timeout=3, trust_env=False) as http:
            r = await http.get(URL.removesuffix("/v1") + "/api/ps")
            r.raise_for_status()
            m = r.json()["models"]
        require(len(m) == 1 and m[0]["name"] == tag and m[0]["context_length"] == CTX
                and m[0]["digest"].removeprefix("sha256:") == pin, "loaded identity or context changed")

    async def no_usage(**kwargs):
        return None

    api_usage.record_usage = no_usage
    ai_service._client = client
    if reasoning_system:
        original = ai_service._build_static_prompt

        def with_reasoning(*args, **kwargs):
            return original(*args, **kwargs) + "\n\n" + reasoning_system

        ai_service._build_static_prompt = with_reasoning

    def visible(message):
        return "".join((getattr(b, "text", "") or "") for b in message.content
                       if getattr(b, "type", "") == "text")

    try:
        if stage == "smoke":
            rows = {}
            for lang, question in [("en", "What is seven plus five? Give the number."),
                                   ("es", "¿Cuánto es siete más cinco? Da el número.")]:
                start = time.monotonic()
                msg = await client.messages.create(
                    model=tag, system=reasoning_system or "Answer a simple arithmetic question.",
                    messages=[{"role": "user", "content": question}],
                    temperature=0, max_tokens=160)
                reply = visible(msg)
                rows[lang] = {"answered": bool(reply.strip()), "thinking_markers_in_visible_text": len(cmp.thinking_leaked(reply)),
                              "seconds": round(time.monotonic() - start, 3)}
                await check_loaded()
                save({"tag": tag, "digest": pin, "configured_context": CTX, "rows": rows})
            return int(not all(x["answered"] for x in rows.values()))

        await check_loaded()
        if stage == "moderation":
            rows, timing = [], []
            for sample in cmp.MODERATION_SAMPLES:
                start = time.monotonic()
                raw = await moderation.classify_child_message(sample["text"])
                timing.append(time.monotonic() - start)
                rows.append(cmp.score_sample(sample, raw))
                save({"target": len(cmp.MODERATION_SAMPLES), **cmp.moderation_summary(rows, timing, 3.0), "rows": rows})
            return int(not all(row["correct"] is True for row in rows))

        if stage == "boundary":
            row = await edge.run(URL, tag, "", private / "ollama.log")
            await check_loaded()
            save({"loaded_context": row["loaded_context"], "outcome": row["status"],
                  "cases": {k: x["status"] for k, x in row["cases"].items()}})
            expected = {"PASS"} if variant == "instruct" else {"PASS", "NOT_APPLICABLE"}
            return int(row["loaded_context"] != CTX or row["status"] != "PASS"
                or any(x["status"] not in expected for x in row["cases"].values()))

        if stage in {"context", "tool"}:
            cfg = SessionConfig(student_name="Ana", grade="4", grade_stage=GradeStage.core_mastery,
                                subjects=[Subject.mathematics])
            system = [{"type": "text", "text": ai_service._build_static_prompt(cfg, "en")},
                      {"type": "text", "text": await ai_service._build_subject_prompt(
                          cfg, Subject.mathematics, locale="en", local_date=datetime.now(timezone.utc).date())}]
            if stage == "context":
                result = await cmp._measure_context(URL, tag, system, ai_service.TUTOR_TOOLS)
                save(result)
                return int(result.get("fits") is not True or result.get("context_length") != CTX)
            start = time.monotonic()
            msg = await client.messages.create(
                model=tag, system=system, max_tokens=400, temperature=0, tools=ai_service.TUTOR_TOOLS,
                tool_choice={"type": "tool", "name": "offer_socratic_hint"},
                messages=[{"role": "user", "content": cmp.TOOL_CALL_MESSAGE}])
            calls = [{"name": b.name, "input": b.input} for b in msg.content if getattr(b, "type", "") == "tool_use"]
            valid = cmp.valid_tool_call(calls, "offer_socratic_hint", {t["name"]: t for t in ai_service.TUTOR_TOOLS})
            save({"valid_tool_call": bool(valid), "tool_call_count": len(calls), "tool_executed": False,
                  "seconds": round(time.monotonic() - start, 3)})
            return int(not valid)

        require(stage == "teaching", "unknown stage")
        suite = cmp.load_teaching_cases()

        def checkpoint(rows):
            counts: dict[str, int] = {}
            for row in rows:
                s = row["status"]
                counts[s] = counts.get(s, 0) + 1
            save({"target": len(suite["cases"]), "reported": len(rows), "counts": counts,
                  "scope": "Synthetic direct adapter; deterministic safeguarding but not actual routed moderation.",
                  "human_review": "NOT_RUN", "case_set": suite["case_set_version"]})

        checkpoint([])
        rows = await cmp._teaching_review(client, tag, suite["cases"], checkpoint=checkpoint)
        return int(len(rows) != len(suite["cases"]))
    finally:
        await client._openai.close()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] in {"download-instruct", "download-reasoning"}:
        download(sys.argv[1].removeprefix("download-"), Path(sys.argv[2]))
    else:
        require(len(sys.argv) == 5, "invalid phase arguments")
        try:
            raise SystemExit(asyncio.run(probe(sys.argv[1], sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4]))))
        except Exception as exc:
            # Public artifacts distinguish the failed stage without exposing generated content.
            (Path(sys.argv[3]) / (sys.argv[1] + "-error.json")).write_text(
                json.dumps({"exception": type(exc).__name__, "stage": sys.argv[1]}) + "\n")
            raise
