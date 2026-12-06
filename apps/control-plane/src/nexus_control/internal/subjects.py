"""Credentials forwarded by platform services ("subjects") and their evaluation (ADR-0014, ADR-0022).

A subject is the principal behind a forwarded credential: an access token (user session), a personal API key
(user), a service-account API key (service account), or a delegation token derived from one of these.
Authorization helpers read DRF-request-like ``user`` and ``auth`` attributes, so a ``Subject`` can be passed
wherever they expect a request.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from rest_framework import status
from rest_framework.exceptions import AuthenticationFailed, NotFound

from nexus_control.accounts import delegation
from nexus_control.accounts.authentication import SessionAuth, authenticate_access_token
from nexus_control.accounts.models import User
from nexus_control.audit.actors import Actor
from nexus_control.common.exceptions import ProblemError
from nexus_control.iam.api_keys import KEY_PREFIX
from nexus_control.iam.authentication import authenticate_api_key
from nexus_control.iam.authorization import (
    AccessContext,
    resolve_organization_access,
    resolve_workspace_access,
)
from nexus_control.iam.models import APIKey, ServiceAccount


class SubjectAuthenticationError(ProblemError):
    """The forwarded credential is invalid; mirrors the subject's authentication error code."""

    status_code = status.HTTP_401_UNAUTHORIZED
    default_detail = "The forwarded credential is not valid."
    default_code = "authentication_failed"
    title = "Authentication required"


@dataclass
class Subject:
    # ``user`` holds the principal (a User or a ServiceAccount) so authorization helpers can read it like
    # ``request.user``; not frozen because those helpers cache permissions on the object.
    user: User | ServiceAccount
    auth: SessionAuth | APIKey
    claims: delegation.DelegationClaims | None = None

    @property
    def principal(self) -> User | ServiceAccount:
        return self.user

    @property
    def is_service_account(self) -> bool:
        return isinstance(self.user, ServiceAccount)

    @property
    def principal_type(self) -> str:
        return "service_account" if self.is_service_account else "user"

    @property
    def api_key(self) -> APIKey | None:
        return self.auth if isinstance(self.auth, APIKey) else None

    @property
    def label(self) -> str:
        return self.user.name if isinstance(self.user, ServiceAccount) else self.user.email

    def actor(self) -> Actor:
        return Actor.for_principal(self.user, self.auth)

    def workspace_access(self, workspace_id: uuid.UUID) -> AccessContext:
        """Access to a workspace; a delegation is bound to its workspace and limited to its scopes."""
        if self.claims is not None and workspace_id != self.claims.workspace_id:
            raise NotFound()
        access = resolve_workspace_access(self, workspace_id)
        if self.claims is None:
            return access
        return AccessContext(
            organization=access.organization,
            workspace=access.workspace,
            permissions=access.permissions & self.claims.scopes,
        )

    def organization_access(self, organization_id: uuid.UUID) -> AccessContext:
        if self.claims is not None and organization_id != self.claims.organization_id:
            raise NotFound()
        access = resolve_organization_access(self, organization_id)
        if self.claims is None:
            return access
        return AccessContext(
            organization=access.organization,
            workspace=None,
            permissions=access.permissions & self.claims.scopes,
        )


def _subject_error(exc: AuthenticationFailed) -> SubjectAuthenticationError:
    codes = exc.get_codes()
    return SubjectAuthenticationError(
        str(exc.detail), code=codes if isinstance(codes, str) else "authentication_failed"
    )


def authenticate_subject(token: str) -> Subject:
    """Authenticate a forwarded credential; raises ``SubjectAuthenticationError`` (401)."""
    try:
        if token.startswith(KEY_PREFIX):
            principal, key = authenticate_api_key(token)
            return Subject(user=principal, auth=key)
        if delegation.looks_like_delegation(token):
            principal, auth, claims = delegation.authenticate(token)
            return Subject(user=principal, auth=auth, claims=claims)
        user, session = authenticate_access_token(token)
        return Subject(user=user, auth=session)
    except AuthenticationFailed as exc:
        raise _subject_error(exc) from exc
