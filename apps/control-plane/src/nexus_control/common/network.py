"""Client network metadata derived only from trusted proxy headers."""

from __future__ import annotations

import ipaddress

from django.http import HttpRequest

from nexus_control.config import get_settings

_MAX_USER_AGENT_LENGTH = 512


def _normalize_ip(value: str) -> str | None:
    try:
        return str(ipaddress.ip_address(value.strip()))
    except ValueError:
        return None


def get_client_ip(request: HttpRequest) -> str | None:
    """Return the client IP address.

    ``X-Forwarded-For`` is honoured only for the number of proxies configured in
    ``NEXUS_TRUSTED_PROXY_COUNT``; the address is taken from the right-hand side of the header so that a
    client cannot spoof it by sending its own header.
    """
    proxy_count = get_settings().trusted_proxy_count
    remote_addr = request.META.get("REMOTE_ADDR", "")
    if proxy_count > 0:
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        hops = [hop.strip() for hop in forwarded.split(",") if hop.strip()]
        if len(hops) >= proxy_count:
            candidate = _normalize_ip(hops[-proxy_count])
            if candidate is not None:
                return candidate
    return _normalize_ip(remote_addr) if remote_addr else None


def get_user_agent(request: HttpRequest) -> str | None:
    value = request.META.get("HTTP_USER_AGENT")
    if not value:
        return None
    return str(value)[:_MAX_USER_AGENT_LENGTH]
