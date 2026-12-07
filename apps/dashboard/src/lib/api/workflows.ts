/**
 * Workflows (control plane `/api/v1/workspaces/{id}/workflows`, ADR-0036), feature flags (ADR-0039), and dead
 * letters (workflow worker `/api/v1/workflow-dead-letters`, ADR-0037).
 */
import { apiRequest } from "@/lib/api/client";

export type EdgeKind = "next" | "true" | "false" | "case" | "error" | "approved" | "rejected";
export type NodeKind =
  | "start"
  | "end"
  | "task"
  | "condition"
  | "switch"
  | "parallel"
  | "join"
  | "delay"
  | "approval"
  | "subworkflow";

export interface ConfigField {
  name: string;
  label: string;
  kind: "text" | "expression" | "number" | "boolean" | "json" | "select" | "duration" | "id";
  required: boolean;
  description: string;
  options: string[];
}

export interface NodeTypeInfo {
  type: string;
  label: string;
  kind: NodeKind;
  category: string;
  description: string;
  config: ConfigField[];
  inputs: string;
  outputs: string;
  permissions: string[];
  default_timeout_seconds: number;
  max_timeout_seconds: number;
  default_retries: number;
  external_write: boolean;
}

export interface Catalog {
  nodes: NodeTypeInfo[];
  templates: { key: string; name: string; description: string }[];
}

export interface GraphNode {
  id: string;
  type: string;
  label?: string;
  config?: Record<string, unknown>;
  position?: { x: number; y: number };
  timeout_seconds?: number;
  retry?: { max_attempts?: number; backoff_seconds?: number };
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  kind?: EdgeKind;
  case?: string;
}

export interface WorkflowGraph {
  nodes: GraphNode[];
  edges: GraphEdge[];
  inputs?: { name: string; description?: string }[];
  outputs?: { name: string; description?: string }[];
}

export interface Problem {
  code: string;
  message: string;
  node: string | null;
  edge: string | null;
}

export interface WorkflowSummary {
  id: string;
  workspace_id: string;
  name: string;
  description: string;
  revision: number;
  latest_version: number;
  template: string;
  valid: boolean;
  problems: Problem[];
  required_permissions: string[];
  created_at: string;
  updated_at: string;
}

export interface Workflow extends WorkflowSummary {
  graph: WorkflowGraph;
}

export interface WorkflowVersion {
  id: string;
  number: number;
  process_key: string;
  process_definition_id: string;
  checksum: string;
  required_permissions: string[];
  published_at: string;
  graph: WorkflowGraph;
  bpmn?: string;
}

export type WorkflowRunStatus = "running" | "suspended" | "completed" | "failed" | "cancelled";

export interface Activity {
  id: string;
  type: string;
  name: string | null;
  started_at: string | null;
  ended_at: string | null;
}

export interface WorkflowRun {
  id: string;
  workflow_id: string;
  version: number;
  status: WorkflowRunStatus;
  process_instance_id: string;
  inputs: Record<string, unknown>;
  outputs: Record<string, unknown>;
  error: Record<string, unknown> | null;
  idempotency_key: string;
  started_at: string;
  ended_at: string | null;
  cancel_reason: string;
  activities?: Activity[];
  graph?: WorkflowGraph;
}

export interface ValidationResult {
  valid: boolean;
  problems: Problem[];
  required_permissions: string[];
}

export interface FeatureFlag {
  key: string;
  description: string;
  default: boolean;
  enabled: boolean;
  workspace_overrides: Record<string, boolean>;
}

export interface DeadLetter {
  id: string;
  source: string;
  topic: string;
  key: string;
  workspace_id: string | null;
  payload: Record<string, unknown>;
  reason: string;
  history: Record<string, unknown>[];
  status: "open" | "replayed" | "discarded";
  resolved_by: string | null;
  resolved_at: string | null;
  created_at: string;
}

const ws = (workspaceId: string) => `/api/v1/workspaces/${workspaceId}`;

export const workflowKeys = {
  catalog: (workspaceId: string) => ["workspaces", workspaceId, "workflow-catalog"] as const,
  list: (workspaceId: string) => ["workspaces", workspaceId, "workflows"] as const,
  detail: (workflowId: string) => ["workflows", workflowId] as const,
  versions: (workflowId: string) => ["workflows", workflowId, "versions"] as const,
  runs: (workflowId: string) => ["workflows", workflowId, "runs"] as const,
  run: (runId: string) => ["workflow-runs", runId] as const,
  flags: (organizationId: string) => ["organizations", organizationId, "feature-flags"] as const,
  deadLetters: (workspaceId: string) => ["workspaces", workspaceId, "dead-letters"] as const,
};

export const workflowsApi = {
  catalog: (workspaceId: string) => apiRequest<Catalog>(`${ws(workspaceId)}/workflows/catalog`),
  list: (workspaceId: string) => apiRequest<WorkflowSummary[]>(`${ws(workspaceId)}/workflows`),
  create: (
    workspaceId: string,
    body: { name: string; description?: string; template?: string; graph?: WorkflowGraph },
  ) => apiRequest<Workflow>(`${ws(workspaceId)}/workflows`, { method: "POST", body }),
  get: (workspaceId: string, workflowId: string) =>
    apiRequest<Workflow>(`${ws(workspaceId)}/workflows/${workflowId}`),
  update: (
    workspaceId: string,
    workflowId: string,
    body: { revision: number; name?: string; description?: string; graph?: WorkflowGraph },
  ) =>
    apiRequest<Workflow>(`${ws(workspaceId)}/workflows/${workflowId}`, { method: "PATCH", body }),
  remove: (workspaceId: string, workflowId: string) =>
    apiRequest<void>(`${ws(workspaceId)}/workflows/${workflowId}`, { method: "DELETE" }),
  validate: (workspaceId: string, graph: WorkflowGraph) =>
    apiRequest<ValidationResult>(`${ws(workspaceId)}/workflows/validate`, {
      method: "POST",
      body: { graph },
    }),
  publish: (workspaceId: string, workflowId: string, revision: number) =>
    apiRequest<WorkflowVersion>(`${ws(workspaceId)}/workflows/${workflowId}/publish`, {
      method: "POST",
      body: { revision },
    }),
  versions: (workspaceId: string, workflowId: string) =>
    apiRequest<WorkflowVersion[]>(`${ws(workspaceId)}/workflows/${workflowId}/versions`),
  runs: (workspaceId: string, workflowId: string) =>
    apiRequest<WorkflowRun[]>(`${ws(workspaceId)}/workflows/${workflowId}/runs`),
  start: (
    workspaceId: string,
    workflowId: string,
    body: { version?: number; inputs: Record<string, unknown>; idempotency_key: string },
  ) =>
    apiRequest<WorkflowRun>(`${ws(workspaceId)}/workflows/${workflowId}/runs`, {
      method: "POST",
      body,
    }),
  run: (workspaceId: string, runId: string) =>
    apiRequest<WorkflowRun>(`${ws(workspaceId)}/workflow-runs/${runId}`),
  act: (workspaceId: string, runId: string, action: "cancel" | "pause" | "resume", reason = "") =>
    apiRequest<WorkflowRun>(`${ws(workspaceId)}/workflow-runs/${runId}/${action}`, {
      method: "POST",
      body: action === "cancel" ? { reason } : {},
    }),
  flags: (organizationId: string) =>
    apiRequest<FeatureFlag[]>(`/api/v1/organizations/${organizationId}/feature-flags`),
  setFlag: (
    organizationId: string,
    body: { key: string; enabled: boolean; workspace_id?: string },
  ) =>
    apiRequest<{ key: string; enabled: boolean }>(
      `/api/v1/organizations/${organizationId}/feature-flags`,
      { method: "PUT", body },
    ),
  deadLetters: (workspaceId: string, status?: DeadLetter["status"]) =>
    apiRequest<DeadLetter[]>(
      `/api/v1/workflow-dead-letters?workspace_id=${workspaceId}${status ? `&status=${status}` : ""}`,
    ),
  replay: (id: string) =>
    apiRequest<{ outcome: "replayed" | "already_processed" | "failed"; dead_letter: DeadLetter }>(
      `/api/v1/workflow-dead-letters/${id}/replay`,
      { method: "POST" },
    ),
  discard: (id: string) =>
    apiRequest<DeadLetter>(`/api/v1/workflow-dead-letters/${id}/discard`, { method: "POST" }),
};

/** Whether a flag is on for a workspace: the workspace override wins over the organization value. */
export function flagEnabled(
  flags: FeatureFlag[] | undefined,
  key: string,
  workspaceId: string | undefined,
): boolean {
  const flag = flags?.find((item) => item.key === key);
  if (!flag) return true;
  if (workspaceId && workspaceId in flag.workspace_overrides)
    return flag.workspace_overrides[workspaceId] ?? flag.enabled;
  return flag.enabled;
}
