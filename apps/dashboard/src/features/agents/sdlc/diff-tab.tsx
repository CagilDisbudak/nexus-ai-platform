import { useQuery } from "@tanstack/react-query";
import { FileDiffIcon, RefreshCwIcon, TriangleAlertIcon } from "lucide-react";
import { useMemo, useState } from "react";

import { DiffViewer } from "@/components/code/code-viewer";
import { monacoLanguage } from "@/components/code/languages";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { type DiffFile, parseUnifiedDiff } from "@/features/agents/sdlc/diff";
import { SandboxUnavailable } from "@/features/agents/sdlc/sandbox-parts";
import { repositoriesApi, repositoryKeys } from "@/lib/api/repositories";
import { type Sandbox, type SandboxDiff, sandboxesApi, sandboxKeys } from "@/lib/api/sandboxes";
import { cn, formatDateTime } from "@/lib/utils";

const KIND_LABELS = { added: "A", deleted: "D", modified: "M", renamed: "R" } as const;
const KIND_VARIANTS = {
  added: "success",
  deleted: "destructive",
  modified: "warning",
  renamed: "info",
} as const;

/** A diff recorded earlier (a diff run's output, or the lead's sandbox_diff call), for gone sandboxes. */
export interface RecordedDiff {
  diff: string;
  stat: string | null;
  recordedAt: string;
  truncated: boolean;
}

/** A unified diff, colored by line kind. */
export function UnifiedDiff({ patch, label }: { patch: string; label: string }) {
  return (
    <pre
      aria-label={label}
      className="max-h-[560px] overflow-auto rounded-md border bg-muted/30 py-2 font-mono text-[12px] leading-[19px]"
    >
      {patch.split("\n").map((line, index) => (
        <div
          key={index}
          className={cn(
            "px-3 whitespace-pre",
            line.startsWith("+") && !line.startsWith("+++") && "bg-success/10 text-success",
            line.startsWith("-") && !line.startsWith("---") && "bg-destructive/10 text-destructive",
            line.startsWith("@@") && "text-info",
            (line.startsWith("diff --git") || line.startsWith("index")) && "text-muted-foreground",
          )}
        >
          {line || " "}
        </div>
      ))}
    </pre>
  );
}

function SideBySide({ file, sandbox }: { file: DiffFile; sandbox: Sandbox }) {
  const originalPath = file.oldPath ?? file.path;
  const versionId = sandbox.version_id ?? undefined;
  const original = useQuery({
    queryKey: repositoryKeys.file(sandbox.repository_id, versionId ?? "current", originalPath),
    queryFn: () => repositoriesApi.file(sandbox.repository_id, originalPath, versionId),
    enabled: file.kind !== "added",
  });
  const modified = useQuery({
    queryKey: sandboxKeys.file(sandbox.id, file.path),
    queryFn: () => sandboxesApi.file(sandbox.id, file.path),
    enabled: file.kind !== "deleted",
  });
  if (
    (file.kind !== "added" && original.isPending) ||
    (file.kind !== "deleted" && modified.isPending)
  )
    return <Skeleton className="h-[520px]" role="status" aria-label="Loading diff" />;
  const error = original.error ?? modified.error;
  if (error)
    return (
      <div className="space-y-2">
        <ErrorState error={error} />
        <UnifiedDiff patch={file.patch} label={`Changes to ${file.path}`} />
      </div>
    );
  return (
    <DiffViewer
      original={file.kind === "added" ? "" : (original.data?.content ?? "")}
      modified={file.kind === "deleted" ? "" : (modified.data?.content ?? "")}
      language={monacoLanguage(file.path)}
      label={`Changes to ${file.path}`}
    />
  );
}

function DiffBody({
  diff,
  stat,
  truncated,
  sandbox,
  source,
}: {
  diff: string;
  stat: Pick<SandboxDiff, "files_changed" | "insertions" | "deletions"> | null;
  truncated: boolean;
  /** The live sandbox, for side-by-side views; null for recorded diffs. */
  sandbox: Sandbox | null;
  source: string;
}) {
  const files = useMemo(() => parseUnifiedDiff(diff), [diff]);
  const [selected, setSelected] = useState<string | null>(null);
  const [mode, setMode] = useState<"side" | "unified">(sandbox ? "side" : "unified");
  const current = files.find((file) => file.path === selected) ?? files[0];
  const additions = stat?.insertions ?? files.reduce((sum, file) => sum + file.additions, 0);
  const deletions = stat?.deletions ?? files.reduce((sum, file) => sum + file.deletions, 0);

  if (files.length === 0)
    return (
      <EmptyState
        icon={FileDiffIcon}
        title="No changes yet"
        description="The sandbox still matches the repository snapshot."
      />
    );
  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="tabular-nums" data-testid="diff-stat">
          {stat?.files_changed ?? files.length} files changed ·{" "}
          <span className="text-success">+{additions}</span>{" "}
          <span className="text-destructive">−{deletions}</span>
        </span>
        <span className="text-xs text-muted-foreground">{source}</span>
        {truncated && (
          <Badge variant="warning">
            <TriangleAlertIcon /> Truncated
          </Badge>
        )}
        {sandbox && (
          <div
            role="radiogroup"
            aria-label="Diff layout"
            className="ml-auto inline-flex rounded-md border p-0.5"
          >
            {(["side", "unified"] as const).map((value) => (
              <button
                key={value}
                type="button"
                role="radio"
                aria-checked={mode === value}
                onClick={() => setMode(value)}
                className={cn(
                  "rounded-[5px] px-2.5 py-0.5 text-xs",
                  mode === value
                    ? "bg-secondary font-medium text-secondary-foreground"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {value === "side" ? "Side by side" : "Unified"}
              </button>
            ))}
          </div>
        )}
      </div>
      <div className="grid gap-4 lg:grid-cols-[260px_minmax(0,1fr)]">
        <ul aria-label="Changed files" className="space-y-0.5">
          {files.map((file) => (
            <li key={`${file.oldPath ?? ""}:${file.path}`}>
              <button
                type="button"
                aria-current={current?.path === file.path ? "true" : undefined}
                onClick={() => setSelected(file.path)}
                className={cn(
                  "flex w-full items-center gap-2 rounded px-1.5 py-1 text-left text-sm hover:bg-muted",
                  current?.path === file.path && "bg-secondary",
                )}
                title={file.oldPath ? `${file.oldPath} → ${file.path}` : file.path}
              >
                <Badge
                  variant={KIND_VARIANTS[file.kind]}
                  className="font-mono"
                  aria-label={file.kind}
                >
                  {KIND_LABELS[file.kind]}
                </Badge>
                <span className="truncate font-mono text-xs">{file.path}</span>
                <span className="ml-auto shrink-0 text-[11px] tabular-nums">
                  <span className="text-success">+{file.additions}</span>{" "}
                  <span className="text-destructive">−{file.deletions}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
        {current &&
          (current.binary ? (
            <p className="text-sm text-muted-foreground">Binary file; no text diff.</p>
          ) : sandbox && mode === "side" ? (
            <SideBySide key={current.path} file={current} sandbox={sandbox} />
          ) : (
            <UnifiedDiff patch={current.patch} label={`Changes to ${current.path}`} />
          ))}
      </div>
    </div>
  );
}

/** The sandbox's changes against the analyzed snapshot: live while the sandbox exists, recorded after. */
export function DiffTab({
  sandbox,
  recorded,
}: {
  sandbox: Sandbox | null;
  recorded: RecordedDiff | null;
}) {
  const live = sandbox?.status === "ready";
  const diff = useQuery({
    queryKey: sandboxKeys.diff(sandbox?.id ?? ""),
    queryFn: () => sandboxesApi.diff(sandbox?.id ?? ""),
    enabled: live,
  });
  if (live) {
    if (diff.isPending)
      return <Skeleton className="h-96" role="status" aria-label="Loading diff" />;
    if (diff.isError) return <ErrorState error={diff.error} onRetry={() => void diff.refetch()} />;
    return (
      <div className="grid gap-2">
        <div className="flex justify-end">
          <Button
            variant="outline"
            size="sm"
            onClick={() => void diff.refetch()}
            disabled={diff.isFetching}
          >
            <RefreshCwIcon className={cn(diff.isFetching && "animate-spin")} /> Refresh
          </Button>
        </div>
        <DiffBody
          diff={diff.data.diff}
          stat={diff.data}
          truncated={diff.data.truncated}
          sandbox={sandbox}
          source={`Live from the sandbox, against base commit ${diff.data.base_commit.slice(0, 12)}`}
        />
      </div>
    );
  }
  if (recorded)
    return (
      <div className="grid gap-3">
        {sandbox && <SandboxUnavailableNotice sandbox={sandbox} />}
        <DiffBody
          diff={recorded.diff}
          stat={null}
          truncated={recorded.truncated}
          sandbox={null}
          source={`Recorded ${formatDateTime(recorded.recordedAt)}`}
        />
      </div>
    );
  return <SandboxUnavailable sandbox={sandbox} what="Its changes" />;
}

function SandboxUnavailableNotice({ sandbox }: { sandbox: Sandbox }) {
  return (
    <p
      role="status"
      className="rounded-md border bg-muted/40 px-3 py-2 text-sm text-muted-foreground"
    >
      The sandbox is {sandbox.status}; this is the diff recorded while it existed.
    </p>
  );
}
