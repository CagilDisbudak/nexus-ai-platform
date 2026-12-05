import type { BudgetPeriod, UsageBucket } from "@/lib/api/gateway";

export const PERIOD_LABELS: Record<BudgetPeriod, string> = {
  daily: "Daily (resets 00:00 UTC)",
  monthly: "Monthly (resets on the 1st, UTC)",
  total: "Total (never resets)",
};

export const DAY_OPTIONS = [1, 7, 30] as const;
export type DayOption = (typeof DAY_OPTIONS)[number];

const DAY_MS = 86_400_000;

/** One bucket per UTC calendar day from `since` through `now`, zero-filled where nothing happened. */
export function fillDays(
  buckets: UsageBucket[],
  since: string,
  now: Date = new Date(),
): UsageBucket[] {
  const byKey = new Map(buckets.map((bucket) => [bucket.key, bucket]));
  const start = new Date(since);
  const first = Date.UTC(start.getUTCFullYear(), start.getUTCMonth(), start.getUTCDate());
  const last = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate());
  const days: UsageBucket[] = [];
  for (let day = first; day <= last; day += DAY_MS) {
    const key = new Date(day).toISOString().slice(0, 10);
    days.push(
      byKey.get(key) ?? {
        key,
        requests: 0,
        errors: 0,
        input_tokens: 0,
        output_tokens: 0,
        cost_usd: "0",
        estimated_cost_usd: "0",
        avg_latency_ms: null,
      },
    );
  }
  return days;
}

/** The smallest 1/2/5 × 10ⁿ value at or above `value`, for clean axis ticks. */
export function niceMax(value: number): number {
  if (value <= 1) return 1;
  const magnitude = 10 ** Math.floor(Math.log10(value));
  for (const step of [1, 2, 5, 10]) {
    if (step * magnitude >= value) return step * magnitude;
  }
  return 10 * magnitude;
}

const dayFormat = new Intl.DateTimeFormat("en", {
  month: "short",
  day: "numeric",
  timeZone: "UTC",
});

/** "2026-12-05" → "Dec 5" (UTC calendar day). */
export function formatDay(key: string): string {
  return dayFormat.format(new Date(`${key}T00:00:00Z`));
}
