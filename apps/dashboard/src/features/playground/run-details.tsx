import { CircleSlashIcon, ShuffleIcon, TriangleAlertIcon } from "lucide-react";

import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { CostBasisBadge } from "@/features/models/gateway-badges";
import { formatMs, formatTokens, formatUsd } from "@/features/models/labels";
import type { RunInfo } from "@/features/playground/chat-run";
import { RouteAttempts } from "@/features/playground/route-attempts";

/** Routing, usage, cost, and timing of one completed (or interrupted) request. */
export function RunDetails({ run }: { run: RunInfo }) {
  const finished = run.status === "done" || run.status === "error" || run.status === "stopped";
  return (
    <div className="space-y-2">
      {run.fallbackFrom && run.model && (
        <Alert variant="info" className="py-2 text-xs">
          <ShuffleIcon />
          <p>
            Fallback used: <code className="font-mono">{run.fallbackFrom}</code> could not answer,
            so <code className="font-mono">{run.model}</code> served this request.
          </p>
        </Alert>
      )}
      {run.warnings.length > 0 && (
        <Alert variant="warning">
          <TriangleAlertIcon />
          <div className="space-y-1">
            {run.warnings.map((warning) => (
              <p key={warning}>{warning}</p>
            ))}
          </div>
        </Alert>
      )}
      {run.streamError && (
        <Alert variant="destructive">
          <CircleSlashIcon />
          <div>
            <p className="font-medium">
              The response was interrupted
              <span className="ml-2 font-mono text-[11px] font-normal text-muted-foreground">
                {run.streamError.code}
              </span>
            </p>
            <p className="text-muted-foreground">{run.streamError.detail}</p>
          </div>
        </Alert>
      )}
      {run.status === "stopped" && (
        <p className="text-xs text-muted-foreground">
          Stopped. The gateway still records usage for the partial response.
        </p>
      )}
      {finished && run.usage && (
        <dl className="flex flex-wrap items-center gap-x-5 gap-y-1 text-xs text-muted-foreground">
          <div className="flex items-center gap-1.5">
            <dt>Tokens</dt>
            <dd className="text-foreground tabular-nums">
              {formatTokens(run.usage.promptTokens)} in · {formatTokens(run.usage.completionTokens)}{" "}
              out
              {run.usage.reasoningTokens > 0 &&
                ` (incl. ${formatTokens(run.usage.reasoningTokens)} reasoning)`}
            </dd>
            {run.usage.estimated && (
              <Badge
                variant="outline"
                title="The provider did not report usage; the gateway counted the tokens."
              >
                Estimated
              </Badge>
            )}
          </div>
          {run.cost && (
            <div className="flex items-center gap-1.5">
              <dt>Cost</dt>
              <dd className="flex items-center gap-1.5 text-foreground tabular-nums">
                {formatUsd(run.cost.amount_usd)} <CostBasisBadge basis={run.cost.basis} />
              </dd>
            </div>
          )}
          <div className="flex items-center gap-1.5">
            <dt>Latency</dt>
            <dd className="text-foreground tabular-nums">{formatMs(run.latencyMs)}</dd>
          </div>
          {run.streamed && (
            <div className="flex items-center gap-1.5">
              <dt>Time to first token</dt>
              <dd className="text-foreground tabular-nums">{formatMs(run.ttftMs)}</dd>
            </div>
          )}
        </dl>
      )}
      {run.route.length > 0 && (
        <details
          className="rounded-md border px-3 py-2 text-xs"
          open={run.route.length > 1 || Boolean(run.fallbackFrom)}
        >
          <summary className="cursor-pointer text-muted-foreground select-none">
            Route · {run.route.length} attempt{run.route.length === 1 ? "" : "s"}
          </summary>
          <div className="pt-2">
            <RouteAttempts route={run.route} />
          </div>
        </details>
      )}
    </div>
  );
}
