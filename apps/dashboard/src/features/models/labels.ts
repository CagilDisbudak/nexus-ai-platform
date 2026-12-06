/** Labels, defaults, and formatters for LLM gateway resources. */

import type {
  CostBasis,
  Money,
  ProviderKind,
  ReasoningEffort,
  RoutingStrategy,
} from "@/lib/api/gateway";
import type { DataClassification } from "@/lib/api/types";

export interface KindOption {
  value: ProviderKind;
  label: string;
  description: string;
  defaultBaseUrl: string | null;
  requiresBaseUrl: boolean;
  acceptsApiKey: boolean;
  local: boolean;
}

/** Mirrors KIND_DEFAULTS in services/llm-gateway (the server applies the same defaults). */
export const KIND_OPTIONS: KindOption[] = [
  {
    value: "deterministic",
    label: "Deterministic (simulated)",
    description: "Labeled test provider with fault injection. Never performs AI inference.",
    defaultBaseUrl: null,
    requiresBaseUrl: false,
    acceptsApiKey: false,
    local: true,
  },
  {
    value: "lm_studio",
    label: "LM Studio",
    description: "Local models served by LM Studio's OpenAI-compatible server.",
    defaultBaseUrl: "http://host.docker.internal:1234/v1",
    requiresBaseUrl: true,
    acceptsApiKey: false,
    local: true,
  },
  {
    value: "ollama",
    label: "Ollama",
    description: "Local models served by Ollama.",
    defaultBaseUrl: "http://host.docker.internal:11434",
    requiresBaseUrl: true,
    acceptsApiKey: false,
    local: true,
  },
  {
    value: "openai_compatible",
    label: "OpenAI-compatible endpoint",
    description: "vLLM, TGI, or any server that implements the OpenAI chat completions API.",
    defaultBaseUrl: null,
    requiresBaseUrl: true,
    acceptsApiKey: true,
    local: false,
  },
  {
    value: "openai",
    label: "OpenAI",
    description: "OpenAI cloud models (requires an API key).",
    defaultBaseUrl: null,
    requiresBaseUrl: false,
    acceptsApiKey: true,
    local: false,
  },
  {
    value: "anthropic",
    label: "Anthropic",
    description: "Anthropic cloud models (requires an API key).",
    defaultBaseUrl: null,
    requiresBaseUrl: false,
    acceptsApiKey: true,
    local: false,
  },
  {
    value: "gemini",
    label: "Google Gemini",
    description: "Gemini cloud models (requires an API key).",
    defaultBaseUrl: null,
    requiresBaseUrl: false,
    acceptsApiKey: true,
    local: false,
  },
  {
    value: "bedrock",
    label: "Amazon Bedrock",
    description: "Bedrock models through the AWS credential chain of the gateway.",
    defaultBaseUrl: null,
    requiresBaseUrl: false,
    acceptsApiKey: false,
    local: false,
  },
];

export function kindOption(kind: ProviderKind): KindOption {
  return KIND_OPTIONS.find((option) => option.value === kind) ?? (KIND_OPTIONS[0] as KindOption);
}

export const CLASSIFICATION_ORDER: DataClassification[] = [
  "public",
  "internal",
  "confidential",
  "restricted",
];

export const COST_BASIS_LABELS: Record<CostBasis, string> = {
  provider_price: "Provider price",
  operational_estimate: "Operational estimate",
  none: "Not priced",
};

export const COST_BASIS_HINTS: Record<CostBasis, string> = {
  provider_price: "What the provider bills for these tokens.",
  operational_estimate:
    "Your own estimate of running this model (hardware, energy). Never shown as a provider charge.",
  none: "Requests are free or not tracked in currency.",
};

export const REASONING_LABELS: Record<ReasoningEffort, string> = {
  none: "Off",
  low: "Low",
  medium: "Medium",
  high: "High",
};

export const STRATEGY_LABELS: Record<RoutingStrategy, string> = {
  priority: "Priority order",
  lowest_latency: "Lowest latency",
  lowest_cost: "Lowest estimated cost",
  highest_quality: "Highest quality",
};

/** Outcomes of routing attempts (gateway `route[].outcome`). */
export const OUTCOME_LABELS: Record<string, string> = {
  success: "Succeeded",
  pending: "Not attempted",
  timeout: "Timed out",
  rate_limited: "Rate limited by provider",
  rate_limited_locally: "Skipped: RPM limit",
  unavailable: "Provider unavailable",
  connection: "Connection failed",
  auth: "Authentication failed",
  not_found: "Model not found",
  bad_request: "Rejected request",
  context_length: "Context too long",
  content_policy: "Blocked by content policy",
  policy_blocked: "Blocked by outbound policy",
  circuit_open: "Skipped: circuit open",
  unknown: "Unknown error",
};

/** Why a model was not a routing candidate (gateway `exclusions[].reason`). */
export const EXCLUSION_LABELS: Record<string, string> = {
  model_disabled: "model is disabled",
  provider_disabled: "provider is disabled",
  data_classification: "provider is not authorized for this workspace's data classification",
  not_local: "not a local model (local only was requested)",
  not_approved: "not approved for this organization",
  streaming_unsupported: "does not support streaming",
  tool_calling_unsupported: "does not support tool calling",
  structured_output_unsupported: "does not support structured output",
  context_window: "context window is too small for this request",
};

const usd = new Intl.NumberFormat("en", { style: "currency", currency: "USD" });
const smallUsd = new Intl.NumberFormat("en", {
  style: "currency",
  currency: "USD",
  maximumSignificantDigits: 3,
});

/** Format a decimal-string amount; sub-cent amounts keep three significant digits. */
export function formatUsd(value: Money | number | null | undefined): string {
  const amount = typeof value === "number" ? value : Number(value ?? 0);
  if (!Number.isFinite(amount) || amount === 0) return usd.format(0);
  return Math.abs(amount) < 0.01 ? smallUsd.format(amount) : usd.format(amount);
}

/** Price per million tokens, e.g. "$1.50 / $3.00 per 1M". */
export function formatPricing(input: Money, output: Money): string {
  if (Number(input) === 0 && Number(output) === 0) return "Free";
  return `${formatUsd(input)} / ${formatUsd(output)} per 1M`;
}

const compact = new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 });

export function formatTokens(value: number): string {
  return value < 10_000 ? value.toLocaleString("en") : compact.format(value);
}

export function formatMs(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return value >= 1000 ? `${(value / 1000).toFixed(2)} s` : `${Math.round(value)} ms`;
}

export const ALIAS_PATTERN = /^[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?$/;

/** Decimal strings accepted by the gateway for money (≤ 10 integer digits, ≤ 8 decimals). */
export const DECIMAL_PATTERN = /^\d{1,10}(?:\.\d{1,8})?$/;

/** "1.500000" → "1.5", "0.00000000" → "0"; leaves integers untouched. */
export function trimDecimal(value: string): string {
  return value.includes(".") ? value.replace(/\.?0+$/, "") || "0" : value;
}

/** Suggest an alias from a provider model name, e.g. "qwen/qwen3-8b" → "qwen3-8b". */
export function suggestAlias(providerModel: string): string {
  const base = providerModel.split("/").at(-1) ?? providerModel;
  return base
    .toLowerCase()
    .replace(/[^a-z0-9._-]+/g, "-")
    .replace(/^[^a-z0-9]+|[^a-z0-9]+$/g, "")
    .slice(0, 64);
}
