import { Badge } from "@/components/ui/badge";
import { kindOption, OUTCOME_LABELS } from "@/features/models/labels";
import type { RouteAttempt } from "@/lib/api/gateway";

const SKIPPED = new Set(["circuit_open", "rate_limited_locally", "pending"]);

/** The models the gateway tried for one request, in order. */
export function RouteAttempts({ route }: { route: RouteAttempt[] }) {
  return (
    <ol className="space-y-1" aria-label="Route attempts">
      {route.map((attempt, index) => {
        const variant =
          attempt.outcome === "success"
            ? "success"
            : SKIPPED.has(attempt.outcome)
              ? "secondary"
              : "destructive";
        return (
          <li
            key={`${attempt.model}-${index}`}
            className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs"
          >
            <span className="w-4 text-right text-muted-foreground tabular-nums">{index + 1}.</span>
            <code className="font-mono text-[12px] text-foreground">{attempt.model}</code>
            <span className="text-muted-foreground">{kindOption(attempt.provider_kind).label}</span>
            <Badge variant={variant}>{OUTCOME_LABELS[attempt.outcome] ?? attempt.outcome}</Badge>
            {attempt.tries > 1 && (
              <span className="text-muted-foreground">{attempt.tries} tries</span>
            )}
            {attempt.detail && (
              <span className="basis-full pl-6 text-muted-foreground">{attempt.detail}</span>
            )}
          </li>
        );
      })}
    </ol>
  );
}
