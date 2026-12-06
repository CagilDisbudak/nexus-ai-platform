import { useQuery } from "@tanstack/react-query";
import { FileCodeIcon, TriangleAlertIcon } from "lucide-react";
import { useMemo, useState } from "react";

import { CodeViewer } from "@/components/code/code-viewer";
import { FileTree } from "@/components/code/file-tree";
import { monacoLanguage } from "@/components/code/languages";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Skeleton } from "@/components/ui/skeleton";
import { SandboxUnavailable } from "@/features/agents/sdlc/sandbox-parts";
import { formatBytes } from "@/features/repositories/labels";
import { type Sandbox, sandboxesApi, sandboxKeys } from "@/lib/api/sandboxes";

function SandboxFile({ sandboxId, path }: { sandboxId: string; path: string }) {
  const file = useQuery({
    queryKey: sandboxKeys.file(sandboxId, path),
    queryFn: () => sandboxesApi.file(sandboxId, path),
  });
  if (file.isPending) return <Skeleton className="h-96" role="status" aria-label="Loading file" />;
  if (file.isError) return <ErrorState error={file.error} onRetry={() => void file.refetch()} />;
  return (
    <div className="grid min-w-0 gap-2">
      <p className="text-xs text-muted-foreground">
        <span className="font-mono text-sm text-foreground">{file.data.path}</span> ·{" "}
        {formatBytes(file.data.size)} · sha256{" "}
        <span className="font-mono">{file.data.sha256.slice(0, 12)}</span>
      </p>
      <CodeViewer
        content={file.data.content}
        language={monacoLanguage(file.data.path)}
        label={`Sandbox contents of ${file.data.path}`}
      />
    </div>
  );
}

/** The sandbox's current files (the repository snapshot plus the agents' changes). */
export function SandboxFilesTab({
  sandbox,
  changed,
}: {
  sandbox: Sandbox | null;
  /** Paths changed against the snapshot (from the diff), marked in the tree. */
  changed: ReadonlyMap<string, string>;
}) {
  const live = sandbox?.status === "ready";
  const tree = useQuery({
    queryKey: sandboxKeys.tree(sandbox?.id ?? ""),
    queryFn: () => sandboxesApi.tree(sandbox?.id ?? ""),
    enabled: live,
  });
  const paths = useMemo(
    () => (tree.data?.entries ?? []).filter((entry) => entry.type === "file").map((e) => e.path),
    [tree.data],
  );
  const [selected, setSelected] = useState<string | null>(null);

  if (!live) return <SandboxUnavailable sandbox={sandbox} what="Its files" />;
  if (tree.isPending)
    return (
      <div className="grid gap-4 lg:grid-cols-[260px_1fr]" role="status" aria-label="Loading">
        <Skeleton className="h-96" />
        <Skeleton className="h-96" />
      </div>
    );
  if (tree.isError) return <ErrorState error={tree.error} onRetry={() => void tree.refetch()} />;
  return (
    <div className="grid gap-4 lg:grid-cols-[260px_minmax(0,1fr)]">
      <div className="space-y-2">
        <FileTree
          label="Sandbox files"
          paths={paths}
          selected={selected}
          onSelect={setSelected}
          className="max-h-[600px]"
          decorate={(path) => {
            const kind = changed.get(path);
            return kind ? (
              <span className="ml-auto shrink-0 font-mono text-[10px] text-warning" title={kind}>
                {kind.charAt(0).toUpperCase()}
              </span>
            ) : null;
          }}
        />
        {tree.data.truncated && (
          <p className="flex items-center gap-1 text-[11px] text-warning">
            <TriangleAlertIcon className="size-3" /> The listing was truncated.
          </p>
        )}
      </div>
      {selected ? (
        <SandboxFile key={selected} sandboxId={sandbox.id} path={selected} />
      ) : (
        <EmptyState
          icon={FileCodeIcon}
          title="Select a file"
          description="Changed files are marked (A added, M modified, D deleted, R renamed)."
        />
      )}
    </div>
  );
}
