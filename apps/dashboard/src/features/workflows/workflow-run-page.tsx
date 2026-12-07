import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PauseIcon, PlayIcon, SquareIcon } from "lucide-react";
import { lazy, Suspense, useMemo, useState } from "react";
import { Link, useParams } from "react-router";

import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { PageHeader } from "@/components/common/page-header";
import { ErrorState } from "@/components/common/states";
import { TabList } from "@/components/common/tab-list";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useOrg } from "@/features/organizations/org-context";
import { nodeStates } from "@/features/workflows/graph";
import { RUN_STATUS } from "@/features/workflows/labels";
import { WorkflowCanvas } from "@/features/workflows/workflow-canvas";
import { type WorkflowContext, WorkflowGate } from "@/features/workflows/workflow-gate";
import { workflowKeys, workflowsApi } from "@/lib/api/workflows";
import { toastError } from "@/lib/toast";
import { formatDateTime, shortId } from "@/lib/utils";

const BpmnViewer = lazy(async () => ({
  default: (await import("@/features/workflows/bpmn-viewer")).BpmnViewer,
}));

function text(value: unknown): string {
  return typeof value === "string" || typeof value === "number" ? String(value) : "";
}

export function WorkflowRunPage() {
  return (
    <WorkflowGate suffix="workflows" title="Workflow run">
      {(context) => <RunView {...context} />}
    </WorkflowGate>
  );
}

function RunView({ workspace, permissions }: WorkflowContext) {
  const { runId = "" } = useParams();
  const { orgPath } = useOrg();
  const queryClient = useQueryClient();
  const [view, setView] = useState<"graph" | "bpmn">("graph");
  const [cancelling, setCancelling] = useState(false);
  const run = useQuery({
    queryKey: workflowKeys.run(runId),
    queryFn: () => workflowsApi.run(workspace.id, runId),
    refetchInterval: (query) =>
      query.state.data?.status === "running" || query.state.data?.status === "suspended"
        ? 3000
        : false,
  });
  const catalog = useQuery({
    queryKey: workflowKeys.catalog(workspace.id),
    queryFn: () => workflowsApi.catalog(workspace.id),
    staleTime: 5 * 60_000,
  });
  const versions = useQuery({
    queryKey: workflowKeys.versions(run.data?.workflow_id ?? ""),
    queryFn: () => workflowsApi.versions(workspace.id, run.data?.workflow_id ?? ""),
    enabled: view === "bpmn" && Boolean(run.data),
  });
  const act = useMutation({
    mutationFn: (action: "pause" | "resume") => workflowsApi.act(workspace.id, runId, action),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: workflowKeys.run(runId) }),
    onError: (error) => toastError(error),
  });
  const failedNode =
    run.data?.error && typeof run.data.error.node === "string" ? run.data.error.node : null;
  const states = useMemo(
    () =>
      nodeStates(
        run.data?.activities,
        (run.data?.graph?.nodes ?? []).map((node) => node.id),
        failedNode,
      ),
    [run.data, failedNode],
  );

  if (run.isPending || catalog.isPending)
    return (
      <div className="space-y-4" role="status" aria-label="Loading">
        <Skeleton className="h-16" />
        <Skeleton className="h-[560px]" />
      </div>
    );
  if (run.isError) return <ErrorState error={run.error} onRetry={() => void run.refetch()} />;
  if (catalog.isError)
    return <ErrorState error={catalog.error} onRetry={() => void catalog.refetch()} />;
  const data = run.data;
  const status = RUN_STATUS[data.status];
  const canExecute = permissions.has("workflow:execute");
  const active = data.status === "running" || data.status === "suspended";
  const bpmn = versions.data?.find((version) => version.number === data.version)?.bpmn;
  // Sequence flows are transitions, not steps; the timeline lists the steps.
  const steps = (data.activities ?? []).filter((activity) => activity.type !== "sequenceFlow");
  const compensations = Array.isArray(data.error?.compensations)
    ? (data.error.compensations as Record<string, string>[])
    : [];
  return (
    <>
      <PageHeader
        eyebrow={
          <Link
            to={orgPath(`w/${workspace.slug}/workflows/${data.workflow_id}`)}
            className="hover:underline"
          >
            Workflow · version {data.version}
          </Link>
        }
        title={`Run ${shortId(data.id)}`}
        actions={
          <>
            <Badge variant={status.variant}>{status.label}</Badge>
            {canExecute && data.status === "running" && (
              <Button
                variant="outline"
                disabled={act.isPending}
                onClick={() => act.mutate("pause")}
              >
                <PauseIcon /> Pause
              </Button>
            )}
            {canExecute && data.status === "suspended" && (
              <Button
                variant="outline"
                disabled={act.isPending}
                onClick={() => act.mutate("resume")}
              >
                <PlayIcon /> Resume
              </Button>
            )}
            {canExecute && active && (
              <Button variant="destructive" onClick={() => setCancelling(true)}>
                <SquareIcon /> Cancel
              </Button>
            )}
          </>
        }
      />
      <div className="mt-4 grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className="space-y-3">
          <TabList
            label="Run views"
            idPrefix="run"
            value={view}
            onChange={setView}
            tabs={[
              { value: "graph", label: "Workflow" },
              { value: "bpmn", label: "BPMN" },
            ]}
          />
          {view === "graph" ? (
            <WorkflowCanvas
              graph={data.graph ?? { nodes: [], edges: [] }}
              catalog={catalog.data.nodes}
              states={states}
            />
          ) : versions.isError ? (
            <ErrorState error={versions.error} />
          ) : bpmn ? (
            <Suspense fallback={<Skeleton className="h-[560px]" />}>
              <BpmnViewer xml={bpmn} activities={data.activities} />
            </Suspense>
          ) : (
            <Skeleton className="h-[560px]" />
          )}
        </div>
        <div className="space-y-4">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Details</CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-sm">
              <p>Started {formatDateTime(data.started_at)}</p>
              {data.ended_at && <p>Ended {formatDateTime(data.ended_at)}</p>}
              {data.cancel_reason && <p>Cancelled: {data.cancel_reason}</p>}
              <details>
                <summary className="cursor-pointer text-muted-foreground">Inputs</summary>
                <pre className="mt-1 overflow-auto rounded bg-muted p-2 font-mono text-xs">
                  {JSON.stringify(data.inputs, null, 2)}
                </pre>
              </details>
              {Object.keys(data.outputs).length > 0 && (
                <details open>
                  <summary className="cursor-pointer text-muted-foreground">Outputs</summary>
                  <pre className="mt-1 overflow-auto rounded bg-muted p-2 font-mono text-xs">
                    {JSON.stringify(data.outputs, null, 2)}
                  </pre>
                </details>
              )}
            </CardContent>
          </Card>
          {data.error && (
            <Card className="border-destructive/40">
              <CardHeader>
                <CardTitle className="text-base text-destructive">
                  Failed at {text(data.error.node) || "?"}
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-2 text-sm">
                <p>
                  <code>{text(data.error.code)}</code> {text(data.error.message)}
                </p>
                {compensations.length > 0 && (
                  <div>
                    <p className="font-medium">Compensation</p>
                    <ul className="space-y-1">
                      {compensations.map((item, index) => (
                        <li key={index} className="flex flex-wrap items-center gap-1.5">
                          <Badge
                            variant={
                              item.status === "compensated"
                                ? "success"
                                : item.status === "irreversible_reported"
                                  ? "warning"
                                  : "destructive"
                            }
                          >
                            {item.status === "irreversible_reported"
                              ? "cannot be undone"
                              : item.status}
                          </Badge>
                          <span>{item.description}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </CardContent>
            </Card>
          )}
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Timeline</CardTitle>
            </CardHeader>
            <CardContent>
              {steps.length === 0 ? (
                <p className="text-sm text-muted-foreground">No activity recorded yet.</p>
              ) : (
                <ol className="space-y-1.5 text-sm" aria-label="Activities">
                  {steps.map((activity, index) => (
                    <li
                      key={`${activity.id}-${index}`}
                      className="flex items-start justify-between gap-2"
                    >
                      <span>
                        {activity.name ?? activity.id}
                        <span className="block text-xs text-muted-foreground">{activity.type}</span>
                      </span>
                      <Badge variant={activity.ended_at ? "success" : "info"}>
                        {activity.ended_at ? "done" : "active"}
                      </Badge>
                    </li>
                  ))}
                </ol>
              )}
            </CardContent>
          </Card>
        </div>
      </div>
      <ConfirmDialog
        open={cancelling}
        onOpenChange={setCancelling}
        title="Cancel this run?"
        description="The process stops in the workflow engine. Work already done is not undone automatically."
        confirmLabel="Cancel run"
        destructive
        onConfirm={async () => {
          await workflowsApi.act(workspace.id, runId, "cancel", "Cancelled from the dashboard.");
          await queryClient.invalidateQueries({ queryKey: workflowKeys.run(runId) });
        }}
      />
    </>
  );
}
