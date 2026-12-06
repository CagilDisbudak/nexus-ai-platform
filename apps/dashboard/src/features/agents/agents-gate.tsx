import { BoxesIcon, ShieldAlertIcon } from "lucide-react";
import type * as React from "react";
import { Navigate, useParams } from "react-router";

import { PageHeader } from "@/components/common/page-header";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Skeleton } from "@/components/ui/skeleton";
import { useOrg } from "@/features/organizations/org-context";
import { useWorkspaceDetail } from "@/features/organizations/queries";
import type { Workspace } from "@/lib/api/types";

export interface AgentsContext {
  workspace: Workspace;
  /** The caller's permissions in this workspace (the backend enforces every request). */
  permissions: ReadonlySet<string>;
}

/**
 * Resolves the workspace from the URL and the caller's permissions in it. Without the permission the
 * page needs, it explains what is missing instead of failing request by request.
 */
export function AgentsWorkspaceGate({
  suffix,
  title,
  permission,
  deniedDescription,
  children,
}: {
  /** Path below the workspace used when redirecting to the first accessible workspace. */
  suffix: string;
  title: string;
  permission: "agent:read" | "memory:read" | "integration:read" | "repository:read";
  deniedDescription: string;
  children: (context: AgentsContext) => React.ReactNode;
}) {
  const { workspaceSlug } = useParams();
  const { workspaces, orgPath } = useOrg();
  const workspace = workspaces.find((item) => item.slug === workspaceSlug);
  const detail = useWorkspaceDetail(workspace?.id);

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
  if (detail.isPending) {
    return (
      <div className="space-y-4" role="status" aria-label="Loading">
        <Skeleton className="h-16" />
        <Skeleton className="h-72" />
      </div>
    );
  }
  if (detail.isError)
    return <ErrorState error={detail.error} onRetry={() => void detail.refetch()} />;
  const permissions = new Set(detail.data.my_permissions);
  if (!permissions.has(permission)) {
    return (
      <>
        <PageHeader eyebrow={`Workspace · ${workspace.name}`} title={title} />
        <EmptyState
          icon={ShieldAlertIcon}
          title={`You can't view ${title.toLowerCase()} in this workspace`}
          description={deniedDescription}
        />
      </>
    );
  }
  return <>{children({ workspace, permissions })}</>;
}
