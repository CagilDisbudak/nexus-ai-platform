import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  FlaskConicalIcon,
  LibraryBigIcon,
  MessageCircleQuestionIcon,
  PencilIcon,
  PlusIcon,
  Trash2Icon,
} from "lucide-react";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";

import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { PageHeader } from "@/components/common/page-header";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { AskPanel } from "@/features/knowledge/ask-panel";
import { KnowledgeBaseFormDialog } from "@/features/knowledge/knowledge-base-form-dialog";
import { PlaygroundPanel } from "@/features/knowledge/playground-panel";
import { STRATEGY_BY_VALUE } from "@/features/knowledge/labels";
import { type KnowledgeContext, KnowledgeWorkspaceGate } from "@/features/knowledge/workspace-gate";
import { useOrg } from "@/features/organizations/org-context";
import { formatTokens } from "@/features/models/labels";
import { type KnowledgeBase, knowledgeApi, knowledgeKeys } from "@/lib/api/knowledge";
import { toastError, toastSuccess } from "@/lib/toast";
import { cn, formatRelative } from "@/lib/utils";

type Tab = "bases" | "ask" | "compare";

export function EmbeddingSummary({ knowledgeBase }: { knowledgeBase: KnowledgeBase }) {
  const { embedding, chunking } = knowledgeBase;
  return (
    <div className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
      <span className="font-mono" title={`${embedding.dimension} dimensions`}>
        {embedding.model}
      </span>
      {embedding.simulated && (
        <Badge
          variant="warning"
          title="The deterministic test embedder matches wording, not meaning."
        >
          <FlaskConicalIcon /> Simulated embeddings
        </Badge>
      )}
      <Badge variant="outline">
        {STRATEGY_BY_VALUE[chunking.strategy].label} · {chunking.size.toLocaleString("en")}{" "}
        {chunking.unit}
        {chunking.overlap > 0 && ` · ${chunking.overlap} overlap`}
        {typeof chunking.parent_size === "number" &&
          ` · parents ${chunking.parent_size.toLocaleString("en")} characters`}
      </Badge>
    </div>
  );
}

function KnowledgeBaseCard({
  knowledgeBase,
  href,
  canManage,
  onEdit,
  onDelete,
}: {
  knowledgeBase: KnowledgeBase;
  href: string;
  canManage: boolean;
  onEdit: () => void;
  onDelete: () => void;
}) {
  return (
    <Card className="flex flex-col">
      <CardHeader className="gap-1">
        <CardTitle className="text-base">
          <Link to={href} className="hover:underline focus-visible:underline">
            {knowledgeBase.name}
          </Link>
        </CardTitle>
        {knowledgeBase.description && (
          <CardDescription className="line-clamp-2">{knowledgeBase.description}</CardDescription>
        )}
      </CardHeader>
      <CardContent className="mt-auto space-y-3">
        <dl className="grid grid-cols-3 gap-2 text-sm">
          <div>
            <dt className="text-xs text-muted-foreground">Documents</dt>
            <dd className="tabular-nums">
              {knowledgeBase.ready_document_count}
              <span className="text-muted-foreground"> / {knowledgeBase.document_count} ready</span>
            </dd>
          </div>
          <div>
            <dt className="text-xs text-muted-foreground">Chunks</dt>
            <dd className="tabular-nums">{formatTokens(knowledgeBase.chunk_count)}</dd>
          </div>
          <div>
            <dt className="text-xs text-muted-foreground">Threshold</dt>
            <dd className="tabular-nums">{knowledgeBase.score_threshold}</dd>
          </div>
        </dl>
        <EmbeddingSummary knowledgeBase={knowledgeBase} />
        <div className="flex items-center justify-between gap-2 border-t pt-3">
          <span className="text-xs text-muted-foreground">
            Updated {formatRelative(knowledgeBase.updated_at)}
          </span>
          <div className="flex gap-1">
            <Button variant="outline" size="sm" asChild>
              <Link to={href}>Open</Link>
            </Button>
            {canManage && (
              <>
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label={`Edit ${knowledgeBase.name}`}
                  onClick={onEdit}
                >
                  <PencilIcon />
                </Button>
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label={`Delete ${knowledgeBase.name}`}
                  onClick={onDelete}
                >
                  <Trash2Icon className="text-destructive" />
                </Button>
              </>
            )}
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

function KnowledgeBases({ workspace, permissions }: KnowledgeContext) {
  const { orgPath } = useOrg();
  const queryClient = useQueryClient();
  const canManage = permissions.has("knowledge:manage");
  const [dialog, setDialog] = useState<{ knowledgeBase: KnowledgeBase | null } | null>(null);
  const [deleting, setDeleting] = useState<KnowledgeBase | null>(null);
  const bases = useQuery({
    queryKey: knowledgeKeys.bases(workspace.id),
    queryFn: () => knowledgeApi.bases(workspace.id),
  });
  const remove = useMutation({
    mutationFn: (knowledgeBase: KnowledgeBase) => knowledgeApi.deleteBase(knowledgeBase.id),
    onSuccess: async (_, knowledgeBase) => {
      await queryClient.invalidateQueries({ queryKey: knowledgeKeys.bases(workspace.id) });
      toastSuccess("Knowledge base deleted", knowledgeBase.name);
    },
    onError: (error) => toastError(error),
  });

  return (
    <section aria-label="Knowledge bases" className="space-y-4">
      {canManage && (
        <div className="flex justify-end">
          <Button onClick={() => setDialog({ knowledgeBase: null })}>
            <PlusIcon /> Create knowledge base
          </Button>
        </div>
      )}
      {bases.isPending ? (
        <div
          className="grid gap-4 md:grid-cols-2 xl:grid-cols-3"
          role="status"
          aria-label="Loading"
        >
          {[0, 1, 2].map((index) => (
            <Skeleton key={index} className="h-48" />
          ))}
        </div>
      ) : bases.isError ? (
        <ErrorState error={bases.error} onRetry={() => void bases.refetch()} />
      ) : bases.data.length === 0 ? (
        <EmptyState
          icon={LibraryBigIcon}
          title="No knowledge bases yet"
          description="A knowledge base holds documents that are chunked, embedded, and searched to answer questions with citations."
          action={
            canManage ? (
              <Button onClick={() => setDialog({ knowledgeBase: null })}>
                <PlusIcon /> Create knowledge base
              </Button>
            ) : undefined
          }
        />
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {bases.data.map((knowledgeBase) => (
            <KnowledgeBaseCard
              key={knowledgeBase.id}
              knowledgeBase={knowledgeBase}
              href={orgPath(`w/${workspace.slug}/knowledge/${knowledgeBase.id}`)}
              canManage={canManage}
              onEdit={() => setDialog({ knowledgeBase })}
              onDelete={() => setDeleting(knowledgeBase)}
            />
          ))}
        </div>
      )}
      <KnowledgeBaseFormDialog
        open={dialog !== null}
        onOpenChange={(open) => !open && setDialog(null)}
        workspaceId={workspace.id}
        knowledgeBase={dialog?.knowledgeBase ?? null}
      />
      <ConfirmDialog
        open={deleting !== null}
        onOpenChange={(open) => !open && setDeleting(null)}
        title={`Delete ${deleting?.name ?? "knowledge base"}?`}
        description="Its documents stop answering questions immediately; their files and vectors are then removed. This cannot be undone."
        confirmLabel="Delete knowledge base"
        destructive
        onConfirm={() => (deleting ? remove.mutateAsync(deleting) : Promise.resolve())}
      />
    </section>
  );
}

function KnowledgeTabs(context: KnowledgeContext) {
  const { workspace, permissions } = context;
  const [params, setParams] = useSearchParams();
  const canRead = permissions.has("knowledge:read");
  const canQuery = permissions.has("knowledge:query");
  const param = params.get("tab");
  const requested: Tab = param === "ask" || param === "compare" ? param : "bases";
  const tab: Tab = !canQuery ? "bases" : !canRead && requested === "bases" ? "ask" : requested;
  const tabs: { value: Tab; label: string; icon: typeof LibraryBigIcon }[] = [
    ...(canRead
      ? [{ value: "bases" as const, label: "Knowledge bases", icon: LibraryBigIcon }]
      : []),
    ...(canQuery ? [{ value: "ask" as const, label: "Ask", icon: MessageCircleQuestionIcon }] : []),
    ...(canQuery
      ? [{ value: "compare" as const, label: "RAG Playground", icon: FlaskConicalIcon }]
      : []),
  ];

  return (
    <>
      <PageHeader
        eyebrow={`Workspace · ${workspace.name}`}
        title="Knowledge"
        description="Upload documents, follow their ingestion, and ask questions answered only from them — with citations to the exact passages."
      />
      {tabs.length > 1 && (
        <div
          role="tablist"
          aria-label="Knowledge views"
          className="inline-flex rounded-md border p-0.5"
        >
          {tabs.map((item) => (
            <button
              key={item.value}
              type="button"
              role="tab"
              id={`knowledge-tab-${item.value}`}
              aria-selected={tab === item.value}
              aria-controls={`knowledge-panel-${item.value}`}
              onClick={() =>
                setParams(item.value === "bases" ? {} : { tab: item.value }, { replace: true })
              }
              className={cn(
                "inline-flex items-center gap-1.5 rounded-[5px] px-3 py-1 text-sm transition-colors [&>svg]:size-4",
                tab === item.value
                  ? "bg-secondary font-medium text-secondary-foreground"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              <item.icon /> {item.label}
            </button>
          ))}
        </div>
      )}
      <div role="tabpanel" id={`knowledge-panel-${tab}`} aria-labelledby={`knowledge-tab-${tab}`}>
        {tab === "bases" ? (
          <KnowledgeBases {...context} />
        ) : tab === "ask" ? (
          <AskPanel {...context} />
        ) : (
          <PlaygroundPanel {...context} />
        )}
      </div>
    </>
  );
}

export function KnowledgePage() {
  return (
    <KnowledgeWorkspaceGate suffix="knowledge" title="Knowledge">
      {/* Remount per workspace so state never leaks into another workspace. */}
      {(context) => <KnowledgeTabs key={context.workspace.id} {...context} />}
    </KnowledgeWorkspaceGate>
  );
}
