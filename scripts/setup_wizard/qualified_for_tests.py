"""Tests only: make a loaded setup wizard see a qualified private AI
configuration. The real list (packaging/local-ai/qualified-configurations.json)
starts empty, so without this every setup test would meet Setup paused.
Never copied into the setup image (its Dockerfile copies wizard.py alone)."""

DIGEST = "ab" * 32
MODEL = "ministral-3:3b-instruct-2512-q4_K_M"
ENTRY = {
    "id": "test-home-macos-arm64", "profile": "home", "role": "this_computer",
    "platform": "macos", "arch": "arm64", "min_memory_gb": 24,
    "runtime": "ollama", "runtime_versions": ["0.40.21"],
    "model": MODEL, "model_digest": DIGEST, "num_ctx": 32768,
    "register_entry": 0, "evidence": ["test only"],
}
SCHOOL = {**ENTRY, "id": "test-school-macos-arm64", "profile": "school"}
SERVER = {**ENTRY, "id": "test-home-lan-server", "role": "lan_server", "platform": "linux", "arch": "x86_64"}
RUNTIME = {"name": "ollama", "version": "0.40.21", "models": {MODEL: DIGEST}}


def qualify(wizard) -> None:
    """This computer runs a qualified configuration."""
    wizard.QUALIFIED = [ENTRY, SCHOOL, SERVER]
    wizard.HOST = {"platform": "macos", "arch": "arm64", "memory_gb": 24}
    wizard.AI_RUNTIME = dict(RUNTIME)
    wizard._SERVER.clear()


def connect(wizard, address: str, query=None) -> None:
    """Use a qualified Bede server at `address` on the home network instead."""
    wizard.QUALIFIED = [ENTRY, SCHOOL, SERVER]
    v = wizard.connect_server(address, probe=lambda ip: dict(RUNTIME), query=query)
    assert v.eligible, v


# A stand-in `docker` for tests that run setup.sh: it answers the private AI
# check the way the setup image would. BEDE_TEST_AI=paused makes this
# computer unqualified; BEDE_TEST_SERVER="address=ip" names the one qualified
# Bede server on the network.
DOCKER_STUB = f"""#!/bin/sh
case "$*" in
  *private_inference.py\\ check*)
    if [ "${{BEDE_TEST_AI:-this}}" = this ]; then
      printf 'ELIGIBLE=yes\\nREASON=\\nDETAIL=\\nENTRY={ENTRY["id"]}\\nMODEL={MODEL}\\nBASE_URL=http://host.docker.internal:11434/v1\\n'
    else
      printf 'ELIGIBLE=no\\nREASON=not_yet_tested\\nDETAIL=No home configuration has been qualified yet.\\nENTRY=\\nMODEL=\\nBASE_URL=\\nCODE=BEDE-S101\\nSUMMARY=BEDE-S101 | profile=home | computer=linux/x86_64/16GB | ai=none | models=0 | qualified_entries=0 | 2026-12-06T00:00:00Z\\n'
    fi;;
  *private_inference.py\\ server\\ *)
    addr=$(echo "$*" | sed 's/.* server //')
    if [ -n "${{BEDE_TEST_SERVER:-}}" ] && [ "$addr" = "${{BEDE_TEST_SERVER%%=*}}" ]; then
      printf 'ELIGIBLE=yes\\nREASON=\\nDETAIL=\\nENTRY={SERVER["id"]}\\nMODEL={MODEL}\\nBASE_URL=http://%s:11434/v1\\n' "${{BEDE_TEST_SERVER#*=}}"
    else
      printf 'ELIGIBLE=no\\nREASON=lan_server_not_qualified\\nDETAIL=The server answered, but its AI software or model does not match a qualified configuration.\\nENTRY=\\nMODEL=\\nBASE_URL=\\nCODE=BEDE-S203\\n'
    fi;;
esac
exit 0
"""


def write_stubs(stubs) -> None:
    """docker (above) and an inert curl, into the `stubs` directory."""
    (stubs / "docker").write_text(DOCKER_STUB)
    (stubs / "curl").write_text("#!/bin/sh\nexit 0\n")
    for name in ("docker", "curl"):
        (stubs / name).chmod(0o755)
