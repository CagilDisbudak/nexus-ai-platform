import {
  CircleCheckIcon,
  CircleHelpIcon,
  CircleXIcon,
  ShieldAlertIcon,
  ShieldCheckIcon,
} from "lucide-react";
import type * as React from "react";

import { Badge } from "@/components/ui/badge";
import {
  REVIEW_STATE_LABELS,
  REVIEW_STATE_VARIANTS,
  RISK_BY_VALUE,
} from "@/features/integrations/labels";
import type { McpServer, ReviewState, RiskCategory } from "@/lib/api/integrations";
import { cn } from "@/lib/utils";

export function RiskBadge({ value, className }: { value: string; className?: string }) {
  const option = value in RISK_BY_VALUE ? RISK_BY_VALUE[value as RiskCategory] : null;
  return (
    <Badge variant={option?.variant ?? "outline"} className={className}>
      {option?.label ?? value}
    </Badge>
  );
}

export function ApprovalRequiredBadge() {
  return (
    <Badge variant="warning" title="Calls need an approval of their exact arguments">
      <ShieldAlertIcon /> Approval required
    </Badge>
  );
}

export function ServerStatusBadge({ status }: { status: string }) {
  if (status === "healthy")
    return (
      <Badge variant="success">
        <CircleCheckIcon /> Healthy
      </Badge>
    );
  if (status === "unhealthy")
    return (
      <Badge variant="destructive">
        <CircleXIcon /> Unhealthy
      </Badge>
    );
  return (
    <Badge variant="secondary">
      <CircleHelpIcon /> {status === "unknown" ? "Unknown" : status}
    </Badge>
  );
}

export function ReviewStateBadge({ state, missing }: { state: ReviewState; missing: boolean }) {
  if (missing)
    return (
      <Badge variant="destructive" title="The server no longer offers this tool">
        Missing on server
      </Badge>
    );
  return (
    <Badge variant={REVIEW_STATE_VARIANTS[state]}>
      {state === "reviewed" && <ShieldCheckIcon />}
      {REVIEW_STATE_LABELS[state]}
    </Badge>
  );
}

/**
 * Text that came from an MCP server or a tool (descriptions, outputs). It is data, never instructions,
 * and is shown verbatim (React escapes it) in a visually distinct box.
 */
export function UntrustedText({
  children,
  label = "Reported by the server (untrusted)",
  className,
  mono = false,
  testId,
}: {
  children: React.ReactNode;
  label?: string;
  className?: string;
  mono?: boolean;
  testId?: string;
}) {
  return (
    <figure
      className={cn("rounded-md border border-dashed bg-muted/40 px-3 py-2 text-xs", className)}
    >
      <figcaption className="mb-1 text-[11px] font-medium tracking-wide text-muted-foreground uppercase">
        {label}
      </figcaption>
      <div
        data-testid={testId}
        className={cn(
          "whitespace-pre-wrap text-muted-foreground",
          mono && "max-h-80 overflow-auto font-mono text-[11px] text-foreground",
        )}
      >
        {children}
      </div>
    </figure>
  );
}

export function JsonBlock({
  value,
  label,
  className,
}: {
  value: unknown;
  label?: string;
  className?: string;
}) {
  return (
    <pre
      aria-label={label}
      className={cn(
        "max-h-80 overflow-auto rounded-md bg-muted p-3 font-mono text-[11px] whitespace-pre-wrap",
        className,
      )}
    >
      {JSON.stringify(value, null, 2)}
    </pre>
  );
}

export function ToolCountsSummary({ server }: { server: McpServer }) {
  const { total, enabled, pending_review: pending } = server.tools;
  return (
    <div className="flex flex-wrap items-center gap-1.5 text-xs" data-testid="tool-counts">
      <span className="tabular-nums">
        {total} {total === 1 ? "tool" : "tools"}
      </span>
      <span className="text-muted-foreground">· {enabled} enabled</span>
      {pending > 0 && <Badge variant="warning">{pending} pending review</Badge>}
    </div>
  );
}
