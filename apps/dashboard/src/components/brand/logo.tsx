import { cn } from "@/lib/utils";

const TILE = "#12161B";
const TILE_EDGE = "#2A3038";
const STEM = "#F1F2F4";
const LINK = "#2EE6C5";

/**
 * The NexusAI mark: an "N" drawn as two services joined by one governed link. The aqua diagonal is
 * the control plane connecting a request (top left) to its outcome (bottom right). Colors are fixed so
 * the mark reads the same on light and dark surfaces. `compact` is the small-size drawing (≤ 24 px):
 * thicker strokes and no nodes.
 */
export function LogoMark({
  className,
  animated = false,
  compact = false,
}: {
  className?: string;
  animated?: boolean;
  compact?: boolean;
}) {
  if (compact)
    return (
      <svg viewBox="0 0 32 32" fill="none" aria-hidden="true" className={cn("size-5", className)}>
        <rect width="32" height="32" rx="7" fill={TILE} />
        <path d="M10 9V23M22 9V23" stroke={STEM} strokeWidth="3.6" strokeLinecap="round" />
        <path d="M10 9 22 23" stroke={LINK} strokeWidth="3.6" strokeLinecap="round" />
      </svg>
    );
  return (
    <svg viewBox="0 0 32 32" fill="none" aria-hidden="true" className={cn("size-7", className)}>
      <rect x="0.5" y="0.5" width="31" height="31" rx="9" fill={TILE} stroke={TILE_EDGE} />
      <path
        d="M10.5 9.5V22.5M21.5 9.5V22.5"
        stroke={STEM}
        strokeWidth="2.2"
        strokeLinecap="round"
      />
      <path
        d="M10.5 9.5 21.5 22.5"
        stroke={LINK}
        strokeWidth="2.2"
        strokeLinecap="round"
        pathLength={30}
        strokeDasharray={animated ? 30 : undefined}
        style={
          animated
            ? { animation: "nx-logo-draw 0.9s 0.15s cubic-bezier(0.2, 0.7, 0.2, 1) backwards" }
            : undefined
        }
      />
      <circle cx="21.5" cy="9.5" r="1.9" fill={STEM} />
      <circle cx="10.5" cy="22.5" r="1.9" fill={STEM} />
      <circle cx="10.5" cy="9.5" r="2.6" fill={LINK} />
      <circle cx="21.5" cy="22.5" r="2.6" fill={LINK} />
      {animated && (
        <circle r="1.3" fill="#FFFFFF" className="nx-motion-only" opacity="0">
          <animateMotion dur="4.2s" repeatCount="indefinite" path="M10.5 9.5 21.5 22.5" />
          <animate
            attributeName="opacity"
            dur="4.2s"
            repeatCount="indefinite"
            values="0;1;1;0;0"
            keyTimes="0;0.06;0.3;0.36;1"
          />
        </circle>
      )}
    </svg>
  );
}

export function Wordmark({ className }: { className?: string }) {
  return (
    <span className={cn("text-[15px] font-semibold tracking-[-0.035em]", className)}>
      Nexus
      <span className="ml-[3px] font-mono text-[0.8em] font-medium tracking-[0.08em] text-signal">
        AI
      </span>
    </span>
  );
}

export function Logo({
  className,
  collapsed = false,
}: {
  className?: string;
  collapsed?: boolean;
}) {
  return (
    <span className={cn("inline-flex items-center gap-2.5", className)}>
      <LogoMark />
      {!collapsed && <Wordmark />}
    </span>
  );
}
