"""Unit tests: credential encryption, deterministic provider, resilience primitives, routing policy."""

from __future__ import annotations

import json
import random
import uuid
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest

from nexus_gateway.providers.deterministic import DeterministicProvider, instance_for_schema
from nexus_gateway.providers.types import (
    ChatRequest,
    ContentDelta,
    ErrorKind,
    ProviderError,
    StreamFinished,
)
from nexus_gateway.resilience import (
    CircuitBreaker,
    CircuitState,
    LatencyTracker,
    RateLimiterRegistry,
    RetryPolicy,
)
from nexus_gateway.routing import Requirements, RoutingSpec, plan_route
from nexus_gateway.security.crypto import (
    CredentialCipher,
    CredentialDecryptionError,
    credential_hint,
)
from nexus_gateway.security.outbound import ensure_destination_allowed
from nexus_service.errors import ProblemError

ORG, PROVIDER = uuid.uuid4(), uuid.uuid4()


class TestCredentialCipher:
    def test_round_trip_and_hint(self) -> None:
        cipher = CredentialCipher(b"k" * 32)
        token = cipher.encrypt("sk-live-1234567890abcd", organization_id=ORG, provider_id=PROVIDER)
        assert "sk-live" not in token
        assert token.startswith(f"v1.{cipher.key_id}.")
        assert (
            cipher.decrypt(token, organization_id=ORG, provider_id=PROVIDER)
            == "sk-live-1234567890abcd"
        )
        assert credential_hint("sk-live-1234567890abcd") == "…abcd"

    def test_ciphertext_is_bound_to_its_tenant_and_provider(self) -> None:
        cipher = CredentialCipher(b"k" * 32)
        token = cipher.encrypt("secret-value", organization_id=ORG, provider_id=PROVIDER)
        with pytest.raises(CredentialDecryptionError):
            cipher.decrypt(token, organization_id=uuid.uuid4(), provider_id=PROVIDER)
        with pytest.raises(CredentialDecryptionError):
            cipher.decrypt(token, organization_id=ORG, provider_id=uuid.uuid4())

    def test_wrong_key_and_tampering_are_detected(self) -> None:
        token = CredentialCipher(b"k" * 32).encrypt(
            "secret-value", organization_id=ORG, provider_id=PROVIDER
        )
        with pytest.raises(CredentialDecryptionError, match="different key"):
            CredentialCipher(b"z" * 32).decrypt(token, organization_id=ORG, provider_id=PROVIDER)
        tampered = token[:-2] + ("AA" if not token.endswith("AA") else "BB")
        with pytest.raises(CredentialDecryptionError):
            CredentialCipher(b"k" * 32).decrypt(tampered, organization_id=ORG, provider_id=PROVIDER)


def _request(**overrides: Any) -> ChatRequest:
    values: dict[str, Any] = {"messages": [{"role": "user", "content": "hello"}], "max_tokens": 128}
    values.update(overrides)
    return ChatRequest(**values)


@pytest.mark.anyio
class TestDeterministicProvider:
    async def test_output_is_deterministic_and_labeled(self) -> None:
        provider = DeterministicProvider(provider_key="p1", model="echo-1", settings={})
        first, second = await provider.complete(_request()), await provider.complete(_request())
        assert first.content == second.content
        assert first.content is not None
        assert "no AI inference" in first.content
        assert first.usage.estimated is True
        other = await provider.complete(
            _request(messages=[{"role": "user", "content": "different"}])
        )
        assert other.content != first.content

    async def test_structured_output_matches_schema(self) -> None:
        schema = {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "minimum": 100},
                "currency": {"enum": ["EUR", "USD"]},
                "approved": {"type": "boolean"},
                "tags": {"type": "array", "items": {"type": "string"}, "minItems": 2},
            },
            "required": ["limit", "currency"],
        }
        provider = DeterministicProvider(provider_key="p1", model="echo-1", settings={})
        result = await provider.complete(
            _request(
                response_format={
                    "type": "json_schema",
                    "json_schema": {"name": "x", "schema": schema},
                }
            )
        )
        value = json.loads(result.content or "")
        assert value["limit"] == 100
        assert value["currency"] in {"EUR", "USD"}
        assert value["approved"] is True
        assert len(value["tags"]) == 2

    async def test_tool_calls_use_the_tool_schema(self) -> None:
        tools = [
            {
                "type": "function",
                "function": {
                    "name": "get_account_limit",
                    "parameters": {
                        "type": "object",
                        "properties": {"account_id": {"type": "string"}},
                    },
                },
            }
        ]
        provider = DeterministicProvider(provider_key="p1", model="echo-1", settings={})
        result = await provider.complete(_request(tools=tools))
        assert result.finish_reason == "tool_calls"
        assert result.tool_calls is not None
        call = result.tool_calls[0]["function"]
        assert call["name"] == "get_account_limit"
        assert "account_id" in json.loads(call["arguments"])
        follow_up = await provider.complete(
            _request(
                tools=tools,
                messages=[
                    {"role": "user", "content": "x"},
                    {"role": "tool", "content": "{}", "tool_call_id": "c1"},
                ],
            )
        )
        assert follow_up.finish_reason == "stop"

    async def test_fault_injection_first_n(self) -> None:
        provider = DeterministicProvider(
            provider_key="flaky",
            model="echo-1",
            settings={"failure_mode": "first_n", "failure_count": 2, "failure_error": "timeout"},
        )
        for _ in range(2):
            with pytest.raises(ProviderError) as error:
                await provider.complete(_request())
            assert error.value.kind is ErrorKind.TIMEOUT
        assert (await provider.complete(_request())).content

    async def test_stream_reassembles_to_the_same_text(self) -> None:
        provider = DeterministicProvider(
            provider_key="p1", model="echo-1", settings={"chunk_delay_ms": 0}
        )
        expected = (await provider.complete(_request())).content
        parts: list[str] = []
        finished = None
        async for event in provider.stream(_request()):
            if isinstance(event, ContentDelta):
                parts.append(event.text)
            elif isinstance(event, StreamFinished):
                finished = event
        assert "".join(parts) == expected
        assert finished is not None
        assert finished.usage.output_tokens > 0


def test_instance_for_schema_handles_nesting_and_formats() -> None:
    schema = {
        "type": "object",
        "properties": {
            "when": {"type": "string", "format": "date-time"},
            "n": {"type": ["null", "number"]},
        },
    }
    value = instance_for_schema(schema, "seed")
    assert value == {"when": "2026-01-01T00:00:00Z", "n": 1.0}


class TestCircuitBreaker:
    def test_opens_after_threshold_then_half_opens_and_recovers(self) -> None:
        breaker = CircuitBreaker(key="p", failure_threshold=2, reset_seconds=10)
        breaker.record_failure(0.0, "timeout")
        assert breaker.state is CircuitState.CLOSED
        breaker.record_failure(1.0, "timeout")
        assert breaker.state is CircuitState.OPEN
        assert breaker.allow(5.0) is False
        assert breaker.allow(11.5) is True
        assert breaker.state is CircuitState.HALF_OPEN
        assert breaker.allow(11.6) is False  # only one trial request while half-open
        breaker.record_success()
        assert breaker.state is CircuitState.CLOSED
        assert breaker.allow(12.0)

    def test_failed_trial_reopens(self) -> None:
        breaker = CircuitBreaker(key="p", failure_threshold=1, reset_seconds=10)
        breaker.record_failure(0.0, "unavailable")
        assert breaker.allow(10.0)
        breaker.record_failure(10.1, "unavailable")
        assert breaker.state is CircuitState.OPEN
        assert breaker.snapshot(12.0)["retry_in_seconds"] == pytest.approx(8.1, abs=0.01)
        assert breaker.opened_count == 2


def test_retry_policy_full_jitter_and_retry_after() -> None:
    policy = RetryPolicy(max_retries=3, base_delay=0.5, max_delay=4.0)
    rng = random.Random(7)
    delays = [policy.delay(attempt, None, rng) for attempt in range(6)]
    assert all(0 <= d <= min(4.0, 0.5 * 2**i) for i, d in enumerate(delays))
    assert policy.delay(0, 3.0, rng) == 3.0
    assert policy.delay(0, 60.0, rng) == 4.0  # Retry-After is capped


def test_rate_limiter_token_bucket() -> None:
    now = [0.0]
    limiter = RateLimiterRegistry(clock=lambda: now[0])
    assert [limiter.try_acquire("m", 2) for _ in range(3)] == [True, True, False]
    now[0] = 30.0  # half a minute refills one token at 2 RPM
    assert limiter.try_acquire("m", 2) is True
    assert limiter.try_acquire("m", None) is True


def test_latency_tracker_ewma() -> None:
    tracker = LatencyTracker(alpha=0.5)
    tracker.record("m", latency_ms=100)
    tracker.record("m", latency_ms=200)
    tracker.record("m", latency_ms=None, error="timeout")
    assert tracker.latency("m") == 150
    assert tracker.snapshot("m")["errors"] == 1


def _model(alias: str, *, max_class: str = "restricted", local: bool = True, **fields: Any) -> Any:
    provider = SimpleNamespace(enabled=True, max_data_classification=max_class, is_local=local)
    values = {
        "alias": alias,
        "enabled": True,
        "provider": provider,
        "approved": True,
        "supports_streaming": True,
        "supports_tools": False,
        "supports_structured_output": False,
        "priority": 100,
        "quality_score": 50,
        "context_window": 8192,
    }
    values.update(fields)
    return SimpleNamespace(**values)


def _plan(
    models: list[Any],
    spec: RoutingSpec,
    classification: str = "internal",
    requirements: Requirements | None = None,
) -> list[str]:
    plan = plan_route(
        models,
        spec,
        requirements or Requirements(),
        classification,
        latency_of=lambda m: getattr(m, "latency", None),
        cost_of=lambda m: Decimal(getattr(m, "cost", 0)),
    )
    return [m.alias for m in plan.candidates]


class TestRouting:
    def test_classification_excludes_unauthorized_providers_everywhere(self) -> None:
        cloud = _model("cloud", max_class="internal", local=False, priority=1)
        local = _model("local", priority=2)
        assert _plan([cloud, local], RoutingSpec(), "restricted") == ["local"]
        # Even as an explicit fallback, the cloud model can never receive restricted data.
        assert _plan(
            [cloud, local], RoutingSpec(model="local", fallbacks=("cloud",)), "restricted"
        ) == ["local"]

    def test_explicit_unauthorized_model_is_an_error_not_a_silent_reroute(self) -> None:
        cloud = _model("cloud", max_class="internal", local=False)
        with pytest.raises(ProblemError) as error:
            _plan([cloud, _model("local")], RoutingSpec(model="cloud"), "confidential")
        assert error.value.status == 403
        assert error.value.code == "data_classification_violation"

    def test_strategies(self) -> None:
        fast = _model("fast", latency=50, cost=5, quality_score=40, priority=3)
        cheap = _model("cheap", latency=300, cost=1, quality_score=30, priority=2)
        smart = _model("smart", latency=900, cost=9, quality_score=95, priority=1)
        unknown = _model("unknown", priority=4)
        models = [fast, cheap, smart, unknown]
        assert _plan(models, RoutingSpec(strategy="priority"))[0] == "smart"
        assert _plan(models, RoutingSpec(strategy="lowest_latency")) == [
            "fast",
            "cheap",
            "smart",
            "unknown",
        ]
        assert _plan(models, RoutingSpec(strategy="lowest_cost"))[0] == "unknown"  # free
        assert _plan(models, RoutingSpec(strategy="highest_quality"))[0] == "smart"

    def test_constraints_and_capabilities(self) -> None:
        cloud = _model("cloud", max_class="confidential", local=False, supports_tools=True)
        unapproved = _model("unapproved", approved=False, supports_tools=True)
        plain = _model("plain")
        assert _plan([cloud, unapproved, plain], RoutingSpec(local_only=True)) == [
            "plain",
            "unapproved",
        ]
        assert _plan(
            [cloud, unapproved, plain], RoutingSpec(approved_only=True, local_only=True)
        ) == ["plain"]
        assert _plan(
            [cloud, unapproved, plain], RoutingSpec(), requirements=Requirements(tools=True)
        ) == ["cloud", "unapproved"]
        with pytest.raises(ProblemError) as error:
            _plan([plain], RoutingSpec(), requirements=Requirements(tools=True))
        assert error.value.code == "no_eligible_model"

    def test_unknown_alias(self) -> None:
        with pytest.raises(ProblemError) as error:
            _plan([_model("a")], RoutingSpec(model="missing"))
        assert error.value.status == 404


@pytest.mark.anyio
class TestOutboundPolicy:
    async def test_metadata_and_link_local_addresses_are_always_blocked(self) -> None:
        for url in ("http://169.254.169.254/latest", "http://[fe80::1]/v1", "http://0.0.0.0:1234"):
            with pytest.raises(ProblemError) as error:
                await ensure_destination_allowed(url, allow_private=True, allow_loopback=True)
            assert error.value.code == "provider_url_not_allowed"

    async def test_loopback_and_private_follow_configuration(self) -> None:
        with pytest.raises(ProblemError):
            await ensure_destination_allowed(
                "http://127.0.0.1:1234/v1", allow_private=True, allow_loopback=False
            )
        await ensure_destination_allowed(
            "http://127.0.0.1:1234/v1", allow_private=True, allow_loopback=True
        )
        with pytest.raises(ProblemError):
            await ensure_destination_allowed(
                "http://10.0.0.5/v1", allow_private=False, allow_loopback=False
            )
        await ensure_destination_allowed(
            "http://10.0.0.5/v1", allow_private=True, allow_loopback=False
        )

    async def test_credentials_in_urls_are_rejected(self) -> None:
        with pytest.raises(ProblemError):
            await ensure_destination_allowed(
                "http://user:pass@10.0.0.5/v1", allow_private=True, allow_loopback=False
            )
