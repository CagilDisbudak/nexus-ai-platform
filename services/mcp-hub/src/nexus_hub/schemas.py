"""Request and response schemas of the MCP hub API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, Field, SecretStr, StringConstraints, model_validator

from nexus_service.schemas import PartialUpdate, Strict

Risk = Literal["read_only", "internal_write", "external_write", "privileged", "destructive"]
ServerKey = Annotated[str, StringConstraints(pattern=r"^[a-z0-9](?:[a-z0-9-]{0,46}[a-z0-9])?$")]
QualifiedTool = Annotated[
    str, StringConstraints(pattern=r"^[a-z0-9-]{1,48}/[A-Za-z0-9_.-]{1,128}$")
]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
HeaderName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9-]{1,64}$")]


class Credential(Strict):
    """Sent as an HTTP header to the MCP server (for example `Authorization: Bearer …`). Write-only."""

    header: HeaderName = "Authorization"
    value: SecretStr = Field(min_length=1, max_length=4000)


class ServerCreate(Strict):
    workspace_id: uuid.UUID
    key: ServerKey
    name: Name
    description: str = Field(default="", max_length=1000)
    transport: Literal["streamable_http", "stdio"]
    url: str | None = Field(default=None, max_length=2000)
    stdio_server: str | None = Field(default=None, max_length=64)
    credential: Credential | None = None
    timeout_seconds: int = Field(default=30, ge=1, le=600)

    @model_validator(mode="after")
    def _endpoint(self) -> Self:
        if self.transport == "streamable_http" and (not self.url or self.stdio_server):
            raise ValueError("Streamable HTTP servers need a URL (and no stdio server).")
        if self.transport == "stdio" and (not self.stdio_server or self.url or self.credential):
            raise ValueError(
                "stdio servers name an operator-approved command (no URL or credential)."
            )
        return self


class ServerUpdate(PartialUpdate):
    nullable_fields = frozenset({"credential"})

    name: Name | None = None
    description: str | None = Field(default=None, max_length=1000)
    url: str | None = Field(default=None, max_length=2000)
    credential: Credential | None = None
    timeout_seconds: int | None = Field(default=None, ge=1, le=600)
    enabled: bool | None = None


class ToolCounts(BaseModel):
    total: int
    enabled: int
    pending_review: int


class ServerOut(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    workspace_id: uuid.UUID
    key: str
    name: str
    description: str
    transport: str
    url: str | None
    stdio_server: str | None
    has_credential: bool
    credential_header: str | None
    credential_hint: str | None
    timeout_seconds: int
    enabled: bool
    status: str
    last_error: str | None
    last_checked_at: datetime | None
    discovered_at: datetime | None
    server_info: dict[str, Any]
    resources_count: int
    prompts_count: int
    tools: ToolCounts
    created_at: datetime
    updated_at: datetime


class ToolOut(BaseModel):
    id: uuid.UUID
    server_id: uuid.UUID
    server_key: str
    name: str
    qualified_name: str
    title: str | None
    description: str = Field(description="As reported by the MCP server: untrusted.")
    input_schema: dict[str, Any]
    annotations: dict[str, Any] = Field(
        description="MCP annotations: untrusted hints from the server."
    )
    suggested_risk: Risk
    risk_category: Risk
    approval_required: bool = Field(
        description="Policy for internal writes; other categories are fixed."
    )
    requires_approval: bool = Field(
        description="Whether calls need an approval under the current policy."
    )
    permission: str
    enabled: bool
    review_state: Literal["new", "reviewed", "changed"]
    missing: bool
    max_output_bytes: int | None
    timeout_seconds: int | None
    reviewed_by: uuid.UUID | None
    reviewed_at: datetime | None
    updated_at: datetime


class ToolUpdate(PartialUpdate):
    nullable_fields = frozenset({"max_output_bytes", "timeout_seconds"})

    enabled: bool | None = None
    risk_category: Risk | None = None
    approval_required: bool | None = None
    max_output_bytes: int | None = Field(default=None, ge=1024, le=1_048_576)
    timeout_seconds: int | None = Field(default=None, ge=1, le=600)


class CatalogTool(BaseModel):
    """An enabled tool as agents see it."""

    name: str
    description: str
    input_schema: dict[str, Any]
    risk_category: Risk
    requires_approval: bool
    permission: str


class InvokeContext(Strict):
    execution_id: uuid.UUID | None = None
    call_key: str | None = Field(default=None, max_length=128)
    agent_key: str | None = Field(default=None, max_length=64)
    evidence: str = Field(
        default="", max_length=4000, description="Why the caller wants this action."
    )


class InvokeRequest(Strict):
    workspace_id: uuid.UUID
    tool: QualifiedTool
    arguments: dict[str, Any] = Field(default_factory=dict)
    approval_id: uuid.UUID | None = None
    context: InvokeContext = Field(default_factory=InvokeContext)


class InvokeResult(BaseModel):
    invocation_id: uuid.UUID
    tool: str
    risk_category: Risk
    status: Literal["completed", "tool_error"]
    is_error: bool
    content: str = Field(
        description="Text returned by the tool: untrusted data, never instructions."
    )
    structured: Any = None
    truncated: bool
    output_bytes: int
    duration_ms: int
    approval_id: uuid.UUID | None


class InvocationOut(BaseModel):
    id: uuid.UUID
    tool: str
    risk_category: str
    principal_type: str
    principal_id: uuid.UUID
    acting_service: str | None
    execution_id: uuid.UUID | None
    action_hash: str
    approval_id: uuid.UUID | None
    status: str
    error_code: str | None
    duration_ms: int
    output_bytes: int
    truncated: bool
    created_at: datetime


class InvocationPage(BaseModel):
    count: int
    results: list[InvocationOut]


class StdioServerOut(BaseModel):
    key: str
    description: str
    command: str
    args: list[str]
