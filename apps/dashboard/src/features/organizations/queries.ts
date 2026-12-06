import { useQuery } from "@tanstack/react-query";

import { api, queryKeys } from "@/lib/api/endpoints";

export function useOrganizations() {
  return useQuery({ queryKey: queryKeys.organizations, queryFn: api.organizations });
}

export function useOrganizationDetail(organizationId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.organization(organizationId ?? ""),
    queryFn: () => api.organization(organizationId ?? ""),
    enabled: Boolean(organizationId),
  });
}

/** Workspace detail including the caller's workspace-level permissions (shared cache with Overview). */
export function useWorkspaceDetail(workspaceId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.workspace(workspaceId ?? ""),
    queryFn: () => api.workspace(workspaceId ?? ""),
    enabled: Boolean(workspaceId),
  });
}

export function useWorkspaces(organizationId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.workspaces(organizationId ?? ""),
    queryFn: () => api.workspaces(organizationId ?? ""),
    enabled: Boolean(organizationId),
  });
}
