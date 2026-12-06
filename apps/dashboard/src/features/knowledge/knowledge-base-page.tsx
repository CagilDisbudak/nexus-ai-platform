import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ArrowLeftIcon, FileTextIcon, MessageCircleQuestionIcon, SearchIcon } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router";

import { PageHeader } from "@/components/common/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/common/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { DocumentSheet } from "@/features/knowledge/document-sheet";
import { EmbeddingSummary } from "@/features/knowledge/knowledge-page";
import { isInProgress, STATUS_LABELS } from "@/features/knowledge/labels";
import { UploadPanel } from "@/features/knowledge/upload-panel";
import { VersionProgress } from "@/features/knowledge/version-status";
import { type KnowledgeContext, KnowledgeWorkspaceGate } from "@/features/knowledge/workspace-gate";
import { useOrg } from "@/features/organizations/org-context";
import { formatTokens } from "@/features/models/labels";
import {
  type DocumentFilters,
  knowledgeApi,
  knowledgeKeys,
  type VersionStatus,
} from "@/lib/api/knowledge";
import { cn, formatDateTime, formatRelative } from "@/lib/utils";

const PAGE_SIZE = 25;
const ALL = "all";

function KnowledgeBaseDetail({ workspace, permissions }: KnowledgeContext) {
  const { knowledgeBaseId = "" } = useParams();
  const { orgPath } = useOrg();
  const canManage = permissions.has("knowledge:manage");
  const [status, setStatus] = useState<VersionStatus | typeof ALL>(ALL);
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [openDocument, setOpenDocument] = useState<string | null>(null);
  const filters: DocumentFilters = {
    status: status === ALL ? undefined : status,
    search: search.trim() || undefined,
    limit: PAGE_SIZE,
    offset,
  };

  const knowledgeBase = useQuery({
    queryKey: knowledgeKeys.base(knowledgeBaseId),
    queryFn: () => knowledgeApi.base(knowledgeBaseId),
  });
  const documents = useQuery({
    queryKey: knowledgeKeys.documents(knowledgeBaseId, filters),
    queryFn: () => knowledgeApi.documents(knowledgeBaseId, filters),
    placeholderData: keepPreviousData,
    // Follow ingestion live while any listed document is still being processed.
    refetchInterval: (query) =>
      query.state.data?.results.some((document) => isInProgress(document.latest_version?.status))
        ? 2000
        : false,
  });
  // Header counts follow the documents: refresh them when a version finishes or fails.
  const settled = documents.data?.results
    .map((document) => `${document.latest_version?.id}:${document.latest_version?.status}`)
    .join(",");
  const refetchBase = knowledgeBase.refetch;
  const previous = useRef<string | undefined>(undefined);
  useEffect(() => {
    if (settled === undefined) return;
    if (previous.current !== undefined && previous.current !== settled) void refetchBase();
    previous.current = settled;
  }, [settled, refetchBase]);

  const back = orgPath(`w/${workspace.slug}/knowledge`);
  if (knowledgeBase.isPending)
    return (
      <div className="space-y-4" role="status" aria-label="Loading">
        <Skeleton className="h-16" />
        <Skeleton className="h-72" />
      </div>
    );
  if (knowledgeBase.isError)
    return (
      <div className="space-y-4">
        <Button variant="ghost" size="sm" asChild>
          <Link to={back}>
            <ArrowLeftIcon /> Knowledge
          </Link>
        </Button>
        <ErrorState error={knowledgeBase.error} onRetry={() => void knowledgeBase.refetch()} />
      </div>
    );
  const kb = knowledgeBase.data;
  const count = documents.data?.count ?? 0;

  return (
    <>
      <PageHeader
        eyebrow={
          <Link to={back} className="inline-flex items-center gap-1 hover:text-foreground">
            <ArrowLeftIcon className="size-3" /> Knowledge · {workspace.name}
          </Link>
        }
        title={kb.name}
        description={kb.description || undefined}
        actions={
          permissions.has("knowledge:query") ? (
            <Button variant="outline" asChild>
              <Link to={`${back}?tab=ask`}>
                <MessageCircleQuestionIcon /> Ask
              </Link>
            </Button>
          ) : undefined
        }
      />
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-sm">
        <span>
          <span className="tabular-nums">{kb.ready_document_count}</span>
          <span className="text-muted-foreground"> / {kb.document_count} documents ready</span>
        </span>
        <span>
          <span className="tabular-nums">{formatTokens(kb.chunk_count)}</span>
          <span className="text-muted-foreground"> chunks</span>
        </span>
        <span className="text-muted-foreground">threshold {kb.score_threshold}</span>
        <EmbeddingSummary knowledgeBase={kb} />
      </div>

      {canManage && <UploadPanel knowledgeBaseId={kb.id} />}

      <Card className="overflow-hidden">
        <CardHeader className="flex-col gap-3 sm:flex-row sm:items-end">
          <div className="space-y-1">
            <CardTitle>Documents</CardTitle>
            <CardDescription>
              Newest first. Open a document for versions and chunks.
            </CardDescription>
          </div>
          <div className="flex flex-wrap gap-2 sm:ml-auto">
            <div className="relative">
              <SearchIcon className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input
                aria-label="Search documents by title"
                placeholder="Search titles"
                className="w-52 pl-8"
                value={search}
                onChange={(event) => {
                  setSearch(event.target.value);
                  setOffset(0);
                }}
              />
            </div>
            <Select
              value={status}
              onValueChange={(value) => {
                setStatus(value as typeof status);
                setOffset(0);
              }}
            >
              <SelectTrigger className="w-40" aria-label="Filter by status">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={ALL}>All statuses</SelectItem>
                {(Object.keys(STATUS_LABELS) as VersionStatus[]).map((value) => (
                  <SelectItem key={value} value={value}>
                    {STATUS_LABELS[value]}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </CardHeader>
        <CardContent className="p-0">
          {documents.isPending ? (
            <TableSkeleton rows={4} columns={5} />
          ) : documents.isError ? (
            <ErrorState
              error={documents.error}
              onRetry={() => void documents.refetch()}
              className="m-4"
            />
          ) : documents.data.results.length === 0 ? (
            <EmptyState
              icon={FileTextIcon}
              title={status === ALL && !search.trim() ? "No documents yet" : "No documents match"}
              description={
                canManage
                  ? "Upload PDF, DOCX, Markdown, text, HTML, or CSV files above."
                  : "Documents appear here once someone with knowledge:manage uploads them."
              }
              className="m-4 border-0"
            />
          ) : (
            <>
              <div className={cn(documents.isPlaceholderData && "opacity-60 transition-opacity")}>
                <Table>
                  <TableHeader>
                    <TableRow className="hover:bg-transparent">
                      <TableHead>Document</TableHead>
                      <TableHead>Version</TableHead>
                      <TableHead>Status</TableHead>
                      <TableHead className="text-right">Chunks</TableHead>
                      <TableHead>Updated</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {documents.data.results.map((document) => {
                      const latest = document.latest_version;
                      return (
                        <TableRow key={document.id}>
                          <TableCell className="max-w-80">
                            <button
                              type="button"
                              className="text-left font-medium hover:underline focus-visible:underline focus-visible:outline-none"
                              onClick={() => setOpenDocument(document.id)}
                            >
                              {document.title}
                            </button>
                            {latest && (
                              <p className="truncate text-xs text-muted-foreground">
                                {latest.filename}
                              </p>
                            )}
                          </TableCell>
                          <TableCell className="whitespace-nowrap tabular-nums">
                            {latest ? `v${latest.version_number}` : "—"}
                            {document.current_version &&
                              latest &&
                              document.current_version.id !== latest.id && (
                                <span className="block text-[11px] text-muted-foreground">
                                  answers use v{document.current_version.version_number}
                                </span>
                              )}
                          </TableCell>
                          <TableCell>{latest && <VersionProgress version={latest} />}</TableCell>
                          <TableCell className="text-right tabular-nums">
                            {document.current_version?.chunk_count ?? "—"}
                          </TableCell>
                          <TableCell
                            className="whitespace-nowrap text-muted-foreground"
                            title={formatDateTime(document.updated_at)}
                          >
                            {formatRelative(document.updated_at)}
                          </TableCell>
                        </TableRow>
                      );
                    })}
                  </TableBody>
                </Table>
              </div>
              {count > PAGE_SIZE && (
                <div className="flex items-center justify-between gap-2 border-t px-5 py-3 text-xs text-muted-foreground">
                  <span>
                    {offset + 1}–{Math.min(offset + PAGE_SIZE, count)} of{" "}
                    {count.toLocaleString("en")}
                  </span>
                  <div className="flex gap-2">
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={offset === 0 || documents.isFetching}
                      onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                    >
                      Previous
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={offset + PAGE_SIZE >= count || documents.isFetching}
                      onClick={() => setOffset(offset + PAGE_SIZE)}
                    >
                      Next
                    </Button>
                  </div>
                </div>
              )}
            </>
          )}
        </CardContent>
      </Card>

      <DocumentSheet
        documentId={openDocument}
        knowledgeBaseId={kb.id}
        canManage={canManage}
        onOpenChange={(open) => !open && setOpenDocument(null)}
      />
    </>
  );
}

export function KnowledgeBasePage() {
  return (
    <KnowledgeWorkspaceGate suffix="knowledge" title="Knowledge">
      {(context) => <KnowledgeBaseDetail key={context.workspace.id} {...context} />}
    </KnowledgeWorkspaceGate>
  );
}
