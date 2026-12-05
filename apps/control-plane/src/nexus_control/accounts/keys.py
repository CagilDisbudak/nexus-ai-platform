"""RS256 signing keys: loading, development auto-generation, key IDs, and the JWKS document."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.core.exceptions import ImproperlyConfigured

from nexus_control.config import get_settings

SIGNING_ALGORITHM = "RS256"
_GENERATED_KEY_NAME = "jwt-signing-key.pem"
_RSA_KEY_SIZE = 3072


def _b64url_uint(value: int) -> str:
    raw = value.to_bytes((value.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


@dataclass(frozen=True)
class SigningKey:
    kid: str
    public_key: rsa.RSAPublicKey
    private_key: rsa.RSAPrivateKey | None = None

    def public_jwk(self) -> dict[str, str]:
        numbers = self.public_key.public_numbers()
        return {
            "kty": "RSA",
            "use": "sig",
            "alg": SIGNING_ALGORITHM,
            "kid": self.kid,
            "n": _b64url_uint(numbers.n),
            "e": _b64url_uint(numbers.e),
        }


@dataclass(frozen=True)
class KeyRing:
    current: SigningKey
    verification_keys: dict[str, SigningKey]

    def jwks(self) -> dict[str, list[dict[str, str]]]:
        return {"keys": [key.public_jwk() for key in self.verification_keys.values()]}


def jwk_thumbprint(public_key: rsa.RSAPublicKey) -> str:
    """RFC 7638 JWK thumbprint (SHA-256), used as the key ID."""
    numbers = public_key.public_numbers()
    canonical = json.dumps(
        {"e": _b64url_uint(numbers.e), "kty": "RSA", "n": _b64url_uint(numbers.n)},
        separators=(",", ":"),
        sort_keys=True,
    )
    return (
        base64.urlsafe_b64encode(hashlib.sha256(canonical.encode()).digest()).rstrip(b"=").decode()
    )


def _load_private_key(path: Path) -> rsa.RSAPrivateKey:
    try:
        key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    except (OSError, ValueError) as exc:
        raise ImproperlyConfigured(f"Cannot load JWT private key from {path}: {exc}") from exc
    if not isinstance(key, rsa.RSAPrivateKey):
        raise ImproperlyConfigured("The JWT private key must be an RSA key (RS256).")
    return key


def _load_public_key(path: Path) -> rsa.RSAPublicKey:
    data = path.read_bytes()
    try:
        key: Any = serialization.load_pem_public_key(data)
    except ValueError:
        key = serialization.load_pem_private_key(data, password=None).public_key()
    if not isinstance(key, rsa.RSAPublicKey):
        raise ImproperlyConfigured(f"Verification key {path} must be an RSA key.")
    return key


def ensure_generated_private_key(directory: Path) -> Path:
    """Create a development signing key once, atomically, with owner-only permissions."""
    target = directory / _GENERATED_KEY_NAME
    if target.exists():
        return target
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    key = rsa.generate_private_key(public_exponent=65537, key_size=_RSA_KEY_SIZE)
    pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    fd, temp_name = tempfile.mkstemp(dir=directory, prefix=".jwt-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(pem)
        Path(temp_name).chmod(0o600)
        # os.link fails if another process created the key first; that key then wins.
        with contextlib.suppress(FileExistsError):
            os.link(temp_name, target)
    finally:
        Path(temp_name).unlink(missing_ok=True)
    return target


@lru_cache(maxsize=1)
def get_key_ring() -> KeyRing:
    config = get_settings()
    if config.jwt_private_key_file is not None:
        private_path = config.jwt_private_key_file
    elif config.effective_jwt_auto_generate:
        private_path = ensure_generated_private_key(config.jwt_key_dir)
    else:
        raise ImproperlyConfigured(
            "No JWT signing key configured. Set NEXUS_JWT_PRIVATE_KEY_FILE (required in production)."
        )
    private_key = _load_private_key(private_path)
    public_key = private_key.public_key()
    current = SigningKey(
        kid=jwk_thumbprint(public_key), public_key=public_key, private_key=private_key
    )
    verification = {current.kid: current}
    for previous_path in config.jwt_previous_public_key_files:
        previous_public = _load_public_key(Path(previous_path))
        previous = SigningKey(kid=jwk_thumbprint(previous_public), public_key=previous_public)
        verification.setdefault(previous.kid, previous)
    return KeyRing(current=current, verification_keys=verification)
