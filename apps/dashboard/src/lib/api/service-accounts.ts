/** Service account types and calls (contract: docs/api/openapi/control-plane.yaml, IAM-015). */

import { apiRequest } from "@/lib/api/client";
import type {
  APIKeyStatus,
  ISODateTime,
  Paginated,
  ScopeType,
  UserSummary,
  UUID,
  WorkspaceSummary,
} from "@/lib/api/types";

export type ServiceAccountStatus = "active" | "disabled";

export interface ServiceAccountRoleAssignment {
  id: UUID;
  role: string;
  role_name: string;
  scope_type: ScopeType;
  workspace: WorkspaceSummary | null;
  created_at: ISODateTime;
}

export interface ServiceAccount {
  id: UUID;
  organization_id: UUID;
  name: string;
  description: string;
  status: ServiceAccountStatus;
  created_by: UserSummary | null;
  created_at: ISODateTime;
  disabled_at: ISODateTime | null;
  role_assignments: ServiceAccountRoleAssignment[];
}

export interface ServiceAccountAPIKey {
  id: UUID;
  name: string;
  prefix: string;
  scopes: string[];
  workspace_id: UUID | null;
  service_account_id: UUID;
  status: APIKeyStatus;
  created_at: ISODateTime;
  expires_at: ISODateTime | null;
  last_used_at: ISODateTime | null;
  revoked_at: ISODateTime | null;
}

export interface ServiceAccountAPIKeyCreated {
  api_key: ServiceAccountAPIKey;
  /** The full API key: shown only once. */
  token: string;
}

export interface ServiceAccountKeyCreate {
  name: string;
  scopes: string[];
  workspace_id?: UUID | null;
  expires_in_days?: number;
}

const root = (organizationId: string) => `/api/v1/organizations/${organizationId}/service-accounts`;
const PAGE = "?limit=200";

export const serviceAccountsApi = {
  list: (organizationId: string) =>
    apiRequest<Paginated<ServiceAccount>>(`${root(organizationId)}${PAGE}`),
  get: (organizationId: string, id: string) =>
    apiRequest<ServiceAccount>(`${root(organizationId)}/${id}`),
  create: (organizationId: string, body: { name: string; description?: string }) =>
    apiRequest<ServiceAccount>(root(organizationId), { method: "POST", body }),
  update: (organizationId: string, id: string, body: { name?: string; description?: string }) =>
    apiRequest<ServiceAccount>(`${root(organizationId)}/${id}`, { method: "PATCH", body }),
  disable: (organizationId: string, id: string) =>
    apiRequest<ServiceAccount>(`${root(organizationId)}/${id}/disable`, { method: "POST" }),
  enable: (organizationId: string, id: string) =>
    apiRequest<ServiceAccount>(`${root(organizationId)}/${id}/enable`, { method: "POST" }),
  addRole: (
    organizationId: string,
    id: string,
    body: { role: string; workspace_id: UUID | null },
  ) =>
    apiRequest<ServiceAccountRoleAssignment>(`${root(organizationId)}/${id}/role-assignments`, {
      method: "POST",
      body,
    }),
  removeRole: (organizationId: string, id: string, assignmentId: string) =>
    apiRequest<void>(`${root(organizationId)}/${id}/role-assignments/${assignmentId}`, {
      method: "DELETE",
    }),
  keys: (organizationId: string, id: string) =>
    apiRequest<Paginated<ServiceAccountAPIKey>>(`${root(organizationId)}/${id}/api-keys${PAGE}`),
  createKey: (organizationId: string, id: string, body: ServiceAccountKeyCreate) =>
    apiRequest<ServiceAccountAPIKeyCreated>(`${root(organizationId)}/${id}/api-keys`, {
      method: "POST",
      body,
    }),
  revokeKey: (organizationId: string, id: string, keyId: string) =>
    apiRequest<void>(`${root(organizationId)}/${id}/api-keys/${keyId}`, { method: "DELETE" }),
};

export const serviceAccountKeys = {
  list: (organizationId: string) => ["organizations", organizationId, "service-accounts"] as const,
  detail: (organizationId: string, id: string) =>
    ["organizations", organizationId, "service-accounts", id] as const,
  keys: (organizationId: string, id: string) =>
    ["organizations", organizationId, "service-accounts", id, "api-keys"] as const,
};
