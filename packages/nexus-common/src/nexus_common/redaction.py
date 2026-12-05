"""Recursive redaction of sensitive values before they reach logs or audit metadata."""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Any

REDACTED = "[REDACTED]"
_SENSITIVE_KEY = re.compile(
    r"(pass(word|wd|phrase)?|secret|token|authorization|api[_-]?key|cookie|credential|private[_-]?key|session[_-]?key)",
    re.IGNORECASE,
)
_MAX_DEPTH = 6
_MAX_STRING_LENGTH = 1000
_MAX_ITEMS = 100


def is_sensitive_key(key: str) -> bool:
    return bool(_SENSITIVE_KEY.search(key))


def sanitize(value: Any, *, _depth: int = 0) -> Any:
    """Return a JSON-safe copy of ``value`` with sensitive keys redacted and sizes bounded."""
    if _depth > _MAX_DEPTH:
        return "[TRUNCATED]"
    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        for index, (key, item) in enumerate(value.items()):
            if index >= _MAX_ITEMS:
                result["_truncated"] = True
                break
            key_str = str(key)
            result[key_str] = (
                REDACTED if is_sensitive_key(key_str) else sanitize(item, _depth=_depth + 1)
            )
        return result
    if isinstance(value, (list, tuple, set, frozenset)):
        items = list(value)
        sanitized = [sanitize(item, _depth=_depth + 1) for item in items[:_MAX_ITEMS]]
        if len(items) > _MAX_ITEMS:
            sanitized.append("[TRUNCATED]")
        return sanitized
    if isinstance(value, str):
        return value if len(value) <= _MAX_STRING_LENGTH else value[:_MAX_STRING_LENGTH] + "…"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, (uuid.UUID, Decimal)):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)[:_MAX_STRING_LENGTH]
