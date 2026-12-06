"""The approval request representation shared by the internal and public APIs."""

from __future__ import annotations

from typing import Any

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from nexus_control.approvals.models import (
    ApprovalDecision,
    ApprovalRequest,
    DecisionActorType,
    DecisionKind,
)

# Decisions that end a pending request; their actor is the request's ``decided_by``.
_FINAL_DECISIONS = frozenset(
    {
        DecisionKind.APPROVE,
        DecisionKind.REJECT,
        DecisionKind.REQUEST_CHANGES,
        DecisionKind.EXPIRE,
        DecisionKind.CANCEL,
    }
)


class ApprovalActorSerializer(serializers.Serializer[Any]):
    type = serializers.ChoiceField(choices=DecisionActorType.choices)
    id = serializers.CharField()
    # DRF's metaclass collects this field; the stubs confuse it with Field.label.
    label = serializers.CharField()  # type: ignore[assignment]


def _decision_actor(decision: ApprovalDecision) -> dict[str, str]:
    return {"type": decision.actor_type, "id": decision.actor_id, "label": decision.actor_label}


class ApprovalRequestSerializer(serializers.ModelSerializer[ApprovalRequest]):
    organization_id = serializers.UUIDField(read_only=True)
    workspace_id = serializers.UUIDField(read_only=True)
    action = serializers.DictField(
        help_text="The hashed action: organization, workspace, server, tool, arguments."
    )
    arguments = serializers.DictField(
        help_text="The exact validated arguments (equal to action.arguments)."
    )
    requested_by = serializers.SerializerMethodField()
    decided_by = serializers.SerializerMethodField()

    class Meta:
        model = ApprovalRequest
        fields = [
            "id",
            "organization_id",
            "workspace_id",
            "status",
            "action_hash",
            "action",
            "tool",
            "target_resource",
            "arguments",
            "expected_effects",
            "risk_category",
            "evidence",
            "execution_id",
            "agent_key",
            "requested_by",
            "requesting_service",
            "required_permission",
            "separation_of_duties",
            "expires_at",
            "created_at",
            "decided_at",
            "decided_by",
            "decision_comment",
            "consumed_at",
        ]
        read_only_fields = fields

    @extend_schema_field(ApprovalActorSerializer)
    def get_requested_by(self, approval: ApprovalRequest) -> dict[str, str]:
        account = approval.requested_by_service_account
        if account is not None:
            return {
                "type": DecisionActorType.SERVICE_ACCOUNT.value,
                "id": str(account.pk),
                "label": account.name,
            }
        user = approval.requested_by_user
        if user is None:  # pragma: no cover - a database constraint requires one requester
            return {"type": "system", "id": "", "label": "unknown"}
        return {"type": "user", "id": str(user.pk), "label": user.email}

    @extend_schema_field(ApprovalActorSerializer(allow_null=True))
    def get_decided_by(self, approval: ApprovalRequest) -> dict[str, str] | None:
        final = [d for d in approval.decisions.all() if d.decision in _FINAL_DECISIONS]
        if final:
            return _decision_actor(final[-1])
        return None


class ApprovalDecisionSerializer(serializers.ModelSerializer[ApprovalDecision]):
    actor = serializers.SerializerMethodField()

    class Meta:
        model = ApprovalDecision
        fields = ["id", "decision", "actor", "comment", "created_at"]
        read_only_fields = fields

    @extend_schema_field(ApprovalActorSerializer)
    def get_actor(self, decision: ApprovalDecision) -> dict[str, str]:
        return _decision_actor(decision)


class ApprovalRequestDetailSerializer(ApprovalRequestSerializer):
    decisions = ApprovalDecisionSerializer(many=True, read_only=True)
    can_decide = serializers.SerializerMethodField(
        help_text="Whether you can approve, reject, or request changes now."
    )

    class Meta(ApprovalRequestSerializer.Meta):
        fields = [*ApprovalRequestSerializer.Meta.fields, "decisions", "can_decide"]
        read_only_fields = fields

    def get_can_decide(self, approval: ApprovalRequest) -> bool:
        return bool(self.context.get("can_decide", False))


class ApprovalDecisionRequestSerializer(serializers.Serializer[Any]):
    comment = serializers.CharField(required=False, allow_blank=True, max_length=2000, default="")


class ApprovalCommentRequiredSerializer(serializers.Serializer[Any]):
    comment = serializers.CharField(max_length=2000)


class ApprovalCancelSerializer(serializers.Serializer[Any]):
    reason = serializers.CharField(required=False, allow_blank=True, max_length=2000, default="")
