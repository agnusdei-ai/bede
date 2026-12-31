"""Bede's one way out: a small forward proxy that reaches only the places this
installation was set up to use (docker-compose.yml's `egress` service).

Every other container is on a network with no route to the internet, so a flaw
in the API, or in a library it uses, cannot send a family's records anywhere
or fetch anything. This process passes a connection on only when its host and
port are on the list below, and checks the address too:

- a cloud service (an AI provider, email, the license server) must resolve to
  a public address, so a tampered lookup cannot turn it into a device at home;
- the family's own model must be on this computer or the home network, unless
  LOCAL_LLM_ALLOW_REMOTE says otherwise;
- an outside tool server the parent named may be either.

The name is looked up once and the checked address is the one connected to.
HTTPS stays sealed end to end: the gate sees a host name and encrypted bytes.
It is given no keys, only whether each service is configured, and it logs a
refused host and port, never content.

Run as `python -m core.egress_gate`. Standard library only.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import os
import socket
import sys
from dataclasses import dataclass
from typing import Mapping, Optional
from urllib.parse import urlsplit

from core.offline_boundary import (
    RESEND_API_HOST, _normal_address, _normal_host, _truthy, is_home_network_address, is_loopback_host,
)

log = logging.getLogger("bede.egress")

PORT = 3128
CONNECT_SECONDS = 5.0
HEAD_SECONDS = 10.0
MAX_HEAD = 32 * 1024
MAX_CONNECTIONS = 256

PUBLIC, HOME, ANY = "public", "home", "any"

# The variable (non-empty means "configured"; compose never passes the key
# itself) and the one host each hosted service is reached at.
HOSTED = {
    "EGRESS_ANTHROPIC": "api.anthropic.com",
    "EGRESS_OPENAI": "api.openai.com",
    "EGRESS_MISTRAL": "api.mistral.ai",
}


@dataclass(frozen=True)
class Rule:
    host: str
    port: int
    where: str


def _target(url: str) -> Optional[tuple[str, int]]:
    try:
        parts = urlsplit((url or "").strip())
        if parts.scheme not in ("http", "https") or not parts.hostname:
            return None
        return _normal_host(parts.hostname), parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        return None


def _tool_server_urls(raw: str) -> list[str]:
    # The same JSON list services/mcp_client.py's parse_servers reads. A bad
    # value opens nothing here; the API is the one that explains it.
    try:
        entries = json.loads(raw)
    except ValueError:
        return []
    return [str(e.get("url", "")) for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []


def rules_from(env: Mapping[str, str]) -> dict[tuple[str, int], Rule]:
    """What this installation may reach, and nothing else. With "keep
    everything on this computer" that is the family's model, and email alerts
    when they are set up."""
    offline = _truthy(env.get("BEDE_OFFLINE_INSTALLATION"))
    rules: list[Rule] = []

    def add(url: str, where: str) -> None:
        target = _target(url)
        if target:
            rules.append(Rule(*target, where))

    remote_model = _truthy(env.get("LOCAL_LLM_ALLOW_REMOTE")) and not offline
    add(env.get("LOCAL_LLM_BASE_URL", ""), ANY if remote_model else HOME)
    if (env.get("EGRESS_EMAIL") or "").strip():
        rules.append(Rule(RESEND_API_HOST, 443, PUBLIC))
    if not offline:
        for name, host in HOSTED.items():
            if (env.get(name) or "").strip():
                rules.append(Rule(host, 443, PUBLIC))
        add(env.get("LICENSE_SERVER_URL", ""), PUBLIC)
        if _truthy(env.get("MCP_EXTERNAL_ENABLED")):
            for url in _tool_server_urls(env.get("MCP_EXTERNAL_SERVERS") or ""):
                add(url, ANY)
    return {(r.host, r.port): r for r in rules}


def address_allowed(address: str, where: str) -> bool:
    text = _normal_address(address)
    if text is None:
        return False
    if where == ANY:
        return True
    if where == HOME:
        return is_home_network_address(text) or is_loopback_host(text)
    return ipaddress.ip_address(text).is_global


class Refused(Exception):
    pass


class Gate:
    def __init__(self, rules: Mapping[tuple[str, int], Rule]) -> None:
        self.rules = dict(rules)
        self._open = 0
        self._told: set[tuple[str, int]] = set()

    def _refuse(self, host: str, port: int, why: str) -> Refused:
        # Once per destination; a name from a request never forges a log line.
        if (host, port) not in self._told and len(self._told) < 1000:
            self._told.add((host, port))
            log.warning("refused %.200r port %d: %s", host, port, why)
        return Refused(why)

    async def connect(self, host: str, port: int):
        name = _normal_host(host)
        rule = self.rules.get((name, port))
        if rule is None:
            raise self._refuse(name, port, "not a place this Bede was set up to use")
        found = await asyncio.wait_for(
            asyncio.get_running_loop().getaddrinfo(name, port, type=socket.SOCK_STREAM), CONNECT_SECONDS)
        addresses = list(dict.fromkeys(item[4][0] for item in found))
        allowed = [a for a in addresses if address_allowed(a, rule.where)]
        if not allowed:
            raise self._refuse(name, port, f"it resolved to an address that is not {rule.where}")
        last: Exception = OSError("no address")
        for address in allowed:
            try:
                return await asyncio.wait_for(asyncio.open_connection(address, port), CONNECT_SECONDS)
            except (OSError, asyncio.TimeoutError) as exc:
                last = exc
        raise last

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self._open >= MAX_CONNECTIONS:
            writer.close()
            return
        self._open += 1
        up: Optional[asyncio.StreamWriter] = None
        tunnel = False
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), HEAD_SECONDS)
            method, target, headers = parse_head(head)
            tunnel = method == "CONNECT"
            if tunnel:
                parts = urlsplit("//" + target)
                if not parts.hostname or not parts.port:
                    raise ValueError("bad CONNECT")
                from_up, up = await self.connect(parts.hostname, parts.port)
                writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
                await writer.drain()
            else:
                where = _target(target)
                if where is None or urlsplit(target).scheme != "http":
                    raise ValueError("not a proxy request")
                from_up, up = await self.connect(*where)
                up.write(origin_head(method, target, headers))
                await up.drain()
            await splice(reader, writer, from_up, up)
        except (Refused, ValueError, OSError, asyncio.TimeoutError,
                asyncio.IncompleteReadError, asyncio.LimitOverrunError) as exc:
            # A plain request is simply dropped, which reads to the API as the
            # connection failure it is, not as an answer from the model server.
            if tunnel and up is None:
                writer.write(b"HTTP/1.1 403 Forbidden\r\n\r\n" if isinstance(exc, Refused)
                             else b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
        finally:
            for end in (up, writer):
                if end is not None:
                    end.close()
            self._open -= 1


def parse_head(head: bytes) -> tuple[str, str, list[bytes]]:
    lines = head[:-4].split(b"\r\n")
    words = lines[0].decode("latin-1").split(" ")
    if len(words) != 3 or not words[2].startswith("HTTP/1."):
        raise ValueError("bad request line")
    return words[0], words[1], lines[1:]


def origin_head(method: str, target: str, headers: list[bytes]) -> bytes:
    """The request as the model server expects it: a path, not a whole URL,
    one request to a connection, and no proxy headers."""
    parts = urlsplit(target)
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    dropped = (b"connection", b"keep-alive", b"proxy-connection", b"proxy-authorization", b"host")
    kept = [h for h in headers if h.split(b":", 1)[0].strip().lower() not in dropped]
    host = parts.netloc.rpartition("@")[2]
    lines = [f"{method} {path} HTTP/1.1".encode("latin-1"), b"Host: " + host.encode("latin-1"),
             *kept, b"Connection: close"]
    return b"\r\n".join(lines) + b"\r\n\r\n"


async def splice(client, client_w, upstream, upstream_w) -> None:
    """Pass bytes both ways until either end closes, then stop: a child who
    leaves must stop the model, not leave it generating."""
    async def pump(source, sink) -> None:
        while data := await source.read(65536):
            sink.write(data)
            await sink.drain()

    ways = [asyncio.create_task(pump(client, upstream_w)), asyncio.create_task(pump(upstream, client_w))]
    try:
        done, _ = await asyncio.wait(ways, return_when=asyncio.FIRST_COMPLETED)
        for way in done:
            way.exception()  # a reset is an ordinary end
    finally:
        for way in ways:
            way.cancel()
        await asyncio.gather(*ways, return_exceptions=True)


async def serve(env: Mapping[str, str], host: str = "0.0.0.0", port: int = PORT) -> asyncio.Server:
    gate = Gate(rules_from(env))
    log.info("open to: %s", ", ".join(sorted(f"{h}:{p}" for h, p in gate.rules)) or "nothing")
    return await asyncio.start_server(gate.handle, host, port, limit=MAX_HEAD)


async def _main() -> None:
    server = await serve(os.environ)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", stream=sys.stdout)
    asyncio.run(_main())
