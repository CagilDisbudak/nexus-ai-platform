# ADR-0015: LLM gateway routing, resilience, and labeling

- Status: Accepted
- Date: 2026-12-05

## Context

ADR-0005 placed provider translation (LiteLLM) inside a NexusAI-owned gateway. Phase 2 had to decide how the
gateway chooses models, how it behaves when providers fail, how it streams, how it keeps simulated output
honest, and how it treats reasoning models — while never sending a workspace's data to a provider that is not
authorized for its data classification (LLM-006).

## Decision

**Service shape.** `services/llm-gateway`: FastAPI, SQLAlchemy 2.1 (async, psycopg 3), Alembic migrations
shipped inside the package, one async worker per container. It owns `nexus_gateway` (providers, models,
budgets, budget periods and reservations, usage records, outbox). The LiteLLM **SDK** is used; the LiteLLM
**Proxy** is not deployed (its 2026 critical advisories concern the proxy's own authentication and key
management). `LITELLM_LOCAL_MODEL_COST_MAP=True` prevents LiteLLM from downloading its cost map at import;
token counting uses LiteLLM's bundled tokenizers offline. Releases 1.82.7/1.82.8 (compromised in March 2026)
are absent from PyPI; 1.112.2 is pinned and hash-locked.

**Providers.** Kinds: `deterministic`, `lm_studio`, `ollama`, `openai_compatible`, `openai`, `anthropic`,
`gemini`, `bedrock`. Each provider declares `is_local` and `max_data_classification`. Cloud kinds are marked
`verified_integration: false` until live-tested.

**Routing.** A request names a model alias (plus optional fallbacks) or asks for automatic routing with a
strategy (`priority`, `lowest_latency` — EWMA per model, `lowest_cost` — estimated from prompt tokens and
`max_tokens`, `highest_quality`) and constraints (`local_only`, `approved_only`). Candidates that are
disabled, lack a required capability (streaming, tools, structured output), do not fit the context window, or
belong to a provider whose `max_data_classification` is below the workspace's classification are removed
**before** routing and fallback. An explicitly requested model that is not permitted for the classification
returns `403 data_classification_violation` (and an audit event) instead of being silently rerouted.

**Resilience.** Per candidate: local RPM token bucket → circuit breaker → budget reservation → SSRF check →
call with retries (exponential backoff with full jitter, honoring `Retry-After`, capped) for retryable errors
(timeout, rate limit, unavailable, connection). Provider-side failures (including authentication problems and
policy-blocked endpoints) trigger fallback to the next candidate; client errors (bad request, context length,
content policy) do not. Circuit breakers are per provider (CLOSED → OPEN after N consecutive provider
failures → one HALF_OPEN trial after the reset timeout). LiteLLM's internal retries are disabled.

**Streaming.** SSE over POST: `event: nexus.route` (selected model, attempts, fallback, simulated flag),
OpenAI-style `chat.completion.chunk` events, optional `event: nexus.reasoning`, `event: nexus.usage`
(tokens, reasoning tokens, cost and basis, latency, time to first token, warnings), `data: [DONE]`; errors after
the first event are sent as `event: error`. Fallback is only possible before the first event. Usage and budget
settlement run in a shielded `finally`, so client disconnects are still accounted for.

**Honest labeling.** The deterministic provider marks every response `simulated: true` and its text says that
no inference happened. Local model costs use `cost_basis: operational_estimate` and are reported separately
from provider prices.

**Reasoning models.** Reasoning content is never returned (brief §8). Requests may set `reasoning_effort`
(`none|low|medium|high`), defaulting to the model's `default_reasoning_effort`; it is forwarded in the request
body to OpenAI-compatible servers (LM Studio) and natively where LiteLLM supports it. Reasoning token counts are
reported, and an explicit warning is returned when `max_tokens` is exhausted by hidden reasoning. This came from
verifying Qwen 3.6 through LM Studio, which otherwise returned empty answers for small `max_tokens`.

## Alternatives

- **LiteLLM Router for retries/fallbacks:** less code, but no classification-aware candidate filtering, budget
  integration, or per-attempt observability in NexusAI's terms.
- **Shared breaker state in Redis now:** consistent across replicas, but unnecessary while one gateway process
  serves a deployment; deferred to horizontal scaling.

## Consequences

- DEMO-005 (outage → retries → circuit opens → approved fallback → recovery) is reproducible with the
  deterministic provider's fault injection and covered by automated tests.
- The gateway image is large (~870 MB) because LiteLLM pulls provider SDKs (boto3, tokenizers).

## Trade-offs

- Process-local circuit and latency state (documented in the health API); shared state is planned for
  Phase 11.
- Cost-based routing uses configured prices and estimates, not live provider pricing.

## Current implementation status

Implemented and tested in Phase 2 (70 gateway tests, including LiteLLM over real HTTP against an
OpenAI-compatible test server). Real inference verified with LM Studio (Qwen 3.6 35B-A3B) on 2026-12-06;
OpenAI, Anthropic, Gemini, and Bedrock adapters are configured but not live-verified.
