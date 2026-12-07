import type { WorkflowRunStatus } from "@/lib/api/workflows";

export const RUN_STATUS: Record<
  WorkflowRunStatus,
  { label: string; variant: "info" | "warning" | "success" | "destructive" | "secondary" }
> = {
  running: { label: "Running", variant: "info" },
  suspended: { label: "Paused", variant: "warning" },
  completed: { label: "Completed", variant: "success" },
  failed: { label: "Failed", variant: "destructive" },
  cancelled: { label: "Cancelled", variant: "secondary" },
};

export const CATEGORY_ORDER = ["Flow", "Logic", "AI", "People", "Integrations", "Code"];
