"""Request and response schemas of the agent engine API, and the validated agent configuration (AGT-001)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Self

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from nexus_agents.tool_catalog import TOOLS
from nexus_service.schemas import PartialUpdate, Strict

AgentKey = Annotated[str, StringConstraints(pattern=r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")]
McpToolName = Annotated[str, StringConstraints(pattern=r"^[a-z0-9-]{1,48}/[A-Za-z0-9_.-]{1,128}$")]
ModelAlias = Annotated[str, StringConstraints(pattern=r"^[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
ReasoningEffort = Literal["none", "low", "medium", "high"]
Status = Literal[
    "CREATED",
    "QUEUED",
    "RUNNING",
    "WAITING_FOR_TOOL",
    "WAITING_FOR_APPROVAL",
    "PAUSED",
    "RETRYING",
    "COMPLETED",
    "FAILED",
    "CANCELLED",
    "TIMED_OUT",
]


class MemoryConfig(Strict):
    # Load the most relevant approved memories into the context at the start of an execution.
    recall_at_start: bool = False
    max_recalled: int = Field(default=5, ge=1, le=20)


class RetryConfig(Strict):
    max_model_retries: int = Field(default=1, ge=0, le=3)


class AgentConfig(Strict):
    system_prompt: str = Field(min_length=1, max_length=20_000)
    model: ModelAlias | None = Field(
        default=None, description="Model alias; omitted routes automatically."
    )
    temperature: float = Field(default=0.2, ge=0, le=2)
    max_output_tokens: int = Field(default=1024, ge=64, le=8192)
    reasoning_effort: ReasoningEffort | None = None
    max_iterations: int = Field(default=8, ge=1, le=50)
    timeout_seconds: int = Field(default=300, ge=10, le=3600)
    tools: list[str] = Field(default_factory=list, max_length=20)
    mcp_tools: list[McpToolName] = Field(
        default_factory=list,
        max_length=20,
        description="MCP tools as `<server key>/<tool name>`; they must be enabled in the MCP hub.",
    )
    sub_agents: list[AgentKey] = Field(default_factory=list, max_length=10)
    skills: list[uuid.UUID] = Field(
        default_factory=list, max_length=10, description="Skill version IDs."
    )
    knowledge_base_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)
    memory: MemoryConfig = Field(default_factory=MemoryConfig)
    output_schema: dict[str, Any] | None = None
    token_budget: int | None = Field(default=None, ge=1000, le=10_000_000)
    cost_budget_usd: Decimal | None = Field(default=None, gt=0, max_digits=18, decimal_places=8)
    retry: RetryConfig = Field(default_factory=RetryConfig)

    @field_validator("tools")
    @classmethod
    def _known_tools(cls, value: list[str]) -> list[str]:
        unknown = sorted(set(value) - TOOLS.keys())
        if unknown:
            raise ValueError(
                f"Unknown tools: {', '.join(unknown)}. Available: {', '.join(sorted(TOOLS))}."
            )
        if len(set(value)) != len(value):
            raise ValueError("Tools must not repeat.")
        return value

    @field_validator("mcp_tools")
    @classmethod
    def _unique_mcp_tools(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("MCP tools must not repeat.")
        return value

    @field_validator("output_schema")
    @classmethod
    def _valid_schema(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is None:
            return None
        if len(str(value)) > 20_000:
            raise ValueError("The output schema is too large.")
        try:
            Draft202012Validator.check_schema(value)
        except SchemaError as exc:
            raise ValueError(f"Invalid JSON Schema: {exc.message}") from exc
        return value

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.sub_agents and "delegate_to_agent" not in self.tools:
            raise ValueError("Sub-agents require the delegate_to_agent tool.")
        if "delegate_to_agent" in self.tools and not self.sub_agents:
            raise ValueError("The delegate_to_agent tool needs at least one sub-agent.")
        return self


class AgentCreate(Strict):
    workspace_id: uuid.UUID
    key: AgentKey
    name: Name
    description: str = Field(default="", max_length=1000)
    config: AgentConfig
    notes: str = Field(default="", max_length=500)


class AgentUpdate(PartialUpdate):
    name: Name | None = None
    description: str | None = Field(default=None, max_length=1000)


class AgentVersionCreate(Strict):
    config: AgentConfig
    notes: str = Field(default="", max_length=500)


class AgentVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    agent_id: uuid.UUID
    version: int
    config: dict[str, Any]
    notes: str
    created_by: uuid.UUID
    created_at: datetime


class EffectiveTools(BaseModel):
    tools: list[str]
    requested_by_skills_but_not_granted: list[str]


class AgentOut(BaseModel):
    id: uuid.UUID
    organization_id: uuid.UUID
    workspace_id: uuid.UUID
    key: str
    name: str
    description: str
    current_version: AgentVersionOut | None
    effective_tools: EffectiveTools | None
    created_at: datetime
    updated_at: datetime


class SkillFile(Strict):
    path: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    content: str = Field(max_length=200_000)


class SkillCreate(Strict):
    workspace_id: uuid.UUID
    skill_md: str = Field(min_length=1, max_length=100_000)
    files: list[SkillFile] = Field(default_factory=list, max_length=20)


class SkillVersionCreate(Strict):
    skill_md: str = Field(min_length=1, max_length=100_000)
    files: list[SkillFile] = Field(default_factory=list, max_length=20)


class SkillValidateRequest(Strict):
    skill_md: str = Field(min_length=1, max_length=100_000)
    files: list[SkillFile] = Field(default_factory=list, max_length=20)


class SkillValidation(BaseModel):
    valid: bool
    errors: list[str]
    warnings: list[str]
    metadata: dict[str, Any] | None


class SkillVersionOut(BaseModel):
    id: uuid.UUID
    skill_id: uuid.UUID
    version: str
    description: str
    allowed_tools: list[str]
    security_classification: str
    input_schema: dict[str, Any] | None
    output_schema: dict[str, Any] | None
    instructions: str
    skill_md: str = Field(description="The SKILL.md text exactly as submitted.")
    files: list[str]
    warnings: list[str]
    content_hash: str
    created_at: datetime


class SkillVersionDetail(SkillVersionOut):
    file_contents: dict[str, str] = Field(
        description="Extra package files by path (stored, never executed)."
    )


class SkillOut(BaseModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    description: str
    latest_version: SkillVersionOut | None
    created_at: datetime
    updated_at: datetime


class CatalogSkill(BaseModel):
    name: str
    version: str
    description: str
    allowed_tools: list[str]
    security_classification: str
    installed_version: str | None


class ExecutionContext(Strict):
    repository_id: uuid.UUID | None = Field(
        default=None,
        description="Repository (knowledge engine) that code and sandbox tools work on.",
    )


class ExecutionCreate(Strict):
    workspace_id: uuid.UUID
    agent: AgentKey
    task: str = Field(min_length=1, max_length=20_000)
    context: ExecutionContext = Field(default_factory=ExecutionContext)
    version: int | None = Field(
        default=None, ge=1, description="Agent version; defaults to the current one."
    )


class ExecutionSummary(BaseModel):
    id: uuid.UUID
    agent_id: uuid.UUID
    agent_key: str
    agent_version: int
    parent_execution_id: uuid.UUID | None
    root_execution_id: uuid.UUID
    depth: int
    status: Status
    task: str
    output: str | None
    error_code: str | None
    error_message: str | None
    iterations: int
    attempts: int
    tokens_used: int
    cost_usd: Decimal
    token_budget: int | None
    cost_budget_usd: Decimal | None
    deadline_at: datetime
    requested_by: uuid.UUID
    context: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


class ToolInvocationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    execution_id: uuid.UUID
    call_key: str
    tool: str
    arguments: dict[str, Any]
    side_effect: bool
    status: str
    approval_id: uuid.UUID | None = Field(
        default=None, description="The approval request this call waits for or was approved by."
    )
    result: dict[str, Any] | None
    error: str | None
    started_at: datetime
    completed_at: datetime | None


class ArtifactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    execution_id: uuid.UUID
    kind: str
    title: str
    content: str
    created_at: datetime


class SkillSnapshot(BaseModel):
    """The skill versions an execution ran with (pinned by its agent version)."""

    id: uuid.UUID
    name: str
    version: str
    allowed_tools: list[str]
    content_hash: str | None = None


class ExecutionDetail(ExecutionSummary):
    children: list[ExecutionSummary]
    tool_invocations: list[ToolInvocationOut]
    artifacts: list[ArtifactOut]
    skills: list[SkillSnapshot]
    granted_permissions: list[str]


class ToolCallStats(BaseModel):
    tool: str
    total: int
    completed: int
    failed: int
    denied: int
    waiting_approval: int


class ReportAgent(BaseModel):
    execution_id: uuid.UUID
    agent_key: str
    depth: int
    status: str
    iterations: int
    tokens_used: int
    cost_usd: Decimal
    duration_seconds: float | None


class ReportApproval(BaseModel):
    approval_id: uuid.UUID
    tool: str
    status: str = Field(
        description="The tool call's status: waiting_approval, completed, denied, or failed."
    )


class ExecutionReport(BaseModel):
    """Facts about an execution tree, computed from records (not written by a model)."""

    execution: ExecutionSummary
    duration_seconds: float | None
    model_calls: int
    tokens_used: int
    cost_usd: Decimal
    agents: list[ReportAgent]
    tool_calls: list[ToolCallStats]
    approvals: list[ReportApproval]
    tests: dict[str, Any] | None = Field(
        description="Results of the latest test run in the sandbox."
    )
    security: dict[str, Any] | None = Field(
        description="Results of the latest security scan in the sandbox."
    )
    diff_stat: str | None
    pull_requests: list[dict[str, Any]]
    artifacts: list[ArtifactOut]
    audit_actions: dict[str, int] = Field(
        description="Audit events this service recorded for the tree, by action."
    )


class ExecutionPage(BaseModel):
    count: int
    results: list[ExecutionSummary]


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    execution_id: uuid.UUID
    type: str
    payload: dict[str, Any]
    created_at: datetime


class MemoryCreate(Strict):
    workspace_id: uuid.UUID
    content: str = Field(min_length=1, max_length=4000)
    kind: Literal["preference", "insight", "summary", "knowledge"]
    scope: Literal["workspace", "user"] = "workspace"
    expires_at: datetime | None = None


class MemoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    scope: str
    user_id: uuid.UUID | None
    kind: str
    content: str
    status: str
    source: str
    source_execution_id: uuid.UUID | None
    expires_at: datetime | None
    created_by: uuid.UUID
    reviewed_by: uuid.UUID | None
    reviewed_at: datetime | None
    created_at: datetime


class MemoryPage(BaseModel):
    count: int
    results: list[MemoryOut]


class MemoryExport(BaseModel):
    workspace_id: uuid.UUID
    exported_at: datetime
    memories: list[MemoryOut]


class MemoryReview(Strict):
    decision: Literal["approve", "reject"]
