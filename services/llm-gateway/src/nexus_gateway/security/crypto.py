"""Encryption of provider credentials at rest (ADR-0016).

AES-256-GCM with a 96-bit random nonce. The associated data binds each ciphertext to its organization and
provider, so a ciphertext copied into another tenant's row fails to decrypt. The key ID (a short SHA-256
fingerprint of the key) is embedded so key rotation can identify which key encrypted a value.
"""

from __future__ import annotations

import base64
import hashlib
import os
import uuid

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_VERSION = "v1"
_NONCE_BYTES = 12


class CredentialDecryptionError(RuntimeError):
    """The ciphertext is malformed, was produced with another key, or belongs to another record."""


def _associated_data(organization_id: uuid.UUID, provider_id: uuid.UUID) -> bytes:
    return f"nexus.provider-credential:{organization_id}:{provider_id}".encode()


class CredentialCipher:
    def __init__(self, key: bytes) -> None:
        if len(key) != 32:
            raise ValueError("AES-256-GCM requires a 32-byte key.")
        self._aead = AESGCM(key)
        self.key_id = hashlib.sha256(key).hexdigest()[:8]

    def encrypt(self, plaintext: str, *, organization_id: uuid.UUID, provider_id: uuid.UUID) -> str:
        nonce = os.urandom(_NONCE_BYTES)
        sealed = self._aead.encrypt(
            nonce, plaintext.encode(), _associated_data(organization_id, provider_id)
        )
        token = base64.urlsafe_b64encode(nonce + sealed).decode().rstrip("=")
        return f"{_VERSION}.{self.key_id}.{token}"

    def decrypt(
        self, ciphertext: str, *, organization_id: uuid.UUID, provider_id: uuid.UUID
    ) -> str:
        try:
            version, key_id, token = ciphertext.split(".", 2)
        except ValueError as exc:
            raise CredentialDecryptionError("Malformed credential ciphertext.") from exc
        if version != _VERSION:
            raise CredentialDecryptionError(f"Unsupported credential format {version}.")
        if key_id != self.key_id:
            raise CredentialDecryptionError("The credential was encrypted with a different key.")
        raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
        try:
            plaintext = self._aead.decrypt(
                raw[:_NONCE_BYTES],
                raw[_NONCE_BYTES:],
                _associated_data(organization_id, provider_id),
            )
        except InvalidTag as exc:
            raise CredentialDecryptionError("The credential failed authentication.") from exc
        return plaintext.decode()


def credential_hint(secret: str) -> str:
    """A non-reversible hint for administrators (last four characters only)."""
    return f"…{secret[-4:]}" if len(secret) >= 8 else "…"
