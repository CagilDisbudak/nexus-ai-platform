"""Authentication use cases: registration, login, refresh rotation, logout, sessions, passwords."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed, ValidationError

from nexus_control.accounts.models import AuthSession, RefreshToken, User, normalize_email
from nexus_control.accounts.tokens import ACCESS, REFRESH, EncodedToken, decode_token, issue_token
from nexus_control.audit.actors import Actor
from nexus_control.audit.models import Outcome
from nexus_control.audit.services import record_event
from nexus_control.common.context import get_request_context
from nexus_control.common.crypto import keyed_hash
from nexus_control.common.exceptions import (
    ConflictError,
    InvitationRequiredError,
    RegistrationDisabledError,
)
from nexus_control.common.ids import uuid7
from nexus_control.config import get_settings
from nexus_control.tenancy import services as tenancy_services

_INVALID_CREDENTIALS = "Invalid email or password."


@dataclass(frozen=True, slots=True)
class IssuedTokens:
    user: User
    session: AuthSession
    access: EncodedToken
    refresh: EncodedToken


def _password_errors(password: str, user: User) -> list[str]:
    try:
        validate_password(password, user=user)
    except DjangoValidationError as exc:
        return list(exc.messages)
    return []


def register_user(
    *, email: str, password: str, display_name: str, invitation_token: str | None = None
) -> User:
    """Create an account; with an invitation token the new account joins the inviting organization.

    ``open`` mode: anyone may register (an invitation is optional and accepted automatically).
    ``invite_only``: registration requires a valid invitation for the same email (IAM-014, IAM-016).
    """
    mode = get_settings().registration_mode
    if mode == "disabled":
        raise RegistrationDisabledError()
    normalized = normalize_email(email)
    invitation = None
    if invitation_token:
        invitation = tenancy_services.invitation_by_token(invitation_token)
        if invitation is None:
            raise ValidationError({"invitation_token": ["The invitation link is not valid."]})
        tenancy_services.ensure_invitation_usable(invitation, normalized)
    elif mode == "invite_only":
        raise InvitationRequiredError()
    candidate = User(email=normalized, display_name=display_name.strip())
    errors = _password_errors(password, candidate)
    if errors:
        raise ValidationError({"password": errors})
    try:
        with transaction.atomic():
            user = User.objects.create_user(normalized, password, display_name)
            record_event(
                action="auth.user.registered",
                actor=Actor.for_user(user),
                resource_type="user",
                resource_id=user.pk,
                metadata={"invitation_id": invitation.pk} if invitation else None,
            )
            if invitation is not None:
                tenancy_services.accept_invitation(invitation_id=invitation.pk, user=user)
    except IntegrityError as exc:
        raise ConflictError(
            "An account with this email already exists.", code="email_taken"
        ) from exc
    return user


def authenticate_credentials(*, email: str, password: str) -> User:
    normalized = normalize_email(email)
    user = User.objects.filter(email=normalized).first()
    if user is None:
        # Equalize timing with the existing-account path and record a privacy-preserving fingerprint.
        User(email=normalized).set_password(password)
        record_event(
            action="auth.login.failed",
            actor=Actor.anonymous(),
            outcome=Outcome.FAILURE,
            metadata={
                "reason": "unknown_email",
                "email_fingerprint": keyed_hash("nexus.audit.email", normalized.encode())[:16],
            },
        )
        raise AuthenticationFailed(_INVALID_CREDENTIALS, code="authentication_failed")
    if not user.check_password(password) or not user.is_active:
        record_event(
            action="auth.login.failed",
            actor=Actor.for_user(user),
            outcome=Outcome.FAILURE,
            resource_type="user",
            resource_id=user.pk,
            metadata={"reason": "invalid_password" if user.is_active else "inactive_account"},
        )
        raise AuthenticationFailed(_INVALID_CREDENTIALS, code="authentication_failed")
    return user


def _issue_pair(
    user: User, session: AuthSession, refresh: RefreshToken, now: datetime
) -> IssuedTokens:
    config = get_settings()
    access_expires = min(
        now + timedelta(seconds=config.access_token_ttl_seconds), session.expires_at
    )
    access = issue_token(
        token_type=ACCESS,
        user_id=user.pk,
        session_id=session.pk,
        token_id=uuid7(),
        issued_at=now,
        expires_at=access_expires,
    )
    refresh_token = issue_token(
        token_type=REFRESH,
        user_id=user.pk,
        session_id=session.pk,
        token_id=refresh.pk,
        issued_at=now,
        expires_at=refresh.expires_at,
    )
    return IssuedTokens(user=user, session=session, access=access, refresh=refresh_token)


def _new_refresh_record(
    session: AuthSession, now: datetime, parent: RefreshToken | None = None
) -> RefreshToken:
    ttl = timedelta(seconds=get_settings().refresh_token_ttl_seconds)
    return RefreshToken.objects.create(
        session=session,
        parent=parent,
        issued_at=now,
        expires_at=min(now + ttl, session.expires_at),
    )


def start_session(*, user: User) -> IssuedTokens:
    config = get_settings()
    context = get_request_context()
    now = timezone.now()
    with transaction.atomic():
        session = AuthSession.objects.create(
            user=user,
            created_at=now,
            expires_at=now + timedelta(seconds=config.session_max_age_seconds),
            ip_address=context.client_ip,
            user_agent=(context.user_agent or "")[:512],
        )
        refresh = _new_refresh_record(session, now)
        user.last_login = now
        user.save(update_fields=["last_login"])
        record_event(
            action="auth.login.succeeded",
            actor=Actor.for_user(user),
            resource_type="session",
            resource_id=session.pk,
        )
    return _issue_pair(user, session, refresh, now)


def _revoke(session: AuthSession, reason: AuthSession.RevocationReason, now: datetime) -> bool:
    updated = AuthSession.objects.filter(pk=session.pk, revoked_at__isnull=True).update(
        revoked_at=now, revocation_reason=reason
    )
    session.revoked_at = session.revoked_at or now
    return updated == 1


def rotate_refresh_token(raw_token: str) -> IssuedTokens:
    """Exchange a refresh token for a new pair; reuse outside the leeway revokes the whole session."""
    claims = decode_token(raw_token, expected_type=REFRESH)
    leeway = timedelta(seconds=get_settings().refresh_reuse_leeway_seconds)
    reuse_detected = False
    with transaction.atomic():
        token = (
            RefreshToken.objects.select_for_update(of=("self",))
            .select_related("session__user")
            .filter(pk=claims.token_id, session_id=claims.session_id)
            .first()
        )
        if token is None or token.session.user_id != claims.user_id:
            raise AuthenticationFailed("Invalid refresh token.", code="authentication_failed")
        session = token.session
        user = session.user
        if not session.is_active or not user.is_active:
            raise AuthenticationFailed("The session is no longer valid.", code="session_revoked")
        now = timezone.now()
        if token.used_at is not None and now - token.used_at > leeway:
            reuse_detected = True
            _revoke(session, AuthSession.RevocationReason.REFRESH_TOKEN_REUSE, now)
            record_event(
                action="auth.refresh_token.reuse_detected",
                actor=Actor.for_user(user),
                outcome=Outcome.DENIED,
                resource_type="session",
                resource_id=session.pk,
                metadata={"token_id": token.pk},
            )
        else:
            if token.used_at is None:
                token.used_at = now
                token.save(update_fields=["used_at"])
            child = _new_refresh_record(session, now, parent=token)
            session.last_refreshed_at = now
            session.save(update_fields=["last_refreshed_at"])
            issued = _issue_pair(user, session, child, now)
    # Raised after the transaction commits so the revocation is persisted.
    if reuse_detected:
        raise AuthenticationFailed(
            "Refresh token reuse detected; the session was revoked.", code="session_revoked"
        )
    return issued


def session_from_refresh_token(raw_token: str) -> AuthSession | None:
    try:
        claims = decode_token(raw_token, expected_type=REFRESH)
    except AuthenticationFailed:
        return None
    return (
        AuthSession.objects.select_related("user")
        .filter(pk=claims.session_id, user_id=claims.user_id)
        .first()
    )


def end_session(session: AuthSession) -> None:
    with transaction.atomic():
        if _revoke(session, AuthSession.RevocationReason.LOGOUT, timezone.now()):
            record_event(
                action="auth.logout",
                actor=Actor.for_user(session.user),
                resource_type="session",
                resource_id=session.pk,
            )


def revoke_user_session(*, user: User, session_id: uuid.UUID) -> AuthSession | None:
    session = AuthSession.objects.select_related("user").filter(pk=session_id, user=user).first()
    if session is None:
        return None
    with transaction.atomic():
        if _revoke(session, AuthSession.RevocationReason.USER_REVOKED, timezone.now()):
            record_event(
                action="auth.session.revoked",
                actor=Actor.for_user(user),
                resource_type="session",
                resource_id=session.pk,
            )
    return session


def change_password(
    *, user: User, current_session: AuthSession | None, current_password: str, new_password: str
) -> int:
    """Change the password and revoke every other active session. Returns the number revoked."""
    if not user.check_password(current_password):
        record_event(
            action="auth.password.change_failed",
            actor=Actor.for_user(user),
            outcome=Outcome.FAILURE,
            resource_type="user",
            resource_id=user.pk,
        )
        raise ValidationError({"current_password": ["The current password is incorrect."]})
    errors = _password_errors(new_password, user)
    if errors:
        raise ValidationError({"new_password": errors})
    now = timezone.now()
    with transaction.atomic():
        user.set_password(new_password)
        user.password_changed_at = now
        user.save(update_fields=["password", "password_changed_at", "updated_at"])
        others = AuthSession.objects.filter(user=user, revoked_at__isnull=True)
        if current_session is not None:
            others = others.exclude(pk=current_session.pk)
        revoked = others.update(
            revoked_at=now, revocation_reason=AuthSession.RevocationReason.PASSWORD_CHANGED
        )
        record_event(
            action="auth.password.changed",
            actor=Actor.for_user(user),
            resource_type="user",
            resource_id=user.pk,
            metadata={"revoked_sessions": revoked},
        )
    return revoked


def purge_expired_sessions(*, older_than: timedelta) -> int:
    """Delete sessions that expired or were revoked longer than ``older_than`` ago."""
    cutoff = timezone.now() - older_than
    expired = AuthSession.objects.filter(expires_at__lt=cutoff)
    revoked = AuthSession.objects.filter(revoked_at__lt=cutoff)
    deleted, _ = (expired | revoked).delete()
    return deleted
