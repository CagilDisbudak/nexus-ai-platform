"""AES-256-GCM encryption of delegation tokens at rest, bound to the evaluation run they belong to.

The same scheme as the agent engine (ADR-0022): `v1.<key id>.<base64url(nonce || ciphertext || tag)>`, with the
run ID as associated data, so a ciphertext copied to another run (or sealed with another key) does not decrypt.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import os
import uuid

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class SecretBoxError(ValueError):
    """The ciphertext cannot be decrypted with this key for this run."""


class SecretBox:
    def __init__(self, key: bytes) -> None:
        self._aead = AESGCM(key)
        self._key_id = hashlib.sha256(key).hexdigest()[:8]

    @staticmethod
    def _aad(run_id: uuid.UUID) -> bytes:
        return f"nexus.knowledge.evaluation-delegation:{run_id}".encode()

    def encrypt(self, plaintext: str, *, run_id: uuid.UUID) -> str:
        nonce = os.urandom(12)
        sealed = self._aead.encrypt(nonce, plaintext.encode(), self._aad(run_id))
        return f"v1.{self._key_id}.{base64.urlsafe_b64encode(nonce + sealed).decode()}"

    def decrypt(self, ciphertext: str, *, run_id: uuid.UUID) -> str:
        try:
            version, key_id, payload = ciphertext.split(".", 2)
        except ValueError as exc:
            raise SecretBoxError("Malformed ciphertext.") from exc
        if version != "v1" or key_id != self._key_id:
            raise SecretBoxError("The ciphertext was sealed with another key.")
        try:
            raw = base64.urlsafe_b64decode(payload)
        except (ValueError, binascii.Error) as exc:
            raise SecretBoxError("Malformed ciphertext.") from exc
        try:
            return self._aead.decrypt(raw[:12], raw[12:], self._aad(run_id)).decode()
        except (InvalidTag, ValueError) as exc:
            raise SecretBoxError("The ciphertext does not belong to this run.") from exc
