"""DRF authentication with session-bound access tokens."""

from __future__ import annotations

from dataclasses import dataclass

from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed, NotAuthenticated, PermissionDenied
from rest_framework.request import Request

from nexus_control.accounts.models import AuthSession, User
from nexus_control.accounts.tokens import ACCESS, TokenClaims, decode_token
from nexus_control.iam.api_keys import KEY_PREFIX


@dataclass(frozen=True, slots=True)
class SessionAuth:
    """``request.auth`` for interactive users."""

    session: AuthSession
    claims: TokenClaims
    is_api_key: bool = False

    @property
    def pk(self) -> object:
        return self.session.pk


def current_user(request: Request) -> User:
    """The authenticated user of a request guarded by ``IsAuthenticated``.

    Service accounts (authenticated with their API keys) are not users: operations that need a person
    refuse them with ``403 user_required``.
    """
    user: object = request.user
    if isinstance(user, User):
        return user
    if getattr(user, "is_service_account", False):
        raise PermissionDenied(
            "This operation requires a user account; service accounts are not accepted.",
            code="user_required",
        )
    raise NotAuthenticated()  # pragma: no cover - guarded by IsAuthenticated


def current_session(request: Request) -> AuthSession | None:
    auth = request.auth
    return auth.session if isinstance(auth, SessionAuth) else None


def bearer_token(request: Request) -> str | None:
    parts = get_authorization_header(request).split()
    if not parts or parts[0].lower() != b"bearer":
        return None
    if len(parts) != 2:
        raise AuthenticationFailed("Invalid Authorization header.", code="authentication_failed")
    try:
        return parts[1].decode("ascii")
    except UnicodeDecodeError as exc:
        raise AuthenticationFailed(
            "Invalid Authorization header.", code="authentication_failed"
        ) from exc


def authenticate_access_token(token: str) -> tuple[User, SessionAuth]:
    """Validate an access token and its session; raises ``AuthenticationFailed``."""
    claims = decode_token(token, expected_type=ACCESS)
    # One query loads the session and the user; revoked or expired sessions fail immediately.
    session = (
        AuthSession.objects.select_related("user")
        .filter(pk=claims.session_id, user_id=claims.user_id)
        .first()
    )
    if session is None or not session.is_active:
        raise AuthenticationFailed("The session is no longer valid.", code="session_revoked")
    if not session.user.is_active:
        raise AuthenticationFailed("The account is disabled.", code="authentication_failed")
    return session.user, SessionAuth(session=session, claims=claims)


class AccessTokenAuthentication(BaseAuthentication):
    def authenticate(self, request: Request) -> tuple[User, SessionAuth] | None:
        token = bearer_token(request)
        if token is None or token.startswith(KEY_PREFIX):
            return None
        return authenticate_access_token(token)

    def authenticate_header(self, request: Request) -> str:
        return 'Bearer realm="nexus"'
