import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeftIcon,
  CheckIcon,
  MessageSquareWarningIcon,
  ShieldAlertIcon,
  SquareIcon,
  UsersIcon,
  XIcon,
} from "lucide-react";
import { type FormEvent, useState } from "react";
import type * as React from "react";
import { Link, useParams } from "react-router";

import { CopyButton } from "@/components/common/copy-button";
import { FormField } from "@/components/common/form-field";
import { PageHeader } from "@/components/common/page-header";
import { ErrorState } from "@/components/common/states";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { DECISION_LABELS, DECISION_VARIANTS, decisionProblem } from "@/features/approvals/labels";
import { ActorLabel, ApprovalStatusBadge } from "@/features/approvals/parts";
import { JsonBlock, RiskBadge, UntrustedText } from "@/features/integrations/parts";
import { useOrg } from "@/features/organizations/org-context";
import {
  type ApprovalAction,
  type ApprovalRequestDetail,
  approvalKeys,
  approvalsApi,
} from "@/lib/api/approvals";
import { describeError, isApiError } from "@/lib/api/errors";
import { useAuthStore } from "@/lib/auth/store";
import { toastSuccess } from "@/lib/toast";
import { formatDateTime, formatRelative } from "@/lib/utils";

/** The hub prefixes the server-reported tool description with this marker in `expected_effects`. */
const UNVERIFIED_MARKER = "Tool description reported by the server (unverified):";

const ACTIONS: Record<
  ApprovalAction,
  {
    label: string;
    title: string;
    description: string;
    commentLabel: string;
    commentRequired: boolean;
    done: string;
    icon: React.ComponentType;
    variant: "default" | "outline" | "destructive";
  }
> = {
  approve: {
    label: "Approve",
    title: "Approve this exact action?",
    description:
      "The requester can then make this one call with exactly these arguments. Any change needs a new approval.",
    commentLabel: "Comment (optional)",
    commentRequired: false,
    done: "Approved",
    icon: CheckIcon,
    variant: "default",
  },
  reject: {
    label: "Reject",
    title: "Reject this action?",
    description: "The requester (or agent) is told why, using your comment.",
    commentLabel: "Reason (required)",
    commentRequired: true,
    done: "Rejected",
    icon: XIcon,
    variant: "destructive",
  },
  "request-changes": {
    label: "Request changes",
    title: "Request changes?",
    description:
      "Explain what should change. A modified call is a different action and needs a new approval.",
    commentLabel: "What should change (required)",
    commentRequired: true,
    done: "Changes requested",
    icon: MessageSquareWarningIcon,
    variant: "outline",
  },
  cancel: {
    label: "Cancel request",
    title: "Cancel this request?",
    description: "Nobody can approve it afterwards; the call will not run with it.",
    commentLabel: "Reason (optional)",
    commentRequired: false,
    done: "Request cancelled",
    icon: SquareIcon,
    variant: "outline",
  },
};

function DecisionDialog({
  action,
  organizationId,
  approval,
  onOpenChange,
}: {
  action: ApprovalAction;
  organizationId: string;
  approval: ApprovalRequestDetail;
  onOpenChange: (open: boolean) => void;
}) {
  const queryClient = useQueryClient();
  const config = ACTIONS[action];
  const [comment, setComment] = useState("");
  const [commentError, setCommentError] = useState<string[] | undefined>();
  const mutation = useMutation({
    mutationFn: () => approvalsApi.decide(organizationId, approval.id, action, comment.trim()),
    onSuccess: async (updated) => {
      queryClient.setQueryData(approvalKeys.detail(organizationId, approval.id), updated);
      await queryClient.invalidateQueries({ queryKey: approvalKeys.root(organizationId) });
      toastSuccess(config.done, approval.tool);
      onOpenChange(false);
    },
    onError: async (error) => {
      // A conflict means the request changed meanwhile: show its current state behind the dialog.
      if (isApiError(error) && error.status === 409)
        await queryClient.invalidateQueries({
          queryKey: approvalKeys.detail(organizationId, approval.id),
        });
    },
  });
  const problem = mutation.error
    ? (decisionProblem(mutation.error) ?? describeError(mutation.error))
    : null;
  const fieldErrors = isApiError(mutation.error) ? mutation.error.fieldErrors : {};

  function submit(event: FormEvent) {
    event.preventDefault();
    if (config.commentRequired && !comment.trim()) {
      setCommentError(["A comment is required for this decision."]);
      return;
    }
    setCommentError(undefined);
    mutation.mutate();
  }

  return (
    <Dialog open onOpenChange={(open) => !mutation.isPending && onOpenChange(open)}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{config.title}</DialogTitle>
          <DialogDescription>{config.description}</DialogDescription>
        </DialogHeader>
        <form className="grid gap-4" onSubmit={submit} noValidate>
          {problem && (
            <Alert variant="destructive">
              <ShieldAlertIcon />
              <div>
                <p className="font-medium">{problem.title}</p>
                {problem.description && (
                  <p className="text-muted-foreground">{problem.description}</p>
                )}
              </div>
            </Alert>
          )}
          <FormField
            label={config.commentLabel}
            errors={commentError ?? fieldErrors.comment ?? fieldErrors.reason}
          >
            {(props) => (
              <Textarea
                {...props}
                rows={3}
                maxLength={2000}
                value={comment}
                onChange={(event) => setComment(event.target.value)}
                autoFocus
              />
            )}
          </FormField>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={mutation.isPending}
              onClick={() => onOpenChange(false)}
            >
              Back
            </Button>
            <Button
              type="submit"
              variant={config.variant === "outline" ? "default" : config.variant}
              disabled={mutation.isPending}
            >
              {mutation.isPending ? "Saving…" : config.label}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid gap-0.5 sm:grid-cols-[10rem_1fr] sm:gap-3">
      <dt className="text-xs text-muted-foreground sm:pt-0.5">{label}</dt>
      <dd className="min-w-0 text-sm break-words">{children}</dd>
    </div>
  );
}

function ExpectedEffects({ text }: { text: string }) {
  const index = text.indexOf(UNVERIFIED_MARKER);
  const own = index >= 0 ? text.slice(0, index).trim() : text;
  const reported = index >= 0 ? text.slice(index + UNVERIFIED_MARKER.length).trim() : "";
  return (
    <div className="space-y-2">
      {own && <p className="text-sm">{own}</p>}
      {reported && (
        <UntrustedText label="Tool description reported by the server (unverified)">
          {reported}
        </UntrustedText>
      )}
    </div>
  );
}

function DecisionHistory({ approval }: { approval: ApprovalRequestDetail }) {
  return (
    <ol aria-label="Decision history" className="space-y-3">
      {approval.decisions.map((decision) => (
        <li key={decision.id} className="flex gap-3 text-sm" data-testid="decision">
          <span className="mt-1.5 size-2 shrink-0 rounded-full bg-border" />
          <div className="min-w-0 flex-1 space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant={DECISION_VARIANTS[decision.decision] ?? "secondary"}>
                {DECISION_LABELS[decision.decision] ?? decision.decision}
              </Badge>
              <ActorLabel actor={decision.actor} />
              <time
                className="ml-auto text-xs text-muted-foreground"
                dateTime={decision.created_at}
                title={formatDateTime(decision.created_at)}
              >
                {formatRelative(decision.created_at)}
              </time>
            </div>
            {decision.comment && (
              <p className="rounded-md bg-muted px-2.5 py-1.5 whitespace-pre-wrap">
                {decision.comment}
              </p>
            )}
          </div>
        </li>
      ))}
    </ol>
  );
}

function DecisionHint({
  approval,
  isRequester,
}: {
  approval: ApprovalRequestDetail;
  isRequester: boolean;
}) {
  if (approval.status !== "pending" || approval.can_decide) return null;
  if (isRequester && approval.separation_of_duties)
    return (
      <Alert variant="info" data-testid="sod-hint">
        <UsersIcon />
        <div>
          <p className="font-medium">You requested this action</p>
          <p className="text-muted-foreground">
            Separation of duties: the person who asks for a sensitive action cannot approve it.
            Another member with {approval.required_permission} in this workspace must decide. You
            can still cancel the request.
          </p>
        </div>
      </Alert>
    );
  return (
    <Alert variant="info">
      <ShieldAlertIcon />
      <p>
        You can review this request, but deciding it needs{" "}
        <span className="font-mono">{approval.required_permission}</span> in its workspace.
      </p>
    </Alert>
  );
}

/** One approval request: the exact action, its hash, the evidence, and the decision history. */
export function ApprovalDetailPage() {
  const { approvalId = "" } = useParams();
  const { organization, orgPath, workspaces } = useOrg();
  const currentUser = useAuthStore((state) => state.user);
  const [action, setAction] = useState<ApprovalAction | null>(null);
  const approval = useQuery({
    queryKey: approvalKeys.detail(organization.id, approvalId),
    queryFn: () => approvalsApi.get(organization.id, approvalId),
  });
  const back = orgPath("approvals");

  if (approval.isPending)
    return (
      <div className="space-y-4" role="status" aria-label="Loading">
        <Skeleton className="h-16" />
        <Skeleton className="h-72" />
      </div>
    );
  if (approval.isError)
    return (
      <div className="space-y-4">
        <Button variant="ghost" size="sm" asChild>
          <Link to={back}>
            <ArrowLeftIcon /> Approvals
          </Link>
        </Button>
        <ErrorState error={approval.error} onRetry={() => void approval.refetch()} />
      </div>
    );

  const data = approval.data;
  const workspace = workspaces.find((item) => item.id === data.workspace_id);
  const isRequester = data.requested_by.type === "user" && data.requested_by.id === currentUser?.id;
  const pending = data.status === "pending";
  const decisions: ApprovalAction[] = data.can_decide
    ? ["approve", "reject", "request-changes"]
    : [];
  if (pending && (data.can_decide || isRequester)) decisions.push("cancel");

  return (
    <>
      <PageHeader
        eyebrow={
          <Link to={back} className="inline-flex items-center gap-1 hover:text-foreground">
            <ArrowLeftIcon className="size-3" /> Approvals
          </Link>
        }
        title={<span className="font-mono">{data.tool}</span>}
        description={
          <>
            Requested by {data.requested_by.label}
            {data.requesting_service ? ` via ${data.requesting_service}` : ""} ·{" "}
            <span title={formatDateTime(data.created_at)}>{formatRelative(data.created_at)}</span>
          </>
        }
        actions={decisions.map((item) => {
          const { label, icon: Icon, variant } = ACTIONS[item];
          return (
            <Button key={item} variant={variant} onClick={() => setAction(item)}>
              <Icon /> {label}
            </Button>
          );
        })}
      />
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <ApprovalStatusBadge status={data.status} />
        <RiskBadge value={data.risk_category} />
        {pending && (
          <span className="text-muted-foreground" title={formatDateTime(data.expires_at)}>
            Expires {formatRelative(data.expires_at)}
          </span>
        )}
        {data.consumed_at && (
          <span className="text-muted-foreground">
            Used {formatRelative(data.consumed_at)} — it cannot be used again
          </span>
        )}
      </div>
      <DecisionHint approval={data} isRequester={isRequester} />

      <div className="grid gap-4 xl:grid-cols-[3fr_2fr]">
        <div className="space-y-4">
          <Card>
            <CardHeader>
              <CardTitle>Exact action</CardTitle>
              <CardDescription>
                The approval binds this hash: the organization, workspace, server, tool, and these
                arguments. Any change needs a new approval.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <dl className="space-y-2">
                <Row label="Tool">
                  <span className="font-mono">{data.tool}</span>
                </Row>
                <Row label="Target resource">
                  <span className="font-mono">{data.target_resource}</span>
                </Row>
                <Row label="Workspace">{workspace?.name ?? data.workspace_id}</Row>
                <Row label="Required permission">
                  <span className="font-mono">{data.required_permission}</span>
                </Row>
                {(data.agent_key || data.execution_id) && (
                  <Row label="Agent">
                    {data.agent_key && <span className="font-mono">{data.agent_key}</span>}
                    {data.execution_id && workspace && (
                      <Link
                        to={orgPath(`w/${workspace.slug}/executions/${data.execution_id}`)}
                        className="ml-2 underline-offset-2 hover:underline"
                      >
                        Open execution
                      </Link>
                    )}
                  </Row>
                )}
                <Row label="Separation of duties">
                  {data.separation_of_duties ? "On — the requester cannot decide" : "Off"}
                </Row>
              </dl>
              <div className="space-y-1.5">
                <h3 className="text-xs font-medium text-muted-foreground">Arguments</h3>
                <JsonBlock value={data.arguments} label="Arguments" />
              </div>
              <div className="space-y-1.5">
                <h3 className="text-xs font-medium text-muted-foreground">Action hash (SHA-256)</h3>
                <div className="flex items-center gap-2 rounded-md border bg-muted/40 p-2">
                  <code
                    data-testid="action-hash"
                    className="min-w-0 flex-1 font-mono text-[12px] break-all"
                  >
                    {data.action_hash}
                  </code>
                  <CopyButton value={data.action_hash} label="Copy hash" />
                </div>
              </div>
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Expected effects</CardTitle>
            </CardHeader>
            <CardContent>
              <ExpectedEffects text={data.expected_effects} />
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Evidence</CardTitle>
              <CardDescription>
                Why the requester wants this action. It is not verified.
              </CardDescription>
            </CardHeader>
            <CardContent>
              {data.evidence ? (
                <UntrustedText
                  label={data.agent_key ? "Agent's stated reason" : "Requester's stated reason"}
                >
                  {data.evidence}
                </UntrustedText>
              ) : (
                <p className="text-sm text-muted-foreground">No reason was given.</p>
              )}
            </CardContent>
          </Card>
        </div>
        <Card>
          <CardHeader>
            <CardTitle>Decision history</CardTitle>
            <CardDescription>Append-only; entries can never be edited or removed.</CardDescription>
          </CardHeader>
          <CardContent>
            <DecisionHistory approval={data} />
          </CardContent>
        </Card>
      </div>
      {action && (
        <DecisionDialog
          key={action}
          action={action}
          organizationId={organization.id}
          approval={data}
          onOpenChange={(open) => !open && setAction(null)}
        />
      )}
    </>
  );
}
