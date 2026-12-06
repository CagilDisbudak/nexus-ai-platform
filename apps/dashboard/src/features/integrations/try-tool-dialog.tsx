import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ExternalLinkIcon, PlayIcon, ShieldAlertIcon, TriangleAlertIcon } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link } from "react-router";

import { FormField } from "@/components/common/form-field";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { APPROVAL_PROBLEMS } from "@/features/integrations/labels";
import {
  ApprovalRequiredBadge,
  JsonBlock,
  RiskBadge,
  UntrustedText,
} from "@/features/integrations/parts";
import { useOrg } from "@/features/organizations/org-context";
import { type ApiError, describeError, isApiError } from "@/lib/api/errors";
import {
  type InvokeResult,
  type McpTool,
  type PendingApproval,
  integrationKeys,
  integrationsApi,
} from "@/lib/api/integrations";
import { formatDateTime } from "@/lib/utils";

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

type Outcome =
  | { kind: "result"; result: InvokeResult }
  | { kind: "approval_required"; approval: PendingApproval; detail: string }
  | { kind: "problem"; error: ApiError }
  | { kind: "error"; error: unknown };

function pendingApproval(error: ApiError): PendingApproval | null {
  const approval = error.extra.approval;
  if (typeof approval !== "object" || approval === null) return null;
  const value = approval as Record<string, unknown>;
  return typeof value.id === "string"
    ? {
        id: value.id,
        status: typeof value.status === "string" ? value.status : "pending",
        action_hash: typeof value.action_hash === "string" ? value.action_hash : "",
        expires_at: typeof value.expires_at === "string" ? value.expires_at : null,
      }
    : null;
}

function ResultView({ result }: { result: InvokeResult }) {
  return (
    <section aria-label="Tool result" className="grid gap-2">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Badge variant={result.is_error ? "warning" : "success"}>
          {result.is_error ? "Tool reported an error" : "Completed"}
        </Badge>
        <span className="text-xs text-muted-foreground tabular-nums">
          {result.duration_ms} ms · {result.output_bytes.toLocaleString("en")} bytes
        </span>
        {result.truncated && (
          <Badge variant="warning" title="The output exceeded the tool's limit">
            Truncated
          </Badge>
        )}
        {result.approval_id && (
          <span className="text-xs text-muted-foreground">
            Used approval <span className="font-mono">{result.approval_id}</span>
          </span>
        )}
      </div>
      <UntrustedText label="Returned by the tool (untrusted)" mono testId="tool-output">
        {result.content || "(no text output)"}
      </UntrustedText>
      {result.structured !== undefined && result.structured !== null && (
        <details className="text-xs">
          <summary className="cursor-pointer text-muted-foreground hover:text-foreground">
            Structured output (untrusted)
          </summary>
          <JsonBlock value={result.structured} className="mt-1" />
        </details>
      )}
    </section>
  );
}

function ApprovalRequestedView({
  approval,
  detail,
  href,
}: {
  approval: PendingApproval;
  detail: string;
  href: string;
}) {
  return (
    <Alert variant="warning">
      <ShieldAlertIcon />
      <div className="grid gap-1.5">
        <p className="font-medium">Approval requested</p>
        <p className="text-muted-foreground">{detail}</p>
        <p className="text-xs text-muted-foreground">
          An approver must approve these exact arguments
          {approval.expires_at ? ` before ${formatDateTime(approval.expires_at)}` : ""}. Then call
          the tool again with the approval ID below (it is already filled in).
        </p>
        {approval.action_hash && (
          <p className="font-mono text-[11px] break-all text-muted-foreground">
            sha256 {approval.action_hash}
          </p>
        )}
        <Button variant="outline" size="sm" className="justify-self-start" asChild>
          <Link to={href}>
            <ExternalLinkIcon /> Open approval request
          </Link>
        </Button>
      </div>
    </Alert>
  );
}

function ProblemView({ error, href }: { error: ApiError; href: (id: string) => string }) {
  const explanation = APPROVAL_PROBLEMS[error.code];
  const comment =
    typeof error.extra.decision_comment === "string" ? error.extra.decision_comment : "";
  return (
    <Alert variant="destructive">
      <TriangleAlertIcon />
      <div className="grid gap-1">
        <p className="font-medium">
          {error.title} · <span className="font-mono">{error.code}</span>
        </p>
        <p className="text-muted-foreground">{explanation ?? error.detail}</p>
        {explanation && error.detail && (
          <p className="text-xs text-muted-foreground">{error.detail}</p>
        )}
        {comment && (
          <blockquote className="border-l-2 pl-2 text-sm" data-testid="decision-comment">
            Approver's comment: {comment}
          </blockquote>
        )}
        {error.errors.length > 0 && (
          <ul className="list-disc pl-4 text-xs">
            {error.errors.map((item, index) => (
              <li key={index}>
                {item.field && <span className="font-mono">{item.field}: </span>}
                {item.message}
              </li>
            ))}
          </ul>
        )}
        {typeof error.extra.approval_id === "string" && (
          <Link to={href(error.extra.approval_id)} className="text-xs underline">
            Open the approval request
          </Link>
        )}
      </div>
    </Alert>
  );
}

/**
 * Call an enabled tool as yourself through the hub's policy checks. Sensitive tools answer with an
 * approval request first; the result is untrusted data and is shown verbatim.
 */
export function TryToolDialog({
  tool,
  workspaceId,
  onOpenChange,
}: {
  tool: McpTool;
  workspaceId: string;
  onOpenChange: (open: boolean) => void;
}) {
  const { orgPath } = useOrg();
  const queryClient = useQueryClient();
  const [args, setArgs] = useState("{}");
  const [evidence, setEvidence] = useState("");
  const [approvalId, setApprovalId] = useState("");
  const [errors, setErrors] = useState<Record<string, string[]>>({});
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const approvalHref = (id: string) => orgPath(`approvals/${id}`);

  const mutation = useMutation({
    mutationFn: (parsed: Record<string, unknown>) =>
      integrationsApi.invoke({
        workspace_id: workspaceId,
        tool: tool.qualified_name,
        arguments: parsed,
        approval_id: approvalId.trim() || null,
        context: { evidence: evidence.trim() },
      }),
    onSuccess: (result) => setOutcome({ kind: "result", result }),
    onError: (error) => {
      if (isApiError(error) && error.code === "approval_required") {
        const approval = pendingApproval(error);
        if (approval) {
          setApprovalId(approval.id);
          setOutcome({ kind: "approval_required", approval, detail: error.detail });
          return;
        }
      }
      setOutcome(isApiError(error) ? { kind: "problem", error } : { kind: "error", error });
    },
    onSettled: () =>
      void queryClient.invalidateQueries({
        queryKey: integrationKeys.invocationsRoot(workspaceId),
      }),
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    const next: Record<string, string[]> = {};
    let parsed: Record<string, unknown> = {};
    try {
      const value: unknown = JSON.parse(args || "{}");
      if (typeof value !== "object" || value === null || Array.isArray(value))
        next.arguments = ["The arguments must be a JSON object."];
      else parsed = value as Record<string, unknown>;
    } catch {
      next.arguments = ["The arguments are not valid JSON."];
    }
    if (approvalId.trim() && !UUID_PATTERN.test(approvalId.trim()))
      next.approval_id = ["An approval ID is a UUID."];
    setErrors(next);
    if (Object.keys(next).length > 0) return;
    setOutcome(null);
    mutation.mutate(parsed);
  }

  return (
    <Dialog open onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90svh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Try {tool.name}</DialogTitle>
          <DialogDescription>
            Calls <span className="font-mono">{tool.qualified_name}</span> as you, with the same
            permission, schema, and approval checks agents get. The call is audited.
          </DialogDescription>
        </DialogHeader>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <RiskBadge value={tool.risk_category} />
          {tool.requires_approval && <ApprovalRequiredBadge />}
          <Badge variant="outline" className="font-mono">
            {tool.permission}
          </Badge>
        </div>
        <form className="grid gap-4" onSubmit={submit} noValidate>
          <details className="text-sm">
            <summary className="cursor-pointer font-medium">Input schema</summary>
            <JsonBlock value={tool.input_schema} label="Input schema" className="mt-2" />
          </details>
          <FormField label="Arguments (JSON)" errors={errors.arguments}>
            {(props) => (
              <Textarea
                {...props}
                rows={5}
                spellCheck={false}
                className="font-mono text-xs"
                value={args}
                onChange={(event) => setArgs(event.target.value)}
              />
            )}
          </FormField>
          <div className="grid gap-4 sm:grid-cols-2">
            <FormField
              label="Reason (optional)"
              errors={errors.evidence}
              hint="Shown to approvers when an approval is needed."
            >
              {(props) => (
                <Input
                  {...props}
                  maxLength={4000}
                  value={evidence}
                  onChange={(event) => setEvidence(event.target.value)}
                />
              )}
            </FormField>
            <FormField
              label="Approval ID (optional)"
              errors={errors.approval_id}
              hint="For a call an approver already approved."
            >
              {(props) => (
                <Input
                  {...props}
                  className="font-mono text-xs"
                  value={approvalId}
                  onChange={(event) => setApprovalId(event.target.value)}
                />
              )}
            </FormField>
          </div>
          {outcome?.kind === "result" && <ResultView result={outcome.result} />}
          {outcome?.kind === "approval_required" && (
            <ApprovalRequestedView
              approval={outcome.approval}
              detail={outcome.detail}
              href={approvalHref(outcome.approval.id)}
            />
          )}
          {outcome?.kind === "problem" && <ProblemView error={outcome.error} href={approvalHref} />}
          {outcome?.kind === "error" && (
            <Alert variant="destructive">
              <TriangleAlertIcon />
              <p>{describeError(outcome.error).title}</p>
            </Alert>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Close
            </Button>
            <Button type="submit" disabled={mutation.isPending}>
              <PlayIcon /> {mutation.isPending ? "Calling…" : "Call tool"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
