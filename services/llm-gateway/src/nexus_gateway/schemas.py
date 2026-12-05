"""Request and response schemas of the gateway API."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, ClassVar, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    ValidationInfo,
    field_validator,
    model_validator,
)

ProviderKind = Literal[
    "openai",
    "anthropic",
    "gemini",
    "bedrock",
    "ollama",
    "lm_studio",
    "openai_compatible",
    "deterministic",
]
Classification = Literal["public", "internal", "confidential", "restricted"]
CostBasis = Literal["provider_price", "operational_estimate", "none"]
ReasoningEffort = Literal["none", "low", "medium", "high"]
Alias = Annotated[str, Field(pattern=r"^[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?$")]
Money = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=8)]
ProviderName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
]

_ALLOWED_SETTINGS = {
    "deterministic": {
        "failure_mode",
        "failure_count",
        "failure_error",
        "latency_ms",
        "chunk_delay_ms",
        "circuit_failure_threshold",
        "circuit_reset_seconds",
    },
}
_COMMON_SETTINGS = {"circuit_failure_threshold", "circuit_reset_seconds"}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PartialUpdate(Strict):
    """Base of PATCH bodies: omitted fields keep their value and ``null`` clears a field.

    ``null`` is accepted only for the fields in ``nullable_fields``. Elsewhere it is a validation error
    naming the field, instead of being silently ignored.
    """

    nullable_fields: ClassVar[frozenset[str]] = frozenset()

    @field_validator("*")
    @classmethod
    def _null_only_where_clearable(cls, value: Any, info: ValidationInfo) -> Any:
        if value is None and info.field_name not in cls.nullable_fields:
            raise ValueError("This field cannot be null; omit it to keep the current value.")
        return value

    def changes(self, *, exclude: set[str] | None = None) -> dict[str, Any]:
        """The fields present in the request body, including explicit nulls."""
        return self.model_dump(exclude_unset=True, exclude=exclude)


def validate_provider_settings(kind: str, settings: dict[str, Any]) -> dict[str, Any]:
    allowed = _ALLOWED_SETTINGS.get(kind, _COMMON_SETTINGS)
    unknown = set(settings) - allowed
    if unknown:
        raise ValueError(f"Unsupported settings for {kind}: {', '.join(sorted(unknown))}.")
    if "failure_mode" in settings and settings["failure_mode"] not in {
        "none",
        "always",
        "first_n",
        "every_nth",
    }:
        raise ValueError("failure_mode must be none, always, first_n, or every_nth.")
    if "failure_error" in settings and settings["failure_error"] not in {
        "timeout",
        "rate_limit",
        "unavailable",
        "auth",
    }:
        raise ValueError("failure_error must be timeout, rate_limit, unavailable, or auth.")
    for key in ("failure_count", "latency_ms", "chunk_delay_ms", "circuit_failure_threshold"):
        if key in settings and (
            not isinstance(settings[key], int) or not 0 <= settings[key] <= 60_000
        ):
            raise ValueError(f"{key} must be an integer between 0 and 60000.")
    if "circuit_reset_seconds" in settings and not (
        isinstance(settings["circuit_reset_seconds"], int | float)
        and 1 <= settings["circuit_reset_seconds"] <= 3600
    ):
        raise ValueError("circuit_reset_seconds must be between 1 and 3600.")
    return settings


class ProviderCreate(Strict):
    name: ProviderName
    kind: ProviderKind
    base_url: str | None = Field(default=None, max_length=500)
    api_key: SecretStr | None = Field(default=None, max_length=4096)
    is_local: bool | None = None
    max_data_classification: Classification | None = None
    timeout_seconds: int = Field(default=60, ge=1, le=600)
    settings: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True

    @model_validator(mode="after")
    def _check_settings(self) -> ProviderCreate:
        validate_provider_settings(self.kind, self.settings)
        return self


class ProviderUpdate(PartialUpdate):
    # null base_url restores the kind's default endpoint; null api_key changes nothing (use clear_api_key).
    nullable_fields = frozenset({"base_url", "api_key"})

    name: ProviderName | None = None
    base_url: str | None = Field(default=None, max_length=500)
    api_key: SecretStr | None = Field(default=None, max_length=4096)
    clear_api_key: bool = False
    is_local: bool | None = None
    max_data_classification: Classification | None = None
    timeout_seconds: int | None = Field(default=None, ge=1, le=600)
    settings: dict[str, Any] | None = None
    enabled: bool | None = None


class CircuitOut(BaseModel):
    state: str
    consecutive_failures: int
    failure_threshold: int
    reset_seconds: float
    retry_in_seconds: float | None
    last_failure: str | None
    opened_count: int


class ProviderOut(BaseModel):
    id: uuid.UUID
    name: str
    kind: ProviderKind
    kind_label: str
    base_url: str | None
    is_local: bool
    max_data_classification: Classification
    timeout_seconds: int
    settings: dict[str, Any]
    enabled: bool
    has_credential: bool
    credential_hint: str | None
    simulated: bool
    verified_integration: bool
    circuit: CircuitOut | None
    model_count: int
    created_at: datetime
    updated_at: datetime


class DiscoveredModelOut(BaseModel):
    provider_model: str
    display_name: str
    source: str
    model_type: str | None
    loaded: bool | None
    context_window: int | None
    max_output_tokens: int | None
    supports_streaming: bool
    supports_tools: bool
    supports_structured_output: bool
    supports_vision: bool
    input_cost_per_million: Decimal | None
    output_cost_per_million: Decimal | None
    already_configured: bool


class ProviderTestOut(BaseModel):
    reachable: bool
    latency_ms: int
    models_found: int
    detail: str


class ModelCreate(Strict):
    provider_id: uuid.UUID
    alias: Alias
    provider_model: str = Field(min_length=1, max_length=200)
    display_name: str | None = Field(default=None, max_length=120)
    supports_streaming: bool | None = None
    supports_tools: bool | None = None
    supports_structured_output: bool | None = None
    supports_vision: bool | None = None
    context_window: int | None = Field(default=None, ge=256, le=10_000_000)
    max_output_tokens: int | None = Field(default=None, ge=1, le=1_000_000)
    input_cost_per_million: Money | None = None
    output_cost_per_million: Money | None = None
    cost_basis: CostBasis | None = None
    quality_score: int = Field(default=50, ge=0, le=100)
    priority: int = Field(default=100, ge=0, le=10_000)
    approved: bool = True
    enabled: bool = True
    rpm_limit: int | None = Field(default=None, ge=1, le=100_000)
    max_retries: int = Field(default=2, ge=0, le=5)
    default_reasoning_effort: ReasoningEffort | None = None


class ModelUpdate(PartialUpdate):
    nullable_fields = frozenset({"rpm_limit", "default_reasoning_effort"})

    display_name: str | None = Field(default=None, max_length=120)
    provider_model: str | None = Field(default=None, min_length=1, max_length=200)
    supports_streaming: bool | None = None
    supports_tools: bool | None = None
    supports_structured_output: bool | None = None
    supports_vision: bool | None = None
    context_window: int | None = Field(default=None, ge=256, le=10_000_000)
    max_output_tokens: int | None = Field(default=None, ge=1, le=1_000_000)
    input_cost_per_million: Money | None = None
    output_cost_per_million: Money | None = None
    cost_basis: CostBasis | None = None
    quality_score: int | None = Field(default=None, ge=0, le=100)
    priority: int | None = Field(default=None, ge=0, le=10_000)
    approved: bool | None = None
    enabled: bool | None = None
    rpm_limit: int | None = Field(default=None, ge=1, le=100_000)
    max_retries: int | None = Field(default=None, ge=0, le=5)
    default_reasoning_effort: ReasoningEffort | None = None


class ProviderSummary(BaseModel):
    id: uuid.UUID
    name: str
    kind: ProviderKind
    is_local: bool
    max_data_classification: Classification
    enabled: bool


class ModelOut(BaseModel):
    id: uuid.UUID
    alias: str
    display_name: str
    provider_model: str
    provider: ProviderSummary
    supports_streaming: bool
    supports_tools: bool
    supports_structured_output: bool
    supports_vision: bool
    context_window: int
    max_output_tokens: int
    input_cost_per_million: Decimal
    output_cost_per_million: Decimal
    cost_basis: CostBasis
    quality_score: int
    priority: int
    approved: bool
    enabled: bool
    rpm_limit: int | None
    max_retries: int
    default_reasoning_effort: ReasoningEffort | None
    simulated: bool
    created_at: datetime
    updated_at: datetime


class InvocableModelOut(BaseModel):
    alias: str
    display_name: str
    provider_kind: ProviderKind
    provider_name: str
    is_local: bool
    simulated: bool
    supports_streaming: bool
    supports_tools: bool
    supports_structured_output: bool
    context_window: int
    max_output_tokens: int
    cost_basis: CostBasis
    input_cost_per_million: Decimal
    output_cost_per_million: Decimal
    default_reasoning_effort: ReasoningEffort | None
    approved: bool


class BudgetCreate(Strict):
    scope: Literal["organization", "user"]
    user_id: uuid.UUID | None = None
    period: Literal["daily", "monthly", "total"]
    limit_usd: Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=8)]
    enabled: bool = True

    @model_validator(mode="after")
    def _scope_user(self) -> BudgetCreate:
        if (self.scope == "user") != (self.user_id is not None):
            raise ValueError(
                "user_id is required for user budgets and not allowed for organization budgets."
            )
        return self


class BudgetUpdate(PartialUpdate):
    limit_usd: Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=8)] | None = None
    enabled: bool | None = None


class BudgetOut(BaseModel):
    id: uuid.UUID
    scope: str
    user_id: uuid.UUID | None
    period: str
    limit_usd: Decimal
    enabled: bool
    period_start: datetime
    spent_usd: Decimal
    reserved_usd: Decimal
    remaining_usd: Decimal
    created_at: datetime


class UsageRecordOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    user_id: uuid.UUID
    api_key_id: uuid.UUID | None
    model_alias: str | None
    provider_kind: str | None
    provider_model: str | None
    status: str
    error_type: str | None
    input_tokens: int
    output_tokens: int
    usage_estimated: bool
    cost_usd: Decimal
    cost_basis: str
    latency_ms: int
    time_to_first_token_ms: int | None
    attempts: int
    fallback_from: str | None
    streamed: bool
    simulated: bool
    correlation_id: str
    created_at: datetime


class UsagePage(BaseModel):
    count: int
    results: list[UsageRecordOut]


class UsageBucket(BaseModel):
    key: str
    requests: int
    errors: int
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal
    estimated_cost_usd: Decimal
    avg_latency_ms: float | None


class UsageSummary(BaseModel):
    since: datetime
    totals: UsageBucket
    by_model: list[UsageBucket]
    by_day: list[UsageBucket]


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="allow")

    role: Literal["system", "user", "assistant", "tool"]
    content: str | list[dict[str, Any]] | None = None
    name: str | None = Field(default=None, max_length=64)
    tool_call_id: str | None = Field(default=None, max_length=128)
    tool_calls: list[dict[str, Any]] | None = None


class RoutingOptions(Strict):
    strategy: Literal["priority", "lowest_latency", "lowest_cost", "highest_quality"] = "priority"
    local_only: bool = False
    approved_only: bool = False


class ChatCompletionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workspace_id: uuid.UUID | None = None
    model: str | None = Field(default=None, max_length=64)
    fallbacks: list[Alias] = Field(default_factory=list, max_length=5)
    routing: RoutingOptions = Field(default_factory=RoutingOptions)
    messages: list[ChatMessage] = Field(min_length=1, max_length=500)
    max_tokens: int = Field(default=1024, ge=1, le=131_072)
    temperature: float | None = Field(default=None, ge=0, le=2)
    stream: bool = False
    tools: list[dict[str, Any]] | None = Field(default=None, max_length=64)
    tool_choice: str | dict[str, Any] | None = None
    response_format: dict[str, Any] | None = None
    reasoning_effort: ReasoningEffort | None = Field(
        default=None,
        description="Overrides the model's default; reasoning content is never returned, only its token count.",
    )
    metadata: dict[str, str] = Field(default_factory=dict, max_length=16)

    @field_validator("response_format")
    @classmethod
    def _response_format(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is None:
            return None
        if value.get("type") not in {"text", "json_object", "json_schema"}:
            raise ValueError("response_format.type must be text, json_object, or json_schema.")
        if value["type"] == "json_schema" and not isinstance(
            value.get("json_schema", {}).get("schema"), dict
        ):
            raise ValueError("json_schema.schema must be an object.")
        return value
