import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeftIcon,
  BotIcon,
  FileTextIcon,
  PauseIcon,
  PlayIcon,
  RotateCcwIcon,
  ShieldAlertIcon,
  SquareIcon,
} from "lucide-react";
import { useState } from "react";
import type * as React from "react";
import { Link, useParams } from "react-router";

import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { PageHeader } from "@/components/common/page-header";
import { ErrorState } from "@/components/common/states";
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
import { ExecutionStatusBadge } from "@/features/agents/execution-parts";
import { SdlcWorkspacePanel } from "@/features/agents/sdlc/sdlc-workspace";
import type { TimelineEntry } from "@/features/agents/execution-stream";
import { ExecutionTimeline } from "@/features/agents/execution-timeline";
import { useExecutionTimeline } from "@/features/agents/use-execution-timeline";
import {
  TOOL_LABELS,
  availableCommands,
  formatUsd,
  isFailureCode,
  isTerminal,
} from "@/features/agents/labels";
import { useOrg } from "@/features/organizations/org-context";
import {
  type ExecutionCommand,
  type ExecutionDetail,
  agentKeys,
  agentsApi,
} from "@/lib/api/agents";
import { toastError, toastSuccess } from "@/lib/toast";
import { formatDateTime, formatRelative, shortId } from "@/lib/utils";

// Events after which the execution's stored state (status, usage, invocations) has changed.
const REFRESHING_EVENTS = new Set([
  "status",
  "model_response",
  "tool_result",
  "delegated",
  "final_answer",
  "approval_requested",
  "approval_decided",
]);

/**
 * Approval requests the execution tree is waiting for: calls of this execution in `waiting_approval`,
 * plus requests announced on the timeline (which covers sub-agents) that were not decided yet.
 */
function pendingApprovals(
  execution: ExecutionDetail,
  entries: TimelineEntry[],
): { id: string; tool: string }[] {
  const pending = new Map<string, string>();
  for (const invocation of execution.tool_invocations) {
    if (invocation.status === "waiting_approval" && invocation.approval_id)
      pending.set(invocation.approval_id, invocation.tool);
  }
  for (const entry of entries) {
    if (entry.type === "approval_requested" && typeof entry.payload.approval_id === "string")
      pending.set(
        entry.payload.approval_id,
        typeof entry.payload.tool === "string" ? entry.payload.tool : "",
      );
    if (entry.type === "approval_decided" && Array.isArray(entry.payload.approvals))
      for (const id of entry.payload.approvals) if (typeof id === "string") pending.delete(id);
  }
  return [...pending].map(([id, tool]) => ({ id, tool }));
}

function WaitingForApproval({
  approvals,
  hrefFor,
  centerHref,
}: {
  approvals: { id: string; tool: string }[];
  hrefFor: (id: string) => string;
  centerHref: string;
}) {
  return (
    <div
      role="status"
      data-testid="waiting-for-approval"
      className="flex gap-3 rounded-md border border-warning/40 bg-warning/10 px-4 py-3 text-sm"
    >
      <ShieldAlertIcon className="mt-0.5 size-4 shrink-0 text-warning" />
      <div className="space-y-1.5">
        <p className="font-medium">Waiting for approval</p>
        <p className="text-muted-foreground">
          The run stopped before a sensitive tool call and released its worker. It continues
          automatically once an approver decides; a rejection is reported to the agent with the
          approver's comment.
        </p>
        {approvals.length > 0 ? (
          <ul className="space-y-0.5" aria-label="Pending approvals">
            {approvals.map((approval) => (
              <li key={approval.id}>
                <Link to={hrefFor(approval.id)} className="underline-offset-2 hover:underline">
                  Open approval request{approval.tool ? ` for ${approval.tool}` : ""} (
                  {shortId(approval.id)})
                </Link>
              </li>
            ))}
          </ul>
        ) : (
          <Link to={centerHref} className="underline-offset-2 hover:underline">
            Open the approval center
          </Link>
        )}
      </div>
    </div>
  );
}

const COMMANDS: Record<
  ExecutionCommand,
  { label: string; icon: React.ComponentType; done: string; variant: "outline" | "default" }
> = {
  pause: { label: "Pause", icon: PauseIcon, done: "Pause requested", variant: "outline" },
  resume: { label: "Resume", icon: PlayIcon, done: "Execution resumed", variant: "default" },
  retry: { label: "Retry", icon: RotateCcwIcon, done: "Retry queued", variant: "default" },
  cancel: { label: "Cancel", icon: SquareIcon, done: "Cancellation requested", variant: "outline" },
};

function Stat({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="tabular-nums">{children}</dd>
    </div>
  );
}

function UsageCard({ execution }: { execution: ExecutionDetail }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Usage and limits</CardTitle>
        <CardDescription>Budgets apply to the whole execution tree.</CardDescription>
      </CardHeader>
      <CardContent>
        <dl className="grid grid-cols-2 gap-3 text-sm">
          <Stat label="Tokens">
            {execution.tokens_used.toLocaleString("en")}
            {execution.token_budget && (
              <span className="text-muted-foreground">
                {" "}
                / {execution.token_budget.toLocaleString("en")}
              </span>
            )}
          </Stat>
          <Stat label="Cost">
            {formatUsd(execution.cost_usd)}
            {execution.cost_budget_usd && (
              <span className="text-muted-foreground">
                {" "}
                / {formatUsd(execution.cost_budget_usd)}
              </span>
            )}
          </Stat>
          <Stat label="Iterations">{execution.iterations}</Stat>
          <Stat label="Attempts">{execution.attempts}</Stat>
          <Stat label="Started">{formatDateTime(execution.started_at)}</Stat>
          <Stat label={execution.completed_at ? "Finished" : "Deadline"}>
            {formatDateTime(execution.completed_at ?? execution.deadline_at)}
          </Stat>
        </dl>
      </CardContent>
    </Card>
  );
}

function ToolInvocations({
  execution,
  approvalHref,
}: {
  execution: ExecutionDetail;
  approvalHref: (id: string) => string;
}) {
  if (execution.tool_invocations.length === 0) return null;
  return (
    <Card className="overflow-hidden">
      <CardHeader>
        <CardTitle>Tool calls</CardTitle>
        <CardDescription>
          Each call was re-authorized with the requester's permissions.
        </CardDescription>
      </CardHeader>
      <CardContent className="p-0">
        <Table>
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead>Tool</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>When</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {execution.tool_invocations.map((invocation) => (
              <TableRow key={invocation.id}>
                <TableCell className="max-w-80 align-top">
                  <span className="font-medium">
                    {TOOL_LABELS[invocation.tool] ?? invocation.tool}
                  </span>
                  {invocation.side_effect && (
                    <Badge variant="outline" className="ml-2">
                      Side effect
                    </Badge>
                  )}
                  {invocation.error && (
                    <p className="text-xs text-destructive">{invocation.error}</p>
                  )}
                  {invocation.approval_id && (
                    <Link
                      to={approvalHref(invocation.approval_id)}
                      className="block text-xs underline-offset-2 hover:underline"
                    >
                      {invocation.status === "waiting_approval"
                        ? "Waiting for approval"
                        : "Approval"}{" "}
                      {shortId(invocation.approval_id)}
                    </Link>
                  )}
                  <details className="text-xs">
                    <summary className="cursor-pointer text-muted-foreground hover:text-foreground">
                      Arguments and result
                    </summary>
                    <pre className="mt-1 max-h-64 overflow-auto rounded-md bg-muted p-2 font-mono text-[11px] whitespace-pre-wrap">
                      {JSON.stringify(
                        { arguments: invocation.arguments, result: invocation.result },
                        null,
                        2,
                      )}
                    </pre>
                  </details>
                </TableCell>
                <TableCell className="align-top">
                  <Badge
                    variant={
                      invocation.status === "completed"
                        ? "success"
                        : invocation.status === "denied" || invocation.status === "failed"
                          ? "destructive"
                          : invocation.status === "waiting_approval"
                            ? "warning"
                            : "secondary"
                    }
                  >
                    {invocation.status.replaceAll("_", " ")}
                  </Badge>
                </TableCell>
                <TableCell
                  className="align-top whitespace-nowrap text-muted-foreground"
                  title={formatDateTime(invocation.started_at)}
                >
                  {formatRelative(invocation.started_at)}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  );
}

function ExecutionView({ workspace, permissions }: AgentsContext) {
  const { executionId = "" } = useParams();
  const { orgPath } = useOrg();
  const queryClient = useQueryClient();
  const [confirmCancel, setConfirmCancel] = useState(false);
  const detailKey = agentKeys.execution(executionId);
  const execution = useQuery({
    queryKey: detailKey,
    queryFn: () => agentsApi.execution(executionId),
    // The live timeline triggers refreshes; polling is the fallback while the run is active.
    refetchInterval: (query) =>
      query.state.data && !isTerminal(query.state.data.status) ? 5000 : false,
  });
  const refresh = () => void queryClient.invalidateQueries({ queryKey: detailKey });
  const timeline = useExecutionTimeline(executionId, {
    onActivity: (entry) => {
      if (REFRESHING_EVENTS.has(entry.type)) refresh();
    },
    onEnd: refresh,
  });
  const control = useMutation({
    mutationFn: (command: ExecutionCommand) => agentsApi.control(executionId, command),
    onSuccess: async (_, command) => {
      await queryClient.invalidateQueries({ queryKey: detailKey });
      await queryClient.invalidateQueries({ queryKey: agentKeys.executionsRoot(workspace.id) });
      toastSuccess(COMMANDS[command].done);
      // The stream ends when a run pauses or fails; follow it again once it is queued anew.
      if (command === "resume" || command === "retry") timeline.restart();
    },
    onError: (error) => toastError(error),
  });

  const back = orgPath(`w/${workspace.slug}/executions`);
  if (execution.isPending)
    return (
      <div className="space-y-4" role="status" aria-label="Loading">
        <Skeleton className="h-16" />
        <Skeleton className="h-72" />
      </div>
    );
  if (execution.isError)
    return (
      <div className="space-y-4">
        <Button variant="ghost" size="sm" asChild>
          <Link to={back}>
            <ArrowLeftIcon /> Executions
          </Link>
        </Button>
        <ErrorState error={execution.error} onRetry={() => void execution.refetch()} />
      </div>
    );
  const data = execution.data;
  const executionPath = (id: string) => orgPath(`w/${workspace.slug}/executions/${id}`);
  const approvalHref = (id: string) => orgPath(`approvals/${id}`);
  const commands =
    permissions.has("agent:execute") && data.depth === 0 ? availableCommands(data.status) : [];
  const waiting = data.status === "WAITING_FOR_APPROVAL";
  const resumeRequired = data.status === "PAUSED" && data.error_code === "resume_required";
  const showError = isFailureCode(data.status, data.error_code);

  return (
    <>
      <PageHeader
        eyebrow={
          <Link to={back} className="inline-flex items-center gap-1 hover:text-foreground">
            <ArrowLeftIcon className="size-3" /> Executions · {workspace.name}
          </Link>
        }
        title={
          <span className="inline-flex items-center gap-2">
            <BotIcon className="size-5 text-muted-foreground" />
            <span className="font-mono">{data.agent_key}</span>
            <span className="text-base font-normal text-muted-foreground">
              v{data.agent_version}
            </span>
          </span>
        }
        description={data.task}
        actions={commands.map((command) => {
          const { label, icon: Icon, variant } = COMMANDS[command];
          return (
            <Button
              key={command}
              variant={variant}
              disabled={control.isPending}
              onClick={() =>
                command === "cancel" ? setConfirmCancel(true) : control.mutate(command)
              }
            >
              <Icon /> {label}
            </Button>
          );
        })}
      />
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <ExecutionStatusBadge status={data.status} />
        {data.depth > 0 && (
          <span className="text-muted-foreground">
            Sub-agent of{" "}
            <Link
              to={executionPath(data.parent_execution_id ?? data.root_execution_id)}
              className="font-mono underline-offset-2 hover:underline"
            >
              {shortId(data.parent_execution_id ?? data.root_execution_id)}
            </Link>
          </span>
        )}
        <span className="text-muted-foreground" title={formatDateTime(data.created_at)}>
          Created {formatRelative(data.created_at)}
        </span>
      </div>
      {waiting && (
        <WaitingForApproval
          approvals={pendingApprovals(data, timeline.entries)}
          hrefFor={approvalHref}
          centerHref={orgPath("approvals")}
        />
      )}
      {resumeRequired && (
        <div
          role="status"
          data-testid="resume-required"
          className="space-y-1 rounded-md border border-warning/40 bg-warning/10 px-4 py-3 text-sm"
        >
          <p className="font-medium">Resume to continue</p>
          <p className="text-muted-foreground">
            The approval was decided after this execution's delegated access expired, so it paused.
            {commands.includes("resume")
              ? " Resume continues from the last checkpoint with fresh access, limited to the requester's current permissions."
              : " Someone with agent:execute can resume it from the last checkpoint."}
          </p>
        </div>
      )}
      {showError && data.error_code && (
        <div
          role="alert"
          data-testid="execution-error"
          className="rounded-md border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm"
        >
          <span className="font-mono text-destructive">{data.error_code}</span>
          {data.error_message && <span> — {data.error_message}</span>}
        </div>
      )}

      <SdlcWorkspacePanel
        execution={data}
        entries={timeline.entries}
        workspace={workspace}
        permissions={permissions}
        approvalHref={approvalHref}
      />

      <div className="grid gap-4 xl:grid-cols-[3fr_2fr]">
        <div className="space-y-4">
          {data.output && (
            <Card>
              <CardHeader>
                <CardTitle>Answer</CardTitle>
              </CardHeader>
              <CardContent>
                <p className="text-sm whitespace-pre-wrap" data-testid="execution-output">
                  {data.output}
                </p>
              </CardContent>
            </Card>
          )}
          <Card>
            <CardContent className="pt-6">
              <ExecutionTimeline
                state={timeline}
                rootExecutionId={data.root_execution_id}
                approvalHref={approvalHref}
              />
            </CardContent>
          </Card>
        </div>
        <div className="space-y-4">
          <UsageCard execution={data} />
          {data.children.length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle>Sub-agents</CardTitle>
              </CardHeader>
              <CardContent>
                <ul aria-label="Sub-agent executions" className="space-y-2 text-sm">
                  {data.children.map((child) => (
                    <li key={child.id} className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <Link
                          to={executionPath(child.id)}
                          className="font-mono hover:underline focus-visible:underline"
                        >
                          {child.agent_key}
                        </Link>
                        <p className="line-clamp-2 text-xs text-muted-foreground">{child.task}</p>
                      </div>
                      <ExecutionStatusBadge status={child.status} />
                    </li>
                  ))}
                </ul>
              </CardContent>
            </Card>
          )}
          {data.artifacts.length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle>Artifacts</CardTitle>
              </CardHeader>
              <CardContent className="space-y-3">
                {data.artifacts.map((artifact) => (
                  <article key={artifact.id} aria-label={artifact.title} className="space-y-1">
                    <h3 className="flex items-center gap-1.5 text-sm font-medium">
                      <FileTextIcon className="size-4 text-muted-foreground" /> {artifact.title}
                      <Badge variant="outline">{artifact.kind}</Badge>
                    </h3>
                    <pre className="max-h-80 overflow-auto rounded-md bg-muted p-3 text-xs whitespace-pre-wrap">
                      {artifact.content}
                    </pre>
                  </article>
                ))}
              </CardContent>
            </Card>
          )}
          <ToolInvocations execution={data} approvalHref={approvalHref} />
          <Card>
            <CardHeader>
              <CardTitle>Access</CardTitle>
              <CardDescription>
                Delegated from the requester; never more than they hold.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3 text-sm">
              <div className="flex flex-wrap gap-1">
                {data.granted_permissions.map((permission) => (
                  <Badge key={permission} variant="secondary" className="font-mono">
                    {permission}
                  </Badge>
                ))}
              </div>
              {data.skills.length > 0 && (
                <div className="space-y-1">
                  <h3 className="text-xs font-medium text-muted-foreground">
                    Skills (frozen at submission)
                  </h3>
                  <ul aria-label="Skills used" className="space-y-1">
                    {data.skills.map((skill) => (
                      <li key={skill.id} className="flex flex-wrap items-center gap-x-2">
                        <span className="font-medium">{skill.name}</span>
                        <span className="font-mono text-xs">{skill.version}</span>
                        {skill.content_hash && (
                          <span
                            className="font-mono text-[11px] text-muted-foreground"
                            title={`sha256 ${skill.content_hash}`}
                          >
                            {skill.content_hash.slice(0, 12)}
                          </span>
                        )}
                        {skill.allowed_tools.length > 0 && (
                          <span className="text-xs text-muted-foreground">
                            asks for{" "}
                            {skill.allowed_tools
                              .map((tool) => TOOL_LABELS[tool] ?? tool)
                              .join(", ")}
                          </span>
                        )}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      </div>
      <ConfirmDialog
        open={confirmCancel}
        onOpenChange={setConfirmCancel}
        title="Cancel this execution?"
        description="The run and all its sub-agents stop at their next step. Completed tool calls are not undone."
        confirmLabel="Cancel execution"
        destructive
        onConfirm={() => control.mutateAsync("cancel")}
      />
    </>
  );
}

export function ExecutionDetailPage() {
  return (
    <AgentsWorkspaceGate
      suffix="executions"
      title="Executions"
      permission="agent:read"
      deniedDescription="Viewing executions requires agent:read in this workspace."
    >
      {(context) => {
        // Remount per execution so the live timeline never mixes two runs.
        return <ExecutionRoute key={context.workspace.id} {...context} />;
      }}
    </AgentsWorkspaceGate>
  );
}

function ExecutionRoute(context: AgentsContext) {
  const { executionId = "" } = useParams();
  return <ExecutionView key={executionId} {...context} />;
}
