"""Count Bede's whole-lesson sizing request on a loopback Ollama (run by hand,
or by local-model-compare.yml after the boundary check passes).

Sends packaging/local-ai/context-sizing-request.json to /api/chat with
truncate and shift off and num_ctx 65536, the way the native installers do,
and prints one JSON line: the model and the prompt tokens Ollama counted, or
the error. The model comes from the MODEL environment variable.
"""
import json
import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
URL = "http://127.0.0.1:11434/api/chat"


def main() -> int:
    model = os.environ["MODEL"]
    body = json.loads((ROOT / "packaging" / "local-ai" / "context-sizing-request.json").read_text())
    body.pop("_about", None)
    body.update(model=model, stream=False, truncate=False, shift=False,
                options={"num_ctx": 65536, "num_predict": 1})
    req = urllib.request.Request(URL, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=880) as resp:
            out = json.load(resp)
        print(json.dumps({"model": model, "prompt_tokens": out.get("prompt_eval_count")}))
        return 0
    except Exception as exc:
        print(json.dumps({"model": model, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
