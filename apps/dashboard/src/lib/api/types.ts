/** Types mirroring docs/api/openapi/control-plane.yaml (the API contract). */

export type UUID = string;
export type ISODateTime = string;

export interface User {
  id: UUID;
  email: string;
  display_name: string;
  created_at: ISODateTime;
  is_platform_admin: boolean;
}

export interface UserSummary {
  id: UUID;
  email: string;
  display_name: string;
}

export interface TokenResponse {
  token_type: string;
  access_token: string;
  expires_in: number;
  access_token_expires_at: ISODateTime;
  refresh_token?: string;
  refresh_token_expires_at: ISODateTime;
  user: User;
}

export type ScopeType = "platform" | "organization" | "workspace";
export type LifecycleStatus = "active" | "suspended";
export type DataClassification = "public" | "internal" | "confidential" | "restricted";
export type PermissionScopeLevel = "platform" | "organization" | "workspace";

export interface MyRole {
  id: UUID;
  role: string;
  role_name: string;
  scope_type: ScopeType;
  workspace_id: UUID | null;
}

export interface Organization {
  id: UUID;
  name: string;
  slug: string;
  status: LifecycleStatus;
  created_at: ISODateTime;
  updated_at: ISODateTime;
  my_roles: MyRole[];
}

export interface OrganizationDetail extends Organization {
  my_permissions: string[];
  member_count: number;
  workspace_count: number;
}

export interface WorkspaceSummary {
  id: UUID;
  name: string;
  slug: string;
}

export interface Workspace {
  id: UUID;
  organization_id: UUID;
  name: string;
  slug: string;
  description: string;
  data_classification: DataClassification;
  is_default: boolean;
  created_at: ISODateTime;
  updated_at: ISODateTime;
}

export interface WorkspaceDetail extends Workspace {
  my_permissions: string[];
}

export interface MemberRoleAssignment {
  id: UUID;
  role: string;
  role_name: string;
  scope_type: ScopeType;
  workspace: WorkspaceSummary | null;
}

export interface Member {
  id: UUID;
  user: UserSummary;
  status: LifecycleStatus;
  joined_at: ISODateTime;
  role_assignments: MemberRoleAssignment[];
}

export interface RoleAssignment {
  id: UUID;
  role: string;
  role_name: string;
  scope_type: ScopeType;
  user: UserSummary;
  workspace: WorkspaceSummary | null;
  created_at: ISODateTime;
}

export interface Role {
  id: UUID;
  key: string;
  name: string;
  description: string;
  scope_level: "platform" | "organization";
  is_system: boolean;
  permissions: string[];
}

export interface Permission {
  code: string;
  scope_level: PermissionScopeLevel;
  category: string;
  description: string;
  grantable_to_api_keys: boolean;
}

export type APIKeyStatus = "active" | "expired" | "revoked";

export interface APIKey {
  id: UUID;
  name: string;
  prefix: string;
  scopes: string[];
  workspace_id: UUID | null;
  owner: UserSummary;
  status: APIKeyStatus;
  created_at: ISODateTime;
  expires_at: ISODateTime | null;
  last_used_at: ISODateTime | null;
  revoked_at: ISODateTime | null;
}

export interface APIKeyCreated {
  api_key: APIKey;
  token: string;
}

export type Outcome = "success" | "failure" | "denied";

export interface AuditEvent {
  id: UUID;
  occurred_at: ISODateTime;
  action: string;
  outcome: Outcome;
  actor: { type: string; id: string; label: string };
  resource: { type: string; id: string };
  workspace_id: UUID | null;
  correlation_id: string;
  execution_id: UUID | null;
  approval_id: UUID | null;
  ip_address: string | null;
  user_agent: string;
  metadata: unknown;
}

export interface Session {
  id: UUID;
  created_at: ISODateTime;
  last_refreshed_at: ISODateTime | null;
  expires_at: ISODateTime;
  ip_address: string | null;
  user_agent: string;
  is_current: boolean;
}

export type HealthStatus = "up" | "degraded" | "down";

export interface SystemHealth {
  status: HealthStatus;
  version: string;
  checked_at: ISODateTime;
  components: Record<
    string,
    { status: HealthStatus; latency_ms?: number; error?: string; pending_migrations?: number }
  >;
}

export interface Paginated<T> {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
}

export interface CursorPage<T> {
  next: string | null;
  previous: string | null;
  results: T[];
}
