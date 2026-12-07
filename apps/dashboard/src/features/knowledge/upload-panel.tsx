import { useQueryClient } from "@tanstack/react-query";
import {
  CircleAlertIcon,
  CircleCheckIcon,
  CopyIcon,
  LoaderCircleIcon,
  UploadIcon,
} from "lucide-react";
import { type DragEvent, useId, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  ACCEPT_ATTRIBUTE,
  ACCEPTED_FORMATS,
  formatBytes,
  validateFile,
} from "@/features/knowledge/labels";
import { describeError } from "@/lib/api/errors";
import { knowledgeApi, knowledgeKeys } from "@/lib/api/knowledge";
import { cn } from "@/lib/utils";

type UploadState = "waiting" | "uploading" | "uploaded" | "duplicate" | "rejected" | "failed";

interface UploadItem {
  id: number;
  name: string;
  size: number;
  state: UploadState;
  message?: string;
}

const STATE_ICON = {
  waiting: LoaderCircleIcon,
  uploading: LoaderCircleIcon,
  uploaded: CircleCheckIcon,
  duplicate: CopyIcon,
  rejected: CircleAlertIcon,
  failed: CircleAlertIcon,
} as const;

/** Drag-and-drop or picked files, checked like the server checks them and uploaded one after another. */
export function UploadPanel({ knowledgeBaseId }: { knowledgeBaseId: string }) {
  const queryClient = useQueryClient();
  const inputId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const nextId = useRef(0);
  const [items, setItems] = useState<UploadItem[]>([]);
  const [dragging, setDragging] = useState(false);
  const busy = items.some((item) => item.state === "waiting" || item.state === "uploading");

  const patch = (id: number, update: Partial<UploadItem>) =>
    setItems((current) => current.map((item) => (item.id === id ? { ...item, ...update } : item)));

  async function uploadAll(files: File[]) {
    const queued = files.map((file) => {
      const problem = validateFile(file);
      return {
        file,
        item: {
          id: ++nextId.current,
          name: file.name,
          size: file.size,
          state: problem ? ("rejected" as const) : ("waiting" as const),
          message: problem ?? undefined,
        },
      };
    });
    setItems((current) => [...queued.map((entry) => entry.item), ...current].slice(0, 20));
    for (const { file, item } of queued) {
      if (item.state === "rejected") continue;
      patch(item.id, { state: "uploading" });
      try {
        const result = await knowledgeApi.upload(knowledgeBaseId, file);
        patch(
          item.id,
          result.deduplicated
            ? {
                state: "duplicate",
                message: `Identical content already uploaded as “${result.document.title}”.`,
              }
            : { state: "uploaded", message: "Uploaded; ingestion has started." },
        );
      } catch (error) {
        const { title, description } = describeError(error);
        patch(item.id, { state: "failed", message: description ?? title });
      }
      await queryClient.invalidateQueries({
        queryKey: knowledgeKeys.documentsRoot(knowledgeBaseId),
      });
    }
    await queryClient.invalidateQueries({ queryKey: knowledgeKeys.base(knowledgeBaseId) });
  }

  function onDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragging(false);
    const files = Array.from(event.dataTransfer.files);
    if (files.length) void uploadAll(files);
  }

  return (
    <section aria-label="Upload documents" className="space-y-3">
      <div
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={cn(
          "flex flex-col items-center gap-2 rounded-xl border border-dashed px-6 py-8 text-center transition-colors",
          dragging ? "border-primary bg-primary/5" : "border-border",
        )}
      >
        <UploadIcon className="size-5 text-muted-foreground" />
        <p className="text-sm font-medium">Drop files here to upload</p>
        <p className="text-xs text-muted-foreground">
          {ACCEPTED_FORMATS} · up to 20 MB each · identical content is detected
        </p>
        <input
          ref={inputRef}
          id={inputId}
          type="file"
          multiple
          accept={ACCEPT_ATTRIBUTE}
          className="sr-only"
          aria-label="Choose files to upload"
          onChange={(event) => {
            const files = Array.from(event.target.files ?? []);
            event.target.value = "";
            if (files.length) void uploadAll(files);
          }}
        />
        <Button type="button" variant="outline" size="sm" onClick={() => inputRef.current?.click()}>
          {busy ? <LoaderCircleIcon className="animate-spin" /> : <UploadIcon />} Choose files
        </Button>
      </div>
      {items.length > 0 && (
        <ul aria-label="Uploads" aria-live="polite" className="space-y-1.5">
          {items.map((item) => {
            const Icon = STATE_ICON[item.state];
            return (
              <li key={item.id} className="flex items-start gap-2 text-sm" data-state={item.state}>
                <Icon
                  className={cn(
                    "mt-0.5 size-4 shrink-0",
                    (item.state === "waiting" || item.state === "uploading") &&
                      "animate-spin text-muted-foreground",
                    item.state === "uploaded" && "text-success",
                    item.state === "duplicate" && "text-info",
                    (item.state === "rejected" || item.state === "failed") && "text-destructive",
                  )}
                />
                <div className="min-w-0">
                  <p className="truncate">
                    {item.name}{" "}
                    <span className="text-xs text-muted-foreground">{formatBytes(item.size)}</span>
                  </p>
                  {item.message && <p className="text-xs text-muted-foreground">{item.message}</p>}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
