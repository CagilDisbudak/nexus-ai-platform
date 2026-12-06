import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ListTreeIcon } from "lucide-react";
import { useState } from "react";

import { PageHeader } from "@/components/common/page-header";
import { Pager } from "@/components/common/pager";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/common/states";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { type AgentsContext, AgentsWorkspaceGate } from "@/features/agents/agents-gate";
import { ExecutionsTable } from "@/features/agents/execution-parts";
import { EXECUTION_STATUSES, STATUS_LABELS, isTerminal } from "@/features/agents/labels";
import { useOrg } from "@/features/organizations/org-context";
import { type ExecutionStatus, agentKeys, agentsApi } from "@/lib/api/agents";
import { cn } from "@/lib/utils";

const ALL = "all";
const PAGE_SIZE = 25;

function ExecutionsList({ workspace }: AgentsContext) {
  const { orgPath } = useOrg();
  const [status, setStatus] = useState<ExecutionStatus | typeof ALL>(ALL);
  const [offset, setOffset] = useState(0);
  const filters = {
    status: status === ALL ? undefined : status,
    limit: PAGE_SIZE,
    offset,
  };
  const executions = useQuery({
    queryKey: agentKeys.executions(workspace.id, filters),
    queryFn: () => agentsApi.executions(workspace.id, filters),
    placeholderData: keepPreviousData,
    // Keep statuses current while anything listed is still in progress.
    refetchInterval: (query) =>
      query.state.data?.results.some((execution) => !isTerminal(execution.status)) ? 3000 : false,
  });
  const count = executions.data?.count ?? 0;

  return (
    <>
      <PageHeader
        eyebrow={`Workspace · ${workspace.name}`}
        title="Executions"
        description="Top-level agent runs; sub-agent executions are listed inside each run."
      />
      <Card className="overflow-hidden">
        <CardHeader className="flex-col gap-3 sm:flex-row sm:items-end">
          <div className="space-y-1">
            <CardTitle>Runs</CardTitle>
            <CardDescription>Newest first.</CardDescription>
          </div>
          <Select
            value={status}
            onValueChange={(value) => {
              setStatus(value as typeof status);
              setOffset(0);
            }}
          >
            <SelectTrigger className="w-48 sm:ml-auto" aria-label="Filter by status">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={ALL}>All statuses</SelectItem>
              {EXECUTION_STATUSES.map((value) => (
                <SelectItem key={value} value={value}>
                  {STATUS_LABELS[value]}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </CardHeader>
        <CardContent className="p-0">
          {executions.isPending ? (
            <TableSkeleton rows={4} columns={6} />
          ) : executions.isError ? (
            <ErrorState
              error={executions.error}
              onRetry={() => void executions.refetch()}
              className="m-4"
            />
          ) : executions.data.results.length === 0 ? (
            <EmptyState
              icon={ListTreeIcon}
              title={status === ALL ? "No executions yet" : "No executions match"}
              description="Run an agent from the Agents page to start one."
              className="m-4 border-0"
            />
          ) : (
            <>
              <div className={cn(executions.isPlaceholderData && "opacity-60 transition-opacity")}>
                <ExecutionsTable
                  executions={executions.data.results}
                  hrefFor={(execution) => orgPath(`w/${workspace.slug}/executions/${execution.id}`)}
                />
              </div>
              <Pager
                offset={offset}
                pageSize={PAGE_SIZE}
                count={count}
                busy={executions.isFetching}
                onOffsetChange={setOffset}
              />
            </>
          )}
        </CardContent>
      </Card>
    </>
  );
}

export function ExecutionsPage() {
  return (
    <AgentsWorkspaceGate
      suffix="executions"
      title="Executions"
      permission="agent:read"
      deniedDescription="Viewing executions requires agent:read in this workspace."
    >
      {(context) => <ExecutionsList key={context.workspace.id} {...context} />}
    </AgentsWorkspaceGate>
  );
}
