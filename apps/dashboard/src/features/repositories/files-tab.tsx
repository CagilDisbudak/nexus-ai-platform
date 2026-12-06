import { useQuery } from "@tanstack/react-query";
import { FileCodeIcon, RadarIcon } from "lucide-react";
import { useMemo } from "react";

import { CodeViewer } from "@/components/code/code-viewer";
import { FileTree } from "@/components/code/file-tree";
import { languageLabel, monacoLanguage } from "@/components/code/languages";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { formatBytes } from "@/features/repositories/labels";
import type { RepositoryTabProps } from "@/features/repositories/tab-props";
import { repositoriesApi, repositoryKeys } from "@/lib/api/repositories";
import { cn } from "@/lib/utils";

const KIND_VARIANTS: Record<string, "default" | "secondary" | "info" | "success" | "warning"> = {
  class: "default",
  function: "info",
  method: "info",
  endpoint: "success",
  model: "warning",
  test: "secondary",
};

function FileView({
  repositoryId,
  versionId,
  path,
  line,
  endLine,
  onSelectLines,
  onImpact,
}: {
  repositoryId: string;
  versionId: string;
  path: string;
  line: number | null;
  endLine: number | null;
  onSelectLines: (line: number, endLine: number) => void;
  onImpact: () => void;
}) {
  const file = useQuery({
    queryKey: repositoryKeys.file(repositoryId, versionId, path),
    queryFn: () => repositoriesApi.file(repositoryId, path),
  });
  if (file.isPending)
    return (
      <div className="space-y-2" role="status" aria-label="Loading file">
        <Skeleton className="h-6 w-1/2" />
        <Skeleton className="h-96" />
      </div>
    );
  if (file.isError) return <ErrorState error={file.error} onRetry={() => void file.refetch()} />;
  const data = file.data;
  const language = monacoLanguage(data.path, data.language);
  return (
    <div className="grid min-w-0 gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <h2 className="truncate font-mono text-sm font-medium" data-testid="open-file-path">
            {data.path}
          </h2>
          <p className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
            <span>{languageLabel(data.language ?? language)}</span>·
            <span>{data.line_count.toLocaleString("en")} lines</span>·
            <span>{formatBytes(data.size)}</span>·<span>{data.role}</span>
            {data.parse_status !== "ok" && data.language && (
              <Badge variant="warning" title={`${data.parse_error_count} syntax errors`}>
                Parse: {data.parse_status.replaceAll("_", " ")}
              </Badge>
            )}
          </p>
        </div>
        {data.language && (
          <Button variant="outline" size="sm" onClick={onImpact}>
            <RadarIcon /> Impact of this file
          </Button>
        )}
      </div>
      <CodeViewer
        content={data.content}
        language={language}
        line={line}
        endLine={endLine}
        label={`Contents of ${data.path}`}
      />
      <section aria-label="Symbols in this file" className="space-y-1.5">
        <h3 className="text-sm font-medium">
          Symbols <span className="text-muted-foreground">({data.symbols.length})</span>
        </h3>
        {data.symbols.length === 0 ? (
          <p className="text-xs text-muted-foreground">
            {data.language
              ? "No classes, functions, endpoints, models, or tests were found in this file."
              : "Only Python, JavaScript, TypeScript, and Java files are analyzed for symbols."}
          </p>
        ) : (
          <ul className="grid gap-0.5 sm:grid-cols-2" aria-label="Symbols">
            {data.symbols.map((symbol) => (
              <li key={symbol.id}>
                <button
                  type="button"
                  onClick={() => onSelectLines(symbol.start_line, symbol.end_line)}
                  className={cn(
                    "flex w-full items-center gap-2 rounded px-1.5 py-1 text-left text-sm hover:bg-muted",
                    line === symbol.start_line && "bg-secondary",
                  )}
                  title={symbol.signature || symbol.qualified_name}
                >
                  <Badge variant={KIND_VARIANTS[symbol.kind] ?? "outline"}>{symbol.kind}</Badge>
                  <span className="truncate font-mono text-xs">{symbol.qualified_name}</span>
                  <span className="ml-auto shrink-0 text-[11px] text-muted-foreground tabular-nums">
                    {symbol.start_line}–{symbol.end_line}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

export function FilesTab({
  repository,
  version,
  params,
  openFile,
  openImpact,
}: RepositoryTabProps) {
  const tree = useQuery({
    queryKey: repositoryKeys.tree(repository.id, version.id),
    queryFn: () => repositoriesApi.tree(repository.id),
  });
  const paths = useMemo(() => tree.data?.files.map((file) => file.path) ?? [], [tree.data]);
  const selected = params.get("path");
  const line = Number(params.get("line")) || null;
  const endLine = Number(params.get("end")) || null;

  if (tree.isPending)
    return (
      <div className="grid gap-4 lg:grid-cols-[280px_1fr]" role="status" aria-label="Loading">
        <Skeleton className="h-96" />
        <Skeleton className="h-96" />
      </div>
    );
  if (tree.isError) return <ErrorState error={tree.error} onRetry={() => void tree.refetch()} />;
  if (paths.length === 0)
    return (
      <EmptyState
        icon={FileCodeIcon}
        title="No files in this snapshot"
        description="Binaries, files over 1 MiB, vendored and build directories, and likely secrets are left out."
      />
    );
  const skipped = Object.entries(tree.data.skipped);

  return (
    <div className="grid gap-4 lg:grid-cols-[280px_minmax(0,1fr)]">
      <div className="flex flex-col gap-2">
        <FileTree
          label="Repository files"
          paths={paths}
          selected={selected}
          onSelect={(path) => openFile(path)}
          className="max-h-[680px]"
        />
        <p className="text-[11px] text-muted-foreground">
          {tree.data.count.toLocaleString("en")} files
          {skipped.length > 0 &&
            ` · skipped: ${skipped.map(([reason, count]) => `${count} ${reason.replaceAll("_", " ")}`).join(", ")}`}
        </p>
      </div>
      {selected ? (
        <FileView
          key={selected}
          repositoryId={repository.id}
          versionId={version.id}
          path={selected}
          line={line}
          endLine={endLine}
          onSelectLines={(start, end) => openFile(selected, start, end)}
          onImpact={() => openImpact(selected)}
        />
      ) : (
        <EmptyState
          icon={FileCodeIcon}
          title="Select a file"
          description="Files open in a read-only viewer with syntax highlighting and the symbols found in them."
        />
      )}
    </div>
  );
}
