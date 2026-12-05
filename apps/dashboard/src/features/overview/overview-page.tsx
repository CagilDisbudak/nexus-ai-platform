import { useQuery } from "@tanstack/react-query";
import {
  ActivityIcon,
  BoxesIcon,
  CheckCircle2Icon,
  CircleIcon,
  KeyRoundIcon,
  ServerIcon,
  ShieldCheckIcon,
  UsersIcon,
} from "lucide-react";
import type * as React from "react";
import { Link, Navigate, useParams } from "react-router";

import { ClassificationBadge, HealthBadge, OutcomeBadge } from "@/components/common/badges";
import { Mono } from "@/components/common/mono";
import { PageHeader } from "@/components/common/page-header";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useOrg } from "@/features/organizations/org-context";
import { GatewayCard } from "@/features/overview/gateway-card";
import { api, queryKeys } from "@/lib/api/endpoints";
import { cn, formatDate, formatRelative } from "@/lib/utils";

function Stat({
  icon: Icon,
  label,
  value,
  hint,
}: {
  icon: typeof UsersIcon;
  label: string;
  value: React.ReactNode;
  hint?: string;
}) {
  return (
    <Card>
      <CardContent className="flex items-start justify-between gap-3 pt-5">
        <div className="space-y-1">
          <p className="text-xs font-medium text-muted-foreground">{label}</p>
          <div className="text-2xl font-semibold tracking-tight tabular-nums">{value}</div>
          {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
        </div>
        <span className="flex size-8 items-center justify-center rounded-md bg-muted">
          <Icon className="size-4 text-muted-foreground" />
        </span>
      </CardContent>
    </Card>
  );
}

export function OverviewPage() {
  const { workspaceSlug } = useParams();
  const org = useOrg();
  const { organization, workspaces, can, orgPath } = org;
  const workspace = workspaces.find((item) => item.slug === workspaceSlug);

  const detail = useQuery({
    queryKey: queryKeys.workspace(workspace?.id ?? ""),
    queryFn: () => api.workspace(workspace?.id ?? ""),
    enabled: Boolean(workspace),
  });
  const apiKeys = useQuery({
    queryKey: queryKeys.apiKeys(organization.id),
    queryFn: () => api.apiKeys(organization.id),
  });
  const health = useQuery({
    queryKey: queryKeys.systemHealth,
    queryFn: api.systemHealth,
    refetchInterval: 30_000,
  });
  const canReadAudit = can("audit:read");
  const recent = useQuery({
    queryKey: queryKeys.audit(organization.id, { limit: 8 }),
    queryFn: () => api.auditEvents(organization.id, { limit: 8 }),
    enabled: canReadAudit,
  });

  if (!workspace) {
    if (workspaces[0]) return <Navigate to={org.workspacePath(workspaces[0])} replace />;
    return (
      <EmptyState
        icon={BoxesIcon}
        title="No accessible workspace"
        description="Ask an Organization Administrator to grant you access to a workspace."
      />
    );
  }

  const checklist = [
    { label: "Create your organization", done: true, to: orgPath("settings/organization") },
    { label: "Invite a teammate", done: organization.member_count > 1, to: orgPath("members") },
    {
      label: "Create an API key",
      done: (apiKeys.data?.count ?? 0) > 0,
      to: orgPath("settings/api-keys"),
    },
    {
      label: "Add another workspace",
      done: organization.workspace_count > 1,
      to: orgPath("workspaces"),
    },
  ];
  const completed = checklist.filter((item) => item.done).length;

  return (
    <>
      <PageHeader
        eyebrow={
          <span className="flex items-center gap-2">
            Workspace
            {workspace.is_default && <Badge variant="secondary">Default</Badge>}
          </span>
        }
        title={workspace.name}
        description={workspace.description || "No description yet."}
        actions={
          <>
            <ClassificationBadge value={workspace.data_classification} />
            <Mono>{workspace.slug}</Mono>
          </>
        }
      />

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat
          icon={UsersIcon}
          label="Members"
          value={organization.member_count}
          hint={`in ${organization.name}`}
        />
        <Stat
          icon={BoxesIcon}
          label="Workspaces"
          value={organization.workspace_count}
          hint="in this organization"
        />
        <Stat
          icon={KeyRoundIcon}
          label={can("api_key:read") ? "API keys" : "Your API keys"}
          value={
            apiKeys.isPending ? <Skeleton className="h-7 w-10" /> : (apiKeys.data?.count ?? "—")
          }
          hint={can("api_key:read") ? "across the organization" : "visible to you"}
        />
        <Stat
          icon={ShieldCheckIcon}
          label="Your roles"
          value={organization.my_roles.length}
          hint={
            organization.my_roles.map((role) => role.role_name).join(", ") ||
            "Baseline member access"
          }
        />
      </div>

      {(can("model:read") || can("usage:read")) && (
        <GatewayCard
          playgroundPath={
            detail.data?.my_permissions.includes("model:invoke")
              ? orgPath(`w/${workspace.slug}/playground`)
              : null
          }
        />
      )}

      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader>
            <div className="space-y-1">
              <CardTitle>Recent activity</CardTitle>
              <CardDescription>Latest audit events in {organization.name}.</CardDescription>
            </div>
            {canReadAudit && (
              <Link
                to={orgPath("audit")}
                className="text-xs font-medium text-primary hover:underline"
              >
                View audit log
              </Link>
            )}
          </CardHeader>
          <CardContent>
            {!canReadAudit ? (
              <EmptyState
                icon={ActivityIcon}
                title="Activity is restricted"
                description="Viewing audit events requires the audit:read permission."
                className="py-8"
              />
            ) : recent.isPending ? (
              <div className="space-y-2">
                {Array.from({ length: 5 }, (_, index) => (
                  <Skeleton key={index} className="h-9" />
                ))}
              </div>
            ) : recent.isError ? (
              <ErrorState error={recent.error} onRetry={() => void recent.refetch()} />
            ) : recent.data.results.length === 0 ? (
              <EmptyState icon={ActivityIcon} title="No activity yet" className="py-8" />
            ) : (
              <ul className="divide-y">
                {recent.data.results.map((event) => (
                  <li key={event.id} className="flex items-center gap-3 py-2.5">
                    <span className="min-w-0 flex-1">
                      <span className="block truncate font-mono text-[12.5px]">{event.action}</span>
                      <span className="block truncate text-xs text-muted-foreground">
                        {event.actor.label || event.actor.type}
                      </span>
                    </span>
                    <OutcomeBadge value={event.outcome} />
                    <span className="w-24 shrink-0 text-right text-xs text-muted-foreground">
                      {formatRelative(event.occurred_at)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <div className="space-y-1">
              <CardTitle>Getting started</CardTitle>
              <CardDescription>
                {completed} of {checklist.length} complete
              </CardDescription>
            </div>
          </CardHeader>
          <CardContent>
            <div className="mb-4 h-1.5 overflow-hidden rounded-full bg-muted">
              <div
                className="h-full rounded-full bg-primary transition-all"
                style={{ width: `${(completed / checklist.length) * 100}%` }}
              />
            </div>
            <ul className="space-y-1">
              {checklist.map((item) => (
                <li key={item.label}>
                  <Link
                    to={item.to}
                    className="flex items-center gap-2.5 rounded-md px-2 py-1.5 text-sm hover:bg-accent"
                  >
                    {item.done ? (
                      <CheckCircle2Icon className="size-4 text-primary" />
                    ) : (
                      <CircleIcon className="size-4 text-muted-foreground" />
                    )}
                    <span className={cn(item.done && "text-muted-foreground line-through")}>
                      {item.label}
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader>
            <div className="space-y-1">
              <CardTitle>Your access in this workspace</CardTitle>
              <CardDescription>
                Effective permissions computed by the control plane.
              </CardDescription>
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="flex flex-wrap gap-2">
              {organization.my_roles.length === 0 && (
                <span className="text-sm text-muted-foreground">No organization-wide roles.</span>
              )}
              {organization.my_roles.map((role) => (
                <Badge key={role.id} variant="outline">
                  {role.role_name}
                  <span className="text-muted-foreground">
                    ·{" "}
                    {role.scope_type === "organization"
                      ? "organization-wide"
                      : (workspaces.find((w) => w.id === role.workspace_id)?.name ?? "workspace")}
                  </span>
                </Badge>
              ))}
            </div>
            {detail.isPending ? (
              <Skeleton className="h-16" />
            ) : detail.isError ? (
              <ErrorState error={detail.error} onRetry={() => void detail.refetch()} />
            ) : (
              <div className="flex flex-wrap gap-1.5">
                {detail.data.my_permissions.map((permission) => (
                  <code
                    key={permission}
                    className="rounded border bg-muted/50 px-1.5 py-0.5 font-mono text-[11.5px]"
                  >
                    {permission}
                  </code>
                ))}
              </div>
            )}
            <p className="text-xs text-muted-foreground">
              Created {formatDate(workspace.created_at)} · ID <Mono>{workspace.id}</Mono>
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <div className="space-y-1">
              <CardTitle>Service health</CardTitle>
              <CardDescription>Control plane and its dependencies.</CardDescription>
            </div>
            {health.data && <HealthBadge value={health.data.status} />}
          </CardHeader>
          <CardContent>
            {health.isPending ? (
              <div className="space-y-2">
                <Skeleton className="h-8" />
                <Skeleton className="h-8" />
              </div>
            ) : health.isError ? (
              <ErrorState error={health.error} onRetry={() => void health.refetch()} />
            ) : (
              <ul className="space-y-2">
                {Object.entries(health.data.components).map(([name, component]) => (
                  <li key={name} className="flex items-center gap-3 rounded-md border px-3 py-2">
                    <ServerIcon className="size-4 text-muted-foreground" />
                    <span className="flex-1 text-sm capitalize">{name}</span>
                    {component.latency_ms !== undefined && (
                      <span className="font-mono text-xs text-muted-foreground">
                        {component.latency_ms} ms
                      </span>
                    )}
                    <HealthBadge value={component.status} />
                  </li>
                ))}
                <li className="pt-1 text-xs text-muted-foreground">
                  Version <Mono>{health.data.version}</Mono> · checked{" "}
                  {formatRelative(health.data.checked_at)}
                </li>
              </ul>
            )}
          </CardContent>
        </Card>
      </div>
    </>
  );
}
