import { describeDetail, stepLabel } from "@/features/knowledge/retrieval";
import { formatMs } from "@/features/models/labels";
import type { StrategyStep } from "@/lib/api/knowledge";
import { cn } from "@/lib/utils";

/**
 * The steps a retrieval strategy took, in order: searches, generated or rewritten queries, grades, fusion,
 * reranking, and graph entities. Details are rendered generically from what the engine reported.
 */
export function StrategySteps({
  steps,
  label = "Retrieval steps",
}: {
  steps: StrategyStep[];
  label?: string;
}) {
  if (steps.length === 0)
    return <p className="text-xs text-muted-foreground">No retrieval steps were recorded.</p>;
  return (
    <ol aria-label={label} className="space-y-3 border-l pl-4">
      {steps.map((step, index) => {
        const rows = describeDetail(step.detail);
        const failed = rows.some((row) => row.problem);
        return (
          <li key={`${step.name}-${index}`} className="relative" data-testid="strategy-step">
            <span
              aria-hidden
              className={cn(
                "absolute top-1.5 -left-[21px] size-2.5 rounded-full border-2 bg-background",
                failed ? "border-destructive" : "border-primary",
              )}
            />
            <div className="flex items-baseline justify-between gap-2 text-sm">
              <span className="font-medium">{stepLabel(step.name)}</span>
              <span className="shrink-0 text-xs text-muted-foreground tabular-nums">
                {formatMs(step.latency_ms)}
              </span>
            </div>
            {rows.length > 0 && (
              <dl className="mt-1 grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-0.5 text-xs">
                {rows.map((row) => (
                  <div key={row.key} className="contents">
                    <dt className="text-muted-foreground">{row.label}</dt>
                    <dd className={cn("break-words", row.problem && "text-destructive")}>
                      {row.value.kind === "text" ? (
                        row.value.text
                      ) : (
                        <ul className="list-disc space-y-0.5 pl-4">
                          {row.value.items.map((item, position) => (
                            <li key={position}>{item}</li>
                          ))}
                        </ul>
                      )}
                    </dd>
                  </div>
                ))}
              </dl>
            )}
          </li>
        );
      })}
    </ol>
  );
}
