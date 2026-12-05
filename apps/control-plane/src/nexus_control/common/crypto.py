"""Purpose-bound keys derived from the server secret, and constant-time helpers."""

from __future__ import annotations

import hashlib
import hmac
from functools import lru_cache

from django.conf import settings


@lru_cache(maxsize=16)
def derive_key(purpose: str) -> bytes:
    """Derive an independent 256-bit key for ``purpose`` from ``SECRET_KEY`` (HKDF-extract style)."""
    return hmac.new(settings.SECRET_KEY.encode(), purpose.encode(), hashlib.sha256).digest()


def keyed_hash(purpose: str, message: bytes) -> str:
    """Return a hex HMAC-SHA-256 of ``message`` under the key derived for ``purpose``."""
    return hmac.new(derive_key(purpose), message, hashlib.sha256).hexdigest()


def constant_time_equals(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode(), right.encode())
