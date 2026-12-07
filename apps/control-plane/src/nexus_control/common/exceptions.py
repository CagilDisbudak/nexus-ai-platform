"""RFC 9457 problem details for every API error."""

from __future__ import annotations

from typing import Any

import structlog
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import exception_handler

from nexus_control.common.context import get_request_context

logger = structlog.get_logger("nexus.errors")

PROBLEM_CONTENT_TYPE = "application/problem+json"


class ProblemError(exceptions.APIException):
    """Base class for domain errors that map to a specific HTTP status and stable error code.

    ``extra`` adds problem-specific members to the response body (RFC 9457 extension members); it can never
    replace the standard members.
    """

    status_code: int = status.HTTP_400_BAD_REQUEST
    default_detail = "The request could not be processed."
    default_code = "bad_request"
    title = "Bad request"

    def __init__(
        self,
        detail: str | None = None,
        code: str | None = None,
        *,
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(detail, code)
        self.extra: dict[str, Any] = dict(extra or {})


class ConflictError(ProblemError):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "The request conflicts with the current state of the resource."
    default_code = "conflict"
    title = "Conflict"


class LastAdministratorError(ConflictError):
    default_detail = "An organization must keep at least one Organization Administrator."
    default_code = "last_admin"


class RegistrationDisabledError(ProblemError):
    status_code = status.HTTP_403_FORBIDDEN
    default_detail = "Self-service registration is not available on this installation."
    default_code = "registration_disabled"
    title = "Registration disabled"


class InvitationRequiredError(ProblemError):
    status_code = status.HTTP_403_FORBIDDEN
    default_detail = "Registration on this installation requires an invitation."
    default_code = "invitation_required"
    title = "Invitation required"


class FeatureDisabledError(ProblemError):
    status_code = status.HTTP_403_FORBIDDEN
    default_detail = "This feature is turned off for the workspace."
    default_code = "feature_disabled"
    title = "Feature disabled"


class HumanDecisionRequiredError(ProblemError):
    status_code = status.HTTP_403_FORBIDDEN
    default_detail = (
        "This decision requires a signed-in person; API keys, service accounts, and delegations "
        "are not accepted."
    )
    default_code = "human_decision_required"
    title = "Permission denied"


class OriginNotAllowedError(ProblemError):
    status_code = status.HTTP_403_FORBIDDEN
    default_detail = "The request origin is not allowed."
    default_code = "origin_not_allowed"
    title = "Origin not allowed"


_TITLES: dict[int, str] = {
    400: "Bad request",
    401: "Authentication required",
    403: "Permission denied",
    404: "Not found",
    405: "Method not allowed",
    406: "Not acceptable",
    409: "Conflict",
    413: "Payload too large",
    415: "Unsupported media type",
    429: "Too many requests",
    500: "Internal server error",
}


def _flatten_validation_errors(detail: Any, prefix: str = "") -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    if isinstance(detail, dict):
        for key, value in detail.items():
            field = f"{prefix}.{key}" if prefix else str(key)
            errors.extend(_flatten_validation_errors(value, field))
    elif isinstance(detail, list):
        for index, item in enumerate(detail):
            if isinstance(item, (dict, list)):
                errors.extend(_flatten_validation_errors(item, f"{prefix}[{index}]"))
            else:
                errors.extend(_flatten_validation_errors(item, prefix))
    else:
        code = getattr(detail, "code", "invalid")
        field_name = prefix if prefix and prefix != "non_field_errors" else None
        entry = {"code": str(code), "message": str(detail)}
        if field_name:
            entry["field"] = field_name
        errors.append(entry)
    return errors


def problem_details_exception_handler(exc: Exception, context: dict[str, Any]) -> Response | None:
    if isinstance(exc, Http404):
        exc = exceptions.NotFound()
    elif isinstance(exc, DjangoPermissionDenied):
        exc = exceptions.PermissionDenied()

    response = exception_handler(exc, context)
    request = context.get("request")
    instance = request.path if request is not None else None
    correlation_id = get_request_context().correlation_id

    if response is None:
        logger.error("unhandled_exception", exc_type=type(exc).__name__, exc_info=exc)
        body: dict[str, Any] = {
            "type": "urn:nexus:problem:internal_error",
            "title": _TITLES[500],
            "status": 500,
            "detail": "An unexpected error occurred. Use the correlation ID when contacting support.",
            "code": "internal_error",
            "instance": instance,
            "correlation_id": correlation_id,
        }
        return Response(body, status=500, content_type=PROBLEM_CONTENT_TYPE)

    if not isinstance(exc, exceptions.APIException):  # pragma: no cover - DRF contract
        return response
    status_code = response.status_code
    if isinstance(exc, exceptions.ValidationError):
        code = "validation_error"
        detail = "One or more fields are invalid."
        errors = _flatten_validation_errors(exc.detail)
    else:
        codes = exc.get_codes()
        code = codes if isinstance(codes, str) else exc.default_code
        detail = (
            str(exc.detail) if not isinstance(exc.detail, (dict, list)) else str(exc.default_detail)
        )
        errors = []

    title = getattr(exc, "title", None) or _TITLES.get(status_code, "Error")
    body = {
        "type": f"urn:nexus:problem:{code}",
        "title": title,
        "status": status_code,
        "detail": detail,
        "code": code,
        "instance": instance,
        "correlation_id": correlation_id,
    }
    if errors:
        body["errors"] = errors
    for key, value in getattr(exc, "extra", {}).items():
        body.setdefault(key, value)
    response.data = body
    response.content_type = PROBLEM_CONTENT_TYPE
    return response
