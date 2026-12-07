import { BoxesIcon, ShieldAlertIcon, ToggleLeftIcon } from "lucide-react";
import type * as React from "react";
import { Navigate, useParams } from "react-router";

import { PageHeader } from "@/components/common/page-header";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Skeleton } from "@/components/ui/skeleton";
import { useOrg } from "@/features/organizations/org-context";
import { useWorkspaceDetail } from "@/features/organizations/queries";
import type { Workspace } from "@/lib/api/types";
import { useFeatureFlags } from "@/features/workflows/use-feature-flags";
import { flagEnabled } from "@/lib/api/workflows";

export interface WorkflowContext {
  workspace: Workspace;
  /** The caller's permissions in this workspace (the backend enforces every request). */
  permissions: ReadonlySet<string>;
  /** Whether HTTP Request nodes may run in this workspace (flag workflow_http_requests). */
  httpRequestsEnabled: boolean;
}

/** Resolves the workspace, the caller's workflow permissions, and the `workflows` feature flag. */
export function WorkflowGate({
  suffix,
  title,
  children,
}: {
  suffix: string;
  title: string;
  children: (context: WorkflowContext) => React.ReactNode;
}) {
  const { workspaceSlug } = useParams();
  const { workspaces, orgPath } = useOrg();
  const workspace = workspaces.find((item) => item.slug === workspaceSlug);
  const detail = useWorkspaceDetail(workspace?.id);
  const flags = useFeatureFlags();

  if (!workspace) {
    if (workspaces[0])
      return <Navigate to={orgPath(`w/${workspaces[0].slug}/${suffix}`)} replace />;
    return (
      <EmptyState
        icon={BoxesIcon}
        title="No accessible workspace"
        description="Ask an Organization Administrator to grant you access to a workspace."
      />
    );
  }
  if (detail.isPending || flags.isPending)
    return (
      <div className="space-y-4" role="status" aria-label="Loading">
        <Skeleton className="h-16" />
        <Skeleton className="h-72" />
      </div>
    );
  if (detail.isError)
    return <ErrorState error={detail.error} onRetry={() => void detail.refetch()} />;
  if (flags.isError) return <ErrorState error={flags.error} onRetry={() => void flags.refetch()} />;
  const permissions = new Set(detail.data.my_permissions);
  if (!flagEnabled(flags.data, "workflows", workspace.id))
    return (
      <>
        <PageHeader eyebrow={`Workspace · ${workspace.name}`} title={title} />
        <EmptyState
          icon={ToggleLeftIcon}
          title="Workflows are turned off for this workspace"
          description="An Organization Administrator can turn them on under Settings → Feature flags."
        />
      </>
    );
  if (!permissions.has("workflow:read"))
    return (
      <>
        <PageHeader eyebrow={`Workspace · ${workspace.name}`} title={title} />
        <EmptyState
          icon={ShieldAlertIcon}
          title="You can't view workflows in this workspace"
          description="Viewing workflows requires workflow:read."
        />
      </>
    );
  return (
    <>
      {children({
        workspace,
        permissions,
        httpRequestsEnabled: flagEnabled(flags.data, "workflow_http_requests", workspace.id),
      })}
    </>
  );
}
