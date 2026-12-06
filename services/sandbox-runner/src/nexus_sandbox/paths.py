"""Validation of client-supplied workspace paths and of the paths a unified diff touches."""

from __future__ import annotations

import re

MAX_PATH_LENGTH = 1024
_DIFF_GIT = re.compile(r"^diff --git (\S+) (\S+)$")
_OLD_NEW = re.compile(r"^(---|\+\+\+) (.+?)(?:\t.*)?$")
_RENAME_COPY = re.compile(r"^(?:rename|copy) (?:from|to) (.+)$")
_HUNK = re.compile(r"^@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@")


class PathError(ValueError):
    """A path that could leave the workspace or touch repository metadata."""


def workspace_path(value: str) -> str:
    """Normalize a path relative to ``/workspace``; refuse anything that could leave it or reach ``.git``.

    Symbolic links are refused separately, inside the sandbox, when the path is opened.
    """
    if not value or len(value) > MAX_PATH_LENGTH:
        raise PathError(f"Paths must be 1 to {MAX_PATH_LENGTH} characters long.")
    if any(ord(c) < 32 or ord(c) == 127 for c in value) or "\\" in value:
        raise PathError("Paths must not contain control characters or backslashes.")
    if value.startswith("/"):
        raise PathError(
            "Absolute paths are not allowed; use a path relative to the repository root."
        )
    parts = [p for p in value.split("/") if p not in ("", ".")]
    if not parts:
        raise PathError("The path does not name a file.")
    if ".." in parts:
        raise PathError("Paths must not contain '..'.")
    if ".git" in parts:
        raise PathError("Paths inside .git are not allowed.")
    return "/".join(parts)


def _strip_prefix(path: str) -> str:
    """Remove the first component, as ``git apply`` does with its default ``-p1``."""
    if path.startswith('"'):
        raise PathError("Quoted (escaped) paths in patches are not supported.")
    _, separator, rest = path.partition("/")
    if not separator or not rest:
        raise PathError(f"Patch path {path!r} has no directory prefix such as 'a/' or 'b/'.")
    return rest


def patch_paths(patch: str) -> list[str]:
    """Every path a unified diff creates, modifies, renames, or deletes, validated and de-duplicated.

    Hunk bodies are skipped by their line counts, so removed lines that look like headers (``--- x``) are not
    mistaken for file names.
    """
    found: list[str] = []
    old_left = new_left = 0
    for line in patch.splitlines():
        if old_left > 0 or new_left > 0:
            marker = line[:1]
            if marker in (" ", ""):
                old_left, new_left = old_left - 1, new_left - 1
            elif marker == "-":
                old_left -= 1
            elif marker == "+":
                new_left -= 1
            elif marker != "\\":
                old_left = new_left = 0  # malformed hunk; git apply reports it
            continue
        candidates: list[str] = []
        if match := _HUNK.match(line):
            old_left = int(match.group(1)) if match.group(1) is not None else 1
            new_left = int(match.group(2)) if match.group(2) is not None else 1
        elif match := _DIFF_GIT.match(line):
            candidates = [_strip_prefix(match.group(1)), _strip_prefix(match.group(2))]
        elif match := _OLD_NEW.match(line):
            raw = match.group(2).strip()
            if raw != "/dev/null":
                candidates = [_strip_prefix(raw)]
        elif match := _RENAME_COPY.match(line):
            raw = match.group(1).strip()
            if raw.startswith('"'):
                raise PathError("Quoted (escaped) paths in patches are not supported.")
            candidates = [raw]
        for candidate in candidates:
            path = workspace_path(candidate)
            if path not in found:
                found.append(path)
    if not found:
        raise PathError("The patch does not change any file.")
    return found
