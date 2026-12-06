"""Record what Ollama's own code makes of Bede's lesson requests (run by hand).

Bede's lesson call goes to Ollama's OpenAI-compatible endpoint, which turns the
request into native chat messages with ``openai.FromChatRequest`` before the
chat template and tokenizer see it. The context check
(``services/adapters/context_guard.py``) counts the same request on native
``/api/chat``, so its message conversion must produce exactly what that
function produces, or it counts a different prompt.

This script builds the requests Bede actually sends (through the real adapter's
``_build_request``: a text turn, a turn with a child's drawing, and the second
round of a tool turn), copies the message loop of ``FromChatRequest`` and its
helpers out of an Ollama checkout VERBATIM (by line range, not retyped), runs
them with Go, and writes the result to
``tests/fixtures/ollama_message_parity.json`` with the Ollama tag, commit and
the SHA-256 of the source file. ``tests/test_ollama_message_parity.py`` then
holds the Python conversion to those vectors in every test run, with no Go and
no network.

Usage (needs git and Go; no module downloads):

    git clone --filter=blob:none https://github.com/ollama/ollama.git /tmp/ollama
    git -C /tmp/ollama checkout v0.40.21 -- openai/openai.go
    python3 scripts/ollama_message_parity.py --ollama-src /tmp/ollama --tag v0.40.21
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

API_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = API_ROOT / "tests" / "fixtures" / "ollama_message_parity.json"

# A 1x1 PNG, the shape of a rebuilt lesson picture.
_PNG = base64.b64encode(bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360000002000154a24f5d00000000"
    "49454e44ae426082")).decode()

_GO_SHIM = '''package api

type ImageData []byte

type ToolCallFunction struct {
	Index     int             `json:"index"`
	Name      string          `json:"name"`
	Arguments json_RawMessage `json:"arguments"`
}

type ToolCall struct {
	ID       string           `json:"id,omitempty"`
	Function ToolCallFunction `json:"function"`
}

type Message struct {
	Role       string      `json:"role"`
	Content    string      `json:"content"`
	Thinking   string      `json:"thinking,omitempty"`
	Images     []ImageData `json:"images,omitempty"`
	ToolCalls  []ToolCall  `json:"tool_calls,omitempty"`
	ToolName   string      `json:"tool_name,omitempty"`
	ToolCallID string      `json:"tool_call_id,omitempty"`
}
'''


def build_inputs() -> list[dict]:
    """The OpenAI-shaped messages Bede's adapter sends for three lesson turns."""
    os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://probe:probe@127.0.0.1/unused")
    sys.path.insert(0, str(API_ROOT))
    from services.adapters.openai_compatible_adapter import _build_request

    system = [{"type": "text", "text": "You are Bede.", "cache_control": {"type": "ephemeral"}},
              {"type": "text", "text": "CURRENT SUBJECT: Mathematics"}]
    turns = {
        "text_turn": [
            {"role": "user", "content": "[START]"},
            {"role": "assistant", "content": "Good morning! What is 3/4 of 8?"},
            {"role": "user", "content": "Is it 6?"},
        ],
        "drawing_turn": [
            {"role": "assistant", "content": "Draw what you saw in the garden."},
            {"role": "user", "content": [
                {"type": "text", "text": "Here is my drawing."},
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": _PNG}},
            ]},
        ],
        "tool_round_two": [
            {"role": "user", "content": "Can I see the painting?"},
            {"role": "assistant", "content": [
                {"type": "text", "text": "Let's look together."},
                {"type": "tool_use", "id": "toolu_1", "name": "show_visual_aid",
                 "input": {"visual_aid_id": "millet-gleaners"}},
            ]},
            {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "toolu_1",
                 "content": json.dumps({"found": True})},
            ]},
        ],
    }
    return [{"name": name, "openai_messages": _build_request("m", {"system": system, "messages": msgs})["messages"]}
            for name, msgs in turns.items()]


def _slice(src: str, start_pat: str, end_pat: str) -> str:
    start = re.search(start_pat, src, re.M)
    if not start:
        raise SystemExit(f"not found in openai.go: {start_pat}")
    end = re.search(end_pat, src[start.end():], re.M)
    if not end:
        raise SystemExit(f"end not found after: {start_pat}")
    return src[start.start():start.end() + end.start()]


def go_program(openai_go: str) -> str:
    loop = _slice(openai_go, r"^\tvar messages \[\]api\.Message$", r"^\toptions := make\(map\[string\]any\)$")
    helpers = "\n".join(_slice(openai_go, rf"^func {name}\(", r"^}$") + "}\n" for name in
                        ("nameFromToolCallID", "decodeImageURL", "FromCompletionToolCall"))
    msg_type = _slice(openai_go, r"^type Message struct \{$", r"^}$") + "}\n"
    tool_call_type = _slice(openai_go, r"^type ToolCall struct \{$", r"^}$") + "}\n"
    return (
        "package main\n\nimport (\n\t\"encoding/base64\"\n\t\"encoding/json\"\n\t\"errors\"\n\t\"fmt\"\n"
        "\t\"os\"\n\t\"slices\"\n\t\"strings\"\n\n\t\"parity/api\"\n)\n\n"
        "var _ = slices.ContainsFunc[[]int]\n\n"
        + msg_type + "\n" + tool_call_type + "\n" + helpers + "\n"
        "type ChatCompletionRequest struct{ Messages []Message }\n\n"
        "func convert(r ChatCompletionRequest) ([]api.Message, error) {\n" + loop + "\treturn messages, nil\n}\n\n"
        "func main() {\n\tvar cases []struct {\n\t\tName string `json:\"name\"`\n"
        "\t\tMessages []Message `json:\"openai_messages\"`\n\t}\n"
        "\tif err := json.NewDecoder(os.Stdin).Decode(&cases); err != nil { panic(err) }\n"
        "\tout := map[string]any{}\n\tfor _, c := range cases {\n"
        "\t\tm, err := convert(ChatCompletionRequest{Messages: c.Messages})\n"
        "\t\tif err != nil { out[c.Name] = map[string]string{\"error\": err.Error()}; continue }\n"
        "\t\tout[c.Name] = m\n\t}\n\t_ = fmt.Sprint\n\t_ = errors.New\n\t_ = base64.StdEncoding\n\t_ = strings.ToLower\n"
        "\tjson.NewEncoder(os.Stdout).Encode(out)\n}\n"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--ollama-src", required=True, type=Path)
    parser.add_argument("--tag", required=True)
    args = parser.parse_args()

    openai_path = args.ollama_src / "openai" / "openai.go"
    openai_go = openai_path.read_text()
    commit = subprocess.run(["git", "-C", str(args.ollama_src), "rev-list", "-n1", args.tag],
                            capture_output=True, text=True, check=True).stdout.strip()
    tagged = subprocess.run(["git", "-C", str(args.ollama_src), "show", f"{args.tag}:openai/openai.go"],
                            capture_output=True, text=True, check=True).stdout
    if tagged != openai_go:
        raise SystemExit(f"openai/openai.go is not the {args.tag} version; check it out first")

    cases = build_inputs()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "go.mod").write_text("module parity\n\ngo 1.22\n")
        (root / "api").mkdir()
        (root / "api" / "api.go").write_text(
            _GO_SHIM.replace("json_RawMessage", "json.RawMessage").replace(
                "package api\n", 'package api\n\nimport "encoding/json"\n'))
        (root / "main.go").write_text(go_program(openai_go))
        env = {**os.environ, "GOTOOLCHAIN": "local", "GOFLAGS": "-mod=mod", "GOPROXY": "off"}
        result = subprocess.run(["go", "run", "."], cwd=root, input=json.dumps(cases),
                                capture_output=True, text=True, env=env)
        if result.returncode != 0:
            raise SystemExit(result.stderr)
        produced = json.loads(result.stdout)

    FIXTURE.parent.mkdir(parents=True, exist_ok=True)
    FIXTURE.write_text(json.dumps({
        "_about": ("Ollama's own conversion (openai.FromChatRequest's message loop, copied verbatim) "
                   "of the requests Bede's adapter sends. Generated by scripts/ollama_message_parity.py."),
        "ollama_tag": args.tag,
        "ollama_commit": commit,
        "openai_go_sha256": hashlib.sha256(openai_go.encode()).hexdigest(),
        "cases": [{**c, "ollama_messages": produced[c["name"]]} for c in cases],
    }, indent=2, ensure_ascii=False) + "\n")
    print("wrote", FIXTURE.relative_to(API_ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
