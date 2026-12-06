"""Candidate selection and ordering with data-classification enforcement (LLM-005, LLM-006).

Exclusions are applied before routing *and* fallback: a provider that may not receive the workspace's data is
never a candidate, so no retry or fallback path can reach it. An explicitly requested model that is not
permitted is an error rather than a silent reroute.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal

from nexus_gateway.errors import ProblemError
from nexus_gateway.models import ModelDeployment
from nexus_gateway.providers.registry import classification_permits

Strategy = Literal["priority", "lowest_latency", "lowest_cost", "highest_quality"]


@dataclass(frozen=True, slots=True)
class RoutingSpec:
    model: str | None = None
    fallbacks: tuple[str, ...] = ()
    strategy: Strategy = "priority"
    local_only: bool = False
    approved_only: bool = False


@dataclass(frozen=True, slots=True)
class Requirements:
    streaming: bool = False
    tools: bool = False
    structured_output: bool = False


@dataclass(frozen=True, slots=True)
class Exclusion:
    alias: str
    reason: str


@dataclass(slots=True)
class RoutePlan:
    candidates: list[ModelDeployment]
    exclusions: list[Exclusion] = field(default_factory=list)


def exclusion_reason(
    model: ModelDeployment, spec: RoutingSpec, requirements: Requirements, classification: str
) -> str | None:
    provider = model.provider
    if not model.enabled:
        return "model_disabled"
    if not provider.enabled:
        return "provider_disabled"
    if not classification_permits(provider.max_data_classification, classification):
        return "data_classification"
    if spec.local_only and not provider.is_local:
        return "not_local"
    if spec.approved_only and not model.approved:
        return "not_approved"
    if requirements.streaming and not model.supports_streaming:
        return "streaming_unsupported"
    if requirements.tools and not model.supports_tools:
        return "tool_calling_unsupported"
    if requirements.structured_output and not model.supports_structured_output:
        return "structured_output_unsupported"
    return None


def plan_route(
    models: Sequence[ModelDeployment],
    spec: RoutingSpec,
    requirements: Requirements,
    classification: str,
    *,
    latency_of: Callable[[ModelDeployment], float | None],
    cost_of: Callable[[ModelDeployment], Decimal],
) -> RoutePlan:
    by_alias = {model.alias: model for model in models}
    if spec.model is not None:
        requested: list[str] = []
        for alias in (spec.model, *spec.fallbacks):
            if alias not in by_alias:
                raise ProblemError(404, "model_not_found", f"No model with alias {alias!r} exists.")
            if alias not in requested:
                requested.append(alias)
        pool = [by_alias[alias] for alias in requested]
    else:
        pool = list(models)

    plan = RoutePlan(candidates=[])
    for model in pool:
        reason = exclusion_reason(model, spec, requirements, classification)
        if reason is None:
            plan.candidates.append(model)
        else:
            plan.exclusions.append(Exclusion(model.alias, reason))

    if spec.model is not None:
        primary_reason = next((e.reason for e in plan.exclusions if e.alias == spec.model), None)
        if primary_reason == "data_classification":
            raise ProblemError(
                403,
                "data_classification_violation",
                f"Model {spec.model!r} uses a provider that is not authorized for {classification} data.",
            )
        if primary_reason is not None:
            raise ProblemError(
                422,
                "model_not_eligible",
                f"Model {spec.model!r} cannot serve this request ({primary_reason}).",
                extra={
                    "exclusions": [{"alias": e.alias, "reason": e.reason} for e in plan.exclusions]
                },
            )
    if not plan.candidates:
        raise ProblemError(
            422,
            "no_eligible_model",
            "No configured model can serve this request in this workspace.",
            extra={"exclusions": [{"alias": e.alias, "reason": e.reason} for e in plan.exclusions]},
        )

    if spec.model is None:
        if spec.strategy == "lowest_latency":
            plan.candidates.sort(
                key=lambda m: (latency_of(m) is None, latency_of(m) or 0.0, m.priority, m.alias)
            )
        elif spec.strategy == "lowest_cost":
            plan.candidates.sort(key=lambda m: (cost_of(m), m.priority, m.alias))
        elif spec.strategy == "highest_quality":
            plan.candidates.sort(key=lambda m: (-m.quality_score, m.priority, m.alias))
        else:
            plan.candidates.sort(key=lambda m: (m.priority, m.alias))
    return plan
