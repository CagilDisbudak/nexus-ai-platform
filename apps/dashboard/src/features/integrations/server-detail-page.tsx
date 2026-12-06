import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ActivityIcon,
  ArrowLeftIcon,
  PencilIcon,
  PlayIcon,
  PlugIcon,
  RefreshCwIcon,
  ShieldCheckIcon,
  Trash2Icon,
  WrenchIcon,
} from "lucide-react";
import { useState } from "react";
import type * as React from "react";
import { Link, useNavigate, useParams } from "react-router";

import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { PageHeader } from "@/components/common/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { type AgentsContext, AgentsWorkspaceGate } from "@/features/agents/agents-gate";
import { TRANSPORT_LABELS, riskLabel } from "@/features/integrations/labels";
import {
  ApprovalRequiredBadge,
  ReviewStateBadge,
  RiskBadge,
  ServerStatusBadge,
  ToolCountsSummary,
  UntrustedText,
} from "@/features/integrations/parts";
import { EditServerDialog } from "@/features/integrations/server-form-dialog";
import { ToolReviewDialog } from "@/features/integrations/tool-review-dialog";
import { TryToolDialog } from "@/features/integrations/try-tool-dialog";
import { useOrg } from "@/features/organizations/org-context";
import {
  type McpServer,
  type McpTool,
  integrationKeys,
  integrationsApi,
} from "@/lib/api/integrations";
import { toastError, toastSuccess } from "@/lib/toast";
import { cn, formatDateTime, formatRelative } from "@/lib/utils";

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="truncate">{children}</dd>
    </div>
  );
}

function ServerInfo({ server }: { server: McpServer }) {
  const info = server.server_info;
  const reported = [info.name, info.version].filter((part) => typeof part === "string").join(" ");
  return (
    <Card>
      <CardHeader>
        <CardTitle>Connection</CardTitle>
        <CardDescription>Credentials are write-only; only a hint is ever shown.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2 lg:grid-cols-4">
          <Field label="Status">
            <ServerStatusBadge status={server.status} />
          </Field>
          <Field label="Transport">{TRANSPORT_LABELS[server.transport] ?? server.transport}</Field>
          <Field label={server.url ? "URL" : "Command"}>
            <span className="font-mono text-xs" title={server.url ?? server.stdio_server ?? ""}>
              {server.url ?? server.stdio_server ?? "—"}
            </span>
          </Field>
          <Field label="Credential">
            <span data-testid="server-credential">
              {server.has_credential
                ? `${server.credential_header ?? "Authorization"} · ••••${server.credential_hint ?? ""}`
                : "None"}
            </span>
          </Field>
          <Field label="Timeout">{server.timeout_seconds} s</Field>
          <Field label="Enabled">
            {server.enabled ? "Yes" : "No — its tools cannot be called"}
          </Field>
          <Field label="Last discovery">
            <span title={formatDateTime(server.discovered_at)}>
              {formatRelative(server.discovered_at)}
            </span>
          </Field>
          <Field label="Last health check">
            <span title={formatDateTime(server.last_checked_at)}>
              {formatRelative(server.last_checked_at)}
            </span>
          </Field>
          <Field label="Resources / prompts">
            {server.resources_count} / {server.prompts_count}
          </Field>
          {reported && (
            <Field label="Reported by the server">
              <span className="text-muted-foreground">{reported}</span>
            </Field>
          )}
        </dl>
        {server.last_error && (
          <div
            role="alert"
            className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm"
          >
            <span className="font-medium text-destructive">Last error:</span> {server.last_error}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function ToolsTable({
  tools,
  canManage,
  permissions,
  serverEnabled,
  onReview,
  onTry,
}: {
  tools: McpTool[];
  canManage: boolean;
  permissions: ReadonlySet<string>;
  serverEnabled: boolean;
  onReview: (tool: McpTool) => void;
  onTry: (tool: McpTool) => void;
}) {
  return (
    <Table aria-label="Tools">
      <TableHeader>
        <TableRow className="hover:bg-transparent">
          <TableHead className="w-[40%]">Tool</TableHead>
          <TableHead>Risk</TableHead>
          <TableHead>Review</TableHead>
          <TableHead>Policy</TableHead>
          <TableHead className="w-40">
            <span className="sr-only">Actions</span>
          </TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {tools.map((tool) => {
          const attention = tool.missing || tool.review_state === "changed";
          const callable = serverEnabled && tool.enabled && tool.review_state === "reviewed";
          return (
            <TableRow
              key={tool.id}
              data-testid="tool-row"
              className={cn(attention && "bg-destructive/5 hover:bg-destructive/10")}
            >
              <TableCell className="max-w-md align-top whitespace-normal">
                <p className="font-mono text-sm font-medium">{tool.name}</p>
                {tool.title && <p className="text-xs text-muted-foreground">{tool.title}</p>}
                <UntrustedText className="mt-1.5">
                  <span className="line-clamp-3">{tool.description || "No description."}</span>
                </UntrustedText>
              </TableCell>
              <TableCell className="align-top">
                <RiskBadge value={tool.risk_category} />
                {tool.review_state === "new" || tool.suggested_risk !== tool.risk_category ? (
                  <p className="mt-1 text-xs text-muted-foreground">
                    Suggested: {riskLabel(tool.suggested_risk)}
                  </p>
                ) : (
                  <p className="mt-1 text-xs text-muted-foreground">Confirmed</p>
                )}
              </TableCell>
              <TableCell className="align-top">
                <ReviewStateBadge state={tool.review_state} missing={tool.missing} />
                <p className="mt-1 text-xs">
                  {tool.enabled ? (
                    <span className="text-success">Enabled</span>
                  ) : (
                    <span className="text-muted-foreground">Disabled</span>
                  )}
                </p>
              </TableCell>
              <TableCell className="space-y-1 align-top">
                {tool.requires_approval && <ApprovalRequiredBadge />}
                <Badge variant="outline" className="block w-fit font-mono text-[11px]">
                  {tool.permission}
                </Badge>
              </TableCell>
              <TableCell className="text-right align-top">
                <div className="flex justify-end gap-1">
                  {canManage && (
                    <Button
                      variant={tool.review_state === "reviewed" ? "outline" : "default"}
                      size="sm"
                      aria-label={`Review ${tool.name}`}
                      onClick={() => onReview(tool)}
                    >
                      <ShieldCheckIcon /> Review
                    </Button>
                  )}
                  {callable && permissions.has(tool.permission) && (
                    <Button
                      variant="outline"
                      size="sm"
                      aria-label={`Try ${tool.name}`}
                      onClick={() => onTry(tool)}
                    >
                      <PlayIcon /> Try
                    </Button>
                  )}
                </div>
              </TableCell>
            </TableRow>
          );
        })}
      </TableBody>
    </Table>
  );
}

function ServerView({ workspace, permissions }: AgentsContext) {
  const { serverId = "" } = useParams();
  const { orgPath } = useOrg();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const canManage = permissions.has("integration:manage");
  const [editing, setEditing] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [reviewing, setReviewing] = useState<McpTool | null>(null);
  const [trying, setTrying] = useState<McpTool | null>(null);
  const back = orgPath(`w/${workspace.slug}/integrations`);
  const server = useQuery({
    queryKey: integrationKeys.server(serverId),
    queryFn: () => integrationsApi.server(serverId),
  });
  const tools = useQuery({
    queryKey: integrationKeys.tools(workspace.id, serverId),
    queryFn: () => integrationsApi.tools(workspace.id, serverId),
  });
  const refresh = async (updated: McpServer) => {
    queryClient.setQueryData(integrationKeys.server(serverId), updated);
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: integrationKeys.toolsRoot(workspace.id) }),
      queryClient.invalidateQueries({ queryKey: integrationKeys.servers(workspace.id) }),
    ]);
  };
  const discover = useMutation({
    mutationFn: () => integrationsApi.discover(serverId),
    onSuccess: async (updated) => {
      await refresh(updated);
      if (updated.status === "unhealthy")
        toastError(new Error(updated.last_error ?? "Discovery failed."), "Discovery failed");
      else
        toastSuccess(
          "Tools refreshed",
          `${updated.tools.total} tool(s), ${updated.tools.pending_review} pending review.`,
        );
    },
    onError: async (error) => {
      toastError(error, "Discovery failed");
      // A failed discovery is recorded as the server's status and last error.
      await queryClient.invalidateQueries({ queryKey: integrationKeys.server(serverId) });
    },
  });
  const check = useMutation({
    mutationFn: () => integrationsApi.check(serverId),
    onSuccess: async (updated) => {
      await refresh(updated);
      if (updated.status === "healthy") toastSuccess("The server is healthy");
      else toastError(new Error(updated.last_error ?? "Unreachable."), "The server is unhealthy");
    },
    onError: (error) => toastError(error),
  });
  const remove = useMutation({
    mutationFn: () => integrationsApi.deleteServer(serverId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: integrationKeys.servers(workspace.id) });
      await queryClient.invalidateQueries({ queryKey: integrationKeys.catalog(workspace.id) });
      toastSuccess("Server deleted", "Its tools can no longer be called.");
      void navigate(back, { replace: true });
    },
    onError: (error) => toastError(error),
  });

  if (server.isPending)
    return (
      <div className="space-y-4" role="status" aria-label="Loading">
        <Skeleton className="h-16" />
        <Skeleton className="h-40" />
        <Skeleton className="h-72" />
      </div>
    );
  if (server.isError)
    return (
      <div className="space-y-4">
        <Button variant="ghost" size="sm" asChild>
          <Link to={back}>
            <ArrowLeftIcon /> Integrations
          </Link>
        </Button>
        <ErrorState error={server.error} onRetry={() => void server.refetch()} />
      </div>
    );
  const data = server.data;
  const busy = discover.isPending || check.isPending;

  return (
    <>
      <PageHeader
        eyebrow={
          <Link to={back} className="inline-flex items-center gap-1 hover:text-foreground">
            <ArrowLeftIcon className="size-3" /> Integrations · {workspace.name}
          </Link>
        }
        title={
          <span className="inline-flex items-center gap-2">
            <PlugIcon className="size-5 text-muted-foreground" /> {data.name}
            <span className="font-mono text-sm font-normal text-muted-foreground">{data.key}</span>
          </span>
        }
        description={data.description || undefined}
        actions={
          <>
            <Button variant="outline" onClick={() => check.mutate()} disabled={busy}>
              <ActivityIcon /> {check.isPending ? "Checking…" : "Check health"}
            </Button>
            {canManage && (
              <>
                <Button variant="outline" onClick={() => discover.mutate()} disabled={busy}>
                  <RefreshCwIcon /> {discover.isPending ? "Refreshing…" : "Refresh tools"}
                </Button>
                <Button variant="outline" onClick={() => setEditing(true)}>
                  <PencilIcon /> Edit
                </Button>
                <Button
                  variant="outline"
                  className="text-destructive"
                  onClick={() => setDeleting(true)}
                >
                  <Trash2Icon /> Delete
                </Button>
              </>
            )}
          </>
        }
      />
      <ServerInfo server={data} />
      <Card className="overflow-hidden">
        <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2">
          <div className="space-y-1">
            <CardTitle>Tools</CardTitle>
            <CardDescription>
              Descriptions and annotations come from the server and are untrusted. A tool can only
              be called once a person reviewed and enabled it.
            </CardDescription>
          </div>
          <ToolCountsSummary server={data} />
        </CardHeader>
        <CardContent className="p-0">
          {tools.isPending ? (
            <TableSkeleton rows={4} columns={5} />
          ) : tools.isError ? (
            <ErrorState error={tools.error} onRetry={() => void tools.refetch()} className="m-4" />
          ) : tools.data.length === 0 ? (
            <EmptyState
              icon={WrenchIcon}
              title="No tools discovered"
              description={
                data.last_error
                  ? "Discovery failed; fix the connection and refresh the tools."
                  : "The server reported no tools. Refresh after it adds some."
              }
              className="m-4 border-0"
            />
          ) : (
            <ToolsTable
              tools={tools.data}
              canManage={canManage}
              permissions={permissions}
              serverEnabled={data.enabled}
              onReview={setReviewing}
              onTry={setTrying}
            />
          )}
        </CardContent>
      </Card>
      {canManage && <EditServerDialog open={editing} onOpenChange={setEditing} server={data} />}
      {reviewing && (
        <ToolReviewDialog
          key={reviewing.id}
          tool={reviewing}
          workspaceId={workspace.id}
          onOpenChange={(open) => !open && setReviewing(null)}
        />
      )}
      {trying && (
        <TryToolDialog
          key={trying.id}
          tool={trying}
          workspaceId={workspace.id}
          onOpenChange={(open) => !open && setTrying(null)}
        />
      )}
      <ConfirmDialog
        open={deleting}
        onOpenChange={setDeleting}
        title={`Delete ${data.name}?`}
        description="Its tools disappear from agents and can no longer be called. Invocation records stay for audit."
        confirmLabel="Delete server"
        destructive
        onConfirm={() => remove.mutateAsync()}
      />
    </>
  );
}

export function ServerDetailPage() {
  return (
    <AgentsWorkspaceGate
      suffix="integrations"
      title="Integrations"
      permission="integration:read"
      deniedDescription="Viewing integrations requires integration:read in this workspace."
    >
      {(context) => <ServerRoute key={context.workspace.id} {...context} />}
    </AgentsWorkspaceGate>
  );
}

function ServerRoute(context: AgentsContext) {
  const { serverId = "" } = useParams();
  return <ServerView key={serverId} {...context} />;
}
