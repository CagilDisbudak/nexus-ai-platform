# ADR-0016: Encryption of provider credentials

- Status: Accepted
- Date: 2026-12-05

## Context

Organization administrators store API keys for model providers in the gateway. These are high-value secrets:
they cost money if stolen and may grant access to other systems. LLM-002 requires encryption at rest and that
credentials are never returned to clients or placed in prompts.

## Decision

- **Algorithm:** AES-256-GCM with a random 96-bit nonce per encryption (`cryptography`'s `AESGCM`).
- **Key:** a 32-byte key from `NEXUS_GATEWAY_ENCRYPTION_KEY` (hex or base64), required outside tests; `make env`
  generates it. Production deployments inject it from a secret manager (KMS-backed envelope encryption with
  AWS KMS is the Phase 10 option).
- **Binding:** the associated data is `nexus.provider-credential:<organization_id>:<provider_id>`, so a
  ciphertext copied into another row or tenant fails authentication.
- **Format:** `v1.<key id>.<base64url(nonce‖ciphertext‖tag)>`, where the key ID is the first 8 hex characters of
  SHA-256(key). Decryption with a different key fails explicitly, which supports detecting and planning key
  rotation.
- **Exposure rules:** the API accepts keys write-only and returns only `has_credential` and a four-character
  hint; audit metadata records `key_configured` and never the value; decrypted keys exist only in memory for the
  outbound call; LiteLLM receives them as call parameters, never through prompts or environment variables.

## Alternatives

- **Database encryption (pgcrypto, TDE):** protects disks, but the application role could still read
  plaintext, and keys would live next to the data.
- **External secret manager per credential (Vault, AWS Secrets Manager):** strongest separation, but adds a
  required dependency for the default installation; planned as an optional backend.
- **Fernet:** simple, but no associated data for tenant binding.

## Consequences

- A database dump without the encryption key does not reveal provider credentials.
- Losing the key makes stored credentials unrecoverable (administrators must re-enter them).

## Trade-offs

- Key rotation currently requires re-entering credentials; a re-encryption command that accepts the previous
  key is planned.
- The key is available to the gateway process; a compromised gateway can decrypt credentials it serves.

## Current implementation status

Implemented in Phase 2 (`services/llm-gateway/src/nexus_gateway/security/crypto.py`) with tests for round trips,
tenant/provider binding, wrong keys, and tampering.
