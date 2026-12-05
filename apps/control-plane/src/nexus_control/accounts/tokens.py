"""Issuing and validating RS256 access and refresh tokens."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

import jwt
from rest_framework.exceptions import AuthenticationFailed

from nexus_control.accounts.keys import SIGNING_ALGORITHM, get_key_ring
from nexus_control.config import get_settings

TokenType = Literal["access", "refresh"]
ACCESS: TokenType = "access"
REFRESH: TokenType = "refresh"
_REQUIRED_CLAIMS = ["iss", "aud", "sub", "sid", "jti", "iat", "exp", "typ"]


def audience_for(token_type: TokenType) -> str:
    config = get_settings()
    # Refresh tokens get a distinct audience so no resource server ever accepts them as access tokens.
    return config.jwt_audience if token_type == ACCESS else f"{config.jwt_issuer}:refresh"


@dataclass(frozen=True, slots=True)
class TokenClaims:
    token_type: TokenType
    user_id: uuid.UUID
    session_id: uuid.UUID
    token_id: uuid.UUID
    issued_at: datetime
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class EncodedToken:
    value: str
    expires_at: datetime


def issue_token(
    *,
    token_type: TokenType,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    token_id: uuid.UUID,
    issued_at: datetime,
    expires_at: datetime,
) -> EncodedToken:
    key = get_key_ring().current
    if key.private_key is None:  # pragma: no cover - the current key always has a private part
        raise RuntimeError("The current signing key has no private key.")
    payload = {
        "iss": get_settings().jwt_issuer,
        "aud": audience_for(token_type),
        "sub": str(user_id),
        "sid": str(session_id),
        "jti": str(token_id),
        "iat": int(issued_at.timestamp()),
        "nbf": int(issued_at.timestamp()),
        "exp": int(expires_at.timestamp()),
        "typ": token_type,
    }
    value = jwt.encode(
        payload, key.private_key, algorithm=SIGNING_ALGORITHM, headers={"kid": key.kid}
    )
    return EncodedToken(value=value, expires_at=expires_at.replace(microsecond=0))


def access_token_lifetime() -> timedelta:
    return timedelta(seconds=get_settings().access_token_ttl_seconds)


def decode_token(token: str, *, expected_type: TokenType) -> TokenClaims:
    """Validate signature, algorithm, issuer, audience, time claims, and token type."""
    try:
        header = jwt.get_unverified_header(token)
    except jwt.InvalidTokenError as exc:
        raise AuthenticationFailed("Malformed token.", code="authentication_failed") from exc
    if header.get("alg") != SIGNING_ALGORITHM:
        raise AuthenticationFailed("Unsupported token algorithm.", code="authentication_failed")
    key = get_key_ring().verification_keys.get(str(header.get("kid", "")))
    if key is None:
        raise AuthenticationFailed("Unknown signing key.", code="authentication_failed")
    try:
        payload = jwt.decode(
            token,
            key.public_key,
            algorithms=[SIGNING_ALGORITHM],
            audience=audience_for(expected_type),
            issuer=get_settings().jwt_issuer,
            options={"require": _REQUIRED_CLAIMS},
            leeway=5,
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationFailed("Token has expired.", code="token_expired") from exc
    except jwt.InvalidTokenError as exc:
        raise AuthenticationFailed("Invalid token.", code="authentication_failed") from exc
    if payload.get("typ") != expected_type:
        raise AuthenticationFailed("Wrong token type.", code="authentication_failed")
    try:
        return TokenClaims(
            token_type=expected_type,
            user_id=uuid.UUID(payload["sub"]),
            session_id=uuid.UUID(payload["sid"]),
            token_id=uuid.UUID(payload["jti"]),
            issued_at=datetime.fromtimestamp(payload["iat"], tz=UTC),
            expires_at=datetime.fromtimestamp(payload["exp"], tz=UTC),
        )
    except (ValueError, TypeError) as exc:
        raise AuthenticationFailed("Invalid token claims.", code="authentication_failed") from exc
