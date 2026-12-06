/** Approval center types and calls (contract: docs/api/openapi/control-plane.yaml, tag `approvals`). */

import { apiRequest } from "@/lib/api/client";
import type { RiskCategory } from "@/lib/api/integrations";
import type { ISODateTime, Paginated, UUID } from "@/lib/api/types";

export type ApprovalStatus =
  "pending" | "approved" | "rejected" | "changes_requested" | "expired" | "cancelled";

export type ApprovalDecisionKind =
  "requested" | "approve" | "reject" | "request_changes" | "expire" | "cancel" | "consume";

export interface ApprovalActor {
  type: "user" | "service_account" | "service" | "system";
  id: string;
  label: string;
}

export interface ApprovalDecision {
  id: UUID;
  decision: ApprovalDecisionKind;
  actor: ApprovalActor;
  comment: string;
  created_at: ISODateTime;
}

export interface ApprovalRequest {
  id: UUID;
  organization_id: UUID;
  workspace_id: UUID;
  status: ApprovalStatus;
  action_hash: string;
  /** The hashed action: organization, workspace, server, tool, arguments. */
  action: Record<string, unknown>;
  tool: string;
  target_resource: string;
  /** The exact validated arguments (equal to action.arguments). */
  arguments: Record<string, unknown>;
  /** Written by the hub; it quotes the tool description reported by the server (unverified). */
  expected_effects: string;
  risk_category: RiskCategory;
  /** The requester's (often an agent's) stated reason. */
  evidence: string;
  execution_id: UUID | null;
  agent_key: string | null;
  requested_by: ApprovalActor;
  requesting_service: string;
  required_permission: string;
  separation_of_duties: boolean;
  expires_at: ISODateTime;
  created_at: ISODateTime;
  decided_at: ISODateTime | null;
  decided_by: ApprovalActor | null;
  decision_comment: string;
  consumed_at: ISODateTime | null;
}

export interface ApprovalRequestDetail extends ApprovalRequest {
  decisions: ApprovalDecision[];
  /** Whether you can approve, reject, or request changes now. */
  can_decide: boolean;
}

export interface ApprovalFilters {
  status?: ApprovalStatus;
  workspace_id?: UUID;
  execution_id?: UUID;
  limit?: number;
  offset?: number;
}

export type ApprovalAction = "approve" | "reject" | "request-changes" | "cancel";

function query(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

const root = (organizationId: string) => `/api/v1/organizations/${organizationId}/approvals`;

export const approvalsApi = {
  list: (organizationId: string, filters: ApprovalFilters = {}) =>
    apiRequest<Paginated<ApprovalRequest>>(`${root(organizationId)}${query({ ...filters })}`),
  get: (organizationId: string, approvalId: string) =>
    apiRequest<ApprovalRequestDetail>(`${root(organizationId)}/${approvalId}`),
  /** Approve (comment optional), reject or request changes (comment required), or cancel (reason). */
  decide: (organizationId: string, approvalId: string, action: ApprovalAction, comment: string) =>
    apiRequest<ApprovalRequestDetail>(`${root(organizationId)}/${approvalId}/${action}`, {
      method: "POST",
      body: action === "cancel" ? { reason: comment } : { comment },
    }),
};

export const approvalKeys = {
  root: (organizationId: string) => ["organizations", organizationId, "approvals"] as const,
  list: (organizationId: string, filters: ApprovalFilters) =>
    ["organizations", organizationId, "approvals", "list", filters] as const,
  detail: (organizationId: string, approvalId: string) =>
    ["organizations", organizationId, "approvals", "detail", approvalId] as const,
};
