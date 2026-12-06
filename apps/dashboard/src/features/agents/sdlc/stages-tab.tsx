import {
  CircleCheckIcon,
  CircleDashedIcon,
  CircleXIcon,
  HourglassIcon,
  LoaderCircleIcon,
} from "lucide-react";
import { Link } from "react-router";

import {
  STAGE_STATE_LABELS,
  type StageState,
  type StageStatus,
} from "@/features/agents/sdlc/stages";
import { cn, shortId } from "@/lib/utils";

const STATE_ICONS: Record<StageState, typeof CircleCheckIcon> = {
  done: CircleCheckIcon,
  in_progress: LoaderCircleIcon,
  waiting: HourglassIcon,
  failed: CircleXIcon,
  not_started: CircleDashedIcon,
};

const STATE_CLASSES: Record<StageState, string> = {
  done: "text-success",
  in_progress: "animate-spin text-info",
  waiting: "text-warning",
  failed: "text-destructive",
  not_started: "text-muted-foreground",
};

/** The twelve stages as a checklist, each with its state and the evidence behind it. */
export function StagesChecklist({
  stages,
  approvalHref,
}: {
  stages: StageStatus[];
  approvalHref: (approvalId: string) => string;
}) {
  const done = stages.filter((stage) => stage.state === "done").length;
  return (
    <div className="space-y-3">
      <p className="text-sm text-muted-foreground">
        {done} of {stages.length} stages done. States are derived from the recorded tool calls,
        sub-agent runs, and approvals; the lead may skip or reorder stages, and approvals are
        enforced regardless.
      </p>
      <ol aria-label="SDLC stages" className="grid gap-1 md:grid-cols-2">
        {stages.map((stage) => {
          const Icon = STATE_ICONS[stage.state];
          return (
            <li
              key={stage.key}
              data-testid="sdlc-stage"
              data-state={stage.state}
              className={cn(
                "flex items-start gap-2.5 rounded-md border px-3 py-2",
                stage.state === "waiting" && "border-warning/40 bg-warning/5",
                stage.state === "failed" && "border-destructive/30 bg-destructive/5",
              )}
            >
              <Icon
                className={cn("mt-0.5 size-4 shrink-0", STATE_CLASSES[stage.state])}
                aria-hidden
              />
              <div className="min-w-0 space-y-0.5">
                <p className="text-sm font-medium">
                  <span className="text-muted-foreground tabular-nums">{stage.number}.</span>{" "}
                  {stage.label}
                  <span className="sr-only">: {STAGE_STATE_LABELS[stage.state]}</span>
                </p>
                <p className="text-xs text-muted-foreground">
                  <span className="font-medium" aria-hidden>
                    {STAGE_STATE_LABELS[stage.state]}
                  </span>
                  {stage.detail ? ` · ${stage.detail}` : ""}
                </p>
                {stage.approvalId && (
                  <Link
                    to={approvalHref(stage.approvalId)}
                    className="text-xs underline-offset-2 hover:underline"
                  >
                    Open approval request {shortId(stage.approvalId)}
                  </Link>
                )}
                <p className="text-[11px] text-muted-foreground/80">Evidence: {stage.evidence}</p>
              </div>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
