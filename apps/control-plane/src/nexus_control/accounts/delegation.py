"""Delegation tokens: let a trusted service act for a user after the user's request has ended (ADR-0022).

The agent engine runs executions in background workers, long after the caller's access token expires. At
submission it exchanges the caller's credential for a delegation token. The token is an RS256 JWT with its
own audience and type, bound to the principal (session or API key), one organization and workspace, an
explicit permission scope, the delegating service, and a reference (the execution ID). It is never accepted
as an access token.

Every use re-validates the underlying session or API key and the principal's current roles, and the granted
permissions are the intersection of the token's scope and the principal's permissions at that moment, so
revoking a session, an API key, or a role assignment takes effect for running executions as well.

Service-account API keys can be delegated too (IAM-015): the subject (``sub``) is then the service account's
ID, and disabling the service account ends the delegation.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed

from nexus_control.accounts.authentication import SessionAuth
from nexus_control.accounts.keys import SIGNING_ALGORITHM, get_key_ring
from nexus_control.accounts.models import AuthSession, User
from nexus_control.accounts.tokens import ACCESS, TokenClaims
from nexus_control.config import get_settings
from nexus_control.iam.authentication import key_principal
from nexus_control.iam.models import APIKey, ServiceAccount

DELEGATION_TYPE = "delegation"
_REQUIRED = ["iss", "aud", "sub", "jti", "iat", "exp", "typ", "org", "ws", "scp", "act"]


def audience() -> str:
    return f"{get_settings().jwt_issuer}:delegation"


def looks_like_delegation(token: str) -> bool:
    """Cheap pre-check on the unverified payload; the signature is verified in ``decode``."""
    try:
        return bool(
            jwt.decode(token, options={"verify_signature": False}).get("typ") == DELEGATION_TYPE
        )
    except jwt.InvalidTokenError:
        return False


@dataclass(frozen=True, slots=True)
class DelegationClaims:
    token_id: uuid.UUID
    # The subject: a user, or a service account when the delegation was derived from its API key.
    user_id: uuid.UUID
    session_id: uuid.UUID | None
    api_key_id: uuid.UUID | None
    organization_id: uuid.UUID
    workspace_id: uuid.UUID
    scopes: frozenset[str]
    service: str
    reference: str
    issued_at: datetime
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class IssuedDelegation:
    token: str
    claims: DelegationClaims


def issue(
    *,
    user: User | ServiceAccount,
    auth: SessionAuth | APIKey,
    organization_id: uuid.UUID,
    workspace_id: uuid.UUID,
    scopes: frozenset[str],
    service: str,
    reference: str,
    ttl_seconds: int,
) -> IssuedDelegation:
    return issue_bound(
        user=user,
        session_id=auth.session.pk if isinstance(auth, SessionAuth) else None,
        api_key_id=auth.pk if isinstance(auth, APIKey) else None,
        organization_id=organization_id,
        workspace_id=workspace_id,
        scopes=scopes,
        service=service,
        reference=reference,
        ttl_seconds=ttl_seconds,
    )


def issue_bound(
    *,
    user: User | ServiceAccount,
    session_id: uuid.UUID | None,
    api_key_id: uuid.UUID | None,
    organization_id: uuid.UUID,
    workspace_id: uuid.UUID,
    scopes: frozenset[str],
    service: str,
    reference: str,
    ttl_seconds: int,
) -> IssuedDelegation:
    """A delegation bound to a stored session or API key (both re-validated whenever the token is used).

    Workflow runs use this to act for the person who started them (ADR-0036).
    """
    if (session_id is None) == (api_key_id is None):
        raise ValueError("Exactly one of session_id and api_key_id is required.")
    key = get_key_ring().current
    if key.private_key is None:  # pragma: no cover - the current key always has a private part
        raise RuntimeError("The current signing key has no private key.")
    now = datetime.now(UTC).replace(microsecond=0)
    ttl = min(ttl_seconds, get_settings().delegation_max_ttl_seconds)
    claims = DelegationClaims(
        token_id=uuid.uuid4(),
        user_id=user.pk,
        session_id=session_id,
        api_key_id=api_key_id,
        organization_id=organization_id,
        workspace_id=workspace_id,
        scopes=scopes,
        service=service,
        reference=reference,
        issued_at=now,
        expires_at=now + timedelta(seconds=ttl),
    )
    payload: dict[str, Any] = {
        "iss": get_settings().jwt_issuer,
        "aud": audience(),
        "typ": DELEGATION_TYPE,
        "sub": str(claims.user_id),
        "sid": str(claims.session_id) if claims.session_id else None,
        "akid": str(claims.api_key_id) if claims.api_key_id else None,
        "org": str(organization_id),
        "ws": str(workspace_id),
        "scp": sorted(scopes),
        "act": service,
        "ref": reference,
        "jti": str(claims.token_id),
        "iat": int(now.timestamp()),
        "nbf": int(now.timestamp()),
        "exp": int(claims.expires_at.timestamp()),
    }
    token = jwt.encode(
        payload, key.private_key, algorithm=SIGNING_ALGORITHM, headers={"kid": key.kid}
    )
    return IssuedDelegation(token=token, claims=claims)


def decode(token: str) -> DelegationClaims:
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
            audience=audience(),
            issuer=get_settings().jwt_issuer,
            options={"require": _REQUIRED},
            leeway=5,
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationFailed(
            "The delegation has expired.", code="delegation_expired"
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise AuthenticationFailed(
            "Invalid delegation token.", code="authentication_failed"
        ) from exc
    if payload.get("typ") != DELEGATION_TYPE or not isinstance(payload.get("scp"), list):
        raise AuthenticationFailed("Wrong token type.", code="authentication_failed")
    try:
        session_id = uuid.UUID(payload["sid"]) if payload.get("sid") else None
        api_key_id = uuid.UUID(payload["akid"]) if payload.get("akid") else None
        if (session_id is None) == (api_key_id is None):
            raise ValueError("exactly one of sid and akid is required")
        return DelegationClaims(
            token_id=uuid.UUID(payload["jti"]),
            user_id=uuid.UUID(payload["sub"]),
            session_id=session_id,
            api_key_id=api_key_id,
            organization_id=uuid.UUID(payload["org"]),
            workspace_id=uuid.UUID(payload["ws"]),
            scopes=frozenset(str(code) for code in payload["scp"]),
            service=str(payload["act"]),
            reference=str(payload.get("ref") or ""),
            issued_at=datetime.fromtimestamp(payload["iat"], tz=UTC),
            expires_at=datetime.fromtimestamp(payload["exp"], tz=UTC),
        )
    except (KeyError, ValueError, TypeError) as exc:
        raise AuthenticationFailed(
            "Invalid delegation claims.", code="authentication_failed"
        ) from exc


def authenticate(
    token: str,
) -> tuple[User | ServiceAccount, SessionAuth | APIKey, DelegationClaims]:
    """Validate a delegation token and the credential it was derived from."""
    principal: User | ServiceAccount
    claims = decode(token)
    if claims.session_id is not None:
        session = (
            AuthSession.objects.select_related("user")
            .filter(pk=claims.session_id, user_id=claims.user_id)
            .first()
        )
        if session is None or not session.is_active:
            raise AuthenticationFailed(
                "The delegating session was revoked.", code="session_revoked"
            )
        principal = session.user
        token_claims = TokenClaims(
            token_type=ACCESS,
            user_id=claims.user_id,
            session_id=session.pk,
            token_id=claims.token_id,
            issued_at=claims.issued_at,
            expires_at=claims.expires_at,
        )
        auth: SessionAuth | APIKey = SessionAuth(session=session, claims=token_claims)
    elif claims.api_key_id is not None:
        key = (
            APIKey.objects.select_related("owner", "service_account")
            .filter(pk=claims.api_key_id)
            .filter(Q(owner_id=claims.user_id) | Q(service_account_id=claims.user_id))
            .first()
        )
        if (
            key is None
            or not key.is_usable
            or (key.expires_at and key.expires_at <= timezone.now())
        ):
            raise AuthenticationFailed(
                "The delegating API key is revoked or expired.", code="authentication_failed"
            )
        principal, auth = key_principal(key), key
    else:  # pragma: no cover - decode() requires exactly one of sid and akid
        raise AuthenticationFailed("Invalid delegation claims.", code="authentication_failed")
    if not principal.is_active:
        raise AuthenticationFailed("The account is disabled.", code="authentication_failed")
    return principal, auth, claims
