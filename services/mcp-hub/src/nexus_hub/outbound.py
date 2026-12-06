"""SSRF protection for MCP server URLs registered by workspace administrators (SEC-006, MCP-007).

Same rules as the LLM gateway's provider URLs (`nexus_gateway.security.outbound`):

Link-local and unspecified addresses (including cloud metadata endpoints such as 169.254.169.254) are always
rejected. Loopback is rejected unless explicitly allowed (local development without Docker). Private networks
are allowed by default because internal MCP servers usually live there;
operators can disallow them. The check resolves the host when the request is made; DNS rebinding between the
check and the MCP client's own connection remains a documented limitation.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit

from nexus_service.errors import ProblemError


def _reject(detail: str) -> ProblemError:
    return ProblemError(400, "server_url_not_allowed", detail)


def validate_url_syntax(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise _reject("MCP server URLs must be absolute http(s) URLs.")
    if parts.username or parts.password:
        raise _reject("MCP server URLs must not embed credentials; use the credential field.")
    return url.rstrip("/")


def _address_allowed(
    address: ipaddress.IPv4Address | ipaddress.IPv6Address,
    *,
    allow_private: bool,
    allow_loopback: bool,
) -> bool:
    # Loopback first: IPv6 ::1 is also inside a reserved range and would otherwise be refused even when allowed.
    if address.is_loopback:
        return allow_loopback
    if (
        address.is_link_local
        or address.is_unspecified
        or address.is_multicast
        or address.is_reserved
    ):
        return False
    if address.is_private:
        return allow_private
    return True


async def ensure_destination_allowed(
    url: str, *, allow_private: bool, allow_loopback: bool, require_resolution: bool = True
) -> None:
    """Reject disallowed destinations. With ``require_resolution=False`` (configuration time), a host that
    cannot be resolved yet is accepted; it is checked again before every call."""
    parts = urlsplit(validate_url_syntax(url))
    host = parts.hostname or ""
    port = parts.port or (443 if parts.scheme == "https" else 80)
    try:
        literal = ipaddress.ip_address(host)
        addresses = [literal]
    except ValueError:
        loop = asyncio.get_running_loop()
        try:
            infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            if not require_resolution:
                return
            raise ProblemError(
                502, "server_unreachable", f"The MCP server host {host!r} cannot be resolved."
            ) from exc
        addresses = [ipaddress.ip_address(info[4][0]) for info in infos]
    for address in addresses:
        if not _address_allowed(
            address, allow_private=allow_private, allow_loopback=allow_loopback
        ):
            raise _reject(f"The MCP server address {address} is not an allowed destination.")
