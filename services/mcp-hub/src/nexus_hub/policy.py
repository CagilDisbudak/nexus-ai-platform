"""Tool risk categories, approval policy, and the canonical action hash (ADR-0027, APR-004)."""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from nexus_hub.models import RISKS

ALWAYS_APPROVED = frozenset({"external_write", "privileged", "destructive"})
READ = "tool:execute_read"
WRITE = "tool:execute_write"


def suggest_risk(annotations: dict[str, Any]) -> str:
    """A conservative suggestion from MCP tool annotations, which are untrusted hints from the server."""
    if annotations.get("destructiveHint") is True:
        return "destructive"
    if annotations.get("openWorldHint") is True:
        return "external_write"
    if annotations.get("readOnlyHint") is True:
        return "read_only"
    return "internal_write"


def permission_for(risk: str) -> str:
    if risk not in RISKS:
        raise ValueError(f"Unknown risk category {risk!r}.")
    return READ if risk == "read_only" else WRITE


def needs_approval(risk: str, approval_required: bool) -> bool:
    """External writes, privileged, and destructive tools always need approval; internal writes when configured."""
    if risk in ALWAYS_APPROVED:
        return True
    if risk == "internal_write":
        return approval_required
    return False


def canonical_action(
    organization_id: uuid.UUID,
    workspace_id: uuid.UUID,
    server: str,
    tool: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    return {
        "organization_id": str(organization_id),
        "workspace_id": str(workspace_id),
        "server": server,
        "tool": tool,
        "arguments": arguments,
    }


def action_hash(action: dict[str, Any]) -> str:
    """SHA-256 of the canonical JSON (sorted keys, no whitespace, UTF-8); the control plane recomputes it."""
    encoded = json.dumps(action, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()


def definition_hash(
    description: str, input_schema: dict[str, Any], annotations: dict[str, Any]
) -> str:
    """Fingerprint of what an administrator reviewed; a change re-opens the review (rug-pull protection)."""
    return action_hash(
        {"description": description, "input_schema": input_schema, "annotations": annotations}
    )
