"""Keyed integrity hashes for audit events (tamper evidence for row modification)."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from nexus_control.common.crypto import constant_time_equals, keyed_hash

_PURPOSE = "nexus.audit.integrity.v1"
_HASHED_FIELDS = (
    "id",
    "occurred_at",
    "organization_id",
    "workspace_id",
    "actor_type",
    "actor_id",
    "actor_label",
    "action",
    "resource_type",
    "resource_id",
    "outcome",
    "correlation_id",
    "execution_id",
    "approval_id",
    "ip_address",
    "user_agent",
    "metadata",
)


def _normalize(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if value is None or isinstance(value, (str, int, float, bool, dict, list)):
        return value
    return str(value)


def canonical_bytes(fields: dict[str, Any]) -> bytes:
    content = {name: _normalize(fields.get(name)) for name in _HASHED_FIELDS}
    return json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def compute_hash(fields: dict[str, Any]) -> str:
    return keyed_hash(_PURPOSE, canonical_bytes(fields))


def verify(event: Any) -> bool:
    fields = {name: getattr(event, name) for name in _HASHED_FIELDS}
    return constant_time_equals(compute_hash(fields), event.integrity_hash)
