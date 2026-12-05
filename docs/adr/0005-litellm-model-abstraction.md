# ADR-0005: LiteLLM inside a NexusAI-owned LLM gateway

- Status: Accepted
- Date: 2026-12-05

## Context

NexusAI must call OpenAI, Anthropic, Gemini, Bedrock, Ollama, LM Studio, and custom OpenAI-compatible
endpoints with one interface, while enforcing tenant-aware policy: data-classification routing, approved
models per organization, budgets with reservations, usage and cost accounting, fallbacks, and circuit
breakers.

## Decision

Build an **`llm-gateway` FastAPI service that uses the LiteLLM SDK for provider translation**. NexusAI
owns everything tenant-specific: provider/model configuration (credentials encrypted at rest), routing
policies, data-classification enforcement, budgets and reservations, usage records, retries, and circuit
breakers. Other services call the gateway over HTTP with the caller's identity and workspace context; the
gateway owns the `nexus_gateway` database.

## Alternatives

- **Deploy the LiteLLM Proxy as-is:** fast to start, but its tenancy model (virtual keys, teams) does not
  match organizations/workspaces/data classifications, and some governance features are commercial.
- **Call provider SDKs directly from each service:** duplicates policy and accounting, and makes
  "never route sensitive data to an unauthorized provider" impossible to guarantee centrally.
- **LangChain chat model wrappers only:** good inside agent nodes, but no central accounting or policy.

## Consequences

- A single enforcement point for model access, budgets, and usage, with consistent correlation IDs.
- LangChain/LangGraph nodes use the gateway through an OpenAI-compatible client.

## Trade-offs

- An extra network hop per model call (sub-millisecond to low milliseconds locally) — negligible compared to
  inference latency, and reported separately in benchmarks.
- LiteLLM releases frequently; versions are pinned and upgraded deliberately.

## Current implementation status

Planned for Phase 2.
