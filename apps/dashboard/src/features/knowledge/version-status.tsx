import { CircleAlertIcon, CircleCheckIcon, LoaderCircleIcon } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { isInProgress, STAGE_LABELS, STATUS_LABELS } from "@/features/knowledge/labels";
import type { DocumentVersion } from "@/lib/api/knowledge";

export function VersionStatusBadge({ version }: { version: DocumentVersion }) {
  if (version.status === "ready")
    return (
      <Badge variant="success">
        <CircleCheckIcon /> {STATUS_LABELS.ready}
      </Badge>
    );
  if (version.status === "failed")
    return (
      <Badge variant="destructive">
        <CircleAlertIcon /> {STATUS_LABELS.failed}
      </Badge>
    );
  return (
    <Badge variant="info">
      <LoaderCircleIcon className="animate-spin" /> {STATUS_LABELS[version.status]}
    </Badge>
  );
}

/** Status, live progress while ingesting, and the error of a failed version. */
export function VersionProgress({ version }: { version: DocumentVersion }) {
  const stage = STAGE_LABELS[version.stage] ?? version.stage;
  return (
    <div className="min-w-40 space-y-1">
      <VersionStatusBadge version={version} />
      {isInProgress(version.status) && (
        <div className="space-y-1">
          <div
            role="progressbar"
            aria-label={`Ingestion progress: ${stage}`}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={version.progress}
            className="h-1.5 w-full overflow-hidden rounded-full bg-muted"
          >
            <div
              className="h-full rounded-full bg-primary transition-[width] duration-500"
              style={{ width: `${Math.max(version.progress, 3)}%` }}
            />
          </div>
          <p className="text-[11px] text-muted-foreground">
            {stage} · {version.progress}%
            {version.error_code === "retrying" && " · retrying after a temporary error"}
          </p>
        </div>
      )}
      {version.status === "failed" && (
        <p className="max-w-72 text-[11px] text-muted-foreground">
          {version.error_code && <span className="font-mono">{version.error_code}</span>}
          {version.error_message && <span className="block">{version.error_message}</span>}
        </p>
      )}
    </div>
  );
}
