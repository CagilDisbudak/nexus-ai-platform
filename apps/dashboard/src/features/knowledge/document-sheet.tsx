import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { LoaderCircleIcon, RotateCcwIcon, Trash2Icon, UploadIcon } from "lucide-react";
import { useRef, useState } from "react";

import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { ErrorState } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import {
  ACCEPT_ATTRIBUTE,
  formatBytes,
  isInProgress,
  MEDIA_TYPE_LABELS,
  validateFile,
} from "@/features/knowledge/labels";
import { VersionProgress } from "@/features/knowledge/version-status";
import { describeError } from "@/lib/api/errors";
import { type DocumentVersion, knowledgeApi, knowledgeKeys } from "@/lib/api/knowledge";
import { toastError, toastSuccess } from "@/lib/toast";
import { cn, formatRelative } from "@/lib/utils";

const CHUNK_PAGE = 20;

function ChunkViewer({ version }: { version: DocumentVersion }) {
  const [offset, setOffset] = useState(0);
  const chunks = useQuery({
    queryKey: knowledgeKeys.chunks(version.id, offset),
    queryFn: () => knowledgeApi.chunks(version.id, { limit: CHUNK_PAGE, offset }),
  });
  if (chunks.isPending)
    return (
      <div className="space-y-2" role="status" aria-label="Loading chunks">
        <Skeleton className="h-16" />
        <Skeleton className="h-16" />
      </div>
    );
  if (chunks.isError)
    return <ErrorState error={chunks.error} onRetry={() => void chunks.refetch()} />;
  const { count, results } = chunks.data;
  return (
    <section aria-label={`Chunks of version ${version.version_number}`} className="space-y-2">
      <ol className="space-y-2">
        {results.map((chunk) => (
          <li key={chunk.id} className="space-y-1 rounded-lg border p-3 text-sm">
            <p className="flex flex-wrap gap-x-2 text-xs text-muted-foreground">
              <span className="font-mono">#{chunk.chunk_index + 1}</span>
              {chunk.section && <span>{chunk.section}</span>}
              {chunk.page !== null && <span>page {chunk.page}</span>}
              <span>{chunk.token_count} tokens</span>
            </p>
            <p className="leading-relaxed whitespace-pre-wrap">{chunk.text}</p>
          </li>
        ))}
      </ol>
      {count > CHUNK_PAGE && (
        <div className="flex items-center justify-between text-xs text-muted-foreground">
          <span>
            {offset + 1}–{Math.min(offset + CHUNK_PAGE, count)} of {count}
          </span>
          <div className="flex gap-2">
            <Button
              variant="outline"
              size="sm"
              disabled={offset === 0}
              onClick={() => setOffset(Math.max(0, offset - CHUNK_PAGE))}
            >
              Previous
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={offset + CHUNK_PAGE >= count}
              onClick={() => setOffset(offset + CHUNK_PAGE)}
            >
              Next
            </Button>
          </div>
        </div>
      )}
    </section>
  );
}

export function DocumentSheet({
  documentId,
  knowledgeBaseId,
  canManage,
  onOpenChange,
}: {
  documentId: string | null;
  knowledgeBaseId: string;
  canManage: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const queryClient = useQueryClient();
  const fileRef = useRef<HTMLInputElement>(null);
  const [viewing, setViewing] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [uploadMessage, setUploadMessage] = useState<string | null>(null);
  const open = documentId !== null;
  const id = documentId ?? "";

  const versions = useQuery({
    queryKey: knowledgeKeys.versions(id),
    queryFn: () => knowledgeApi.versions(id),
    enabled: open,
    refetchInterval: (query) =>
      query.state.data?.some((version) => isInProgress(version.status)) ? 2000 : false,
  });
  const document = useQuery({
    queryKey: knowledgeKeys.document(id),
    queryFn: () => knowledgeApi.document(id),
    enabled: open,
  });

  async function refresh() {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: knowledgeKeys.versions(id) }),
      queryClient.invalidateQueries({ queryKey: knowledgeKeys.document(id) }),
      queryClient.invalidateQueries({ queryKey: knowledgeKeys.documentsRoot(knowledgeBaseId) }),
      queryClient.invalidateQueries({ queryKey: knowledgeKeys.base(knowledgeBaseId) }),
    ]);
  }

  const uploadVersion = useMutation({
    mutationFn: (file: File) => knowledgeApi.uploadVersion(id, file),
    onSuccess: async (result) => {
      setUploadMessage(
        result.deduplicated
          ? "This content is identical to the latest version; no new version was created."
          : `Version ${result.version.version_number} uploaded; ingestion has started.`,
      );
      await refresh();
    },
    onError: (error) => {
      const { title, description } = describeError(error);
      setUploadMessage(description ?? title);
    },
  });
  const retry = useMutation({
    mutationFn: (versionId: string) => knowledgeApi.retry(versionId),
    onSuccess: async (version) => {
      toastSuccess("Ingestion restarted", `Version ${version.version_number}`);
      await refresh();
    },
    onError: (error) => toastError(error),
  });
  const remove = useMutation({
    mutationFn: () => knowledgeApi.deleteDocument(id),
    onSuccess: async () => {
      toastSuccess("Document deleted", document.data?.title);
      onOpenChange(false);
      await queryClient.invalidateQueries({
        queryKey: knowledgeKeys.documentsRoot(knowledgeBaseId),
      });
      await queryClient.invalidateQueries({ queryKey: knowledgeKeys.base(knowledgeBaseId) });
    },
    onError: (error) => toastError(error),
  });

  const currentId = document.data?.current_version?.id;
  return (
    <Sheet
      open={open}
      onOpenChange={(next) => {
        if (!next) {
          setViewing(null);
          setUploadMessage(null);
        }
        onOpenChange(next);
      }}
    >
      <SheetContent className="sm:max-w-2xl">
        <SheetHeader>
          <SheetTitle className="pr-6 break-words">{document.data?.title ?? "Document"}</SheetTitle>
          <SheetDescription>
            Answers cite the current version — the newest version that finished ingestion.
          </SheetDescription>
        </SheetHeader>
        <div className="space-y-5 px-6 pb-6">
          {canManage && (
            <div className="flex flex-wrap gap-2">
              <input
                ref={fileRef}
                type="file"
                accept={ACCEPT_ATTRIBUTE}
                className="sr-only"
                aria-label="Choose the new version's file"
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  event.target.value = "";
                  if (!file) return;
                  const problem = validateFile(file);
                  if (problem) setUploadMessage(problem);
                  else uploadVersion.mutate(file);
                }}
              />
              <Button
                variant="outline"
                size="sm"
                disabled={uploadVersion.isPending}
                onClick={() => fileRef.current?.click()}
              >
                {uploadVersion.isPending ? (
                  <LoaderCircleIcon className="animate-spin" />
                ) : (
                  <UploadIcon />
                )}
                Upload new version
              </Button>
              <Button variant="outline" size="sm" onClick={() => setConfirmDelete(true)}>
                <Trash2Icon className="text-destructive" /> Delete document
              </Button>
            </div>
          )}
          {uploadMessage && (
            <p role="status" className="text-sm text-muted-foreground">
              {uploadMessage}
            </p>
          )}

          <section aria-label="Versions" className="space-y-2">
            <h3 className="text-sm font-medium">Versions</h3>
            {versions.isPending ? (
              <Skeleton className="h-20" />
            ) : versions.isError ? (
              <ErrorState error={versions.error} onRetry={() => void versions.refetch()} />
            ) : (
              <ol className="space-y-2">
                {versions.data.map((version) => (
                  <li
                    key={version.id}
                    className={cn(
                      "space-y-2 rounded-lg border p-3 text-sm",
                      version.id === currentId && "border-primary/50",
                    )}
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="space-y-0.5">
                        <p className="font-medium">
                          Version {version.version_number}{" "}
                          {version.id === currentId && <Badge variant="default">Current</Badge>}
                        </p>
                        <p className="text-xs text-muted-foreground">
                          {version.filename} ·{" "}
                          {MEDIA_TYPE_LABELS[version.media_type] ?? version.media_type} ·{" "}
                          {formatBytes(version.size_bytes)}
                          {version.page_count !== null && ` · ${version.page_count} pages`} ·{" "}
                          {formatRelative(version.created_at)}
                        </p>
                        <p
                          className="font-mono text-[11px] text-muted-foreground"
                          title="SHA-256 of the uploaded file"
                        >
                          {version.content_hash.slice(0, 16)}…
                        </p>
                      </div>
                      <VersionProgress version={version} />
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {version.status === "ready" && (
                        <Button
                          variant="ghost"
                          size="sm"
                          aria-expanded={viewing === version.id}
                          onClick={() => setViewing(viewing === version.id ? null : version.id)}
                        >
                          {viewing === version.id
                            ? "Hide chunks"
                            : `Show ${version.chunk_count} chunks`}
                        </Button>
                      )}
                      {canManage && version.status === "failed" && (
                        <Button
                          variant="outline"
                          size="sm"
                          disabled={retry.isPending}
                          onClick={() => retry.mutate(version.id)}
                        >
                          <RotateCcwIcon /> Retry
                        </Button>
                      )}
                    </div>
                    {viewing === version.id && <ChunkViewer version={version} />}
                  </li>
                ))}
              </ol>
            )}
          </section>
        </div>
        <ConfirmDialog
          open={confirmDelete}
          onOpenChange={setConfirmDelete}
          title="Delete this document?"
          description="It stops answering questions immediately; its versions, chunks, vectors, and stored files are then removed."
          confirmLabel="Delete document"
          destructive
          onConfirm={() => remove.mutateAsync()}
        />
      </SheetContent>
    </Sheet>
  );
}
