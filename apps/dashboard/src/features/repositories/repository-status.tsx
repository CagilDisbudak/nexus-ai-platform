import { CircleAlertIcon, CircleCheckIcon, LoaderCircleIcon } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { isIndexing, STAGE_LABELS, STATUS_LABELS } from "@/features/repositories/labels";
import type { RepositoryVersion } from "@/lib/api/repositories";

export function RepositoryStatusBadge({ version }: { version: RepositoryVersion | null }) {
  if (!version) return <Badge variant="secondary">No version</Badge>;
  if (version.status === "ready")
    return (
      <Badge variant="success" data-testid="repository-status">
        <CircleCheckIcon /> {STATUS_LABELS.ready}
      </Badge>
    );
  if (version.status === "failed")
    return (
      <Badge variant="destructive" data-testid="repository-status">
        <CircleAlertIcon /> {STATUS_LABELS.failed}
      </Badge>
    );
  return (
    <Badge variant="info" data-testid="repository-status">
      <LoaderCircleIcon className="animate-spin" /> {STATUS_LABELS[version.status]}
    </Badge>
  );
}

/** Status, live progress and stage while indexing, and the error of a failed version. */
export function RepositoryProgress({ version }: { version: RepositoryVersion | null }) {
  if (!version) return <RepositoryStatusBadge version={null} />;
  const stage = STAGE_LABELS[version.stage] ?? version.stage;
  return (
    <div className="min-w-44 space-y-1">
      <div className="flex items-center gap-1.5">
        <RepositoryStatusBadge version={version} />
        <span className="text-xs text-muted-foreground">v{version.number}</span>
      </div>
      {isIndexing(version.status) && (
        <div className="space-y-1">
          <div
            role="progressbar"
            aria-label={`Indexing progress: ${stage}`}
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
        <p className="max-w-80 text-[11px] text-muted-foreground" data-testid="repository-error">
          {version.error_code && <span className="font-mono">{version.error_code}</span>}
          {version.error_message && <span className="block">{version.error_message}</span>}
        </p>
      )}
    </div>
  );
}
