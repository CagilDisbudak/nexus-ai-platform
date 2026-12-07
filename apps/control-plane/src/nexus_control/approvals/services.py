"""Approval center use cases: request, decide, cancel, expire, and consume (ADR-0027).

Every state change locks the request row, appends an ``ApprovalDecision``, and records an audit event in the
same transaction. Expiry is lazy: any read or action on a pending request past ``expires_at`` first moves it to
``expired``; the ``expire_approvals`` command does the same in bulk. Errors that follow a committed expiry are
raised after the transaction so the expiry is kept.
"""

from __future__ import annotations

import hmac
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import QuerySet
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError

from nexus_control.accounts.models import User
from nexus_control.approvals.hashing import ACTION_KEYS, action_hash, canonical_json
from nexus_control.approvals.models import (
    ApprovalDecision,
    ApprovalRequest,
    ApprovalStatus,
    DecisionActorType,
    DecisionKind,
)
from nexus_control.audit.actors import Actor
from nexus_control.audit.services import record_event
from nexus_control.common.exceptions import ConflictError, ProblemError
from nexus_control.events import services as events
from nexus_control.iam.models import APIKey, ServiceAccount
from nexus_control.tenancy.models import Organization, Workspace

WRITE_PERMISSION = "tool:execute_write"

_AUDIT_ACTIONS: dict[str, str] = {
    DecisionKind.REQUESTED: "approval.requested",
    DecisionKind.APPROVE: "approval.approved",
    DecisionKind.REJECT: "approval.rejected",
    DecisionKind.REQUEST_CHANGES: "approval.changes_requested",
    DecisionKind.EXPIRE: "approval.expired",
    DecisionKind.CANCEL: "approval.cancelled",
    DecisionKind.CONSUME: "approval.consumed",
}

_DECISION_OUTCOMES: dict[str, str] = {
    DecisionKind.APPROVE: ApprovalStatus.APPROVED,
    DecisionKind.REJECT: ApprovalStatus.REJECTED,
    DecisionKind.REQUEST_CHANGES: ApprovalStatus.CHANGES_REQUESTED,
}

# Why a request cannot be consumed, by status (the approved case is handled separately).
_STATE_CODES: dict[str, str] = {
    ApprovalStatus.PENDING: "approval_pending",
    ApprovalStatus.REJECTED: "approval_rejected",
    ApprovalStatus.CHANGES_REQUESTED: "approval_changes_requested",
    ApprovalStatus.EXPIRED: "approval_expired",
    ApprovalStatus.CANCELLED: "approval_cancelled",
}


class ActionHashMismatchError(ProblemError):
    default_detail = "The action hash does not match the canonical hash of the action."
    default_code = "action_hash_mismatch"


class ActionScopeMismatchError(ProblemError):
    default_detail = "The action's organization and workspace must be those of the request."
    default_code = "action_scope_mismatch"


class SeparationOfDutiesError(ProblemError):
    status_code = status.HTTP_403_FORBIDDEN
    default_detail = "Separation of duties: the requester cannot decide their own approval request."
    default_code = "separation_of_duties"
    title = "Permission denied"


class ApprovalStateError(ConflictError):
    """The request cannot be consumed; ``decision_comment`` tells the caller why (if a person said so)."""


@dataclass(frozen=True, slots=True)
class DecisionActor:
    type: DecisionActorType
    id: str
    label: str

    @classmethod
    def for_principal(cls, principal: User | ServiceAccount) -> DecisionActor:
        if isinstance(principal, ServiceAccount):
            return cls(DecisionActorType.SERVICE_ACCOUNT, str(principal.pk), principal.name)
        return cls(DecisionActorType.USER, str(principal.pk), principal.email)

    @classmethod
    def for_service(cls, name: str) -> DecisionActor:
        return cls(DecisionActorType.SERVICE, name, name)

    @classmethod
    def system(cls) -> DecisionActor:
        return cls(DecisionActorType.SYSTEM, "", "system")


@dataclass(frozen=True, slots=True)
class Requester:
    """The principal behind the credential a service forwarded (a delegation's subject counts as itself)."""

    principal: User | ServiceAccount
    api_key: APIKey | None
    actor: Actor

    def matches(self, approval: ApprovalRequest) -> bool:
        if isinstance(self.principal, ServiceAccount):
            return approval.requested_by_service_account_id == self.principal.pk
        return approval.requested_by_user_id == self.principal.pk


@dataclass(frozen=True, slots=True)
class ApprovalDraft:
    idempotency_key: str
    action: dict[str, Any]
    action_hash: str
    tool: str
    target_resource: str
    arguments: dict[str, Any]
    expected_effects: str
    risk_category: str
    evidence: str
    execution_id: uuid.UUID | None
    agent_key: str | None
    expires_in_seconds: int


# ---------------------------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------------------------


def _append_decision(
    approval: ApprovalRequest,
    decision: DecisionKind,
    actor: DecisionActor,
    comment: str,
    now: datetime,
) -> ApprovalDecision:
    return ApprovalDecision.objects.create(
        request=approval,
        decision=decision,
        actor_type=actor.type,
        actor_id=actor.id,
        actor_label=actor.label[:320],
        comment=comment,
        created_at=now,
    )


def _audit(
    approval: ApprovalRequest, decision: DecisionKind, actor: Actor, **metadata: Any
) -> None:
    record_event(
        action=_AUDIT_ACTIONS[decision],
        actor=actor,
        organization_id=approval.organization_id,
        workspace_id=approval.workspace_id,
        resource_type="approval_request",
        resource_id=approval.pk,
        approval_id=approval.pk,
        execution_id=approval.execution_id,
        metadata={
            "tool": approval.tool,
            "risk_category": approval.risk_category,
            "action_hash": approval.action_hash,
            "status": approval.status,
            **metadata,
        },
    )


def _transition(
    approval: ApprovalRequest,
    *,
    target: str,
    decision: DecisionKind,
    actor: DecisionActor,
    audit_actor: Actor,
    comment: str,
    now: datetime,
    decided_by: User | None = None,
) -> None:
    """Move a locked pending request to a final state (the database trigger re-checks the transition)."""
    approval.status = target
    approval.decided_at = now
    approval.decided_by_user = decided_by
    approval.decision_comment = comment
    approval.save(update_fields=["status", "decided_at", "decided_by_user", "decision_comment"])
    _append_decision(approval, decision, actor, comment, now)
    _audit(approval, decision, audit_actor, comment=comment)
    # Consumers (the workflow worker) react to the decision without polling (ADR-0037).
    events.enqueue(
        topic=events.APPROVALS_TOPIC,
        key=approval.pk,
        event_type="approval.decided",
        organization_id=approval.organization_id,
        workspace_id=approval.workspace_id,
        subject_type="approval",
        payload={
            "approval_id": str(approval.pk),
            "workspace_id": str(approval.workspace_id),
            "status": target,
            "comment": comment,
            "execution_id": str(approval.execution_id) if approval.execution_id else None,
            "tool": approval.tool,
            "requesting_service": approval.requesting_service,
        },
    )


def _expire_locked_if_due(approval: ApprovalRequest, now: datetime) -> bool:
    if approval.status != ApprovalStatus.PENDING or not approval.is_past_expiry(now):
        return False
    _transition(
        approval,
        target=ApprovalStatus.EXPIRED,
        decision=DecisionKind.EXPIRE,
        actor=DecisionActor.system(),
        audit_actor=Actor.system("approval-expiry"),
        comment="",
        now=now,
    )
    return True


def _locked(approval_id: uuid.UUID) -> ApprovalRequest:
    return ApprovalRequest.objects.select_for_update().get(pk=approval_id)


def _invalid_transition(approval: ApprovalRequest) -> ConflictError:
    return ConflictError(
        f"The approval request is {approval.status}; only pending requests can change.",
        code="invalid_transition",
        extra={"approval_status": approval.status},
    )


# ---------------------------------------------------------------------------------------------
# Expiry
# ---------------------------------------------------------------------------------------------


def expire_if_due(approval: ApprovalRequest) -> ApprovalRequest:
    """Lazy expiry before a read; returns the current state of the request."""
    now = timezone.now()
    if approval.status != ApprovalStatus.PENDING or not approval.is_past_expiry(now):
        return approval
    with transaction.atomic():
        locked = _locked(approval.pk)
        _expire_locked_if_due(locked, now)
    return locked


def expire_due(
    *,
    organization_id: uuid.UUID | None = None,
    workspaces: QuerySet[Workspace] | Iterable[uuid.UUID] | None = None,
) -> int:
    """Expire every pending request past its deadline (rows locked by others are left to them)."""
    now = timezone.now()
    queryset = ApprovalRequest.objects.filter(status=ApprovalStatus.PENDING, expires_at__lte=now)
    if organization_id is not None:
        queryset = queryset.filter(organization_id=organization_id)
    if workspaces is not None:
        queryset = queryset.filter(workspace__in=workspaces)
    with transaction.atomic():
        due = list(queryset.select_for_update(skip_locked=True).order_by("expires_at", "id"))
        for approval in due:
            _expire_locked_if_due(approval, now)
    return len(due)


# ---------------------------------------------------------------------------------------------
# Requesting
# ---------------------------------------------------------------------------------------------


def _validate_action(
    draft: ApprovalDraft, organization: Organization, workspace: Workspace
) -> None:
    action = draft.action
    if set(action) != ACTION_KEYS:
        raise ValidationError(
            {"action": [f"The action must contain exactly: {', '.join(sorted(ACTION_KEYS))}."]}
        )
    server, tool = action["server"], action["tool"]
    if not isinstance(server, str) or not server or not isinstance(tool, str) or not tool:
        raise ValidationError({"action": ["server and tool must be non-empty strings."]})
    if not isinstance(action["arguments"], dict):
        raise ValidationError({"action": ["arguments must be an object."]})
    if action["organization_id"] != str(organization.pk) or action["workspace_id"] != str(
        workspace.pk
    ):
        raise ActionScopeMismatchError()
    # Approvers see `tool` and `arguments`; they must describe exactly the hashed action.
    if canonical_json(action["arguments"]) != canonical_json(draft.arguments):
        raise ValidationError({"arguments": ["The arguments must equal action.arguments."]})
    if draft.tool not in {tool, f"{server}/{tool}"}:
        raise ValidationError(
            {"tool": ["The tool must name action.tool (optionally server/tool)."]}
        )
    if not hmac.compare_digest(action_hash(action), draft.action_hash):
        raise ActionHashMismatchError()


def _replay(
    existing: ApprovalRequest, draft: ApprovalDraft, workspace: Workspace, requester: Requester
) -> ApprovalRequest:
    if (
        existing.action_hash != draft.action_hash
        or existing.workspace_id != workspace.pk
        or not requester.matches(existing)
    ):
        raise ConflictError(
            "This idempotency key was already used for a different action.",
            code="idempotency_conflict",
        )
    return expire_if_due(existing)


def request_approval(
    *,
    organization: Organization,
    workspace: Workspace,
    draft: ApprovalDraft,
    requester: Requester,
    service: str,
) -> tuple[ApprovalRequest, bool]:
    """Create a pending request, or return the existing one for the same idempotency key and action.

    Returns ``(request, created)``. The caller has already checked that the requester holds
    ``tool:execute_write`` in ``workspace``.
    """
    _validate_action(draft, organization, workspace)
    existing = ApprovalRequest.objects.filter(
        organization=organization, idempotency_key=draft.idempotency_key
    ).first()
    if existing is not None:
        return _replay(existing, draft, workspace, requester), False

    principal = requester.principal
    now = timezone.now()
    try:
        with transaction.atomic():
            approval = ApprovalRequest.objects.create(
                organization=organization,
                workspace=workspace,
                action=draft.action,
                action_hash=draft.action_hash,
                tool=draft.tool,
                target_resource=draft.target_resource,
                arguments=draft.arguments,
                expected_effects=draft.expected_effects,
                risk_category=draft.risk_category,
                evidence=draft.evidence,
                execution_id=draft.execution_id,
                agent_key=draft.agent_key,
                requested_by_user=principal if isinstance(principal, User) else None,
                requested_by_service_account=principal
                if isinstance(principal, ServiceAccount)
                else None,
                requested_by_api_key=requester.api_key,
                requesting_service=service,
                idempotency_key=draft.idempotency_key,
                created_at=now,
                expires_at=now + timedelta(seconds=draft.expires_in_seconds),
            )
            _append_decision(
                approval,
                DecisionKind.REQUESTED,
                DecisionActor.for_principal(principal),
                "",
                now,
            )
            _audit(
                approval,
                DecisionKind.REQUESTED,
                requester.actor,
                requesting_service=service,
                expires_at=approval.expires_at,
            )
    except IntegrityError:
        # A concurrent request with the same idempotency key won the race.
        existing = ApprovalRequest.objects.filter(
            organization=organization, idempotency_key=draft.idempotency_key
        ).first()
        if existing is None:  # pragma: no cover - another constraint failed
            raise
        return _replay(existing, draft, workspace, requester), False
    return approval, True


# ---------------------------------------------------------------------------------------------
# Human decisions and cancellation
# ---------------------------------------------------------------------------------------------


def can_decide(approval: ApprovalRequest, user: User | None, permissions: frozenset[str]) -> bool:
    """Whether ``user`` (``None`` for non-human callers) may decide ``approval`` now."""
    return (
        user is not None
        and approval.status == ApprovalStatus.PENDING
        and not approval.is_past_expiry()
        and approval.required_permission in permissions
        and not (approval.separation_of_duties and approval.requested_by_user_id == user.pk)
    )


def decide_approval(
    *,
    approval: ApprovalRequest,
    user: User,
    permissions: frozenset[str],
    decision: DecisionKind,
    comment: str,
) -> ApprovalRequest:
    """Approve, reject, or request changes (human-only; the caller has rejected non-human credentials)."""
    target = _DECISION_OUTCOMES[decision]
    comment = comment.strip()
    if decision != DecisionKind.APPROVE and not comment:
        raise ValidationError({"comment": ["A comment is required for this decision."]})
    if approval.required_permission not in permissions:
        raise PermissionDenied(f"Missing permission: {approval.required_permission}.")
    if approval.separation_of_duties and approval.requested_by_user_id == user.pk:
        raise SeparationOfDutiesError()

    error: ConflictError | None = None
    with transaction.atomic():
        locked = _locked(approval.pk)
        now = timezone.now()
        _expire_locked_if_due(locked, now)
        if locked.status != ApprovalStatus.PENDING:
            error = _invalid_transition(locked)
        else:
            _transition(
                locked,
                target=target,
                decision=decision,
                actor=DecisionActor.for_principal(user),
                audit_actor=Actor.for_user(user),
                comment=comment,
                now=now,
                decided_by=user,
            )
    if error is not None:
        raise error
    return locked


def ensure_can_cancel(approval: ApprovalRequest, user: User, permissions: frozenset[str]) -> None:
    """The person who requested it, or anyone who may decide it, can cancel a request."""
    if approval.requested_by_user_id != user.pk and approval.required_permission not in permissions:
        raise PermissionDenied(
            "Only the requester or an approver can cancel this approval request."
        )


def cancel_approval(
    *,
    approval: ApprovalRequest,
    actor: DecisionActor,
    audit_actor: Actor,
    reason: str,
    user: User | None = None,
) -> ApprovalRequest:
    error: ConflictError | None = None
    with transaction.atomic():
        locked = _locked(approval.pk)
        now = timezone.now()
        _expire_locked_if_due(locked, now)
        if locked.status != ApprovalStatus.PENDING:
            error = _invalid_transition(locked)
        else:
            _transition(
                locked,
                target=ApprovalStatus.CANCELLED,
                decision=DecisionKind.CANCEL,
                actor=actor,
                audit_actor=audit_actor,
                comment=reason.strip(),
                now=now,
                decided_by=user,
            )
    if error is not None:
        raise error
    return locked


# ---------------------------------------------------------------------------------------------
# Consumption
# ---------------------------------------------------------------------------------------------


def _consume_refusal(
    approval: ApprovalRequest,
    requester: Requester,
    permissions: frozenset[str] | None,
    presented_hash: str,
    now: datetime,
) -> ProblemError | PermissionDenied | None:
    if permissions is None or not requester.matches(approval):
        return ApprovalStateError(
            "The credential does not belong to the requester of this approval in its workspace.",
            code="approval_mismatch",
        )
    if WRITE_PERMISSION not in permissions:
        return PermissionDenied(f"Missing permission: {WRITE_PERMISSION}.")
    comment = {"decision_comment": approval.decision_comment}
    if approval.status != ApprovalStatus.APPROVED:
        return ApprovalStateError(
            f"The approval request is {approval.status}.",
            code=_STATE_CODES[approval.status],
            extra=comment,
        )
    if approval.consumed_at is not None:
        return ApprovalStateError(
            "The approval was already used; approvals are single-use.",
            code="approval_already_used",
            extra=comment,
        )
    if approval.is_past_expiry(now):
        return ApprovalStateError(
            "The approval expired before it was used.", code="approval_expired", extra=comment
        )
    if not hmac.compare_digest(approval.action_hash, presented_hash):
        return ApprovalStateError(
            "The action differs from the approved action; a changed action needs a new approval.",
            code="approval_mismatch",
            extra=comment,
        )
    return None


def consume_approval(
    *,
    approval: ApprovalRequest,
    requester: Requester,
    permissions: frozenset[str] | None,
    presented_hash: str,
    service: str,
) -> ApprovalRequest:
    """Atomically use an approval once for exactly the approved action (APR-004).

    ``permissions`` are the requester's current permissions in the approval's workspace (``None`` when the
    credential cannot address it).
    """
    error: ProblemError | PermissionDenied | None = None
    with transaction.atomic():
        locked = _locked(approval.pk)
        now = timezone.now()
        _expire_locked_if_due(locked, now)
        error = _consume_refusal(locked, requester, permissions, presented_hash, now)
        if error is None:
            locked.consumed_at = now
            locked.consumed_by_service = service
            locked.save(update_fields=["consumed_at", "consumed_by_service"])
            _append_decision(
                locked,
                DecisionKind.CONSUME,
                DecisionActor.for_principal(requester.principal),
                f"Used by {service}.",
                now,
            )
            _audit(locked, DecisionKind.CONSUME, requester.actor, consumed_by_service=service)
    if error is not None:
        raise error
    return locked
