import { useQuery } from "@tanstack/react-query";
import { ClipboardListIcon } from "lucide-react";
import { Link } from "react-router";

import { EmptyState } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import type { TimelineEntry } from "@/features/agents/execution-stream";
import { APPROVAL_STATUS_LABELS, APPROVAL_STATUS_VARIANTS } from "@/features/approvals/labels";
import { useOrg } from "@/features/organizations/org-context";
import type { ToolInvocation } from "@/lib/api/agents";
import { approvalKeys, approvalsApi } from "@/lib/api/approvals";
import { formatDateTime, shortId } from "@/lib/utils";

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

/** What the recorded tool call says about the decision (the approval center is authoritative). */
function callOutcome(call: ToolInvocation): {
  label: string;
  variant: "success" | "warning" | "destructive" | "secondary";
} {
  const result = call.result ?? {};
  if (call.status === "waiting_approval")
    return { label: "Waiting for approval", variant: "warning" };
  if (call.status === "started") return { label: "Requesting approval", variant: "secondary" };
  if (call.status === "completed" && result.approved === true)
    return { label: "Approved", variant: "success" };
  if (call.status === "completed")
    return {
      label: text(result.error).replaceAll("_", " ") || "Not approved",
      variant: "destructive",
    };
  return { label: call.status.replaceAll("_", " "), variant: "destructive" };
}

function ApprovalStatus({ approvalId }: { approvalId: string }) {
  const { organization } = useOrg();
  const approval = useQuery({
    queryKey: approvalKeys.detail(organization.id, approvalId),
    queryFn: () => approvalsApi.get(organization.id, approvalId),
  });
  if (!approval.data) return null;
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
      Approval center:
      <Badge
        variant={APPROVAL_STATUS_VARIANTS[approval.data.status]}
        data-testid="plan-approval-status"
      >
        {APPROVAL_STATUS_LABELS[approval.data.status]}
      </Badge>
      {approval.data.decided_by && <span>by {approval.data.decided_by.label}</span>}
    </span>
  );
}

/** The implementation plans the lead submitted for approval (request_approval, stage `plan`). */
export function PlanTab({
  invocations,
  entries,
  approvalHref,
  canReadApprovals,
}: {
  invocations: ToolInvocation[];
  entries: TimelineEntry[];
  approvalHref: (approvalId: string) => string;
  canReadApprovals: boolean;
}) {
  const plans = invocations
    .filter((call) => call.tool === "request_approval" && call.arguments.stage === "plan")
    .sort((a, b) => b.started_at.localeCompare(a.started_at));
  const announced = entries.filter(
    (entry) =>
      entry.type === "approval_requested" &&
      text(entry.payload.tool) === "sdlc.plan" &&
      !plans.some((call) => call.approval_id === entry.payload.approval_id),
  );

  if (plans.length === 0 && announced.length === 0)
    return (
      <EmptyState
        icon={ClipboardListIcon}
        title="No plan submitted yet"
        description="After architecture planning, the lead asks a person to approve the implementation plan before any code is written."
      />
    );
  return (
    <div className="grid gap-4">
      {announced.map((entry) => (
        <p key={entry.id} role="status" className="text-sm">
          A plan is waiting for approval:{" "}
          <Link
            to={approvalHref(text(entry.payload.approval_id))}
            className="underline-offset-2 hover:underline"
          >
            open approval request {shortId(text(entry.payload.approval_id))}
          </Link>
        </p>
      ))}
      {plans.map((call, index) => {
        const outcome = callOutcome(call);
        const comment = text(call.result?.approver_comment);
        return (
          <Card key={call.id} data-testid="sdlc-plan">
            <CardHeader>
              <CardTitle className="flex flex-wrap items-center gap-2">
                {index === 0 ? "Implementation plan" : "Earlier plan"}
                <Badge variant={outcome.variant}>{outcome.label}</Badge>
              </CardTitle>
              <CardDescription>Submitted {formatDateTime(call.started_at)}</CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              <p className="text-sm whitespace-pre-wrap">{text(call.arguments.summary)}</p>
              {text(call.arguments.details) && (
                <pre className="max-h-[480px] overflow-auto rounded-md bg-muted p-3 font-mono text-xs whitespace-pre-wrap">
                  {text(call.arguments.details)}
                </pre>
              )}
              {comment && (
                <p className="text-sm">
                  <span className="text-muted-foreground">Approver's comment:</span> {comment}
                </p>
              )}
              {call.approval_id && (
                <div className="flex flex-wrap items-center gap-3">
                  <Link
                    to={approvalHref(call.approval_id)}
                    className="text-sm underline-offset-2 hover:underline"
                  >
                    Open approval request {shortId(call.approval_id)}
                  </Link>
                  {canReadApprovals && <ApprovalStatus approvalId={call.approval_id} />}
                </div>
              )}
            </CardContent>
          </Card>
        );
      })}
    </div>
  );
}
