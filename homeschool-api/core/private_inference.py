"""Is there a qualified private AI configuration here? (owner ruling 2026-12-06)

Bede's family and school releases require a qualified local inference
configuration. An unqualified configuration is never rescued by sending
learner content to a cloud provider: setup stops instead.

Eligibility comes from a list of qualified configurations
(packaging/local-ai/qualified-configurations.json), never from a memory
number alone: an entry names the profile, the computer it was measured on,
the AI runtime and its versions, the exact model artifact (digest), the
context setting and the memory it needs, with the decision-register entry and
evidence that qualified it. The list starts empty, so until the first
configuration is qualified every new install pauses.

Dependency-free on purpose: the setup wizard's small container copies this
file, as it copies core/pin_policy.py, so the installer and the API answer
the same question the same way.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

PROFILES = ("home", "school")
ROLES = ("this_computer", "lan_server")
REASONS = (
    "not_yet_tested",
    "insufficient_memory_for_model",
    "unsupported_runtime",
    "cloud_provider_not_permitted",
    "lan_server_not_qualified",
)
_DIGEST = re.compile(r"[0-9a-f]{64}")
_REQUIRED = ("id", "profile", "role", "platform", "arch", "min_memory_gb", "runtime",
             "runtime_versions", "model", "model_digest", "num_ctx", "register_entry", "evidence")


# Stable error codes, one per specific cause. A code is never reused for
# another cause; docs/SETUP_ERROR_CODES.md is the troubleshooting table and a
# test keeps it and this table identical. (reason, what the family is told,
# what a Bede engineer checks)
CODES = {
    "BEDE-S101": ("not_yet_tested", "No configuration has been qualified yet for this kind of install.",
                  "qualified-configurations.json has no entry for this profile; expected until the first qualification."),
    "BEDE-S102": ("not_yet_tested", "No configuration has been qualified yet for this kind of computer.",
                  "No entry for this platform and processor; compare the summary's computer line with the list."),
    "BEDE-S103": ("not_yet_tested", "No AI software was found running on this computer.",
                  "Nothing answered at 127.0.0.1:11434; is Ollama installed and running, or blocked by a firewall?"),
    "BEDE-S104": ("unsupported_runtime", "The AI software on this computer is not one Bede has qualified.",
                  "A runtime other than the qualified one answered; see the summary's AI software line."),
    "BEDE-S105": ("unsupported_runtime", "The AI software on this computer is a version Bede has not qualified.",
                  "Runtime version differs from the entry's runtime_versions; update or pin the runtime."),
    "BEDE-S106": ("not_yet_tested", "The qualified AI model is not installed on this computer.",
                  "The entry's model name is absent from the runtime's model list; install it from the signed release."),
    "BEDE-S107": ("not_yet_tested", "A different build of the qualified AI model is installed.",
                  "Model name present but digest differs from model_digest; reinstall from the signed release."),
    "BEDE-S108": ("insufficient_memory_for_model", "This computer has less memory than the qualified AI model needs.",
                  "Installed memory is below the entry's min_memory_gb."),
    "BEDE-S109": ("insufficient_memory_for_model", "Setup could not read how much memory this computer has.",
                  "HOST_MEMORY_GB was empty; check the launcher's detect-ai script on this platform."),
    "BEDE-S110": ("cloud_provider_not_permitted", "Bede's setup does not send lessons to an online AI provider.",
                  "A cloud provider or key was submitted; family and school releases refuse it by design."),
    "BEDE-S201": ("lan_server_not_qualified", "That address is not on your home or school network.",
                  "The server address resolved to a public address; only private addresses are asked."),
    "BEDE-S202": ("lan_server_not_qualified", "No Bede server answered at that address.",
                  "Nothing answered on port 11434 at the resolved private address, or the name did not resolve."),
    "BEDE-S203": ("lan_server_not_qualified", "The Bede server answered, but it does not run a qualified configuration.",
                  "Runtime version or model digest differs from every lan_server entry."),
    "BEDE-S204": ("lan_server_not_qualified", "No Bede server configuration has been qualified yet.",
                  "qualified-configurations.json has no lan_server entry for this profile."),
}


@dataclass(frozen=True)
class Verdict:
    eligible: bool
    reason: Optional[str] = None        # one of REASONS when not eligible
    detail: str = ""                    # the specific finding, for "Why setup stopped"
    entry: Optional[dict] = None        # the qualified configuration that matched
    code: str = ""                      # one of CODES when not eligible


def _no(code: str, detail: str) -> Verdict:
    return Verdict(False, CODES[code][0], detail, None, code)


def entry_problems(entry: dict) -> list:
    """What is wrong with one list entry; [] when it is well formed."""
    out = [f"missing {k}" for k in _REQUIRED if k not in entry]
    if out:
        return out
    if entry["profile"] not in PROFILES:
        out.append("profile must be home or school")
    if entry["role"] not in ROLES:
        out.append("role must be this_computer or lan_server")
    if not _DIGEST.fullmatch(str(entry["model_digest"])):
        out.append("model_digest must be a full sha256 hex digest")
    if not isinstance(entry["runtime_versions"], list) or not entry["runtime_versions"]:
        out.append("runtime_versions must list at least one version")
    if not isinstance(entry["min_memory_gb"], (int, float)) or entry["min_memory_gb"] <= 0:
        out.append("min_memory_gb must be a positive number")
    if not isinstance(entry["num_ctx"], int) or entry["num_ctx"] < 32768:
        out.append("num_ctx must be at least 32768")
    if not isinstance(entry["evidence"], list) or not entry["evidence"]:
        out.append("evidence must list at least one document")
    return out


def load(path) -> list:
    """The qualified configurations. A missing, unreadable or malformed file
    qualifies nothing: failing closed is the point."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    entries = data.get("configurations") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return []
    return [e for e in entries if isinstance(e, dict) and not entry_problems(e)]


def parse_models(raw: str) -> dict:
    """HOST_AI_MODELS from the launcher, "name@digest,name@digest" -> {name: digest}."""
    out = {}
    for item in (raw or "").split(","):
        name, _, digest = item.strip().rpartition("@")
        if name and _DIGEST.fullmatch(digest):
            out[name] = digest
    return out


def _version_ok(version: str, allowed: list) -> bool:
    return bool(version) and version in [str(v) for v in allowed]


def evaluate(profile: str, host: dict, runtime: dict, entries: list) -> Verdict:
    """This computer, running its own AI. `host` is {"platform", "arch",
    "memory_gb"}; `runtime` is {"name", "version", "models": {name: digest}}."""
    mine = [e for e in entries if e["profile"] == profile and e["role"] == "this_computer"]
    if not mine:
        return _no("BEDE-S101", f"No {profile} configuration has been qualified yet.")
    here = [e for e in mine if e["platform"] == host.get("platform") and e["arch"] == host.get("arch")]
    if not here:
        return _no("BEDE-S102", f"No configuration has been qualified yet for this kind of computer "
                       f"({host.get('platform') or 'unknown system'}, {host.get('arch') or 'unknown processor'}).")
    if not runtime.get("name"):
        return _no("BEDE-S103", "No AI software was found running on this computer.")
    same_runtime = [e for e in here if e["runtime"] == runtime.get("name")]
    if not same_runtime:
        return _no("BEDE-S104", f"This computer runs {runtime.get('name')}, which has not been qualified.")
    versions = [e for e in same_runtime if _version_ok(runtime.get("version", ""), e["runtime_versions"])]
    if not versions:
        wanted = sorted({str(v) for e in same_runtime for v in e["runtime_versions"]})
        return _no("BEDE-S105", f"This computer has {runtime.get('name')} {runtime.get('version') or '(version unknown)'}; "
                       f"the qualified version is {', '.join(wanted)}.")
    models = runtime.get("models") or {}
    with_model = [e for e in versions if models.get(e["model"]) == e["model_digest"]]
    if not with_model:
        names = ", ".join(sorted({e["model"] for e in versions}))
        if any(e["model"] in models for e in versions):
            return _no("BEDE-S107", f"A different build of the qualified AI model ({names}) is installed.")
        return _no("BEDE-S106", f"The qualified AI model ({names}) is not installed on this computer.")
    memory = host.get("memory_gb")
    fits = [e for e in with_model if isinstance(memory, (int, float)) and memory >= e["min_memory_gb"]]
    if not fits:
        need = min(e["min_memory_gb"] for e in with_model)
        if not isinstance(memory, (int, float)):
            return _no("BEDE-S109", f"The qualified model needs a computer with at least {need:g} GB of memory; "
                                    "setup could not read how much this one has (an unknown amount of memory).")
        return _no("BEDE-S108", f"The qualified model needs a computer with at least {need:g} GB of memory; "
                                f"this one has {memory:g} GB memory.")
    return Verdict(True, entry=fits[0])


def evaluate_server(profile: str, runtime: dict, entries: list) -> Verdict:
    """A Bede AI server on the home or school network. Matched by what it
    reports (runtime version and model digest). That it is the machine that
    was qualified is a trust assumption: the address is the family's or
    school's own private network."""
    servers = [e for e in entries if e["profile"] == profile and e["role"] == "lan_server"]
    models = runtime.get("models") or {}
    for e in servers:
        if (runtime.get("name") == e["runtime"] and _version_ok(runtime.get("version", ""), e["runtime_versions"])
                and models.get(e["model"]) == e["model_digest"]):
            return Verdict(True, entry=e)
    if not servers:
        return _no("BEDE-S204", f"No Bede server has been qualified yet for {'schools' if profile == 'school' else 'homes'}.")
    if not runtime.get("name"):
        return _no("BEDE-S202", "Nothing answered as an AI server at that address.")
    return _no("BEDE-S203", "The server answered, but its AI software or model does not match a qualified configuration.")


def diagnostic_summary(code: str, profile: str, host: dict, runtime: dict, entries: list, when: str) -> str:
    """One line for a Bede engineer: what setup found, never anything personal
    (no name, address, network name, password, key or answer)."""
    models = runtime.get("models") or {}
    mem = host.get("memory_gb")
    return " | ".join([
        code or "BEDE-S000", f"profile={profile}",
        f"computer={host.get('platform') or '?'}/{host.get('arch') or '?'}/{mem if mem is not None else '?'}GB",
        f"ai={runtime.get('name') or 'none'} {runtime.get('version') or ''}".rstrip(),
        f"models={len(models)}" + (f" ({', '.join(sorted(models)[:3])})" if models else ""),
        f"qualified_entries={len(entries)}", when,
    ])


# ── Terminal setup (setup.sh) asks through this ─────────────────────────────

def _probe(address: str) -> dict:
    import socket
    import urllib.request
    try:
        ip = socket.gethostbyname(address)
    except OSError:
        return {}
    import ipaddress
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return {}
    if not (a.is_private and not a.is_loopback and not a.is_link_local):
        return {"_public": ip}
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with op.open(f"http://{ip}:11434/api/version", timeout=3) as r:
            version = json.loads(r.read(4096)).get("version", "")
        with op.open(f"http://{ip}:11434/api/tags", timeout=5) as r:
            tags = json.loads(r.read(1 << 20)).get("models", [])
    except (OSError, ValueError, AttributeError):
        return {"name": "", "version": "", "models": {}, "_ip": ip}
    pairs = ",".join(f"{m.get('name')}@{m.get('digest')}" for m in tags if isinstance(m, dict))
    return {"name": "ollama", "version": str(version), "models": parse_models(pairs), "_ip": ip}


def main(argv=None, environ=None) -> int:
    """`check` (this computer) or `server ADDRESS`; prints KEY=VALUE lines:
    ELIGIBLE, REASON, DETAIL, ENTRY, MODEL, BASE_URL. Exit 0 when eligible."""
    import os
    import sys
    argv = sys.argv[1:] if argv is None else argv
    env = os.environ if environ is None else environ
    entries = load(env.get("BEDE_QUALIFIED_LIST", "/app/qualified-configurations.json"))
    profile = "school" if env.get("BEDE_INSTALL_CONTEXT", "").strip() == "campus" else "home"
    base_url = "http://host.docker.internal:11434/v1"
    if argv[:1] == ["server"] and len(argv) == 2:
        runtime = _probe(argv[1])
        if "_public" in runtime:
            v = _no("BEDE-S201", f"{argv[1]} is not on your home or school network.")
        elif not runtime:
            v = _no("BEDE-S202", f"{argv[1]} could not be found on your network.")
        else:
            v = evaluate_server(profile, runtime, entries)
            base_url = f"http://{runtime['_ip']}:11434/v1"
    elif argv == ["check"]:
        mem = env.get("HOST_MEMORY_GB", "").strip()
        host = {"platform": env.get("HOST_PLATFORM", "").strip(), "arch": env.get("HOST_ARCH", "").strip(),
                "memory_gb": int(mem) if mem.isdigit() else None}
        runtime = {"name": env.get("HOST_AI_RUNTIME", "").strip(), "version": env.get("HOST_AI_VERSION", "").strip(),
                   "models": parse_models(env.get("HOST_AI_MODELS", ""))}
        v = evaluate(profile, host, runtime, entries)
    else:
        print("usage: private_inference.py check | server ADDRESS", file=sys.stderr)
        return 2
    one_line = lambda s: " ".join(str(s).split())
    print(f"ELIGIBLE={'yes' if v.eligible else 'no'}")
    print(f"REASON={v.reason or ''}")
    print(f"DETAIL={one_line(v.detail)}")
    print(f"ENTRY={v.entry['id'] if v.entry else ''}")
    print(f"MODEL={v.entry['model'] if v.entry else ''}")
    print(f"BASE_URL={base_url if v.eligible else ''}")
    print(f"CODE={v.code}")
    if not v.eligible:
        import datetime as _dt
        when = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        rt = runtime if argv[:1] != ["server"] else {k: v2 for k, v2 in runtime.items() if not k.startswith("_")}
        print("SUMMARY=" + diagnostic_summary(v.code, profile, host if argv == ["check"] else {}, rt, entries, when))
    return 0 if v.eligible else 3


if __name__ == "__main__":
    raise SystemExit(main())
