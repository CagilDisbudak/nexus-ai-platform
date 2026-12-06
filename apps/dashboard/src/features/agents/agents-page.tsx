import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BotIcon,
  GitPullRequestIcon,
  PackagePlusIcon,
  PlayIcon,
  PlusIcon,
  TriangleAlertIcon,
} from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { PageHeader } from "@/components/common/page-header";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { AgentFormDialog } from "@/features/agents/agent-form-dialog";
import { type AgentsContext, AgentsWorkspaceGate } from "@/features/agents/agents-gate";
import { TOOL_LABELS } from "@/features/agents/labels";
import { RunAgentDialog } from "@/features/agents/run-agent-dialog";
import { useOrg } from "@/features/organizations/org-context";
import { type Agent, type AgentSet, agentKeys, agentsApi } from "@/lib/api/agents";
import { toastError, toastSuccess } from "@/lib/toast";
import { formatRelative } from "@/lib/utils";

export function SkillToolWarning({ agent }: { agent: Agent }) {
  const ungranted = agent.effective_tools?.requested_by_skills_but_not_granted ?? [];
  if (ungranted.length === 0) return null;
  return (
    <p className="flex items-start gap-1.5 text-xs text-warning">
      <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" />
      <span>
        Skills ask for {ungranted.map((tool) => TOOL_LABELS[tool] ?? tool).join(", ")}, which this
        agent does not have. Skills cannot grant tools; these calls will be refused.
      </span>
    </p>
  );
}

function AgentCard({
  agent,
  href,
  canExecute,
  onRun,
}: {
  agent: Agent;
  href: string;
  canExecute: boolean;
  onRun: () => void;
}) {
  const tools = agent.effective_tools?.tools ?? [];
  const version = agent.current_version;
  return (
    <Card className="flex flex-col">
      <CardHeader className="flex-col justify-start gap-1">
        <CardTitle className="flex items-center gap-2 text-base">
          <Link to={href} className="hover:underline focus-visible:underline">
            {agent.name}
          </Link>
          <span className="font-mono text-xs font-normal text-muted-foreground">{agent.key}</span>
        </CardTitle>
        {agent.description && (
          <CardDescription className="line-clamp-2">{agent.description}</CardDescription>
        )}
      </CardHeader>
      <CardContent className="mt-auto space-y-3">
        <div className="flex flex-wrap gap-1">
          {tools.length === 0 ? (
            <span className="text-xs text-muted-foreground">No tools</span>
          ) : (
            tools.map((tool) => (
              <Badge key={tool} variant="outline">
                {TOOL_LABELS[tool] ?? tool}
              </Badge>
            ))
          )}
        </div>
        {version && version.config.sub_agents && version.config.sub_agents.length > 0 && (
          <p className="text-xs text-muted-foreground">
            Delegates to <span className="font-mono">{version.config.sub_agents.join(", ")}</span>
          </p>
        )}
        <SkillToolWarning agent={agent} />
        <div className="flex items-center justify-between gap-2 border-t pt-3">
          <span className="text-xs text-muted-foreground">
            v{version?.version ?? "—"} · updated {formatRelative(agent.updated_at)}
          </span>
          <div className="flex gap-1">
            <Button variant="outline" size="sm" asChild>
              <Link to={href}>Open</Link>
            </Button>
            {canExecute && (
              <Button size="sm" onClick={onRun} aria-label={`Run ${agent.name}`}>
                <PlayIcon /> Run
              </Button>
            )}
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

function AgentsList({ workspace, permissions }: AgentsContext) {
  const { orgPath } = useOrg();
  const queryClient = useQueryClient();
  const canConfigure = permissions.has("agent:configure");
  const canExecute = permissions.has("agent:execute");
  const [creating, setCreating] = useState(false);
  const [running, setRunning] = useState<Agent | null>(null);
  const agents = useQuery({
    queryKey: agentKeys.agents(workspace.id),
    queryFn: () => agentsApi.agents(workspace.id),
  });
  const install = useMutation({
    mutationFn: (set: AgentSet) => agentsApi.installDefaults(workspace.id, set),
    onSuccess: async (installed, set) => {
      await queryClient.invalidateQueries({ queryKey: agentKeys.agents(workspace.id) });
      const what = set === "sdlc" ? "SDLC agents" : "Default agents";
      if (installed.length === 0)
        toastSuccess(`${what} are already installed`, "Nothing was changed.");
      else toastSuccess(`${what} installed`, installed.map((agent) => agent.name).join(", "));
    },
    onError: (error) => toastError(error),
  });
  const installing = install.isPending ? install.variables : null;
  const actions = canConfigure ? (
    <>
      <Button variant="outline" onClick={() => install.mutate("core")} disabled={install.isPending}>
        <PackagePlusIcon /> {installing === "core" ? "Installing…" : "Install default agents"}
      </Button>
      <Button
        variant="outline"
        onClick={() => install.mutate("sdlc")}
        disabled={install.isPending}
        title="The Agentic SDLC lead and its Code Intelligence, Architect, Developer, QA, Security, Reviewer, and Documentation agents"
      >
        <GitPullRequestIcon /> {installing === "sdlc" ? "Installing…" : "Install SDLC agents"}
      </Button>
      <Button onClick={() => setCreating(true)}>
        <PlusIcon /> Create agent
      </Button>
    </>
  ) : undefined;

  return (
    <>
      <PageHeader
        eyebrow={`Workspace · ${workspace.name}`}
        title="Agents"
        description="Versioned agents that plan, use tools with your permissions, delegate to sub-agents, and leave an auditable timeline."
        actions={actions}
      />
      {agents.isPending ? (
        <div
          className="grid gap-4 md:grid-cols-2 xl:grid-cols-3"
          role="status"
          aria-label="Loading"
        >
          {[0, 1, 2].map((index) => (
            <Skeleton key={index} className="h-48" />
          ))}
        </div>
      ) : agents.isError ? (
        <ErrorState error={agents.error} onRetry={() => void agents.refetch()} />
      ) : agents.data.length === 0 ? (
        <EmptyState
          icon={BotIcon}
          title="No agents yet"
          description={
            canConfigure
              ? "Install the default Research and Supervisor agents, the Agentic SDLC agents, or create your own."
              : "Agents appear here once someone with agent:configure creates them."
          }
          action={actions ? <div className="flex gap-2">{actions}</div> : undefined}
        />
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {agents.data.map((agent) => (
            <AgentCard
              key={agent.id}
              agent={agent}
              href={orgPath(`w/${workspace.slug}/agents/${agent.id}`)}
              canExecute={canExecute}
              onRun={() => setRunning(agent)}
            />
          ))}
        </div>
      )}
      <AgentFormDialog
        open={creating}
        onOpenChange={setCreating}
        workspaceId={workspace.id}
        canReadKnowledge={permissions.has("knowledge:read")}
        canReadIntegrations={permissions.has("integration:read")}
      />
      {running && (
        <RunAgentDialog
          open
          onOpenChange={(open) => !open && setRunning(null)}
          agent={running}
          workspace={workspace}
          canReadRepositories={permissions.has("repository:read")}
        />
      )}
    </>
  );
}

export function AgentsPage() {
  return (
    <AgentsWorkspaceGate
      suffix="agents"
      title="Agents"
      permission="agent:read"
      deniedDescription="Viewing agents requires agent:read in this workspace."
    >
      {(context) => <AgentsList key={context.workspace.id} {...context} />}
    </AgentsWorkspaceGate>
  );
}
