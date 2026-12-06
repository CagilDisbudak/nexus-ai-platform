import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArchiveIcon, ArrowLeftIcon, HistoryIcon, ListTreeIcon, PlayIcon } from "lucide-react";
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
import { AgentVersionDialog } from "@/features/agents/agent-form-dialog";
import { type AgentsContext, AgentsWorkspaceGate } from "@/features/agents/agents-gate";
import { SkillToolWarning } from "@/features/agents/agents-page";
import { ExecutionsTable } from "@/features/agents/execution-parts";
import { TOOL_LABELS, formatUsd } from "@/features/agents/labels";
import { RunAgentDialog } from "@/features/agents/run-agent-dialog";
import { useOrg } from "@/features/organizations/org-context";
import { type Agent, type AgentConfig, agentKeys, agentsApi } from "@/lib/api/agents";
import { toastError, toastSuccess } from "@/lib/toast";
import { formatDateTime, formatRelative } from "@/lib/utils";

function ConfigSummary({ config }: { config: AgentConfig }) {
  const rows: [string, React.ReactNode][] = [
    ["Model", config.model ? <span className="font-mono">{config.model}</span> : "Automatic"],
    ["Temperature", config.temperature ?? 0.2],
    ["Reasoning effort", config.reasoning_effort ?? "Model default"],
    ["Max iterations", config.max_iterations ?? 8],
    ["Timeout", `${config.timeout_seconds ?? 300} s`],
    ["Max output tokens", (config.max_output_tokens ?? 1024).toLocaleString("en")],
    [
      "Sub-agents",
      config.sub_agents?.length ? (
        <span className="font-mono">{config.sub_agents.join(", ")}</span>
      ) : (
        "None"
      ),
    ],
    [
      "MCP tools",
      config.mcp_tools?.length ? (
        <span className="font-mono">{config.mcp_tools.join(", ")}</span>
      ) : (
        "None"
      ),
    ],
    ["Skills", config.skills?.length ? `${config.skills.length} pinned version(s)` : "None"],
    [
      "Knowledge bases",
      config.knowledge_base_ids?.length
        ? `${config.knowledge_base_ids.length} selected`
        : "All in the workspace",
    ],
    [
      "Memory",
      config.memory?.recall_at_start
        ? `Recalls up to ${config.memory.max_recalled ?? 5} approved memories`
        : "Recalls on request only",
    ],
    ["Token budget", config.token_budget ? config.token_budget.toLocaleString("en") : "No limit"],
    ["Cost budget", config.cost_budget_usd ? formatUsd(config.cost_budget_usd) : "No limit"],
    ["Output schema", config.output_schema ? "JSON Schema enforced" : "Free text"],
  ];
  return (
    <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2 lg:grid-cols-3">
      {rows.map(([label, value]) => (
        <div key={label}>
          <dt className="text-xs text-muted-foreground">{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function AgentDetail({ workspace, permissions }: AgentsContext) {
  const { agentId = "" } = useParams();
  const { orgPath } = useOrg();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const canConfigure = permissions.has("agent:configure");
  const canExecute = permissions.has("agent:execute");
  const [running, setRunning] = useState(false);
  const [versioning, setVersioning] = useState(false);
  const [archiving, setArchiving] = useState(false);
  const back = orgPath(`w/${workspace.slug}/agents`);

  const agent = useQuery({
    queryKey: agentKeys.agent(agentId),
    queryFn: () => agentsApi.agent(agentId),
  });
  const versions = useQuery({
    queryKey: agentKeys.versions(agentId),
    queryFn: () => agentsApi.versions(agentId),
    enabled: agent.isSuccess,
  });
  const filters = { agent_id: agentId, limit: 10 };
  const executions = useQuery({
    queryKey: agentKeys.executions(workspace.id, filters),
    queryFn: () => agentsApi.executions(workspace.id, filters),
    enabled: agent.isSuccess,
  });
  const archive = useMutation({
    mutationFn: (target: Agent) => agentsApi.archiveAgent(target.id),
    onSuccess: async (_, target) => {
      await queryClient.invalidateQueries({ queryKey: agentKeys.agents(workspace.id) });
      toastSuccess("Agent archived", `${target.name}; its executions stay available.`);
      void navigate(back);
    },
    onError: (error) => toastError(error),
  });

  if (agent.isPending)
    return (
      <div className="space-y-4" role="status" aria-label="Loading">
        <Skeleton className="h-16" />
        <Skeleton className="h-72" />
      </div>
    );
  if (agent.isError)
    return (
      <div className="space-y-4">
        <Button variant="ghost" size="sm" asChild>
          <Link to={back}>
            <ArrowLeftIcon /> Agents
          </Link>
        </Button>
        <ErrorState error={agent.error} onRetry={() => void agent.refetch()} />
      </div>
    );
  const data = agent.data;
  const tools = data.effective_tools?.tools ?? [];

  return (
    <>
      <PageHeader
        eyebrow={
          <Link to={back} className="inline-flex items-center gap-1 hover:text-foreground">
            <ArrowLeftIcon className="size-3" /> Agents · {workspace.name}
          </Link>
        }
        title={data.name}
        description={data.description || undefined}
        actions={
          <>
            {canConfigure && (
              <>
                <Button variant="outline" onClick={() => setArchiving(true)}>
                  <ArchiveIcon /> Archive
                </Button>
                <Button variant="outline" onClick={() => setVersioning(true)}>
                  <HistoryIcon /> New version
                </Button>
              </>
            )}
            {canExecute && data.current_version && (
              <Button onClick={() => setRunning(true)}>
                <PlayIcon /> Run
              </Button>
            )}
          </>
        }
      />
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-mono text-muted-foreground">{data.key}</span>
        <Badge variant="secondary">v{data.current_version?.version ?? "—"}</Badge>
        {tools.map((tool) => (
          <Badge key={tool} variant="outline">
            {TOOL_LABELS[tool] ?? tool}
          </Badge>
        ))}
        {tools.length === 0 && <span className="text-muted-foreground">No tools</span>}
      </div>
      <SkillToolWarning agent={data} />

      {data.current_version && (
        <Card>
          <CardHeader>
            <CardTitle>Current configuration</CardTitle>
            <CardDescription>Version {data.current_version.version}</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <ConfigSummary config={data.current_version.config} />
            <details className="text-sm">
              <summary className="cursor-pointer text-muted-foreground hover:text-foreground">
                System prompt
              </summary>
              <pre className="mt-2 max-h-72 overflow-auto rounded-md bg-muted p-3 text-xs whitespace-pre-wrap">
                {data.current_version.config.system_prompt}
              </pre>
            </details>
          </CardContent>
        </Card>
      )}

      <div className="grid gap-4 xl:grid-cols-[2fr_1fr]">
        <Card className="overflow-hidden">
          <CardHeader>
            <CardTitle>Recent executions</CardTitle>
          </CardHeader>
          <CardContent className="p-0">
            {executions.isPending ? (
              <TableSkeleton rows={3} columns={5} />
            ) : executions.isError ? (
              <ErrorState
                error={executions.error}
                onRetry={() => void executions.refetch()}
                className="m-4"
              />
            ) : executions.data.results.length === 0 ? (
              <EmptyState
                icon={ListTreeIcon}
                title="Not run yet"
                description={canExecute ? "Run the agent to see its executions here." : undefined}
                className="m-4 border-0"
              />
            ) : (
              <ExecutionsTable
                executions={executions.data.results}
                showAgent={false}
                hrefFor={(execution) => orgPath(`w/${workspace.slug}/executions/${execution.id}`)}
              />
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Versions</CardTitle>
            <CardDescription>Immutable; executions record the version they used.</CardDescription>
          </CardHeader>
          <CardContent>
            {versions.isPending ? (
              <Skeleton className="h-24" />
            ) : versions.isError ? (
              <ErrorState error={versions.error} onRetry={() => void versions.refetch()} />
            ) : (
              <ol aria-label="Agent versions" className="space-y-3">
                {versions.data.map((version) => (
                  <li key={version.id} className="space-y-1 border-b pb-3 text-sm last:border-0">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-medium">Version {version.version}</span>
                      <span
                        className="text-xs text-muted-foreground"
                        title={formatDateTime(version.created_at)}
                      >
                        {formatRelative(version.created_at)}
                      </span>
                    </div>
                    {version.notes && <p className="text-muted-foreground">{version.notes}</p>}
                    <details className="text-xs">
                      <summary className="cursor-pointer text-muted-foreground hover:text-foreground">
                        Configuration
                      </summary>
                      <pre className="mt-1 max-h-64 overflow-auto rounded-md bg-muted p-2 font-mono text-[11px] whitespace-pre-wrap">
                        {JSON.stringify(version.config, null, 2)}
                      </pre>
                    </details>
                  </li>
                ))}
              </ol>
            )}
          </CardContent>
        </Card>
      </div>

      {running && (
        <RunAgentDialog
          open
          onOpenChange={setRunning}
          agent={data}
          workspace={workspace}
          canReadRepositories={permissions.has("repository:read")}
        />
      )}
      <AgentVersionDialog
        open={versioning}
        onOpenChange={setVersioning}
        agent={data}
        canReadKnowledge={permissions.has("knowledge:read")}
        canReadIntegrations={permissions.has("integration:read")}
      />
      <ConfirmDialog
        open={archiving}
        onOpenChange={setArchiving}
        title={`Archive ${data.name}?`}
        description="It can no longer be run or used as a sub-agent. Its versions and executions stay available for audit."
        confirmLabel="Archive agent"
        destructive
        onConfirm={() => archive.mutateAsync(data)}
      />
    </>
  );
}

export function AgentDetailPage() {
  return (
    <AgentsWorkspaceGate
      suffix="agents"
      title="Agents"
      permission="agent:read"
      deniedDescription="Viewing agents requires agent:read in this workspace."
    >
      {(context) => <AgentDetail key={context.workspace.id} {...context} />}
    </AgentsWorkspaceGate>
  );
}
