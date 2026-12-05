import { type KeyboardEvent, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { fillDays, formatDay, niceMax } from "@/features/llm-usage/labels";
import { formatMs, formatTokens, formatUsd } from "@/features/models/labels";
import type { UsageBucket } from "@/lib/api/gateway";
import { cn } from "@/lib/utils";

/*
 * Chart colors (validated with the dataviz palette checks, light on #ffffff and dark on the card
 * surface): successful requests use the primary teal, a darker selected step in dark mode so it stays
 * inside the dark lightness band; errors use the destructive status color and are always labeled.
 */
const SUCCESS_FILL = "bg-primary dark:bg-[oklch(0.68_0.12_182)]";
const ERROR_FILL = "bg-destructive";

function LegendKey({ className, label }: { className: string; label: string }) {
  return (
    <span className="flex items-center gap-1.5">
      <span aria-hidden className={cn("size-2.5 rounded-[2px]", className)} />
      {label}
    </span>
  );
}

/** Stacked columns of successful and failed requests per UTC day, with a table view. */
export function DailyRequestsChart({ buckets, since }: { buckets: UsageBucket[]; since: string }) {
  const days = fillDays(buckets, since);
  const [active, setActive] = useState<number | null>(null);
  const [showTable, setShowTable] = useState(false);
  const max = niceMax(Math.max(...days.map((day) => day.requests), 1));
  const totalRequests = days.reduce((sum, day) => sum + day.requests, 0);
  const totalErrors = days.reduce((sum, day) => sum + day.errors, 0);
  const labelEvery = Math.ceil(days.length / 7);
  const current = active === null ? null : days[active];

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const lastIndex = days.length - 1;
    const moves: Record<string, number> = {
      ArrowLeft: Math.max(0, (active ?? lastIndex) - 1),
      ArrowRight: Math.min(lastIndex, (active ?? lastIndex) + 1),
      Home: 0,
      End: lastIndex,
    };
    if (event.key in moves) {
      event.preventDefault();
      setActive(moves[event.key] ?? null);
    } else if (event.key === "Escape") {
      setActive(null);
    }
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
        <div className="flex items-center gap-4">
          <LegendKey className={SUCCESS_FILL} label="Successful" />
          <LegendKey className={ERROR_FILL} label="Errors" />
        </div>
        <Button
          variant="ghost"
          size="sm"
          aria-pressed={showTable}
          onClick={() => setShowTable((value) => !value)}
        >
          {showTable ? "Show chart" : "Table view"}
        </Button>
      </div>
      {showTable ? (
        <Table>
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead>Day (UTC)</TableHead>
              <TableHead className="text-right">Requests</TableHead>
              <TableHead className="text-right">Errors</TableHead>
              <TableHead className="text-right">Tokens</TableHead>
              <TableHead className="text-right">Provider cost</TableHead>
              <TableHead className="text-right">Est. local cost</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {days.map((day) => (
              <TableRow key={day.key}>
                <TableCell>{formatDay(day.key)}</TableCell>
                <TableCell className="text-right tabular-nums">{day.requests}</TableCell>
                <TableCell className="text-right tabular-nums">{day.errors}</TableCell>
                <TableCell className="text-right tabular-nums">
                  {formatTokens(day.input_tokens + day.output_tokens)}
                </TableCell>
                <TableCell className="text-right tabular-nums">{formatUsd(day.cost_usd)}</TableCell>
                <TableCell className="text-right tabular-nums">
                  {formatUsd(day.estimated_cost_usd)}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      ) : (
        <div className="grid grid-cols-[2.5rem_minmax(0,1fr)] gap-x-2">
          <div className="relative h-44 text-right text-[11px] text-muted-foreground tabular-nums">
            <span className="absolute top-0 right-0 -translate-y-1/2">
              {max.toLocaleString("en")}
            </span>
            {Number.isInteger(max / 2) && (
              <span className="absolute top-1/2 right-0 -translate-y-1/2">
                {(max / 2).toLocaleString("en")}
              </span>
            )}
            <span className="absolute right-0 bottom-0 translate-y-1/2">0</span>
          </div>
          <div
            role="group"
            tabIndex={0}
            aria-label={`Requests per day: ${totalRequests} requests and ${totalErrors} errors over ${days.length} days. Use the arrow keys to read each day, or open the table view.`}
            className="relative h-44 rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring/50"
            onKeyDown={onKeyDown}
            onFocus={() => setActive((value) => value ?? days.length - 1)}
            onBlur={() => setActive(null)}
            onPointerLeave={() => setActive(null)}
          >
            <div aria-hidden className="absolute inset-x-0 top-0 border-t border-border/70" />
            <div aria-hidden className="absolute inset-x-0 top-1/2 border-t border-border/70" />
            <div aria-hidden className="absolute inset-x-0 bottom-0 border-t border-border" />
            <div className="absolute inset-0 flex items-end">
              {days.map((day, index) => {
                const success = day.requests - day.errors;
                return (
                  <div
                    key={day.key}
                    aria-hidden
                    className={cn(
                      "flex h-full min-w-0 flex-1 flex-col items-center justify-end px-[1px]",
                      active === index && "bg-muted/60",
                    )}
                    onPointerEnter={() => setActive(index)}
                  >
                    <div className="flex h-full w-full max-w-6 flex-col justify-end gap-[2px]">
                      {day.errors > 0 && (
                        <div
                          className={cn(ERROR_FILL, "w-full rounded-t-[4px]")}
                          style={{ height: `${(day.errors / max) * 100}%` }}
                        />
                      )}
                      {success > 0 && (
                        <div
                          className={cn(
                            SUCCESS_FILL,
                            "w-full",
                            day.errors === 0 && "rounded-t-[4px]",
                          )}
                          style={{ height: `${(success / max) * 100}%` }}
                        />
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
            {current && active !== null && (
              <div
                role="status"
                className="pointer-events-none absolute top-0 z-10 rounded-md border bg-popover px-2.5 py-1.5 text-xs whitespace-nowrap shadow-md"
                // Beside the hovered column, inside the plot: it never covers that bar or the controls.
                style={
                  active >= days.length / 2
                    ? { right: `calc(${100 - (active / days.length) * 100}% + 6px)` }
                    : { left: `calc(${((active + 1) / days.length) * 100}% + 6px)` }
                }
              >
                <p className="font-semibold">
                  {current.requests.toLocaleString("en")} request{current.requests === 1 ? "" : "s"}
                </p>
                <p className="text-muted-foreground">
                  {current.errors} error{current.errors === 1 ? "" : "s"} ·{" "}
                  {formatTokens(current.input_tokens + current.output_tokens)} tokens
                </p>
                <p className="text-muted-foreground">{formatDay(current.key)} (UTC)</p>
              </div>
            )}
          </div>
          <div />
          <div className="relative mt-1.5 flex text-[11px] text-muted-foreground">
            {days.map((day, index) => (
              <span key={day.key} className="min-w-0 flex-1 text-center whitespace-nowrap">
                {(index % labelEvery === 0 || index === days.length - 1) &&
                (index === days.length - 1 || days.length - 1 - index >= labelEvery / 2)
                  ? formatDay(day.key)
                  : ""}
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

/** Requests per model as ranked bars, with tokens, cost, and latency in the same rows. */
export function ModelBreakdown({ buckets }: { buckets: UsageBucket[] }) {
  const max = Math.max(...buckets.map((bucket) => bucket.requests), 1);
  return (
    <Table>
      <TableHeader>
        <TableRow className="hover:bg-transparent">
          <TableHead>Model</TableHead>
          <TableHead className="w-[40%]">Requests</TableHead>
          <TableHead className="text-right">Errors</TableHead>
          <TableHead className="text-right">Tokens in / out</TableHead>
          <TableHead className="text-right">Provider cost</TableHead>
          <TableHead className="text-right">Est. local cost</TableHead>
          <TableHead className="text-right">Avg latency</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {buckets.map((bucket) => (
          <TableRow key={bucket.key}>
            <TableCell className="font-mono text-[12.5px]">
              {bucket.key === "(none)" ? (
                <span className="font-sans text-muted-foreground">No model selected</span>
              ) : (
                bucket.key
              )}
            </TableCell>
            <TableCell>
              <div className="flex items-center gap-2">
                <div
                  aria-hidden
                  className={cn(SUCCESS_FILL, "h-3 rounded-r-[4px]")}
                  style={{ width: `${Math.max((bucket.requests / max) * 80, 1)}%` }}
                />
                <span className="text-xs tabular-nums">{bucket.requests.toLocaleString("en")}</span>
              </div>
            </TableCell>
            <TableCell className="text-right tabular-nums">{bucket.errors}</TableCell>
            <TableCell className="text-right whitespace-nowrap tabular-nums">
              {formatTokens(bucket.input_tokens)} / {formatTokens(bucket.output_tokens)}
            </TableCell>
            <TableCell className="text-right tabular-nums">{formatUsd(bucket.cost_usd)}</TableCell>
            <TableCell className="text-right tabular-nums">
              {formatUsd(bucket.estimated_cost_usd)}
            </TableCell>
            <TableCell className="text-right tabular-nums">
              {formatMs(bucket.avg_latency_ms)}
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}
