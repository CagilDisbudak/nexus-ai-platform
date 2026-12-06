"""AES-256-GCM encryption of integration credentials at rest, bound to the server they belong to (ADR-0026)."""

from __future__ import annotations

import base64
import hashlib
import os
import uuid

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class SecretBoxError(ValueError):
    """The ciphertext cannot be decrypted with this key for this execution."""


class SecretBox:
    def __init__(self, key: bytes) -> None:
        self._aead = AESGCM(key)
        self._key_id = hashlib.sha256(key).hexdigest()[:8]

    @staticmethod
    def _aad(server_id: uuid.UUID) -> bytes:
        return f"nexus.hub.credential:{server_id}".encode()

    def encrypt(self, plaintext: str, *, server_id: uuid.UUID) -> str:
        nonce = os.urandom(12)
        sealed = self._aead.encrypt(nonce, plaintext.encode(), self._aad(server_id))
        return f"v1.{self._key_id}.{base64.urlsafe_b64encode(nonce + sealed).decode()}"

    def decrypt(self, ciphertext: str, *, server_id: uuid.UUID) -> str:
        try:
            version, key_id, payload = ciphertext.split(".", 2)
        except ValueError as exc:
            raise SecretBoxError("Malformed ciphertext.") from exc
        if version != "v1" or key_id != self._key_id:
            raise SecretBoxError("The ciphertext was sealed with another key.")
        raw = base64.urlsafe_b64decode(payload)
        try:
            return self._aead.decrypt(raw[:12], raw[12:], self._aad(server_id)).decode()
        except InvalidTag as exc:
            raise SecretBoxError("The ciphertext does not belong to this server.") from exc
