"""Chat orchestration: routing, budgets, resilience, provider calls, usage accounting (ADR-0015)."""

from __future__ import annotations

import asyncio
import dataclasses
import functools
import json
import random
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import anyio
import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import joinedload

from nexus_common.ids import uuid7
from nexus_gateway import budgets
from nexus_gateway import telemetry as gateway_telemetry
from nexus_gateway.audit import enqueue_audit_event
from nexus_gateway.config import Settings
from nexus_gateway.models import ModelDeployment, Provider, UsageRecord
from nexus_gateway.providers.litellm_provider import REASONING_EXHAUSTED
from nexus_gateway.providers.registry import build_provider
from nexus_gateway.providers.types import (
    ChatProvider,
    ChatRequest,
    ChatResult,
    ContentDelta,
    ErrorKind,
    ProviderError,
    ReasoningProgress,
    StreamEvent,
    StreamFinished,
    Usage,
)
from nexus_gateway.resilience import (
    CircuitBreaker,
    CircuitBreakerRegistry,
    LatencyTracker,
    RateLimiterRegistry,
    RetryPolicy,
)
from nexus_gateway.routing import Exclusion, Requirements, RoutingSpec, plan_route
from nexus_gateway.security.crypto import CredentialCipher, CredentialDecryptionError
from nexus_gateway.security.outbound import ensure_destination_allowed
from nexus_gateway.tokens import count_message_tokens, count_text_tokens
from nexus_service.authz import AuthContext, ControlPlaneAuthorizer
from nexus_service.context import get_request_context
from nexus_service.errors import ProblemError

logger = structlog.get_logger("nexus.chat")
ProviderFactory = Callable[[Provider, ModelDeployment, str | None], ChatProvider]


@dataclass
class GatewayState:
    """Process-wide dependencies, created in the application lifespan."""

    settings: Settings
    sessions: async_sessionmaker[AsyncSession]
    http: httpx.AsyncClient
    authorizer: ControlPlaneAuthorizer
    cipher: CredentialCipher
    breakers: CircuitBreakerRegistry
    limiters: RateLimiterRegistry = field(default_factory=RateLimiterRegistry)
    latency: LatencyTracker = field(default_factory=LatencyTracker)
    rng: random.Random = field(default_factory=random.Random)
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    provider_factory: ProviderFactory = build_provider


@dataclass(slots=True)
class ChatCall:
    auth: AuthContext
    request: ChatRequest
    spec: RoutingSpec
    requirements: Requirements


@dataclass(slots=True)
class Attempt:
    alias: str
    provider_kind: str
    outcome: str
    tries: int = 0
    detail: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "model": self.alias,
            "provider_kind": self.provider_kind,
            "outcome": self.outcome,
            "tries": self.tries,
            "detail": self.detail,
        }


@dataclass(slots=True)
class Completion:
    request_id: uuid.UUID
    model: ModelDeployment
    result: ChatResult
    cost: Decimal
    latency_ms: int
    attempts: list[Attempt]
    fallback_from: str | None


class _RetriesExhaustedError(Exception):
    def __init__(self, error: ProviderError, tries: int) -> None:
        super().__init__(error.message)
        self.error = error
        self.tries = tries


def _sse(data: dict[str, Any] | str, event: str | None = None) -> bytes:
    payload = (
        data if isinstance(data, str) else json.dumps(data, separators=(",", ":"), default=str)
    )
    prefix = f"event: {event}\n" if event else ""
    return f"{prefix}data: {payload}\n\n".encode()


class ChatService:
    def __init__(self, state: GatewayState) -> None:
        self.state = state

    # -- planning ----------------------------------------------------------------------------------
    async def _plan(self, call: ChatCall) -> tuple[list[ModelDeployment], list[Exclusion], int]:
        auth = call.auth
        organization_id, _workspace_id, classification = auth.workspace_scope()
        async with self.state.sessions() as session:
            models = list(
                (
                    await session.execute(
                        select(ModelDeployment)
                        .where(ModelDeployment.organization_id == organization_id)
                        .options(joinedload(ModelDeployment.provider))
                    )
                )
                .scalars()
                .unique()
                .all()
            )
        prompt_tokens = count_message_tokens(call.request.messages, call.request.tools)

        def estimated(model: ModelDeployment) -> Decimal:
            return budgets.cost_of(model, prompt_tokens, call.request.max_tokens)

        try:
            plan = plan_route(
                models,
                call.spec,
                call.requirements,
                classification,
                latency_of=lambda m: self.state.latency.latency(str(m.id)),
                cost_of=estimated,
            )
        except ProblemError as error:
            if error.code == "data_classification_violation":
                await self._audit_denied(
                    call, "llm.request.denied", {"reason": error.code, "model": call.spec.model}
                )
            raise
        fitting = [
            m
            for m in plan.candidates
            if prompt_tokens + call.request.max_tokens <= m.context_window
        ]
        exclusions = plan.exclusions + [
            Exclusion(m.alias, "context_window") for m in plan.candidates if m not in fitting
        ]
        if not fitting:
            smallest = min(plan.candidates, key=lambda m: m.context_window)
            raise ProblemError(
                400,
                "context_window_exceeded",
                f"The prompt ({prompt_tokens} tokens) plus max_tokens ({call.request.max_tokens}) exceeds the "
                f"context window of every eligible model (largest considered: {smallest.alias}).",
                extra={"prompt_tokens": prompt_tokens},
            )
        return fitting, exclusions, prompt_tokens

    async def _audit_denied(self, call: ChatCall, action: str, metadata: dict[str, Any]) -> None:
        auth = call.auth
        if auth.organization_id is None:
            return
        async with self.state.sessions() as session, session.begin():
            enqueue_audit_event(
                session,
                action=action,
                auth=auth,
                organization_id=auth.organization_id,
                workspace_id=auth.workspace_id,
                outcome="denied",
                resource_type="llm_request",
                metadata=metadata,
            )

    # -- provider plumbing -------------------------------------------------------------------------
    @staticmethod
    def _request_for(call: ChatCall, model: ModelDeployment) -> ChatRequest:
        """The request with the reasoning effort that applies to this candidate model."""
        effort = call.request.reasoning_effort or model.default_reasoning_effort
        return dataclasses.replace(call.request, reasoning_effort=effort)

    def _client(self, model: ModelDeployment) -> ChatProvider:
        provider = model.provider
        api_key: str | None = None
        if provider.credential_ciphertext:
            try:
                api_key = self.state.cipher.decrypt(
                    provider.credential_ciphertext,
                    organization_id=provider.organization_id,
                    provider_id=provider.id,
                )
            except CredentialDecryptionError as exc:
                logger.error("credential_decryption_failed", provider_id=str(provider.id))
                raise ProviderError(
                    ErrorKind.AUTH, "The provider credential cannot be decrypted."
                ) from exc
        return self.state.provider_factory(provider, model, api_key)

    async def _ensure_destination(self, provider: Provider) -> None:
        if not provider.base_url or provider.kind == "deterministic":
            return
        try:
            await ensure_destination_allowed(
                provider.base_url,
                allow_private=self.state.settings.allow_private_network_providers,
                allow_loopback=self.state.settings.allow_loopback_providers,
            )
        except ProblemError as error:
            kind = (
                ErrorKind.CONNECTION
                if error.code == "provider_unreachable"
                else ErrorKind.POLICY_BLOCKED
            )
            raise ProviderError(kind, error.detail) from error

    async def _with_retries[T](
        self, model: ModelDeployment, breaker: CircuitBreaker, operation: Callable[[], Awaitable[T]]
    ) -> tuple[T, int]:
        settings = self.state.settings
        policy = RetryPolicy(
            model.max_retries, settings.retry_base_delay_seconds, settings.retry_max_delay_seconds
        )
        tries = 0
        while True:
            tries += 1
            started = time.perf_counter()
            try:
                value = await operation()
            except ProviderError as error:
                now = self.state.breakers.now()
                if error.counts_as_provider_failure:
                    breaker.record_failure(now, error.kind.value)
                else:
                    breaker.release_trial()
                self.state.latency.record(str(model.id), latency_ms=None, error=error.kind.value)
                if (
                    error.retryable
                    and tries <= policy.max_retries
                    and breaker.allow(self.state.breakers.now())
                ):
                    delay = policy.delay(tries - 1, error.retry_after, self.state.rng)
                    logger.info(
                        "provider_retry",
                        model=model.alias,
                        error=error.kind.value,
                        attempt=tries,
                        delay_s=round(delay, 3),
                    )
                    await self.state.sleep(delay)
                    continue
                raise _RetriesExhaustedError(error, tries) from error
            breaker.record_success()
            self.state.latency.record(
                str(model.id), latency_ms=(time.perf_counter() - started) * 1000
            )
            return value, tries

    async def _reserve(self, call: ChatCall, request_id: uuid.UUID, amount: Decimal) -> None:
        auth = call.auth
        organization_id, _workspace_id, _classification = auth.workspace_scope()
        try:
            async with self.state.sessions() as session, session.begin():
                await budgets.reserve(
                    session,
                    organization_id=organization_id,
                    user_id=auth.user_id,
                    request_id=request_id,
                    amount=amount,
                )
        except budgets.BudgetExceededError as error:
            await self._audit_denied(
                call,
                "llm.request.denied",
                {
                    "reason": "budget_exceeded",
                    "budget_id": str(error.budget_id),
                    "estimated_usd": str(amount),
                },
            )
            raise

    async def _release(self, request_id: uuid.UUID) -> None:
        async with self.state.sessions() as session, session.begin():
            await budgets.release(session, request_id=request_id)

    async def _finalize(
        self,
        call: ChatCall,
        *,
        request_id: uuid.UUID,
        model: ModelDeployment | None,
        usage: Usage | None,
        status: str,
        error_type: str | None,
        latency_ms: int,
        ttft_ms: int | None,
        attempts: list[Attempt],
        fallback_from: str | None,
        streamed: bool,
    ) -> Decimal:
        auth = call.auth
        organization_id, workspace_id, _classification = auth.workspace_scope()
        cost = (
            budgets.cost_of(model, usage.input_tokens, usage.output_tokens)
            if model and usage
            else Decimal(0)
        )
        async with self.state.sessions() as session, session.begin():
            if model is not None and usage is not None:
                await budgets.settle(session, request_id=request_id, actual=cost)
            else:
                await budgets.release(session, request_id=request_id)
            provider = model.provider if model else None
            session.add(
                UsageRecord(
                    id=request_id,
                    organization_id=organization_id,
                    workspace_id=workspace_id,
                    user_id=auth.user_id,
                    api_key_id=auth.api_key_id,
                    model_id=model.id if model else None,
                    model_alias=model.alias
                    if model
                    else (attempts[-1].alias if attempts else None),
                    provider_id=provider.id if provider else None,
                    provider_kind=provider.kind
                    if provider
                    else (attempts[-1].provider_kind if attempts else None),
                    provider_model=model.provider_model if model else None,
                    status=status,
                    error_type=error_type,
                    input_tokens=usage.input_tokens if usage else 0,
                    output_tokens=usage.output_tokens if usage else 0,
                    usage_estimated=usage.estimated if usage else False,
                    cost_usd=cost,
                    cost_basis=model.cost_basis if model else "none",
                    latency_ms=latency_ms,
                    time_to_first_token_ms=ttft_ms,
                    attempts=sum(a.tries for a in attempts),
                    fallback_from=fallback_from,
                    streamed=streamed,
                    simulated=bool(provider and provider.kind == "deterministic"),
                    correlation_id=get_request_context().correlation_id,
                )
            )
        provider_kind = (
            model.provider.kind if model else (attempts[-1].provider_kind if attempts else None)
        )
        gateway_telemetry.record_call(
            provider=provider_kind,
            model=model.alias if model else (attempts[-1].alias if attempts else None),
            provider_model=model.provider_model if model else None,
            status=status,
            error_type=error_type,
            input_tokens=usage.input_tokens if usage else 0,
            output_tokens=usage.output_tokens if usage else 0,
            cost=cost,
            latency_ms=latency_ms,
            ttft_ms=ttft_ms,
            attempts=sum(a.tries for a in attempts),
            fallback_from=fallback_from,
            streamed=streamed,
            simulated=provider_kind == "deterministic",
            execution_id=auth.delegation_reference or None,
            acting_service=auth.acting_service,
            correlation_id=get_request_context().correlation_id,
        )
        return cost

    def _no_candidate_error(
        self, attempts: list[Attempt], last: ProviderError | None
    ) -> ProblemError:
        if last is None:
            return ProblemError(
                503,
                "providers_unavailable",
                "Every eligible model is temporarily unavailable (open circuit or local rate limit).",
                extra={"route": [a.as_dict() for a in attempts]},
                headers={"Retry-After": "10"},
            )
        # Provider-side failures are upstream errors (502); request problems are the caller's (400).
        status = 502 if last.fallback_eligible else 400
        return ProblemError(
            status,
            f"provider_{last.kind.value}",
            f"The model provider failed: {last.message}",
            extra={"route": [a.as_dict() for a in attempts]},
        )

    # -- non-streaming ------------------------------------------------------------------------------
    async def complete(self, call: ChatCall) -> Completion:
        request_id = uuid7()
        started = time.perf_counter()
        candidates, _exclusions, prompt_tokens = await self._plan(call)
        attempts: list[Attempt] = []
        last_error: ProviderError | None = None
        for index, model in enumerate(candidates):
            attempt = Attempt(model.alias, model.provider.kind, "pending")
            attempts.append(attempt)
            breaker = self.state.breakers.get(str(model.provider_id), model.provider.settings)
            if not self.state.limiters.try_acquire(str(model.id), model.rpm_limit):
                attempt.outcome = "rate_limited_locally"
                continue
            if not breaker.allow(self.state.breakers.now()):
                attempt.outcome = "circuit_open"
                continue
            try:
                await self._reserve(
                    call, request_id, budgets.cost_of(model, prompt_tokens, call.request.max_tokens)
                )
            except ProblemError:
                breaker.release_trial()
                raise
            try:
                await self._ensure_destination(model.provider)
                client = self._client(model)
                result, attempt.tries = await self._with_retries(
                    model,
                    breaker,
                    functools.partial(client.complete, self._request_for(call, model)),
                )
            except _RetriesExhaustedError as exhausted:
                attempt.tries, attempt.outcome, attempt.detail = (
                    exhausted.tries,
                    exhausted.error.kind.value,
                    exhausted.error.message,
                )
                last_error = exhausted.error
                await self._release(request_id)
                if exhausted.error.fallback_eligible and index < len(candidates) - 1:
                    continue
                break
            except (ProviderError, ProblemError) as error:
                breaker.release_trial()
                await self._release(request_id)
                if isinstance(error, ProblemError):
                    raise
                attempt.outcome, attempt.detail, last_error = error.kind.value, error.message, error
                if error.fallback_eligible and index < len(candidates) - 1:
                    continue
                break
            attempt.outcome = "success"
            latency_ms = int((time.perf_counter() - started) * 1000)
            fallback_from = candidates[0].alias if index > 0 else None
            cost = await self._finalize(
                call,
                request_id=request_id,
                model=model,
                usage=result.usage,
                status="success",
                error_type=None,
                latency_ms=latency_ms,
                ttft_ms=None,
                attempts=attempts,
                fallback_from=fallback_from,
                streamed=False,
            )
            return Completion(request_id, model, result, cost, latency_ms, attempts, fallback_from)

        await self._finalize(
            call,
            request_id=request_id,
            model=None,
            usage=None,
            status="error",
            error_type=last_error.kind.value if last_error else "unavailable",
            latency_ms=int((time.perf_counter() - started) * 1000),
            ttft_ms=None,
            attempts=attempts,
            fallback_from=None,
            streamed=False,
        )
        raise self._no_candidate_error(attempts, last_error)

    # -- streaming ----------------------------------------------------------------------------------
    async def open_stream(self, call: ChatCall) -> AsyncIterator[bytes]:
        """Select a model and obtain the first stream event (retries and fallback happen here), then
        return an SSE byte iterator. After the first event, errors are reported in-stream."""
        request_id = uuid7()
        started = time.perf_counter()
        candidates, _exclusions, prompt_tokens = await self._plan(call)
        attempts: list[Attempt] = []
        last_error: ProviderError | None = None
        for index, model in enumerate(candidates):
            attempt = Attempt(model.alias, model.provider.kind, "pending")
            attempts.append(attempt)
            breaker = self.state.breakers.get(str(model.provider_id), model.provider.settings)
            if not self.state.limiters.try_acquire(str(model.id), model.rpm_limit):
                attempt.outcome = "rate_limited_locally"
                continue
            if not breaker.allow(self.state.breakers.now()):
                attempt.outcome = "circuit_open"
                continue
            try:
                await self._reserve(
                    call, request_id, budgets.cost_of(model, prompt_tokens, call.request.max_tokens)
                )
            except ProblemError:
                breaker.release_trial()
                raise
            try:
                await self._ensure_destination(model.provider)
                client = self._client(model)

                candidate_request = self._request_for(call, model)

                async def first_event(
                    client: ChatProvider = client,
                    request: ChatRequest = candidate_request,
                ) -> tuple[AsyncIterator[StreamEvent], StreamEvent]:
                    iterator = client.stream(request).__aiter__()
                    try:
                        return iterator, await iterator.__anext__()
                    except StopAsyncIteration as exc:
                        raise ProviderError(
                            ErrorKind.UNKNOWN, "The provider returned an empty stream."
                        ) from exc

                (iterator, first), attempt.tries = await self._with_retries(
                    model, breaker, first_event
                )
            except _RetriesExhaustedError as exhausted:
                attempt.tries, attempt.outcome, attempt.detail = (
                    exhausted.tries,
                    exhausted.error.kind.value,
                    exhausted.error.message,
                )
                last_error = exhausted.error
                await self._release(request_id)
                if exhausted.error.fallback_eligible and index < len(candidates) - 1:
                    continue
                break
            except (ProviderError, ProblemError) as error:
                breaker.release_trial()
                await self._release(request_id)
                if isinstance(error, ProblemError):
                    raise
                attempt.outcome, attempt.detail, last_error = error.kind.value, error.message, error
                if error.fallback_eligible and index < len(candidates) - 1:
                    continue
                break
            attempt.outcome = "success"
            fallback_from = candidates[0].alias if index > 0 else None
            return self._sse_stream(
                call, request_id, model, iterator, first, attempts, fallback_from, started, breaker
            )

        await self._finalize(
            call,
            request_id=request_id,
            model=None,
            usage=None,
            status="error",
            error_type=last_error.kind.value if last_error else "unavailable",
            latency_ms=int((time.perf_counter() - started) * 1000),
            ttft_ms=None,
            attempts=attempts,
            fallback_from=None,
            streamed=True,
        )
        raise self._no_candidate_error(attempts, last_error)

    async def _sse_stream(
        self,
        call: ChatCall,
        request_id: uuid.UUID,
        model: ModelDeployment,
        iterator: AsyncIterator[StreamEvent],
        first: StreamEvent,
        attempts: list[Attempt],
        fallback_from: str | None,
        started: float,
        breaker: CircuitBreaker,
    ) -> AsyncIterator[bytes]:
        completion_id = f"chatcmpl-{request_id.hex}"
        created = int(time.time())
        text: list[str] = []
        usage: Usage | None = None
        ttft_ms: int | None = None
        status, error_type = "success", None
        disconnected = False
        reasoning_announced = False
        finish_reason: str | None = None

        def chunk(delta: dict[str, Any], finish_reason: str | None = None) -> bytes:
            return _sse(
                {
                    "id": completion_id,
                    "object": "chat.completion.chunk",
                    "created": created,
                    "model": model.alias,
                    "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}],
                }
            )

        try:
            yield _sse(
                {
                    "request_id": str(request_id),
                    "model": model.alias,
                    "provider_kind": model.provider.kind,
                    "provider_name": model.provider.name,
                    "simulated": model.provider.kind == "deterministic",
                    "fallback_from": fallback_from,
                    "route": [a.as_dict() for a in attempts],
                },
                event="nexus.route",
            )
            event: StreamEvent | None = first
            while event is not None:
                if isinstance(event, ReasoningProgress):
                    if not reasoning_announced:
                        reasoning_announced = True
                        yield _sse({"status": "reasoning"}, event="nexus.reasoning")
                elif isinstance(event, ContentDelta):
                    if ttft_ms is None:
                        ttft_ms = int((time.perf_counter() - started) * 1000)
                    text.append(event.text)
                    yield chunk(
                        {"content": event.text}
                        if len(text) > 1
                        else {"role": "assistant", "content": event.text}
                    )
                elif isinstance(event, StreamFinished):
                    usage = event.usage
                    finish_reason = event.finish_reason
                    delta: dict[str, Any] = (
                        {"tool_calls": event.tool_calls} if event.tool_calls else {}
                    )
                    yield chunk(delta, event.finish_reason)
                    break
                try:
                    event = await iterator.__anext__()
                except StopAsyncIteration:
                    event = None
        except (GeneratorExit, asyncio.CancelledError):
            disconnected = True
            raise
        except ProviderError as error:
            status, error_type = "error", error.kind.value
            if error.counts_as_provider_failure:
                breaker.record_failure(self.state.breakers.now(), error.kind.value)
            yield _sse(
                {
                    "code": f"provider_{error.kind.value}",
                    "detail": f"The stream was interrupted: {error.message}",
                },
                event="error",
            )
        finally:
            final_usage: Usage = (
                usage
                if usage is not None
                else Usage(
                    count_message_tokens(call.request.messages, call.request.tools),
                    count_text_tokens("".join(text)),
                    estimated=True,
                )
            )
            if usage is None and status == "success":
                status = "error"
                error_type = "client_disconnected" if disconnected else "incomplete_stream"
            latency_ms = int((time.perf_counter() - started) * 1000)
            # Accounting must complete even when the client disconnects and the generator is cancelled.
            with anyio.CancelScope(shield=True):
                cost = await self._finalize(
                    call,
                    request_id=request_id,
                    model=model,
                    usage=final_usage,
                    status=status,
                    error_type=error_type,
                    latency_ms=latency_ms,
                    ttft_ms=ttft_ms,
                    attempts=attempts,
                    fallback_from=fallback_from,
                    streamed=True,
                )
        yield _sse(
            {
                "request_id": str(request_id),
                "usage": {
                    "prompt_tokens": final_usage.input_tokens,
                    "completion_tokens": final_usage.output_tokens,
                    "total_tokens": final_usage.total_tokens,
                    "reasoning_tokens": final_usage.reasoning_tokens,
                    "estimated": final_usage.estimated,
                },
                "cost": {"amount_usd": f"{cost:.8f}", "basis": model.cost_basis},
                "latency_ms": latency_ms,
                "time_to_first_token_ms": ttft_ms,
                "status": status,
                "warnings": [REASONING_EXHAUSTED]
                if not text and finish_reason == "length" and final_usage.reasoning_tokens
                else [],
            },
            event="nexus.usage",
        )
        yield _sse("[DONE]")
