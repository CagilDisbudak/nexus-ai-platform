"""Authentication endpoints, the current user, sessions, and the JWKS document."""

from __future__ import annotations

from typing import Any

from django.http import HttpRequest, JsonResponse
from django.utils import timezone
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.exceptions import AuthenticationFailed, NotAuthenticated, NotFound
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from nexus_control.accounts.authentication import bearer_token, current_session, current_user
from nexus_control.accounts.keys import get_key_ring
from nexus_control.accounts.models import AuthSession
from nexus_control.accounts.serializers import (
    ChangePasswordResponseSerializer,
    ChangePasswordSerializer,
    LoginSerializer,
    LogoutSerializer,
    RefreshSerializer,
    RegisterSerializer,
    SessionSerializer,
    TokenResponseSerializer,
    UpdateUserSerializer,
    UserSerializer,
)
from nexus_control.accounts.services import (
    IssuedTokens,
    authenticate_credentials,
    change_password,
    end_session,
    register_user,
    revoke_user_session,
    rotate_refresh_token,
    session_from_refresh_token,
    start_session,
)
from nexus_control.accounts.tokens import ACCESS, decode_token
from nexus_control.audit.actors import Actor
from nexus_control.audit.services import record_event
from nexus_control.common.exceptions import OriginNotAllowedError
from nexus_control.common.throttling import (
    LoginEmailRateThrottle,
    LoginIPRateThrottle,
    RefreshRateThrottle,
    RegisterRateThrottle,
)
from nexus_control.config import get_settings
from nexus_control.iam.permissions import RequiresInteractiveSession

REFRESH_COOKIE = "nexus_refresh"
REFRESH_COOKIE_PATH = "/api/v1/auth"


def _set_refresh_cookie(response: Response, tokens: IssuedTokens) -> None:
    max_age = max(0, int((tokens.refresh.expires_at - timezone.now()).total_seconds()))
    response.set_cookie(
        REFRESH_COOKIE,
        tokens.refresh.value,
        max_age=max_age,
        path=REFRESH_COOKIE_PATH,
        secure=get_settings().effective_cookie_secure,
        httponly=True,
        samesite="Strict",
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(REFRESH_COOKIE, path=REFRESH_COOKIE_PATH, samesite="Strict")


def _ensure_allowed_origin(request: Request) -> None:
    """CSRF defense for cookie-authenticated endpoints (in addition to SameSite=Strict and JSON-only)."""
    origin = request.headers.get("Origin")
    if origin is None:
        return
    allowed = set(get_settings().allowed_origins)
    allowed.add(f"{request.scheme}://{request.get_host()}")
    if origin not in allowed:
        raise OriginNotAllowedError()


def _token_response(tokens: IssuedTokens, transport: str, status_code: int = 200) -> Response:
    now = timezone.now()
    body: dict[str, Any] = {
        "token_type": "Bearer",  # nosec B105 - OAuth token type, not a credential
        "access_token": tokens.access.value,
        "expires_in": max(0, int((tokens.access.expires_at - now).total_seconds())),
        "access_token_expires_at": tokens.access.expires_at,
        "refresh_token_expires_at": tokens.refresh.expires_at,
        "user": UserSerializer(tokens.user).data,
    }
    if transport == "body":
        body["refresh_token"] = tokens.refresh.value
    response = Response(body, status=status_code)
    response["Cache-Control"] = "no-store"
    if transport == "cookie":
        _set_refresh_cookie(response, tokens)
    return response


class PublicAuthView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get_authenticate_header(self, request: Request) -> str:
        # Without authentication classes DRF would turn 401 responses into 403.
        return 'Bearer realm="nexus"'


class RegisterView(PublicAuthView):
    throttle_classes = [RegisterRateThrottle]

    @extend_schema(
        operation_id="auth_register",
        request=RegisterSerializer,
        responses={201: TokenResponseSerializer},
        tags=["auth"],
    )
    def post(self, request: Request) -> Response:
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        user = register_user(
            email=data["email"],
            password=data["password"],
            display_name=data["display_name"],
            invitation_token=data.get("invitation_token") or None,
        )
        tokens = start_session(user=user)
        return _token_response(tokens, data["refresh_token_transport"], status.HTTP_201_CREATED)


class LoginView(PublicAuthView):
    throttle_classes = [LoginIPRateThrottle, LoginEmailRateThrottle]

    @extend_schema(
        operation_id="auth_login",
        request=LoginSerializer,
        responses={200: TokenResponseSerializer},
        tags=["auth"],
    )
    def post(self, request: Request) -> Response:
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        user = authenticate_credentials(email=data["email"], password=data["password"])
        tokens = start_session(user=user)
        return _token_response(tokens, data["refresh_token_transport"])


class RefreshView(PublicAuthView):
    throttle_classes = [RefreshRateThrottle]

    @extend_schema(
        operation_id="auth_refresh",
        request=RefreshSerializer,
        responses={200: TokenResponseSerializer},
        tags=["auth"],
        description=(
            "Rotates the refresh token. Browsers send it in the `nexus_refresh` cookie; programmatic clients "
            "send it in the body and receive the rotated token in the body."
        ),
    )
    def post(self, request: Request) -> Response:
        serializer = RefreshSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        raw = serializer.validated_data.get("refresh_token")
        from_cookie = raw is None
        if from_cookie:
            _ensure_allowed_origin(request)
            raw = request.COOKIES.get(REFRESH_COOKIE)
        if not raw:
            raise NotAuthenticated("No refresh token provided.")
        try:
            tokens = rotate_refresh_token(raw)
        except AuthenticationFailed as exc:
            response = self.handle_exception(exc)
            if from_cookie:
                _clear_refresh_cookie(response)
            return response
        return _token_response(tokens, "cookie" if from_cookie else "body")


class LogoutView(PublicAuthView):
    @extend_schema(
        operation_id="auth_logout",
        request=LogoutSerializer,
        responses={204: OpenApiResponse(description="Session revoked (idempotent).")},
        tags=["auth"],
    )
    def post(self, request: Request) -> Response:
        serializer = LogoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        raw = serializer.validated_data.get("refresh_token")
        if raw is None:
            _ensure_allowed_origin(request)
            raw = request.COOKIES.get(REFRESH_COOKIE)
        session: AuthSession | None = session_from_refresh_token(raw) if raw else None
        if session is None:
            session = _session_from_access_token(request)
        if session is not None:
            end_session(session)
        response = Response(status=status.HTTP_204_NO_CONTENT)
        _clear_refresh_cookie(response)
        return response


def _session_from_access_token(request: Request) -> AuthSession | None:
    token = bearer_token(request)
    if token is None:
        return None
    try:
        claims = decode_token(token, expected_type=ACCESS)
    except Exception:  # noqa: BLE001 - an invalid access token simply identifies no session
        return None
    return AuthSession.objects.select_related("user").filter(pk=claims.session_id).first()


class MeView(APIView):
    def get_permissions(self) -> list[Any]:
        if self.request.method == "GET":
            return [IsAuthenticated()]
        return [IsAuthenticated(), RequiresInteractiveSession()]

    @extend_schema(operation_id="users_me_retrieve", responses=UserSerializer, tags=["users"])
    def get(self, request: Request) -> Response:
        return Response(UserSerializer(current_user(request)).data)

    @extend_schema(
        operation_id="users_me_update",
        request=UpdateUserSerializer,
        responses=UserSerializer,
        tags=["users"],
    )
    def patch(self, request: Request) -> Response:
        serializer = UpdateUserSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = current_user(request)
        display_name = serializer.validated_data["display_name"].strip()
        if display_name != user.display_name:
            user.display_name = display_name
            user.save(update_fields=["display_name", "updated_at"])
            record_event(
                action="user.profile.updated",
                actor=Actor.for_user(user),
                resource_type="user",
                resource_id=user.pk,
                metadata={"fields": ["display_name"]},
            )
        return Response(UserSerializer(user).data)


class ChangePasswordView(APIView):
    permission_classes = [IsAuthenticated, RequiresInteractiveSession]

    @extend_schema(
        operation_id="users_me_change_password",
        request=ChangePasswordSerializer,
        responses=ChangePasswordResponseSerializer,
        tags=["users"],
    )
    def post(self, request: Request) -> Response:
        serializer = ChangePasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        revoked = change_password(
            user=current_user(request),
            current_session=current_session(request),
            current_password=serializer.validated_data["current_password"],
            new_password=serializer.validated_data["new_password"],
        )
        return Response({"revoked_sessions": revoked})


class SessionListView(APIView):
    permission_classes = [IsAuthenticated, RequiresInteractiveSession]

    @extend_schema(
        operation_id="users_me_sessions_list",
        responses=SessionSerializer(many=True),
        tags=["users"],
    )
    def get(self, request: Request) -> Response:
        sessions = AuthSession.objects.filter(
            user=current_user(request), revoked_at__isnull=True, expires_at__gt=timezone.now()
        ).order_by("-created_at")
        current = current_session(request)
        serializer = SessionSerializer(
            sessions, many=True, context={"current_session_id": current.pk if current else None}
        )
        return Response(serializer.data)


class SessionDetailView(APIView):
    permission_classes = [IsAuthenticated, RequiresInteractiveSession]

    @extend_schema(
        operation_id="users_me_sessions_revoke",
        responses={204: OpenApiResponse(description="Session revoked.")},
        tags=["users"],
    )
    def delete(self, request: Request, session_id: Any) -> Response:
        if revoke_user_session(user=current_user(request), session_id=session_id) is None:
            raise NotFound()
        return Response(status=status.HTTP_204_NO_CONTENT)


def jwks(request: HttpRequest) -> JsonResponse:
    response = JsonResponse(get_key_ring().jwks())
    response["Cache-Control"] = "public, max-age=300"
    return response
