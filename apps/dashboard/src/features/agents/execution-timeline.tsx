import {
  ActivityIcon,
  ArrowRightIcon,
  BotIcon,
  CircleAlertIcon,
  FlagIcon,
  HistoryIcon,
  RefreshCwIcon,
  ShieldAlertIcon,
  ShieldCheckIcon,
  SparklesIcon,
  WorkflowIcon,
  WrenchIcon,
} from "lucide-react";
import type * as React from "react";
import { Link } from "react-router";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { TimelineEntry } from "@/features/agents/execution-stream";
import type { TimelineState } from "@/features/agents/use-execution-timeline";
import { STATUS_LABELS, TOOL_LABELS, formatUsd } from "@/features/agents/labels";
import type { ExecutionStatus } from "@/lib/api/agents";
import { describeError } from "@/lib/api/errors";
import { cn, formatDateTime, shortId } from "@/lib/utils";

function text(value: unknown): string {
  if (value === null || value === undefined) return "";
  return typeof value === "string" ? value : JSON.stringify(value);
}

function Details({ summary, value }: { summary: string; value: unknown }) {
  if (value === undefined || value === null || text(value) === "{}") return null;
  return (
    <details className="mt-1 text-xs">
      <summary className="cursor-pointer text-muted-foreground select-none hover:text-foreground">
        {summary}
      </summary>
      <pre className="mt-1 max-h-64 overflow-auto rounded-md bg-muted p-2 font-mono text-[11px] whitespace-pre-wrap">
        {typeof value === "string" ? value : JSON.stringify(value, null, 2)}
      </pre>
    </details>
  );
}

function statusLabel(value: unknown): string {
  return typeof value === "string" && value in STATUS_LABELS
    ? STATUS_LABELS[value as ExecutionStatus]
    : text(value);
}

interface Rendered {
  icon: React.ComponentType<{ className?: string }>;
  title: React.ReactNode;
  body?: React.ReactNode;
  tone?: "error" | "warning" | "success";
}

/** The tool's display name: MCP tools carry their qualified `<server>/<tool>` name. */
function toolName(p: Record<string, unknown>): string {
  return text(p.mcp_tool) || TOOL_LABELS[text(p.tool)] || text(p.tool);
}

function ApprovalLinks({
  ids,
  approvalHref,
}: {
  ids: string[];
  approvalHref?: (approvalId: string) => string;
}) {
  if (ids.length === 0 || !approvalHref) return null;
  return (
    <p className="flex flex-wrap gap-x-3 text-xs">
      {ids.map((id) => (
        <Link key={id} to={approvalHref(id)} className="underline-offset-2 hover:underline">
          Open approval request {shortId(id)}
        </Link>
      ))}
    </p>
  );
}

function renderEntry(
  entry: TimelineEntry,
  approvalHref?: (approvalId: string) => string,
): Rendered {
  const p = entry.payload;
  switch (entry.type) {
    case "created":
      return {
        icon: BotIcon,
        title: (
          <>
            Started <span className="font-mono">{text(p.agent)}</span>
            {p.version !== undefined && <> v{text(p.version)}</>}
          </>
        ),
        body: p.task ? <p className="line-clamp-3 text-muted-foreground">{text(p.task)}</p> : null,
      };
    case "status": {
      const failed = ["FAILED", "TIMED_OUT"].includes(text(p.to));
      return {
        icon: ActivityIcon,
        tone: failed ? "error" : p.to === "COMPLETED" ? "success" : undefined,
        title: (
          <>
            {statusLabel(p.from)} <ArrowRightIcon className="inline size-3" /> {statusLabel(p.to)}
          </>
        ),
        body: p.code ? (
          <p className={cn(failed && "text-destructive")}>
            <span className="font-mono">{text(p.code)}</span>
            {p.message ? ` — ${text(p.message)}` : null}
          </p>
        ) : null,
      };
    }
    case "model_response": {
      const calls = Array.isArray(p.tool_calls) ? (p.tool_calls as { name?: string }[]) : [];
      const tokens = (p.tokens ?? {}) as { prompt?: number; completion?: number };
      return {
        icon: SparklesIcon,
        title: (
          <>
            Model reply · iteration {text(p.iteration)}
            {p.simulated === true && (
              <Badge variant="warning" className="ml-2">
                Simulated
              </Badge>
            )}
          </>
        ),
        body: (
          <>
            {text(p.content) && <p className="whitespace-pre-wrap">{text(p.content)}</p>}
            {calls.length > 0 && (
              <p className="text-muted-foreground">
                Requests {calls.map((call) => TOOL_LABELS[call.name ?? ""] ?? call.name).join(", ")}
              </p>
            )}
            <p className="text-xs text-muted-foreground">
              <span className="font-mono">{text(p.model)}</span> ·{" "}
              {(tokens.prompt ?? 0) + (tokens.completion ?? 0)} tokens ·{" "}
              {formatUsd(text(p.cost_usd))}
            </p>
          </>
        ),
      };
    }
    case "model_retry":
      return {
        icon: RefreshCwIcon,
        tone: "warning",
        title: <>Model call retried (attempt {text(p.attempt)})</>,
        body: (
          <p className="text-muted-foreground">
            <span className="font-mono">{text(p.code)}</span> — {text(p.detail)}
          </p>
        ),
      };
    case "tool_call":
      return {
        icon: WrenchIcon,
        title: (
          <>
            Calls {toolName(p)}
            {p.side_effect === true && (
              <Badge variant="outline" className="ml-2">
                Side effect
              </Badge>
            )}
          </>
        ),
        body: <Details summary="Arguments" value={p.arguments} />,
      };
    case "tool_result": {
      const status = text(p.status);
      return {
        icon: WrenchIcon,
        tone: status === "denied" || status === "failed" ? "error" : undefined,
        title: (
          <>
            {toolName(p)} · {status}
            {p.replayed === true && " (replayed after resume)"}
          </>
        ),
        body: (
          <>
            {p.error ? <p className="text-destructive">{text(p.error)}</p> : null}
            <Details summary="Result" value={p.result} />
          </>
        ),
      };
    }
    case "approval_requested":
      return {
        icon: ShieldAlertIcon,
        tone: "warning",
        title: (
          <>
            Approval requested to call <span className="font-mono">{text(p.tool)}</span>
            {p.risk_category ? (
              <Badge variant="warning" className="ml-2">
                {text(p.risk_category).replaceAll("_", " ")}
              </Badge>
            ) : null}
          </>
        ),
        body: (
          <>
            <p className="text-muted-foreground">
              The run stopped before this call and continues once an approver decides
              {p.expires_at ? ` (expires ${formatDateTime(text(p.expires_at))})` : ""}.
            </p>
            <ApprovalLinks
              ids={typeof p.approval_id === "string" ? [p.approval_id] : []}
              approvalHref={approvalHref}
            />
          </>
        ),
      };
    case "approval_decided": {
      const ids = Array.isArray(p.approvals)
        ? p.approvals.filter((id): id is string => typeof id === "string")
        : [];
      return {
        icon: ShieldCheckIcon,
        title: "Approval decided — the run continues",
        body: (
          <>
            <p className="text-muted-foreground">
              The tool call is sent again; the hub reports whether it was approved.
            </p>
            <ApprovalLinks ids={ids} approvalHref={approvalHref} />
          </>
        ),
      };
    }
    case "delegated":
      return {
        icon: WorkflowIcon,
        title: (
          <>
            Delegated to <span className="font-mono">{text(p.agent)}</span>
          </>
        ),
        body: <p className="line-clamp-3 text-muted-foreground">{text(p.task)}</p>,
      };
    case "resumed":
      return {
        icon: HistoryIcon,
        tone: "warning",
        title: <>Resumed from the last checkpoint (attempt {text(p.attempt)})</>,
      };
    case "warning":
      return { icon: CircleAlertIcon, tone: "warning", title: text(p.message) || "Warning" };
    case "final_answer":
      return {
        icon: FlagIcon,
        tone: "success",
        title: "Final answer",
        body: <p className="whitespace-pre-wrap">{text(p.content)}</p>,
      };
    default:
      return {
        icon: ActivityIcon,
        title: entry.type,
        body: <Details summary="Details" value={p} />,
      };
  }
}

/** Agent key per execution, learned from each execution's `created` event. */
function agentLabels(entries: TimelineEntry[]): Map<string, string> {
  const labels = new Map<string, string>();
  for (const entry of entries) {
    if (entry.type === "created" && typeof entry.payload.agent === "string")
      labels.set(entry.executionId, entry.payload.agent);
  }
  return labels;
}

function ConnectionIndicator({ state }: { state: TimelineState }) {
  if (state.connection === "live")
    return (
      <span className="inline-flex items-center gap-1.5 text-xs text-success">
        <span className="size-2 animate-pulse rounded-full bg-success" /> Live
      </span>
    );
  if (state.connection === "ended")
    return (
      <span className="text-xs text-muted-foreground">
        Timeline ended{state.endedWith ? ` · ${STATUS_LABELS[state.endedWith]}` : ""}
      </span>
    );
  if (state.connection === "error") return null;
  return (
    <span className="text-xs text-muted-foreground">
      {state.connection === "reconnecting" ? "Reconnecting…" : "Connecting…"}
    </span>
  );
}

export function ExecutionTimeline({
  state,
  rootExecutionId,
  approvalHref,
}: {
  state: TimelineState;
  rootExecutionId: string;
  /** Link target of an approval request (the approval center's detail page). */
  approvalHref?: (approvalId: string) => string;
}) {
  const labels = agentLabels(state.entries);
  const { title, description } = describeError(state.error);
  return (
    <section aria-label="Execution timeline" className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-medium">Timeline</h2>
        <ConnectionIndicator state={state} />
      </div>
      {state.connection === "error" && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm"
        >
          <span>
            The live timeline disconnected: {title}
            {description ? ` (${description})` : ""}
          </span>
          <Button variant="outline" size="sm" onClick={state.restart}>
            <RefreshCwIcon /> Reconnect
          </Button>
        </div>
      )}
      {state.entries.length === 0 ? (
        <p className="rounded-md border border-dashed px-4 py-6 text-center text-sm text-muted-foreground">
          {state.connection === "ended"
            ? "No events were recorded."
            : "Waiting for the first event…"}
        </p>
      ) : (
        <ol className="space-y-0">
          {state.entries.map((entry) => {
            const rendered = renderEntry(entry, approvalHref);
            const Icon = rendered.icon;
            const subAgent = entry.executionId !== rootExecutionId;
            return (
              <li
                key={entry.id}
                data-testid="timeline-event"
                data-type={entry.type}
                className={cn("relative flex gap-3 pb-4 text-sm", subAgent && "pl-6")}
              >
                <span
                  className={cn(
                    "mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-full border bg-background [&>svg]:size-3.5",
                    rendered.tone === "error" && "border-destructive/40 text-destructive",
                    rendered.tone === "warning" && "border-warning/40 text-warning",
                    rendered.tone === "success" && "border-success/40 text-success",
                  )}
                >
                  <Icon />
                </span>
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                    <span className="font-medium">{rendered.title}</span>
                    {subAgent && (
                      <Badge variant="outline" title={entry.executionId}>
                        <BotIcon /> {labels.get(entry.executionId) ?? shortId(entry.executionId)}
                      </Badge>
                    )}
                    <time
                      className="ml-auto text-xs text-muted-foreground"
                      dateTime={entry.createdAt}
                    >
                      {formatDateTime(entry.createdAt)}
                    </time>
                  </div>
                  {rendered.body}
                </div>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
