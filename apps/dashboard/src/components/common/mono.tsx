import type * as React from "react";

import { cn } from "@/lib/utils";

export function Mono({ children, className }: { children: React.ReactNode; className?: string }) {
  return (
    <code className={cn("font-mono text-[12px] text-muted-foreground", className)}>{children}</code>
  );
}
