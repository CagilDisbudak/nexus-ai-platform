"""The canonical action hash that binds an approval to one exact action (APR-004, ADR-0027).

``action`` is ``{"organization_id", "workspace_id", "server", "tool", "arguments"}``. Every service computes the
hash the same way: canonical JSON (sorted keys, no whitespace, UTF-8 without ASCII escaping), then SHA-256.
Any change to the server, tool, tenant, or a single argument yields a different hash and needs a new approval.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

ACTION_KEYS = frozenset({"organization_id", "workspace_id", "server", "tool", "arguments"})


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def action_hash(action: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(action).encode("utf-8")).hexdigest()
