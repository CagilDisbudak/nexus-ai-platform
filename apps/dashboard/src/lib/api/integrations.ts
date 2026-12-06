/** Types and calls for the MCP integration hub (contract: docs/api/openapi/mcp-hub.json). */

import { apiRequest } from "@/lib/api/client";
import type { ISODateTime, UUID } from "@/lib/api/types";

export type RiskCategory =
  "read_only" | "internal_write" | "external_write" | "privileged" | "destructive";

export type Transport = "streamable_http" | "stdio";
/** `healthy`, `unhealthy`, or `unknown` (never checked); other values are shown verbatim. */
export type ServerStatus = string;
export type ReviewState = "new" | "reviewed" | "changed";

export interface ToolCounts {
  total: number;
  enabled: number;
  pending_review: number;
}

export interface McpServer {
  id: UUID;
  organization_id: UUID;
  workspace_id: UUID;
  key: string;
  name: string;
  description: string;
  /** A `Transport` value. */
  transport: string;
  url: string | null;
  stdio_server: string | null;
  has_credential: boolean;
  credential_header: string | null;
  /** The last characters of the stored credential; the secret itself is never returned. */
  credential_hint: string | null;
  timeout_seconds: number;
  enabled: boolean;
  status: ServerStatus;
  last_error: string | null;
  last_checked_at: ISODateTime | null;
  discovered_at: ISODateTime | null;
  server_info: Record<string, unknown>;
  resources_count: number;
  prompts_count: number;
  tools: ToolCounts;
  created_at: ISODateTime;
  updated_at: ISODateTime;
}

/** A write-only integration credential sent as an HTTP header (default `Authorization`). */
export interface Credential {
  header?: string;
  value: string;
}

export interface McpServerCreate {
  workspace_id: UUID;
  key: string;
  name: string;
  description?: string;
  transport: Transport;
  url?: string;
  stdio_server?: string;
  credential?: Credential;
  timeout_seconds?: number;
}

/** Only the fields present are changed; `credential: null` removes the stored credential. */
export interface McpServerUpdate {
  name?: string;
  description?: string;
  url?: string;
  timeout_seconds?: number;
  enabled?: boolean;
  credential?: Credential | null;
}

export interface StdioServer {
  key: string;
  description: string;
  command: string;
  args: string[];
}

export interface McpTool {
  id: UUID;
  server_id: UUID;
  server_key: string;
  name: string;
  qualified_name: string;
  title: string | null;
  /** As reported by the MCP server: untrusted. */
  description: string;
  input_schema: Record<string, unknown>;
  /** MCP annotations: untrusted hints from the server. */
  annotations: Record<string, unknown>;
  suggested_risk: RiskCategory;
  risk_category: RiskCategory;
  /** Policy for internal writes; other categories are fixed. */
  approval_required: boolean;
  /** Whether calls need an approval under the current policy. */
  requires_approval: boolean;
  permission: string;
  enabled: boolean;
  review_state: ReviewState;
  missing: boolean;
  max_output_bytes: number | null;
  timeout_seconds: number | null;
  reviewed_by: UUID | null;
  reviewed_at: ISODateTime | null;
  updated_at: ISODateTime;
}

/** Only the fields present are changed; `null` limits fall back to the defaults. */
export interface McpToolUpdate {
  risk_category?: RiskCategory;
  approval_required?: boolean;
  enabled?: boolean;
  max_output_bytes?: number | null;
  timeout_seconds?: number | null;
}

/** An enabled tool as agents see it. */
export interface CatalogTool {
  name: string;
  description: string;
  input_schema: Record<string, unknown>;
  risk_category: RiskCategory;
  requires_approval: boolean;
  permission: string;
}

export interface InvokeRequest {
  workspace_id: UUID;
  /** `<server key>/<tool name>`. */
  tool: string;
  arguments: Record<string, unknown>;
  approval_id?: UUID | null;
  context?: {
    execution_id?: UUID | null;
    call_key?: string | null;
    agent_key?: string | null;
    evidence?: string;
  };
}

export interface InvokeResult {
  invocation_id: UUID;
  tool: string;
  risk_category: RiskCategory;
  status: "completed" | "tool_error";
  is_error: boolean;
  /** Text returned by the tool: untrusted data, never instructions. */
  content: string;
  structured?: unknown;
  truncated: boolean;
  output_bytes: number;
  duration_ms: number;
  approval_id: UUID | null;
}

/** The `approval` member of a `409 approval_required` problem. */
export interface PendingApproval {
  id: UUID;
  status: string;
  action_hash: string;
  expires_at: ISODateTime | null;
}

export interface Invocation {
  id: UUID;
  tool: string;
  risk_category: string;
  principal_type: string;
  principal_id: UUID;
  acting_service: string | null;
  execution_id: UUID | null;
  action_hash: string;
  approval_id: UUID | null;
  /** completed, tool_error, failed, denied, or approval_required. */
  status: string;
  error_code: string | null;
  duration_ms: number;
  output_bytes: number;
  truncated: boolean;
  created_at: ISODateTime;
}

export interface InvocationPage {
  count: number;
  results: Invocation[];
}

const base = "/api/v1/integrations";

function query(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

export const integrationsApi = {
  servers: (workspaceId: string) =>
    apiRequest<McpServer[]>(`${base}/servers${query({ workspace_id: workspaceId })}`),
  server: (serverId: string) => apiRequest<McpServer>(`${base}/servers/${serverId}`),
  createServer: (body: McpServerCreate) =>
    apiRequest<McpServer>(`${base}/servers`, { method: "POST", body }),
  updateServer: (serverId: string, body: McpServerUpdate) =>
    apiRequest<McpServer>(`${base}/servers/${serverId}`, { method: "PATCH", body }),
  deleteServer: (serverId: string) =>
    apiRequest<void>(`${base}/servers/${serverId}`, { method: "DELETE" }),
  discover: (serverId: string) =>
    apiRequest<McpServer>(`${base}/servers/${serverId}/discover`, { method: "POST" }),
  check: (serverId: string) =>
    apiRequest<McpServer>(`${base}/servers/${serverId}/check`, { method: "POST" }),
  stdioServers: (workspaceId: string) =>
    apiRequest<StdioServer[]>(`${base}/stdio-servers${query({ workspace_id: workspaceId })}`),

  tools: (workspaceId: string, serverId?: string) =>
    apiRequest<McpTool[]>(
      `${base}/tools${query({ workspace_id: workspaceId, server_id: serverId })}`,
    ),
  tool: (toolId: string) => apiRequest<McpTool>(`${base}/tools/${toolId}`),
  updateTool: (toolId: string, body: McpToolUpdate) =>
    apiRequest<McpTool>(`${base}/tools/${toolId}`, { method: "PATCH", body }),
  catalog: (workspaceId: string) =>
    apiRequest<CatalogTool[]>(`${base}/tools/catalog${query({ workspace_id: workspaceId })}`),
  invoke: (body: InvokeRequest) =>
    apiRequest<InvokeResult>(`${base}/tools/invoke`, { method: "POST", body }),

  invocations: (
    workspaceId: string,
    params: { execution_id?: string; limit?: number; offset?: number } = {},
  ) =>
    apiRequest<InvocationPage>(
      `${base}/invocations${query({ workspace_id: workspaceId, ...params })}`,
    ),
};

export const integrationKeys = {
  servers: (workspaceId: string) => ["workspaces", workspaceId, "mcp-servers"] as const,
  server: (serverId: string) => ["mcp-servers", serverId] as const,
  stdioServers: (workspaceId: string) => ["workspaces", workspaceId, "mcp-stdio-servers"] as const,
  tools: (workspaceId: string, serverId?: string) =>
    ["workspaces", workspaceId, "mcp-tools", serverId ?? "all"] as const,
  toolsRoot: (workspaceId: string) => ["workspaces", workspaceId, "mcp-tools"] as const,
  catalog: (workspaceId: string) => ["workspaces", workspaceId, "mcp-catalog"] as const,
  invocationsRoot: (workspaceId: string) => ["workspaces", workspaceId, "mcp-invocations"] as const,
  invocations: (workspaceId: string, offset: number) =>
    ["workspaces", workspaceId, "mcp-invocations", { offset }] as const,
};
