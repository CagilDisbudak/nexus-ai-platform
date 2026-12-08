import { useQuery } from "@tanstack/react-query";

import {
  usePendingApprovals,
  useSystemHealth,
  useWorkspacePermissions,
} from "@/components/layout/shell-data";
import { isTerminal } from "@/features/agents/labels";
import { useOrg } from "@/features/organizations/org-context";
import { useFeatureFlags } from "@/features/workflows/use-feature-flags";
import { agentKeys, agentsApi, type ExecutionFilters } from "@/lib/api/agents";
import { api, queryKeys } from "@/lib/api/endpoints";
import { gatewayApi, gatewayKeys } from "@/lib/api/gateway";
import { integrationKeys, integrationsApi } from "@/lib/api/integrations";
import { knowledgeApi, knowledgeKeys } from "@/lib/api/knowledge";
import type { Workspace } from "@/lib/api/types";
import { flagEnabled, workflowKeys, workflowsApi } from "@/lib/api/workflows";

const RUNNING: ExecutionFilters = { status: "RUNNING", limit: 1 };
const RECENT: ExecutionFilters = { limit: 6 };
const AUDIT = { limit: 8 } as const;

/**
 * Everything the overview shows, fetched from the real APIs and gated by the caller's permissions.
 * A query is disabled (never sent) when the caller cannot read it; cards then say "No access".
 * Keys are shared with the feature pages, so their caches are reused.
 */
export function useOverviewData(workspace: Workspace) {
  const org = useOrg();
  const permissions = useWorkspacePermissions();
  const has = (permission: string) => permissions.has(permission) || org.can(permission);
  const flags = useFeatureFlags();
  const organizationId = org.organization.id;

  const access = {
    agents: has("agent:read"),
    usage: org.can("usage:read"),
    models: org.can("model:read"),
    knowledge: permissions.has("knowledge:query") || has("knowledge:read"),
    tools: has("integration:read"),
    workflows: flagEnabled(flags.data, "workflows", workspace.id) && has("workflow:read"),
    audit: org.can("audit:read"),
    invoke: has("model:invoke"),
  };

  const running = useQuery({
    queryKey: agentKeys.executions(workspace.id, RUNNING),
    queryFn: () => agentsApi.executions(workspace.id, RUNNING),
    enabled: access.agents,
    refetchInterval: 10_000,
  });
  const recent = useQuery({
    queryKey: agentKeys.executions(workspace.id, RECENT),
    queryFn: () => agentsApi.executions(workspace.id, RECENT),
    enabled: access.agents,
    refetchInterval: (query) =>
      query.state.data?.results.some((execution) => !isTerminal(execution.status)) ? 5_000 : 30_000,
  });
  const usage = useQuery({
    queryKey: gatewayKeys.usageSummary(organizationId, 7),
    queryFn: () => gatewayApi.usageSummary(organizationId, { days: 7 }),
    enabled: access.usage,
    refetchInterval: 60_000,
  });
  const models = useQuery({
    queryKey: gatewayKeys.models(organizationId),
    queryFn: () => gatewayApi.models(organizationId),
    enabled: access.models,
  });
  const budgets = useQuery({
    queryKey: gatewayKeys.budgets(organizationId),
    queryFn: () => gatewayApi.budgets(organizationId),
    enabled: access.models && access.usage,
  });
  const modelHealth = useQuery({
    queryKey: ["organizations", organizationId, "model-health"],
    queryFn: () => gatewayApi.modelHealth(organizationId),
    enabled: access.models,
    refetchInterval: 30_000,
  });
  const knowledge = useQuery({
    queryKey: knowledgeKeys.bases(workspace.id),
    queryFn: () => knowledgeApi.bases(workspace.id),
    enabled: access.knowledge,
  });
  const servers = useQuery({
    queryKey: integrationKeys.servers(workspace.id),
    queryFn: () => integrationsApi.servers(workspace.id),
    enabled: access.tools,
  });
  const workflows = useQuery({
    queryKey: workflowKeys.list(workspace.id),
    queryFn: () => workflowsApi.list(workspace.id),
    enabled: access.workflows,
  });
  const apiKeys = useQuery({
    queryKey: queryKeys.apiKeys(organizationId),
    queryFn: () => api.apiKeys(organizationId),
  });
  const audit = useQuery({
    queryKey: queryKeys.audit(organizationId, AUDIT),
    queryFn: () => api.auditEvents(organizationId, AUDIT),
    enabled: access.audit,
  });
  const detail = useQuery({
    queryKey: queryKeys.workspace(workspace.id),
    queryFn: () => api.workspace(workspace.id),
  });

  return {
    access,
    health: useSystemHealth(),
    approvals: usePendingApprovals(),
    running,
    recent,
    usage,
    models,
    budgets,
    modelHealth,
    knowledge,
    servers,
    workflows,
    apiKeys,
    audit,
    detail,
  };
}

export type OverviewData = ReturnType<typeof useOverviewData>;
