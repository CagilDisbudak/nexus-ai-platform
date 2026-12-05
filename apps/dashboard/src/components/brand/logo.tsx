import { cn } from "@/lib/utils";

/** The NexusAI mark: a hexagonal frame with three nodes converging on a core. */
export function LogoMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" fill="none" aria-hidden="true" className={cn("size-7", className)}>
      <rect width="32" height="32" rx="8" className="fill-primary/10" />
      <g className="stroke-primary" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
        <path d="M16 5.5 25.1 10.75v10.5L16 26.5 6.9 21.25v-10.5Z" opacity=".45" />
        <path d="M16 16 16 5.5M16 16l9.1 5.25M16 16l-9.1 5.25" />
      </g>
      <g className="fill-primary">
        <circle cx="16" cy="16" r="3" />
        <circle cx="16" cy="5.5" r="2" />
        <circle cx="25.1" cy="21.25" r="2" />
        <circle cx="6.9" cy="21.25" r="2" />
      </g>
    </svg>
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
      {!collapsed && (
        <span className="text-[15px] font-semibold tracking-tight">
          Nexus<span className="text-primary">AI</span>
        </span>
      )}
    </span>
  );
}
