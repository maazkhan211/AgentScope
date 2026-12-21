"""Guarded HTTP GET for tools (SSRF protection).

Rules: https only, exact-host allowlist, no IP literals, resolved addresses must be public,
no redirects, hard size and time limits.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import socket
from collections.abc import Awaitable, Callable, Collection
from typing import Any
from urllib.parse import urlsplit

import httpx

from agentscope.tools.errors import ToolError

USER_AGENT = (
    "AgentScope/0.1 (open-source AI agent benchmark; https://github.com/maazkhan211/AgentScope)"
)
MAX_BYTES = 256 * 1024

Resolver = Callable[[str], Awaitable[list[str]]]


async def _system_resolver(host: str) -> list[str]:
    infos = await asyncio.to_thread(socket.getaddrinfo, host, 443, proto=socket.IPPROTO_TCP)
    return sorted({str(info[4][0]) for info in infos})


def _is_public(addr: str) -> bool:
    ip = ipaddress.ip_address(addr)
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return False
    return True


async def check_url(url: str, allowed_hosts: Collection[str], resolver: Resolver) -> str:
    """Validate ``url`` and return it. Raises ToolError for anything unsafe."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https":
        raise ToolError("only https URLs are allowed")
    if parts.username or parts.password:
        raise ToolError("credentials in URLs are not allowed")
    if not host or _is_ip_literal(host):
        raise ToolError("IP-address URLs are not allowed")
    if host not in {h.lower() for h in allowed_hosts}:
        raise ToolError(f"host {host!r} is not on the allowlist")
    try:
        addresses = await resolver(host)
    except OSError as exc:
        raise ToolError(f"could not resolve {host!r}") from exc
    if not addresses or not all(_is_public(a) for a in addresses):
        raise ToolError(f"host {host!r} resolves to a non-public address")
    return url


async def fetch_json(
    url: str,
    *,
    allowed_hosts: Collection[str],
    client: httpx.AsyncClient | None = None,
    resolver: Resolver = _system_resolver,
    timeout_s: float = 10.0,
    max_bytes: int = MAX_BYTES,
) -> Any:
    await check_url(url, allowed_hosts, resolver)
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}

    async def _get(c: httpx.AsyncClient) -> Any:
        async with c.stream(
            "GET", url, headers=headers, timeout=timeout_s, follow_redirects=False
        ) as resp:
            if 300 <= resp.status_code < 400:
                raise ToolError("redirects are not followed")
            if resp.status_code == 404:
                raise ToolError("not found")
            if resp.status_code >= 400:
                raise ToolError(f"upstream returned HTTP {resp.status_code}")
            body = bytearray()
            async for chunk in resp.aiter_bytes():
                body.extend(chunk)
                if len(body) > max_bytes:
                    raise ToolError("response too large")
        try:
            return json.loads(body)
        except ValueError as exc:
            raise ToolError("upstream did not return JSON") from exc

    try:
        if client is not None:
            return await _get(client)
        async with httpx.AsyncClient() as c:
            return await _get(c)
    except httpx.TimeoutException as exc:
        raise ToolError("upstream timed out") from exc
    except httpx.HTTPError as exc:
        raise ToolError(f"network error: {type(exc).__name__}") from exc
