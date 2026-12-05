import { BuildingIcon } from "lucide-react";
import { useEffect, useMemo } from "react";
import { Link, Navigate, useParams } from "react-router";

import { EmptyState, ErrorState, FullPageLoader } from "@/components/common/states";
import { AppShell } from "@/components/layout/app-shell";
import { Button } from "@/components/ui/button";
import { OrgContext, type OrgContextValue, useOrg } from "@/features/organizations/org-context";
import {
  useOrganizationDetail,
  useOrganizations,
  useWorkspaces,
} from "@/features/organizations/queries";
import type { Workspace } from "@/lib/api/types";
import { useUiStore } from "@/lib/ui-store";

export function OrgLayout() {
  const { orgSlug, workspaceSlug } = useParams();
  const organizations = useOrganizations();
  const summary = organizations.data?.find((organization) => organization.slug === orgSlug);
  const detail = useOrganizationDetail(summary?.id);
  const workspaces = useWorkspaces(summary?.id);
  const lastWorkspace = useUiStore((state) =>
    summary ? state.lastWorkspace[summary.id] : undefined,
  );
  const rememberWorkspace = useUiStore((state) => state.rememberWorkspace);

  const currentWorkspace = useMemo<Workspace | null>(() => {
    const list = workspaces.data ?? [];
    const wanted = workspaceSlug ?? lastWorkspace;
    return (
      list.find((workspace) => workspace.slug === wanted) ??
      list.find((workspace) => workspace.is_default) ??
      list[0] ??
      null
    );
  }, [workspaces.data, workspaceSlug, lastWorkspace]);

  useEffect(() => {
    if (summary && currentWorkspace) rememberWorkspace(summary.id, currentWorkspace.slug);
  }, [summary, currentWorkspace, rememberWorkspace]);

  const value = useMemo<OrgContextValue | null>(() => {
    if (!detail.data || !workspaces.data) return null;
    const organization = detail.data;
    const permissions = new Set(organization.my_permissions);
    return {
      organization,
      workspaces: workspaces.data,
      currentWorkspace,
      can: (permission) => permissions.has(permission),
      orgPath: (suffix = "") => `/o/${organization.slug}${suffix ? `/${suffix}` : ""}`,
      workspacePath: (workspace) => `/o/${organization.slug}/w/${workspace.slug}/overview`,
    };
  }, [detail.data, workspaces.data, currentWorkspace]);

  if (organizations.isPending) return <FullPageLoader label="Loading organizations" />;
  if (organizations.isError)
    return (
      <div className="p-8">
        <ErrorState error={organizations.error} onRetry={() => void organizations.refetch()} />
      </div>
    );
  if (!summary) {
    if (organizations.data.length === 0) return <Navigate to="/onboarding" replace />;
    return (
      <div className="mx-auto max-w-lg p-8">
        <EmptyState
          icon={BuildingIcon}
          title="Organization not found"
          description="It does not exist or you are not a member of it."
          action={
            <Button asChild variant="outline">
              <Link to="/">Go to my organizations</Link>
            </Button>
          }
        />
      </div>
    );
  }
  const failure = detail.error ?? workspaces.error;
  if (failure)
    return (
      <div className="p-8">
        <ErrorState
          error={failure}
          onRetry={() => {
            void detail.refetch();
            void workspaces.refetch();
          }}
        />
      </div>
    );
  if (!value) return <FullPageLoader label="Loading workspace" />;

  return (
    <OrgContext value={value}>
      <AppShell />
    </OrgContext>
  );
}

export function OrgIndexRedirect() {
  const { currentWorkspace, workspacePath, orgPath } = useOrg();
  if (!currentWorkspace) return <Navigate to={orgPath("workspaces")} replace />;
  return <Navigate to={workspacePath(currentWorkspace)} replace />;
}

export function RootRedirect() {
  const organizations = useOrganizations();
  if (organizations.isPending) return <FullPageLoader label="Loading organizations" />;
  if (organizations.isError)
    return (
      <div className="p-8">
        <ErrorState error={organizations.error} onRetry={() => void organizations.refetch()} />
      </div>
    );
  const first = organizations.data[0];
  if (!first) return <Navigate to="/onboarding" replace />;
  return <Navigate to={`/o/${first.slug}`} replace />;
}
