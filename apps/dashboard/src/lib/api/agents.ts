/** Types and calls for the agent engine (contract: docs/api/openapi/agent-engine.json). */

import { apiRequest, apiStream } from "@/lib/api/client";
import type { DataClassification, ISODateTime, UUID } from "@/lib/api/types";
import type { ReasoningEffort } from "@/lib/api/gateway";

export type ToolName =
  | "knowledge_search"
  | "delegate_to_agent"
  | "recall_memory"
  | "propose_memory"
  | "create_report"
  // Code intelligence (knowledge engine) and sandbox tools of the Agentic SDLC (ADR-0032).
  | "repo_summary"
  | "repo_tree"
  | "read_file"
  | "search_code"
  | "code_impact"
  | "sandbox_read_file"
  | "sandbox_write_file"
  | "sandbox_apply_patch"
  | "sandbox_run_tests"
  | "sandbox_security_scan"
  | "sandbox_diff"
  | "sandbox_commit"
  | "request_approval";

/** Default agent sets: the Research and Supervisor agents, or the Agentic SDLC agents. */
export type AgentSet = "core" | "sdlc";

/** Execution context, inherited by every sub-agent of the tree. */
export interface ExecutionContext {
  /** Knowledge engine repository that code and sandbox tools work on. */
  repository_id?: UUID | null;
}

export type ExecutionStatus =
  | "CREATED"
  | "QUEUED"
  | "RUNNING"
  | "WAITING_FOR_TOOL"
  | "WAITING_FOR_APPROVAL"
  | "PAUSED"
  | "RETRYING"
  | "COMPLETED"
  | "FAILED"
  | "CANCELLED"
  | "TIMED_OUT";

export type ExecutionCommand = "cancel" | "pause" | "resume" | "retry";
export type MemoryKind = "preference" | "insight" | "summary" | "knowledge";
export type MemoryScope = "workspace" | "user";
export type MemoryStatus = "pending" | "approved" | "rejected";

/** The validated agent configuration (AGT-001); every version stores one, immutably. */
export interface AgentConfig {
  system_prompt: string;
  model?: string | null;
  temperature?: number;
  max_output_tokens?: number;
  reasoning_effort?: ReasoningEffort | null;
  max_iterations?: number;
  timeout_seconds?: number;
  tools?: ToolName[];
  /** MCP tools as `<server key>/<tool name>`; they must be enabled in the MCP hub. */
  mcp_tools?: string[];
  sub_agents?: string[];
  /** Skill version IDs. */
  skills?: UUID[];
  knowledge_base_ids?: UUID[];
  memory?: { recall_at_start?: boolean; max_recalled?: number };
  output_schema?: Record<string, unknown> | null;
  token_budget?: number | null;
  /** Decimal as a string or number. */
  cost_budget_usd?: string | number | null;
  retry?: { max_model_retries?: number };
}

export interface AgentVersion {
  id: UUID;
  agent_id: UUID;
  version: number;
  config: AgentConfig;
  notes: string;
  created_by: UUID;
  created_at: ISODateTime;
}

export interface EffectiveTools {
  tools: ToolName[];
  /** Tools a skill asks for that the agent does not have: reported, never granted. */
  requested_by_skills_but_not_granted: string[];
}

export interface Agent {
  id: UUID;
  organization_id: UUID;
  workspace_id: UUID;
  key: string;
  name: string;
  description: string;
  current_version: AgentVersion | null;
  effective_tools: EffectiveTools | null;
  created_at: ISODateTime;
  updated_at: ISODateTime;
}

export interface AgentCreate {
  workspace_id: UUID;
  key: string;
  name: string;
  description?: string;
  config: AgentConfig;
  notes?: string;
}

export interface SkillFile {
  path: string;
  content: string;
}

export interface SkillVersion {
  id: UUID;
  skill_id: UUID;
  version: string;
  description: string;
  allowed_tools: string[];
  security_classification: DataClassification;
  input_schema: Record<string, unknown> | null;
  output_schema: Record<string, unknown> | null;
  instructions: string;
  /** The SKILL.md exactly as submitted. */
  skill_md: string;
  /** Paths of the package's additional files (stored for review; scripts are never executed). */
  files: string[];
  warnings: string[];
  content_hash: string;
  created_at: ISODateTime;
}

/** A version with the contents of its additional files, keyed by path. */
export interface SkillVersionDetail extends SkillVersion {
  file_contents: Record<string, string>;
}

/** The skill versions an execution ran with, frozen when it was submitted. */
export interface SkillSnapshot {
  id: UUID;
  name: string;
  version: string;
  allowed_tools: string[];
  content_hash?: string | null;
}

export interface Skill {
  id: UUID;
  workspace_id: UUID;
  name: string;
  description: string;
  latest_version: SkillVersion | null;
  created_at: ISODateTime;
  updated_at: ISODateTime;
}

export interface SkillValidation {
  valid: boolean;
  errors: string[];
  warnings: string[];
  metadata: Record<string, unknown> | null;
}

export interface CatalogSkill {
  name: string;
  version: string;
  description: string;
  allowed_tools: string[];
  security_classification: DataClassification;
  installed_version: string | null;
}

export interface ExecutionSummary {
  id: UUID;
  agent_id: UUID;
  agent_key: string;
  agent_version: number;
  parent_execution_id: UUID | null;
  root_execution_id: UUID;
  depth: number;
  status: ExecutionStatus;
  task: string;
  output: string | null;
  error_code: string | null;
  error_message: string | null;
  iterations: number;
  attempts: number;
  tokens_used: number;
  cost_usd: string;
  token_budget: number | null;
  cost_budget_usd: string | null;
  deadline_at: ISODateTime;
  requested_by: UUID;
  created_at: ISODateTime;
  started_at: ISODateTime | null;
  completed_at: ISODateTime | null;
  context?: ExecutionContext;
}

export interface ToolInvocation {
  id: UUID;
  execution_id: UUID;
  call_key: string;
  tool: string;
  arguments: Record<string, unknown>;
  side_effect: boolean;
  /** started, completed, failed, denied, or waiting_approval. */
  status: string;
  result: Record<string, unknown> | null;
  error: string | null;
  /** The approval request this call waits for or was approved by. */
  approval_id?: UUID | null;
  started_at: ISODateTime;
  completed_at: ISODateTime | null;
}

export interface Artifact {
  id: UUID;
  execution_id: UUID;
  kind: string;
  title: string;
  content: string;
  created_at: ISODateTime;
}

export interface ExecutionDetail extends ExecutionSummary {
  children: ExecutionSummary[];
  tool_invocations: ToolInvocation[];
  artifacts: Artifact[];
  skills: SkillSnapshot[];
  granted_permissions: string[];
}

export interface ReportAgent {
  execution_id: UUID;
  agent_key: string;
  depth: number;
  status: ExecutionStatus;
  iterations: number;
  tokens_used: number;
  cost_usd: string;
  duration_seconds: number | null;
}

export interface ToolCallStats {
  tool: string;
  total: number;
  completed: number;
  failed: number;
  denied: number;
  waiting_approval: number;
}

export interface ReportApproval {
  approval_id: UUID;
  tool: string;
  /** The tool call's status: waiting_approval, completed, denied, or failed. */
  status: string;
}

/** Facts about an execution tree, computed from records (not written by a model). */
export interface ExecutionReport {
  execution: ExecutionSummary;
  duration_seconds: number | null;
  model_calls: number;
  tokens_used: number;
  cost_usd: string;
  agents: ReportAgent[];
  tool_calls: ToolCallStats[];
  approvals: ReportApproval[];
  /** Results of the latest test run in the sandbox. */
  tests: Record<string, unknown> | null;
  /** Results of the latest security scan in the sandbox. */
  security: Record<string, unknown> | null;
  diff_stat: string | null;
  pull_requests: Record<string, unknown>[];
  artifacts: Artifact[];
  /** Audit events the agent engine recorded for the tree, by action. */
  audit_actions: Record<string, number>;
}

export interface ExecutionPage {
  count: number;
  results: ExecutionSummary[];
}

export interface ExecutionEvent {
  id: number;
  execution_id: UUID;
  type: string;
  payload: Record<string, unknown>;
  created_at: ISODateTime;
}

export interface ExecutionFilters {
  status?: ExecutionStatus;
  agent_id?: UUID;
  include_children?: boolean;
  limit?: number;
  offset?: number;
}

export interface Memory {
  id: UUID;
  workspace_id: UUID;
  scope: MemoryScope;
  user_id: UUID | null;
  kind: MemoryKind;
  content: string;
  status: MemoryStatus;
  source: string;
  source_execution_id: UUID | null;
  expires_at: ISODateTime | null;
  created_by: UUID;
  reviewed_by: UUID | null;
  reviewed_at: ISODateTime | null;
  created_at: ISODateTime;
}

export interface MemoryPage {
  count: number;
  results: Memory[];
}

export interface MemoryCreate {
  workspace_id: UUID;
  content: string;
  kind: MemoryKind;
  scope?: MemoryScope;
  expires_at?: ISODateTime | null;
}

export interface MemoryFilters {
  status?: MemoryStatus;
  kind?: MemoryKind;
  q?: string;
  include_expired?: boolean;
  limit?: number;
  offset?: number;
}

export interface MemoryExport {
  workspace_id: UUID;
  exported_at: ISODateTime;
  memories: Memory[];
}

const base = "/api/v1/agents";

function query(params: Record<string, string | number | boolean | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

export const agentsApi = {
  agents: (workspaceId: string) =>
    apiRequest<Agent[]>(`${base}${query({ workspace_id: workspaceId })}`),
  agent: (agentId: string) => apiRequest<Agent>(`${base}/${agentId}`),
  createAgent: (body: AgentCreate) => apiRequest<Agent>(base, { method: "POST", body }),
  updateAgent: (agentId: string, body: { name?: string; description?: string }) =>
    apiRequest<Agent>(`${base}/${agentId}`, { method: "PATCH", body }),
  archiveAgent: (agentId: string) => apiRequest<void>(`${base}/${agentId}`, { method: "DELETE" }),
  installDefaults: (workspaceId: string, set: AgentSet = "core") =>
    apiRequest<Agent[]>(
      `${base}/defaults${query({ workspace_id: workspaceId, set: set === "core" ? undefined : set })}`,
      { method: "POST" },
    ),
  versions: (agentId: string) => apiRequest<AgentVersion[]>(`${base}/${agentId}/versions`),
  createVersion: (agentId: string, body: { config: AgentConfig; notes?: string }) =>
    apiRequest<AgentVersion>(`${base}/${agentId}/versions`, { method: "POST", body }),

  skills: (workspaceId: string) =>
    apiRequest<Skill[]>(`${base}/skills${query({ workspace_id: workspaceId })}`),
  skill: (skillId: string) => apiRequest<Skill>(`${base}/skills/${skillId}`),
  createSkill: (body: { workspace_id: UUID; skill_md: string; files?: SkillFile[] }) =>
    apiRequest<Skill>(`${base}/skills`, { method: "POST", body }),
  validateSkill: (body: { skill_md: string; files?: SkillFile[] }) =>
    apiRequest<SkillValidation>(`${base}/skills/validate`, { method: "POST", body }),
  skillVersions: (skillId: string) =>
    apiRequest<SkillVersion[]>(`${base}/skills/${skillId}/versions`),
  skillVersion: (skillId: string, versionId: string) =>
    apiRequest<SkillVersionDetail>(`${base}/skills/${skillId}/versions/${versionId}`),
  createSkillVersion: (skillId: string, body: { skill_md: string; files?: SkillFile[] }) =>
    apiRequest<SkillVersion>(`${base}/skills/${skillId}/versions`, { method: "POST", body }),
  catalog: (workspaceId: string) =>
    apiRequest<CatalogSkill[]>(`${base}/skills/catalog${query({ workspace_id: workspaceId })}`),
  installCatalogSkill: (workspaceId: string, name: string) =>
    apiRequest<Skill>(
      `${base}/skills/catalog/${encodeURIComponent(name)}/install${query({ workspace_id: workspaceId })}`,
      { method: "POST" },
    ),

  executions: (workspaceId: string, filters: ExecutionFilters = {}) =>
    apiRequest<ExecutionPage>(
      `${base}/executions${query({ workspace_id: workspaceId, ...filters })}`,
    ),
  execution: (executionId: string) =>
    apiRequest<ExecutionDetail>(`${base}/executions/${executionId}`),
  /** `idempotencyKey` makes a retried submission return the original execution. */
  submit: (
    body: {
      workspace_id: UUID;
      agent: string;
      task: string;
      version?: number;
      context?: ExecutionContext;
    },
    idempotencyKey: string,
  ) =>
    apiRequest<ExecutionSummary>(`${base}/executions`, {
      method: "POST",
      body,
      headers: { "Idempotency-Key": idempotencyKey },
    }),
  /** Duration, usage, tool calls, approvals, test and scan results, and audit actions of the tree. */
  report: (executionId: string) =>
    apiRequest<ExecutionReport>(`${base}/executions/${executionId}/report`),
  events: (executionId: string, after = 0) =>
    apiRequest<ExecutionEvent[]>(`${base}/executions/${executionId}/events${query({ after })}`),
  /** The live timeline (SSE) of the execution tree, resuming after `lastEventId`. */
  stream: (executionId: string, lastEventId: string | undefined, signal: AbortSignal) =>
    apiStream(`${base}/executions/${executionId}/stream`, {
      accept: "text/event-stream",
      signal,
      ...(lastEventId ? { headers: { "Last-Event-ID": lastEventId } } : {}),
    }),
  control: (executionId: string, command: ExecutionCommand) =>
    apiRequest<ExecutionSummary>(`${base}/executions/${executionId}/${command}`, {
      method: "POST",
    }),

  memories: (workspaceId: string, filters: MemoryFilters = {}) =>
    apiRequest<MemoryPage>(`${base}/memory${query({ workspace_id: workspaceId, ...filters })}`),
  createMemory: (body: MemoryCreate) =>
    apiRequest<Memory>(`${base}/memory`, { method: "POST", body }),
  reviewMemory: (memoryId: string, decision: "approve" | "reject") =>
    apiRequest<Memory>(`${base}/memory/${memoryId}/review`, {
      method: "POST",
      body: { decision },
    }),
  deleteMemory: (memoryId: string) =>
    apiRequest<void>(`${base}/memory/${memoryId}`, { method: "DELETE" }),
  exportMemory: (workspaceId: string) =>
    apiRequest<MemoryExport>(`${base}/memory/export${query({ workspace_id: workspaceId })}`),
};

export const agentKeys = {
  agents: (workspaceId: string) => ["workspaces", workspaceId, "agents"] as const,
  agent: (agentId: string) => ["agents", agentId] as const,
  versions: (agentId: string) => ["agents", agentId, "versions"] as const,
  skills: (workspaceId: string) => ["workspaces", workspaceId, "skills"] as const,
  skill: (skillId: string) => ["skills", skillId] as const,
  skillVersions: (skillId: string) => ["skills", skillId, "versions"] as const,
  skillVersion: (skillId: string, versionId: string) =>
    ["skills", skillId, "versions", versionId] as const,
  catalog: (workspaceId: string) => ["workspaces", workspaceId, "skill-catalog"] as const,
  executionsRoot: (workspaceId: string) => ["workspaces", workspaceId, "executions"] as const,
  executions: (workspaceId: string, filters: ExecutionFilters) =>
    ["workspaces", workspaceId, "executions", filters] as const,
  execution: (executionId: string) => ["executions", executionId] as const,
  report: (executionId: string) => ["executions", executionId, "report"] as const,
  memoriesRoot: (workspaceId: string) => ["workspaces", workspaceId, "memory"] as const,
  memories: (workspaceId: string, filters: MemoryFilters) =>
    ["workspaces", workspaceId, "memory", filters] as const,
};
