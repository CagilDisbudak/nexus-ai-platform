/** Types and calls for the LLM gateway (contract: docs/api/openapi/llm-gateway.json). */

import { apiRequest, apiStream } from "@/lib/api/client";
import type { DataClassification, ISODateTime, UUID } from "@/lib/api/types";

/** Monetary amounts are decimal strings (never floats) in the gateway API. */
export type Money = string;

export type ProviderKind =
  | "openai"
  | "anthropic"
  | "gemini"
  | "bedrock"
  | "ollama"
  | "lm_studio"
  | "openai_compatible"
  | "deterministic";
export type CostBasis = "provider_price" | "operational_estimate" | "none";
export type CircuitStateName = "closed" | "open" | "half_open";
export type RoutingStrategy = "priority" | "lowest_latency" | "lowest_cost" | "highest_quality";
export type BudgetScope = "organization" | "user";
export type BudgetPeriod = "daily" | "monthly" | "total";
/** Hidden-reasoning effort; "none" disables reasoning. Newer gateway builds only (fields are optional). */
export type ReasoningEffort = "none" | "low" | "medium" | "high";

export interface ProviderSettings {
  failure_mode?: "none" | "always" | "first_n" | "every_nth";
  failure_count?: number;
  failure_error?: "timeout" | "rate_limit" | "unavailable" | "auth";
  latency_ms?: number;
  chunk_delay_ms?: number;
  circuit_failure_threshold?: number;
  circuit_reset_seconds?: number;
}

export interface Circuit {
  state: CircuitStateName;
  consecutive_failures: number;
  failure_threshold: number;
  reset_seconds: number;
  retry_in_seconds: number | null;
  last_failure: string | null;
  opened_count: number;
}

export interface Provider {
  id: UUID;
  name: string;
  kind: ProviderKind;
  kind_label: string;
  base_url: string | null;
  is_local: boolean;
  max_data_classification: DataClassification;
  timeout_seconds: number;
  settings: ProviderSettings;
  enabled: boolean;
  has_credential: boolean;
  credential_hint: string | null;
  simulated: boolean;
  verified_integration: boolean;
  circuit: Circuit | null;
  model_count: number;
  created_at: ISODateTime;
  updated_at: ISODateTime;
}

export interface ProviderInput {
  name: string;
  kind: ProviderKind;
  base_url?: string | null;
  api_key?: string;
  is_local?: boolean;
  max_data_classification?: DataClassification;
  timeout_seconds?: number;
  settings?: ProviderSettings;
  enabled?: boolean;
}

export interface ProviderUpdateInput {
  name?: string;
  base_url?: string | null;
  api_key?: string;
  clear_api_key?: boolean;
  is_local?: boolean;
  max_data_classification?: DataClassification;
  timeout_seconds?: number;
  settings?: ProviderSettings;
  enabled?: boolean;
}

export interface ProviderTestResult {
  reachable: boolean;
  latency_ms: number;
  models_found: number;
  detail: string;
}

export interface DiscoveredModel {
  provider_model: string;
  display_name: string;
  source: string;
  model_type: string | null;
  loaded: boolean | null;
  context_window: number | null;
  max_output_tokens: number | null;
  supports_streaming: boolean;
  supports_tools: boolean;
  supports_structured_output: boolean;
  supports_vision: boolean;
  input_cost_per_million: Money | null;
  output_cost_per_million: Money | null;
  already_configured: boolean;
}

export interface ProviderSummary {
  id: UUID;
  name: string;
  kind: ProviderKind;
  is_local: boolean;
  max_data_classification: DataClassification;
  enabled: boolean;
}

export interface ModelDeployment {
  id: UUID;
  alias: string;
  display_name: string;
  provider_model: string;
  provider: ProviderSummary;
  supports_streaming: boolean;
  supports_tools: boolean;
  supports_structured_output: boolean;
  supports_vision: boolean;
  context_window: number;
  max_output_tokens: number;
  input_cost_per_million: Money;
  output_cost_per_million: Money;
  cost_basis: CostBasis;
  quality_score: number;
  priority: number;
  approved: boolean;
  enabled: boolean;
  rpm_limit: number | null;
  max_retries: number;
  /** Absent on gateway builds without reasoning-effort support. */
  default_reasoning_effort?: ReasoningEffort | null;
  simulated: boolean;
  created_at: ISODateTime;
  updated_at: ISODateTime;
}

export interface ModelInput {
  provider_id: UUID;
  alias: string;
  provider_model: string;
  display_name?: string;
  supports_streaming?: boolean;
  supports_tools?: boolean;
  supports_structured_output?: boolean;
  supports_vision?: boolean;
  context_window?: number;
  max_output_tokens?: number;
  input_cost_per_million?: Money;
  output_cost_per_million?: Money;
  cost_basis?: CostBasis;
  quality_score?: number;
  priority?: number;
  approved?: boolean;
  enabled?: boolean;
  rpm_limit?: number | null;
  max_retries?: number;
  default_reasoning_effort?: ReasoningEffort | null;
}

export type ModelUpdateInput = Partial<Omit<ModelInput, "provider_id" | "alias">>;

export interface InvocableModel {
  alias: string;
  display_name: string;
  provider_kind: ProviderKind;
  provider_name: string;
  is_local: boolean;
  simulated: boolean;
  supports_streaming: boolean;
  supports_tools: boolean;
  supports_structured_output: boolean;
  context_window: number;
  max_output_tokens: number;
  cost_basis: CostBasis;
  input_cost_per_million: Money;
  output_cost_per_million: Money;
  default_reasoning_effort?: ReasoningEffort | null;
  approved: boolean;
}

export interface Budget {
  id: UUID;
  scope: BudgetScope;
  user_id: UUID | null;
  period: BudgetPeriod;
  limit_usd: Money;
  enabled: boolean;
  period_start: ISODateTime;
  spent_usd: Money;
  reserved_usd: Money;
  remaining_usd: Money;
  created_at: ISODateTime;
}

export interface BudgetInput {
  scope: BudgetScope;
  user_id?: UUID | null;
  period: BudgetPeriod;
  limit_usd: Money;
  enabled?: boolean;
}

export interface UsageRecord {
  id: UUID;
  workspace_id: UUID;
  user_id: UUID;
  api_key_id: UUID | null;
  model_alias: string | null;
  provider_kind: ProviderKind | null;
  provider_model: string | null;
  status: "success" | "error";
  error_type: string | null;
  input_tokens: number;
  output_tokens: number;
  usage_estimated: boolean;
  cost_usd: Money;
  cost_basis: CostBasis;
  latency_ms: number;
  time_to_first_token_ms: number | null;
  attempts: number;
  fallback_from: string | null;
  streamed: boolean;
  simulated: boolean;
  correlation_id: string;
  created_at: ISODateTime;
}

export interface UsagePage {
  count: number;
  results: UsageRecord[];
}

export interface UsageBucket {
  key: string;
  requests: number;
  errors: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: Money;
  estimated_cost_usd: Money;
  avg_latency_ms: number | null;
}

export interface UsageSummary {
  since: ISODateTime;
  totals: UsageBucket;
  by_model: UsageBucket[];
  by_day: UsageBucket[];
}

export interface UsageFilters {
  workspace_id?: string;
  /** Only records from the last N days, matching the summary period. */
  days?: number;
  model_alias?: string;
  status?: "success" | "error";
  limit?: number;
  offset?: number;
}

/** One routing attempt, as reported in responses and in problem details (`route`). */
export interface RouteAttempt {
  model: string;
  provider_kind: ProviderKind;
  outcome: string;
  tries: number;
  detail: string | null;
}

export interface ChatMessage {
  role: "system" | "user" | "assistant" | "tool";
  content: string;
}

export interface ChatRequestBody {
  workspace_id: UUID;
  model?: string | null;
  fallbacks?: string[];
  routing?: { strategy: RoutingStrategy; local_only: boolean; approved_only: boolean };
  messages: ChatMessage[];
  max_tokens: number;
  temperature?: number | null;
  /** Send only when chosen: older gateway builds reject unknown fields. */
  reasoning_effort?: ReasoningEffort;
  stream: boolean;
}

export interface ToolCall {
  id: string | null;
  type: string;
  function: { name: string; arguments: string };
}

export interface NexusDetails {
  request_id: string;
  model_alias: string;
  provider_model: string;
  provider_kind: ProviderKind;
  provider_name: string;
  simulated: boolean;
  usage_estimated: boolean;
  cost: { amount_usd: Money; basis: CostBasis };
  latency_ms: number;
  fallback_from: string | null;
  route: RouteAttempt[];
  reasoning_tokens?: number;
  warnings?: string[];
}

export interface ChatCompletion {
  id: string;
  object: "chat.completion";
  created: number;
  model: string;
  choices: {
    index: number;
    message: { role: "assistant"; content: string | null; tool_calls?: ToolCall[] };
    finish_reason: string;
  }[];
  usage: { prompt_tokens: number; completion_tokens: number; total_tokens: number };
  nexus: NexusDetails;
}

/** `event: nexus.route` — sent once the gateway has selected a model and received its first token. */
export interface StreamRouteEvent {
  request_id: string;
  model: string;
  provider_kind: ProviderKind;
  provider_name: string;
  simulated: boolean;
  fallback_from: string | null;
  route: RouteAttempt[];
}

/** OpenAI-style `chat.completion.chunk` data events. */
export interface StreamChunk {
  id: string;
  object: "chat.completion.chunk";
  created: number;
  model: string;
  choices: {
    index: number;
    delta: { role?: string; content?: string; tool_calls?: ToolCall[] };
    finish_reason: string | null;
  }[];
}

/** `event: nexus.usage` — accounting after the stream finished (or was interrupted). */
export interface StreamUsageEvent {
  request_id: string;
  usage: {
    prompt_tokens: number;
    completion_tokens: number;
    total_tokens: number;
    estimated: boolean;
    reasoning_tokens?: number;
  };
  cost: { amount_usd: Money; basis: CostBasis };
  latency_ms: number;
  time_to_first_token_ms: number | null;
  status: "success" | "error";
  warnings?: string[];
}

/** `event: nexus.reasoning` — the model is reasoning; its content is never exposed. */
export interface StreamReasoningEvent {
  status: "reasoning";
}

/** `event: error` — the provider failed after streaming had started (no fallback is possible then). */
export interface StreamErrorEvent {
  code: string;
  detail: string;
}

export interface ModelHealth {
  scope: string;
  note: string;
  providers: {
    id: UUID;
    name: string;
    kind: ProviderKind;
    enabled: boolean;
    circuit: Partial<Circuit>;
  }[];
  models: {
    id: UUID;
    alias: string;
    provider: string;
    ewma_latency_ms: number | null;
    requests: number;
    errors: number;
    last_error: string | null;
  }[];
}

const v1 = "/api/v1";
const org = (organizationId: string) => `${v1}/organizations/${organizationId}`;

function query(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

export const gatewayApi = {
  providers: (organizationId: string) =>
    apiRequest<Provider[]>(`${org(organizationId)}/model-providers`),
  createProvider: (organizationId: string, body: ProviderInput) =>
    apiRequest<Provider>(`${org(organizationId)}/model-providers`, { method: "POST", body }),
  updateProvider: (organizationId: string, providerId: string, body: ProviderUpdateInput) =>
    apiRequest<Provider>(`${org(organizationId)}/model-providers/${providerId}`, {
      method: "PATCH",
      body,
    }),
  deleteProvider: (organizationId: string, providerId: string) =>
    apiRequest<void>(`${org(organizationId)}/model-providers/${providerId}`, { method: "DELETE" }),
  testProvider: (organizationId: string, providerId: string) =>
    apiRequest<ProviderTestResult>(`${org(organizationId)}/model-providers/${providerId}/test`, {
      method: "POST",
      body: {},
    }),
  discoverModels: (organizationId: string, providerId: string) =>
    apiRequest<DiscoveredModel[]>(`${org(organizationId)}/model-providers/${providerId}/discover`),

  models: (organizationId: string) =>
    apiRequest<ModelDeployment[]>(`${org(organizationId)}/models`),
  createModel: (organizationId: string, body: ModelInput) =>
    apiRequest<ModelDeployment>(`${org(organizationId)}/models`, { method: "POST", body }),
  updateModel: (organizationId: string, modelId: string, body: ModelUpdateInput) =>
    apiRequest<ModelDeployment>(`${org(organizationId)}/models/${modelId}`, {
      method: "PATCH",
      body,
    }),
  deleteModel: (organizationId: string, modelId: string) =>
    apiRequest<void>(`${org(organizationId)}/models/${modelId}`, { method: "DELETE" }),

  budgets: (organizationId: string) => apiRequest<Budget[]>(`${org(organizationId)}/budgets`),
  createBudget: (organizationId: string, body: BudgetInput) =>
    apiRequest<Budget>(`${org(organizationId)}/budgets`, { method: "POST", body }),
  updateBudget: (
    organizationId: string,
    budgetId: string,
    body: { limit_usd?: Money; enabled?: boolean },
  ) => apiRequest<Budget>(`${org(organizationId)}/budgets/${budgetId}`, { method: "PATCH", body }),
  deleteBudget: (organizationId: string, budgetId: string) =>
    apiRequest<void>(`${org(organizationId)}/budgets/${budgetId}`, { method: "DELETE" }),

  usage: (organizationId: string, filters: UsageFilters) =>
    apiRequest<UsagePage>(`${org(organizationId)}/llm-usage${query({ ...filters })}`),
  usageSummary: (organizationId: string, params: { days: number; workspace_id?: string }) =>
    apiRequest<UsageSummary>(`${org(organizationId)}/llm-usage/summary${query(params)}`),
  modelHealth: (organizationId: string) =>
    apiRequest<ModelHealth>(`${org(organizationId)}/model-health`),

  invocableModels: (workspaceId: string) =>
    apiRequest<InvocableModel[]>(`${v1}/llm/models${query({ workspace_id: workspaceId })}`),
  complete: (body: ChatRequestBody, signal?: AbortSignal) =>
    apiRequest<ChatCompletion>(`${v1}/llm/chat/completions`, { method: "POST", body, signal }),
  stream: (body: ChatRequestBody, signal?: AbortSignal) =>
    apiStream(`${v1}/llm/chat/completions`, {
      method: "POST",
      body,
      signal,
      accept: "text/event-stream",
    }),
};

export const gatewayKeys = {
  providers: (organizationId: string) =>
    ["organizations", organizationId, "model-providers"] as const,
  models: (organizationId: string) => ["organizations", organizationId, "models"] as const,
  budgets: (organizationId: string) => ["organizations", organizationId, "budgets"] as const,
  usageRoot: (organizationId: string) => ["organizations", organizationId, "llm-usage"] as const,
  usage: (organizationId: string, filters: UsageFilters) =>
    ["organizations", organizationId, "llm-usage", "records", filters] as const,
  usageSummary: (organizationId: string, days: number, workspaceId?: string) =>
    ["organizations", organizationId, "llm-usage", "summary", { days, workspaceId }] as const,
  invocable: (workspaceId: string) => ["workspaces", workspaceId, "llm-models"] as const,
};
