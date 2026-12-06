/** Agent configuration form values, their validation (mirrors AGT-001), and conversion. */

import { TOOLS } from "@/features/agents/labels";
import type { AgentConfig, ToolName } from "@/lib/api/agents";
import type { ReasoningEffort } from "@/lib/api/gateway";

export const MODEL_ALIAS_PATTERN = /^[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?$/;
export const DEFAULT_EFFORT = "default";

/** Form values as typed (strings), converted and checked by `validateConfigForm`. */
export interface ConfigFormState {
  systemPrompt: string;
  model: string;
  temperature: string;
  maxOutputTokens: string;
  reasoningEffort: ReasoningEffort | typeof DEFAULT_EFFORT;
  maxIterations: string;
  timeoutSeconds: string;
  tools: ToolName[];
  /** Qualified MCP tool names (`<server key>/<tool name>`). */
  mcpTools: string[];
  subAgents: string[];
  skills: string[];
  knowledgeBaseIds: string[];
  recallAtStart: boolean;
  maxRecalled: string;
  tokenBudget: string;
  costBudget: string;
  outputSchema: string;
}

export function configToForm(config?: AgentConfig | null): ConfigFormState {
  return {
    systemPrompt: config?.system_prompt ?? "",
    model: config?.model ?? "",
    temperature: String(config?.temperature ?? 0.2),
    maxOutputTokens: String(config?.max_output_tokens ?? 1024),
    reasoningEffort: config?.reasoning_effort ?? DEFAULT_EFFORT,
    maxIterations: String(config?.max_iterations ?? 8),
    timeoutSeconds: String(config?.timeout_seconds ?? 300),
    tools: [...(config?.tools ?? [])],
    mcpTools: [...(config?.mcp_tools ?? [])],
    subAgents: [...(config?.sub_agents ?? [])],
    skills: [...(config?.skills ?? [])],
    knowledgeBaseIds: [...(config?.knowledge_base_ids ?? [])],
    recallAtStart: config?.memory?.recall_at_start ?? false,
    maxRecalled: String(config?.memory?.max_recalled ?? 5),
    tokenBudget: config?.token_budget ? String(config.token_budget) : "",
    costBudget: config?.cost_budget_usd ? String(config.cost_budget_usd) : "",
    outputSchema: config?.output_schema ? JSON.stringify(config.output_schema, null, 2) : "",
  };
}

function numberIn(
  value: string,
  { min, max, integer }: { min: number; max: number; integer: boolean },
): number | null {
  if (value.trim() === "") return null;
  const parsed = Number(value);
  if (!Number.isFinite(parsed) || (integer && !Number.isInteger(parsed))) return null;
  return parsed >= min && parsed <= max ? parsed : null;
}

/**
 * Check the form like the engine does (AGT-001) and build the configuration. Errors are keyed by the
 * API's field paths (`config.<field>`), so server-side field errors land on the same inputs.
 * Settings the form does not edit (for example `retry`) are kept from `base`.
 */
export function validateConfigForm(
  form: ConfigFormState,
  base?: AgentConfig | null,
): { config: AgentConfig | null; errors: Record<string, string[]> } {
  const errors: Record<string, string[]> = {};
  const fail = (field: string, message: string) => (errors[`config.${field}`] = [message]);

  if (!form.systemPrompt.trim()) fail("system_prompt", "Describe what the agent does.");
  else if (form.systemPrompt.length > 20_000)
    fail("system_prompt", "Use at most 20,000 characters.");
  const model = form.model.trim();
  if (model && !MODEL_ALIAS_PATTERN.test(model))
    fail("model", "Use a model alias: lowercase letters, digits, '.', '_' or '-'.");
  const temperature = numberIn(form.temperature, { min: 0, max: 2, integer: false });
  if (temperature === null) fail("temperature", "Use a number from 0 to 2.");
  const maxOutputTokens = numberIn(form.maxOutputTokens, { min: 64, max: 8192, integer: true });
  if (maxOutputTokens === null) fail("max_output_tokens", "Use a whole number from 64 to 8192.");
  const maxIterations = numberIn(form.maxIterations, { min: 1, max: 50, integer: true });
  if (maxIterations === null) fail("max_iterations", "Use a whole number from 1 to 50.");
  const timeoutSeconds = numberIn(form.timeoutSeconds, { min: 10, max: 3600, integer: true });
  if (timeoutSeconds === null) fail("timeout_seconds", "Use a whole number from 10 to 3600.");
  const maxRecalled = numberIn(form.maxRecalled, { min: 1, max: 20, integer: true });
  if (form.recallAtStart && maxRecalled === null)
    fail("memory", "Recall between 1 and 20 memories.");

  if (form.mcpTools.length > 20) fail("mcp_tools", "Select at most 20 MCP tools.");

  const delegates = form.tools.includes("delegate_to_agent");
  if (delegates && form.subAgents.length === 0)
    fail("sub_agents", "Delegation needs at least one sub-agent.");

  let tokenBudget: number | null = null;
  if (form.tokenBudget.trim()) {
    tokenBudget = numberIn(form.tokenBudget, { min: 1000, max: 10_000_000, integer: true });
    if (tokenBudget === null) fail("token_budget", "Use a whole number from 1,000 to 10,000,000.");
  }
  let costBudget: string | null = null;
  if (form.costBudget.trim()) {
    const parsed = Number(form.costBudget);
    if (!Number.isFinite(parsed) || parsed <= 0) fail("cost_budget_usd", "Use an amount above 0.");
    else costBudget = form.costBudget.trim();
  }
  let outputSchema: Record<string, unknown> | null = null;
  if (form.outputSchema.trim()) {
    try {
      const parsed: unknown = JSON.parse(form.outputSchema);
      if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed))
        fail("output_schema", "The output schema must be a JSON object.");
      else outputSchema = parsed as Record<string, unknown>;
    } catch {
      fail("output_schema", "The output schema is not valid JSON.");
    }
  }
  if (Object.keys(errors).length > 0) return { config: null, errors };

  return {
    errors,
    config: {
      ...base,
      system_prompt: form.systemPrompt.trim(),
      model: model || null,
      temperature: temperature ?? 0.2,
      max_output_tokens: maxOutputTokens ?? 1024,
      reasoning_effort: form.reasoningEffort === DEFAULT_EFFORT ? null : form.reasoningEffort,
      max_iterations: maxIterations ?? 8,
      timeout_seconds: timeoutSeconds ?? 300,
      tools: TOOLS.map((tool) => tool.value).filter((tool) => form.tools.includes(tool)),
      mcp_tools: form.mcpTools,
      sub_agents: delegates ? form.subAgents : [],
      skills: form.skills,
      knowledge_base_ids: form.knowledgeBaseIds,
      memory: { recall_at_start: form.recallAtStart, max_recalled: maxRecalled ?? 5 },
      output_schema: outputSchema,
      token_budget: tokenBudget,
      cost_budget_usd: costBudget,
    },
  };
}
