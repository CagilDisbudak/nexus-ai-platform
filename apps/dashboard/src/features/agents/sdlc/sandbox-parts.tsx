import { BoxIcon, LoaderCircleIcon } from "lucide-react";

import { EmptyState } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import type { Sandbox, SandboxStatus } from "@/lib/api/sandboxes";
import { formatDateTime, formatRelative } from "@/lib/utils";

const STATUS_LABELS: Record<SandboxStatus, string> = {
  creating: "Creating",
  ready: "Ready",
  failed: "Failed",
  destroyed: "Destroyed",
  expired: "Expired",
};

const STATUS_VARIANTS = {
  creating: "info",
  ready: "success",
  failed: "destructive",
  destroyed: "secondary",
  expired: "secondary",
} as const;

export function SandboxStatusBadge({ sandbox }: { sandbox: Sandbox }) {
  const when =
    sandbox.status === "ready" || sandbox.status === "creating"
      ? `expires ${formatRelative(sandbox.expires_at)}`
      : sandbox.destroyed_at
        ? `${sandbox.status} ${formatRelative(sandbox.destroyed_at)}`
        : null;
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
      <Badge variant={STATUS_VARIANTS[sandbox.status]} data-testid="sandbox-status">
        {sandbox.status === "creating" && <LoaderCircleIcon className="animate-spin" />}
        Sandbox {STATUS_LABELS[sandbox.status].toLowerCase()}
      </Badge>
      {when && <span title={formatDateTime(sandbox.expires_at)}>{when}</span>}
    </span>
  );
}

/** Why live sandbox content (files, live diff) is not available. */
export function SandboxUnavailable({ sandbox, what }: { sandbox: Sandbox | null; what: string }) {
  if (!sandbox)
    return (
      <EmptyState
        icon={BoxIcon}
        title="No sandbox yet"
        description={`The run's first sandbox tool call creates an isolated copy of the repository (no network, read-only root, resource limits). ${what} appear here once it exists.`}
      />
    );
  if (sandbox.status === "creating")
    return (
      <EmptyState
        icon={LoaderCircleIcon}
        title="Creating the sandbox…"
        description="The repository snapshot is being copied into a new isolated container."
      />
    );
  return (
    <EmptyState
      icon={BoxIcon}
      title={`The sandbox is ${STATUS_LABELS[sandbox.status].toLowerCase()}`}
      description={
        sandbox.status === "failed"
          ? `It could not be created${sandbox.error ? `: ${sandbox.error}` : "."}`
          : `It was removed ${sandbox.destroyed_at ? formatDateTime(sandbox.destroyed_at) : "after its lifetime"}, so its files are gone. Recorded runs (tests, scans, diffs) and the report stay available.`
      }
    />
  );
}
