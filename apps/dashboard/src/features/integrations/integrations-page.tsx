import { useQuery } from "@tanstack/react-query";
import { PlugIcon, PlusIcon } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";

import { PageHeader } from "@/components/common/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { type AgentsContext, AgentsWorkspaceGate } from "@/features/agents/agents-gate";
import { InvocationsTable } from "@/features/integrations/invocations-table";
import { TRANSPORT_LABELS } from "@/features/integrations/labels";
import { ServerStatusBadge, ToolCountsSummary } from "@/features/integrations/parts";
import { AddServerDialog } from "@/features/integrations/server-form-dialog";
import { useOrg } from "@/features/organizations/org-context";
import { type McpServer, integrationKeys, integrationsApi } from "@/lib/api/integrations";
import { cn, formatDateTime, formatRelative } from "@/lib/utils";

type Tab = "servers" | "invocations";

function ServersTable({
  servers,
  hrefFor,
}: {
  servers: McpServer[];
  hrefFor: (id: string) => string;
}) {
  return (
    <Table aria-label="MCP servers">
      <TableHeader>
        <TableRow className="hover:bg-transparent">
          <TableHead>Server</TableHead>
          <TableHead>Transport</TableHead>
          <TableHead>Status</TableHead>
          <TableHead>Tools</TableHead>
          <TableHead>Last checked</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {servers.map((server) => (
          <TableRow key={server.id}>
            <TableCell className="max-w-80">
              <Link
                to={hrefFor(server.id)}
                className="font-medium hover:underline focus-visible:underline"
              >
                {server.name}
              </Link>
              <span className="ml-2 font-mono text-xs text-muted-foreground">{server.key}</span>
              {!server.enabled && (
                <Badge variant="secondary" className="ml-2">
                  Disabled
                </Badge>
              )}
              {server.description && (
                <p className="line-clamp-2 text-xs text-muted-foreground">{server.description}</p>
              )}
            </TableCell>
            <TableCell className="max-w-64 text-xs">
              <p>{TRANSPORT_LABELS[server.transport] ?? server.transport}</p>
              <p className="truncate font-mono text-[11px] text-muted-foreground">
                {server.url ?? server.stdio_server}
              </p>
            </TableCell>
            <TableCell className="max-w-64">
              <ServerStatusBadge status={server.status} />
              {server.last_error && (
                <p className="mt-1 line-clamp-2 text-xs text-destructive" title={server.last_error}>
                  {server.last_error}
                </p>
              )}
            </TableCell>
            <TableCell>
              <ToolCountsSummary server={server} />
            </TableCell>
            <TableCell
              className="whitespace-nowrap text-muted-foreground"
              title={formatDateTime(server.last_checked_at)}
            >
              {formatRelative(server.last_checked_at)}
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function IntegrationsView({ workspace, permissions }: AgentsContext) {
  const { orgPath } = useOrg();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const [adding, setAdding] = useState(false);
  const canManage = permissions.has("integration:manage");
  const tab: Tab = params.get("tab") === "invocations" ? "invocations" : "servers";
  const servers = useQuery({
    queryKey: integrationKeys.servers(workspace.id),
    queryFn: () => integrationsApi.servers(workspace.id),
  });
  const hrefFor = (id: string) => orgPath(`w/${workspace.slug}/integrations/${id}`);
  const tabs: { value: Tab; label: string }[] = [
    { value: "servers", label: "Servers" },
    { value: "invocations", label: "Invocation history" },
  ];
  const addButton = canManage ? (
    <Button onClick={() => setAdding(true)}>
      <PlusIcon /> Add server
    </Button>
  ) : undefined;

  return (
    <>
      <PageHeader
        eyebrow={`Workspace · ${workspace.name}`}
        title="Integrations"
        description="MCP servers and their tools. Every call, from a person or an agent, goes through the hub's permission, schema, and approval checks."
        actions={addButton}
      />
      <div
        role="tablist"
        aria-label="Integration views"
        className="inline-flex rounded-md border p-0.5"
      >
        {tabs.map((item) => (
          <button
            key={item.value}
            type="button"
            role="tab"
            id={`integrations-tab-${item.value}`}
            aria-selected={tab === item.value}
            aria-controls={`integrations-panel-${item.value}`}
            onClick={() =>
              setParams(item.value === "invocations" ? { tab: "invocations" } : {}, {
                replace: true,
              })
            }
            className={cn(
              "rounded-[5px] px-3 py-1 text-sm transition-colors",
              tab === item.value
                ? "bg-secondary font-medium text-secondary-foreground"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            {item.label}
          </button>
        ))}
      </div>
      <div
        role="tabpanel"
        id={`integrations-panel-${tab}`}
        aria-labelledby={`integrations-tab-${tab}`}
      >
        {tab === "invocations" ? (
          <InvocationsTable workspace={workspace} />
        ) : (
          <Card className="overflow-hidden">
            {servers.isPending ? (
              <TableSkeleton rows={3} columns={5} />
            ) : servers.isError ? (
              <ErrorState
                error={servers.error}
                onRetry={() => void servers.refetch()}
                className="m-4"
              />
            ) : servers.data.length === 0 ? (
              <EmptyState
                icon={PlugIcon}
                title="No MCP servers yet"
                description={
                  canManage
                    ? "Add a Streamable HTTP server by URL, or an operator-approved stdio server."
                    : "Servers appear here once someone with integration:manage adds them."
                }
                action={addButton}
                className="m-4 border-0"
              />
            ) : (
              <ServersTable servers={servers.data} hrefFor={hrefFor} />
            )}
          </Card>
        )}
      </div>
      <AddServerDialog
        open={adding}
        onOpenChange={setAdding}
        workspaceId={workspace.id}
        onCreated={(server) => void navigate(hrefFor(server.id))}
      />
    </>
  );
}

export function IntegrationsPage() {
  return (
    <AgentsWorkspaceGate
      suffix="integrations"
      title="Integrations"
      permission="integration:read"
      deniedDescription="Viewing integrations requires integration:read in this workspace."
    >
      {(context) => <IntegrationsView key={context.workspace.id} {...context} />}
    </AgentsWorkspaceGate>
  );
}
