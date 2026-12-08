import { useEffect, useId, useRef, useState } from "react";

import { usePreferencesStore } from "@/lib/preferences";
import { cn } from "@/lib/utils";

function prefersReducedMotion(): boolean {
  return typeof window.matchMedia === "function"
    ? window.matchMedia("(prefers-reduced-motion: reduce)").matches
    : false;
}

/**
 * Counts up to `value` once when it first appears. Assistive technology always gets the final value;
 * the animation is skipped when motion is paused or reduced.
 */
export function CountUp({
  value,
  format,
  durationMs = 900,
}: {
  value: number;
  format: (value: number) => string;
  durationMs?: number;
}) {
  const motion = usePreferencesStore((state) => state.motion);
  const animate = motion && !prefersReducedMotion() && typeof requestAnimationFrame === "function";
  const [shown, setShown] = useState(animate ? 0 : value);
  const last = useRef(animate ? 0 : value);

  useEffect(() => {
    if (!animate) return;
    let frame = 0;
    const start = performance.now();
    const from = last.current;
    const tick = (now: number) => {
      const progress = Math.min(1, (now - start) / durationMs);
      const eased = 1 - Math.pow(1 - progress, 3);
      const next = from + (value - from) * eased;
      last.current = next;
      setShown(next);
      if (progress < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [animate, value, durationMs]);

  const display = animate ? shown : value;
  const rounded = Number.isInteger(value) ? Math.round(display) : display;
  return (
    <>
      <span aria-hidden="true">{format(rounded)}</span>
      <span className="sr-only">{format(value)}</span>
    </>
  );
}

/** A small trend line with a soft area; values are plotted left to right, oldest first. */
export function Sparkline({
  values,
  className,
  stroke = "var(--iris-dot)",
}: {
  values: number[];
  className?: string;
  stroke?: string;
}) {
  const gradient = useId();
  if (values.length < 2) return null;
  const width = 120;
  const height = 32;
  const max = Math.max(...values, 1);
  const step = width / (values.length - 1);
  const line = values
    .map((value, index) => {
      const x = index * step;
      const y = height - 2 - (value / max) * (height - 6);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      preserveAspectRatio="none"
      aria-hidden="true"
      className={cn("h-8 w-full overflow-visible", className)}
    >
      <defs>
        <linearGradient id={gradient} x1="0" x2="0" y1="0" y2="1">
          <stop offset="0" stopColor={stroke} stopOpacity="0.28" />
          <stop offset="1" stopColor={stroke} stopOpacity="0" />
        </linearGradient>
      </defs>
      <polygon points={`0,${height} ${line} ${width},${height}`} fill={`url(#${gradient})`} />
      <polyline
        points={line}
        fill="none"
        stroke={stroke}
        strokeWidth="1.6"
        strokeLinejoin="round"
        strokeLinecap="round"
        vectorEffect="non-scaling-stroke"
      />
    </svg>
  );
}

/** Horizontal meter; `value` and `max` share a unit. Over-budget fills red. */
export function Meter({ value, max, label }: { value: number; max: number; label: string }) {
  const ratio = max > 0 ? Math.min(1, value / max) : 0;
  const tone = ratio >= 1 ? "bg-red-dot" : ratio >= 0.8 ? "bg-amber-dot" : "bg-foreground";
  return (
    <div
      role="meter"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={max}
      aria-valuenow={value}
      className="h-1.5 overflow-hidden rounded-full bg-muted"
    >
      <div
        className={cn("h-full nx-growx rounded-full", tone)}
        style={{ width: `${(ratio * 100).toFixed(1)}%` }}
      />
    </div>
  );
}
