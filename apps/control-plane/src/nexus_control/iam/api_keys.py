"""API key format, generation, and hashing.

Format: ``nxs_<prefix>_<secret>`` where ``prefix`` (12 characters, lowercase base32 alphabet) identifies the
key for lookup and display, and ``secret`` is 32 random bytes encoded as base64url (43 characters). Only an
HMAC-SHA-256 of the secret, keyed with a server-derived key, is stored.
"""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass

from nexus_control.common.crypto import constant_time_equals, keyed_hash

KEY_PREFIX = "nxs_"
_PREFIX_ALPHABET = "abcdefghijklmnopqrstuvwxyz234567"
_PREFIX_LENGTH = 12
_KEY_PATTERN = re.compile(r"^nxs_([a-z2-7]{12})_([A-Za-z0-9_\-]{43})$")
_HASH_PURPOSE = "nexus.api_keys.v1"


@dataclass(frozen=True, slots=True)
class GeneratedKey:
    prefix: str
    secret: str
    secret_hash: str

    @property
    def token(self) -> str:
        return f"{KEY_PREFIX}{self.prefix}_{self.secret}"


@dataclass(frozen=True, slots=True)
class ParsedKey:
    prefix: str
    secret: str


def hash_secret(secret: str) -> str:
    return keyed_hash(_HASH_PURPOSE, secret.encode())


def generate_key() -> GeneratedKey:
    prefix = "".join(secrets.choice(_PREFIX_ALPHABET) for _ in range(_PREFIX_LENGTH))
    secret = secrets.token_urlsafe(32)
    return GeneratedKey(prefix=prefix, secret=secret, secret_hash=hash_secret(secret))


def parse_key(token: str) -> ParsedKey | None:
    match = _KEY_PATTERN.match(token.strip())
    if match is None:
        return None
    return ParsedKey(prefix=match.group(1), secret=match.group(2))


def secret_matches(secret: str, stored_hash: str) -> bool:
    return constant_time_equals(hash_secret(secret), stored_hash)
