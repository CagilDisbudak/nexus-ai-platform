"""Circuit breakers, retry backoff, rate limiting, and latency statistics (DIST-004, DIST-005, LLM-004).

State is process-local: the gateway runs one async worker per container. Sharing breaker state across replicas
(for example through Redis) is planned for horizontal scaling (Phase 11) and documented in ADR-0015.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

import structlog

logger = structlog.get_logger("nexus.resilience")


class CircuitState(StrEnum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


@dataclass(slots=True)
class CircuitBreaker:
    key: str
    failure_threshold: int
    reset_seconds: float
    state: CircuitState = CircuitState.CLOSED
    consecutive_failures: int = 0
    opened_at: float | None = None
    trial_in_flight: bool = False
    last_failure: str | None = None
    opened_count: int = 0

    def _transition(self, new_state: CircuitState) -> None:
        if new_state is not self.state:
            logger.warning(
                "circuit_state_changed",
                provider=self.key,
                previous=self.state.value,
                state=new_state.value,
            )
            self.state = new_state

    def allow(self, now: float) -> bool:
        if self.state is CircuitState.CLOSED:
            return True
        if self.state is CircuitState.OPEN:
            if self.opened_at is not None and now - self.opened_at >= self.reset_seconds:
                self._transition(CircuitState.HALF_OPEN)
                self.trial_in_flight = True
                return True
            return False
        if self.trial_in_flight:
            return False
        self.trial_in_flight = True
        return True

    def record_success(self) -> None:
        self.consecutive_failures = 0
        self.opened_at = None
        self.trial_in_flight = False
        self._transition(CircuitState.CLOSED)

    def record_failure(self, now: float, reason: str) -> None:
        self.last_failure = reason
        self.trial_in_flight = False
        if self.state is CircuitState.HALF_OPEN:
            self.opened_at = now
            self.opened_count += 1
            self._transition(CircuitState.OPEN)
            return
        self.consecutive_failures += 1
        if (
            self.state is CircuitState.CLOSED
            and self.consecutive_failures >= self.failure_threshold
        ):
            self.opened_at = now
            self.opened_count += 1
            self._transition(CircuitState.OPEN)

    def release_trial(self) -> None:
        """A half-open trial ended without evidence about provider health (for example a client error)."""
        self.trial_in_flight = False

    def snapshot(self, now: float) -> dict[str, Any]:
        retry_in = None
        if self.state is CircuitState.OPEN and self.opened_at is not None:
            retry_in = max(0.0, round(self.reset_seconds - (now - self.opened_at), 1))
        return {
            "state": self.state.value,
            "consecutive_failures": self.consecutive_failures,
            "failure_threshold": self.failure_threshold,
            "reset_seconds": self.reset_seconds,
            "retry_in_seconds": retry_in,
            "last_failure": self.last_failure,
            "opened_count": self.opened_count,
        }


class CircuitBreakerRegistry:
    def __init__(
        self,
        *,
        failure_threshold: int,
        reset_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._threshold = failure_threshold
        self._reset = reset_seconds
        self._clock = clock
        self._breakers: dict[str, CircuitBreaker] = {}

    def now(self) -> float:
        return self._clock()

    def get(self, key: str, settings: dict[str, Any] | None = None) -> CircuitBreaker:
        settings = settings or {}
        threshold = int(settings.get("circuit_failure_threshold", self._threshold))
        reset = float(settings.get("circuit_reset_seconds", self._reset))
        breaker = self._breakers.get(key)
        if breaker is None:
            breaker = CircuitBreaker(key=key, failure_threshold=threshold, reset_seconds=reset)
            self._breakers[key] = breaker
        else:
            breaker.failure_threshold, breaker.reset_seconds = threshold, reset
        return breaker

    def snapshot(self, key: str) -> dict[str, Any] | None:
        breaker = self._breakers.get(key)
        return breaker.snapshot(self._clock()) if breaker else None

    def reset(self, key: str | None = None) -> None:
        if key is None:
            self._breakers.clear()
        else:
            self._breakers.pop(key, None)


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    max_retries: int
    base_delay: float
    max_delay: float

    def delay(self, attempt: int, retry_after: float | None, rng: random.Random) -> float:
        """Exponential backoff with full jitter; honours Retry-After up to the configured maximum."""
        ceiling = min(self.max_delay, self.base_delay * (2**attempt))
        backoff = rng.uniform(0, ceiling)
        if retry_after is not None:
            return min(max(backoff, retry_after), self.max_delay)
        return backoff


@dataclass(slots=True)
class _Bucket:
    tokens: float
    updated: float


class RateLimiterRegistry:
    """Token bucket per model deployment; capacity and refill derive from the model's RPM limit."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._buckets: dict[str, _Bucket] = {}

    def try_acquire(self, key: str, rpm: int | None) -> bool:
        if not rpm:
            return True
        now = self._clock()
        bucket = self._buckets.get(key)
        if bucket is None:
            bucket = self._buckets[key] = _Bucket(tokens=float(rpm), updated=now)
        bucket.tokens = min(float(rpm), bucket.tokens + (now - bucket.updated) * rpm / 60.0)
        bucket.updated = now
        if bucket.tokens >= 1.0:
            bucket.tokens -= 1.0
            return True
        return False


@dataclass(slots=True)
class ModelStats:
    ewma_latency_ms: float | None = None
    requests: int = 0
    errors: int = 0
    last_error: str | None = None
    last_used: float | None = field(default=None)


class LatencyTracker:
    """Exponentially weighted latency per model, used by the lowest-latency routing strategy."""

    def __init__(self, alpha: float = 0.3, clock: Callable[[], float] = time.monotonic) -> None:
        self._alpha = alpha
        self._clock = clock
        self._stats: dict[str, ModelStats] = {}

    def record(self, key: str, *, latency_ms: float | None, error: str | None = None) -> None:
        stats = self._stats.setdefault(key, ModelStats())
        stats.requests += 1
        stats.last_used = self._clock()
        if error is not None:
            stats.errors += 1
            stats.last_error = error
            return
        if latency_ms is not None:
            previous = stats.ewma_latency_ms
            stats.ewma_latency_ms = (
                latency_ms
                if previous is None
                else self._alpha * latency_ms + (1 - self._alpha) * previous
            )

    def latency(self, key: str) -> float | None:
        stats = self._stats.get(key)
        return stats.ewma_latency_ms if stats else None

    def snapshot(self, key: str) -> dict[str, Any]:
        stats = self._stats.get(key, ModelStats())
        return {
            "ewma_latency_ms": round(stats.ewma_latency_ms, 1)
            if stats.ewma_latency_ms is not None
            else None,
            "requests": stats.requests,
            "errors": stats.errors,
            "last_error": stats.last_error,
        }
