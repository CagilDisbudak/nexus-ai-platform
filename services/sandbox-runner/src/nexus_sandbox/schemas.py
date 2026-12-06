"""Request and response schemas of the sandbox runner API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal, Self

from pydantic import BaseModel, Field, model_validator

from nexus_service.schemas import Strict

Command = Literal["tests", "security_scan", "diff", "commit"]
Status = Literal["creating", "ready", "failed", "destroyed", "expired"]


class SandboxCreate(Strict):
    workspace_id: uuid.UUID
    repository_id: uuid.UUID
    version_id: uuid.UUID | None = Field(
        default=None, description="Repository version; the latest ready version when omitted."
    )
    execution_id: uuid.UUID | None = Field(
        default=None,
        description="Agent execution. Creating again with the same execution returns its live sandbox.",
    )
    ttl_seconds: int | None = Field(
        default=None, ge=60, description="Lifetime; the runner's default and maximum apply."
    )


class SandboxOut(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    workspace_id: uuid.UUID
    repository_id: uuid.UUID
    version_id: uuid.UUID | None
    execution_id: uuid.UUID | None
    status: Status
    image: str
    limits: dict[str, Any]
    base_commit: str | None
    error: str | None
    created_by: uuid.UUID
    created_at: datetime
    expires_at: datetime
    destroyed_at: datetime | None


class TreeEntry(BaseModel):
    path: str
    type: Literal["file", "directory", "symlink", "other"]
    size: int


class TreeOut(BaseModel):
    entries: list[TreeEntry]
    truncated: bool


class FileOut(BaseModel):
    path: str
    content: str
    size: int
    sha256: str


class FileWrite(Strict):
    path: str = Field(min_length=1, max_length=1024, description="Relative to the repository root.")
    content: str = Field(description="UTF-8 text, at most 1 MiB once encoded.")


class FileChangeOut(BaseModel):
    path: str
    operation: Literal["write", "patch"]
    size: int | None = Field(description="Null when the change deleted the file.")
    sha256: str | None


class PatchIn(Strict):
    patch: str = Field(
        min_length=1, description="Unified diff (git format), applied with git apply."
    )


class PatchOut(BaseModel):
    files: list[FileChangeOut]


class DiffOut(BaseModel):
    base_commit: str
    diff: str
    stat: str
    truncated: bool
    files_changed: int
    insertions: int
    deletions: int


class RunCreate(Strict):
    command: Command
    message: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        description="Commit message (single line); required for `commit` only.",
    )
    timeout_seconds: int | None = Field(
        default=None, ge=1, le=900, description="At most the runner's maximum command timeout."
    )

    @model_validator(mode="after")
    def _message(self) -> Self:
        if self.command == "commit":
            if self.message is None or not self.message.strip():
                raise ValueError("A commit needs a message.")
            if any(ord(c) < 32 or ord(c) == 127 for c in self.message):
                raise ValueError(
                    "The commit message must be a single line without control characters."
                )
        elif self.message is not None:
            raise ValueError("Only the commit command takes a message.")
        return self


class RunOut(BaseModel):
    id: uuid.UUID
    sandbox_id: uuid.UUID
    command: Command
    args: dict[str, Any]
    exit_code: int | None
    timed_out: bool
    duration_ms: int
    stdout: str = Field(description="Untrusted tool output, truncated to the runner's limit.")
    stderr: str = Field(description="Untrusted tool output, truncated to the runner's limit.")
    stdout_truncated: bool
    stderr_truncated: bool
    results: dict[str, Any] | None = Field(
        description="Parsed report: JUnit totals and cases, Bandit findings, diff statistics, or the commit."
    )
    created_by: uuid.UUID
    created_at: datetime
