import { useMutation, useQueryClient } from "@tanstack/react-query";
import { LibraryBigIcon } from "lucide-react";
import { type FormEvent, useState } from "react";

import { FormField } from "@/components/common/form-field";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import {
  DEFAULT_PARENT_SIZE,
  MAX_PARENT_SIZE,
  STRATEGIES,
  STRATEGY_BY_VALUE,
} from "@/features/knowledge/labels";
import { isApiError } from "@/lib/api/errors";
import {
  type ChunkingStrategy,
  type KnowledgeBase,
  type KnowledgeBaseUpdate,
  knowledgeApi,
  knowledgeKeys,
} from "@/lib/api/knowledge";
import { toastError, toastSuccess } from "@/lib/toast";

interface FormState {
  name: string;
  description: string;
  strategy: ChunkingStrategy;
  size: string;
  overlap: string;
  /** Parent-child only. */
  parentSize: string;
  threshold: string;
}

function initialState(knowledgeBase: KnowledgeBase | null): FormState {
  const strategy = knowledgeBase?.chunking.strategy ?? "recursive";
  const option = STRATEGY_BY_VALUE[strategy];
  return {
    name: knowledgeBase?.name ?? "",
    description: knowledgeBase?.description ?? "",
    strategy,
    size: String(knowledgeBase?.chunking.size ?? option.defaultSize),
    overlap: String(knowledgeBase?.chunking.overlap ?? option.defaultOverlap),
    parentSize: String(knowledgeBase?.chunking.parent_size ?? DEFAULT_PARENT_SIZE),
    threshold: knowledgeBase ? String(knowledgeBase.score_threshold) : "",
  };
}

/** The engine reports every chunking problem on `chunk_size`; show parent-size problems on their own field. */
function placeParentErrors(errors: Record<string, string[]>): Record<string, string[]> {
  const parent = (errors.chunk_size ?? []).filter((message) => /parent size/i.test(message));
  if (parent.length === 0) return errors;
  const rest = (errors.chunk_size ?? []).filter((message) => !parent.includes(message));
  const { chunk_size: _ignored, ...others } = errors;
  return {
    ...others,
    ...(rest.length > 0 ? { chunk_size: rest } : {}),
    parent_chunk_size: [...(errors.parent_chunk_size ?? []), ...parent],
  };
}

function wholeNumber(value: string): number | null {
  const parsed = Number(value);
  return value.trim() !== "" && Number.isInteger(parsed) ? parsed : null;
}

export function KnowledgeBaseFormDialog({
  open,
  onOpenChange,
  workspaceId,
  knowledgeBase,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  workspaceId: string;
  /** Edit this knowledge base; create a new one when null. */
  knowledgeBase: KnowledgeBase | null;
}) {
  const queryClient = useQueryClient();
  const editing = knowledgeBase !== null;
  const [form, setForm] = useState<FormState>(() => initialState(knowledgeBase));
  const [errors, setErrors] = useState<Record<string, string[]>>({});
  const [lastOpen, setLastOpen] = useState(open);
  if (open !== lastOpen) {
    // Reset whenever the dialog opens (state derived from props, without an effect).
    setLastOpen(open);
    if (open) {
      setForm(initialState(knowledgeBase));
      setErrors({});
    }
  }
  const option = STRATEGY_BY_VALUE[form.strategy];
  const set = <K extends keyof FormState>(key: K, value: FormState[K]) =>
    setForm((current) => ({ ...current, [key]: value }));

  function chooseStrategy(value: ChunkingStrategy) {
    const next = STRATEGY_BY_VALUE[value];
    setForm((current) => ({
      ...current,
      strategy: value,
      size: String(next.defaultSize),
      overlap: String(next.defaultOverlap),
      parentSize: String(DEFAULT_PARENT_SIZE),
    }));
  }
  const parentChild = form.strategy === "parent_child";

  const mutation = useMutation({
    mutationFn: (payload: {
      size: number;
      overlap: number;
      parentSize: number | undefined;
      threshold: number | undefined;
    }) => {
      if (editing) {
        const changes: KnowledgeBaseUpdate = {};
        if (form.name.trim() !== knowledgeBase.name) changes.name = form.name.trim();
        if (form.description.trim() !== knowledgeBase.description)
          changes.description = form.description.trim();
        if (payload.threshold !== undefined && payload.threshold !== knowledgeBase.score_threshold)
          changes.score_threshold = payload.threshold;
        return knowledgeApi.updateBase(knowledgeBase.id, changes);
      }
      return knowledgeApi.createBase({
        workspace_id: workspaceId,
        name: form.name.trim(),
        description: form.description.trim(),
        chunking_strategy: form.strategy,
        chunk_size: payload.size,
        chunk_overlap: payload.overlap,
        ...(payload.parentSize !== undefined ? { parent_chunk_size: payload.parentSize } : {}),
        ...(payload.threshold !== undefined ? { score_threshold: payload.threshold } : {}),
      });
    },
    onSuccess: async (saved) => {
      await queryClient.invalidateQueries({ queryKey: knowledgeKeys.bases(workspaceId) });
      queryClient.setQueryData(knowledgeKeys.base(saved.id), saved);
      toastSuccess(editing ? "Knowledge base updated" : "Knowledge base created", saved.name);
      onOpenChange(false);
    },
    onError: (error) => {
      if (isApiError(error) && Object.keys(error.fieldErrors).length > 0)
        setErrors(placeParentErrors(error.fieldErrors));
      else if (isApiError(error) && error.status === 400)
        setErrors(placeParentErrors({ chunk_size: [error.detail] }));
      else toastError(error);
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    const next: Record<string, string[]> = {};
    if (!form.name.trim()) next.name = ["Give the knowledge base a name."];
    const size = wholeNumber(form.size);
    const overlap = wholeNumber(form.overlap);
    if (!editing) {
      if (size === null || size < option.min || size > option.max)
        next.chunk_size = [`Use ${option.min} to ${option.max} ${option.unit}.`];
      if (overlap === null || overlap < 0 || (size !== null && overlap > Math.floor(size / 2)))
        next.chunk_overlap = ["Use 0 up to half the chunk size."];
      if (parentChild) {
        const parent = wholeNumber(form.parentSize);
        const low = size !== null ? 2 * size : 2 * option.min;
        if (parent === null || parent < low || parent > MAX_PARENT_SIZE)
          next.parent_chunk_size = [
            `Use ${low.toLocaleString("en")} (twice the chunk size) to ${MAX_PARENT_SIZE.toLocaleString("en")} characters.`,
          ];
      }
    }
    let threshold: number | undefined;
    if (form.threshold.trim() !== "") {
      const parsed = Number(form.threshold);
      if (!Number.isFinite(parsed) || parsed < 0 || parsed > 1)
        next.score_threshold = ["Use a number from 0 to 1."];
      else threshold = parsed;
    }
    setErrors(next);
    if (Object.keys(next).length === 0)
      mutation.mutate({
        size: size ?? option.defaultSize,
        overlap: overlap ?? 0,
        parentSize: parentChild ? (wholeNumber(form.parentSize) ?? undefined) : undefined,
        threshold,
      });
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>
            {editing ? `Edit ${knowledgeBase.name}` : "Create knowledge base"}
          </DialogTitle>
          <DialogDescription>
            {editing
              ? "Chunking and the embedding model are fixed when a knowledge base is created."
              : "Documents in a knowledge base are chunked and embedded the same way."}
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="grid gap-4" noValidate>
          <FormField label="Name" errors={errors.name}>
            {(props) => (
              <Input
                {...props}
                maxLength={120}
                placeholder="Customer policies"
                value={form.name}
                onChange={(event) => set("name", event.target.value)}
              />
            )}
          </FormField>
          <FormField label="Description (optional)" errors={errors.description}>
            {(props) => (
              <Textarea
                {...props}
                rows={2}
                maxLength={1000}
                value={form.description}
                onChange={(event) => set("description", event.target.value)}
              />
            )}
          </FormField>
          {!editing && (
            <>
              <FormField label="Chunking strategy" hint={option.description}>
                {(props) => (
                  <Select
                    value={form.strategy}
                    onValueChange={(value) => chooseStrategy(value as ChunkingStrategy)}
                  >
                    <SelectTrigger id={props.id} aria-describedby={props["aria-describedby"]}>
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {STRATEGIES.map((item) => (
                        <SelectItem key={item.value} value={item.value}>
                          {item.label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                )}
              </FormField>
              <div className="grid gap-4 sm:grid-cols-2">
                <FormField
                  label={`${parentChild ? "Child chunk size" : "Chunk size"} (${option.unit})`}
                  errors={errors.chunk_size}
                  hint={`${option.min}–${option.max}`}
                >
                  {(props) => (
                    <Input
                      {...props}
                      inputMode="numeric"
                      value={form.size}
                      onChange={(event) => set("size", event.target.value)}
                    />
                  )}
                </FormField>
                <FormField
                  label={`Overlap (${option.unit})`}
                  errors={errors.chunk_overlap}
                  hint="Up to half the chunk size."
                >
                  {(props) => (
                    <Input
                      {...props}
                      inputMode="numeric"
                      value={form.overlap}
                      onChange={(event) => set("overlap", event.target.value)}
                    />
                  )}
                </FormField>
              </div>
              {parentChild && (
                <FormField
                  label="Parent size (characters)"
                  errors={errors.parent_chunk_size}
                  hint={`The passage returned for a matching child. At least twice the chunk size, up to ${MAX_PARENT_SIZE.toLocaleString("en")}.`}
                >
                  {(props) => (
                    <Input
                      {...props}
                      inputMode="numeric"
                      value={form.parentSize}
                      onChange={(event) => set("parentSize", event.target.value)}
                    />
                  )}
                </FormField>
              )}
            </>
          )}
          <FormField
            label="Similarity threshold (optional)"
            errors={errors.score_threshold}
            hint={
              editing
                ? "Passages scoring below it are not used as evidence."
                : "0–1. Leave empty for the embedding model's measured default."
            }
          >
            {(props) => (
              <Input
                {...props}
                inputMode="decimal"
                placeholder={editing ? undefined : "Default"}
                value={form.threshold}
                onChange={(event) => set("threshold", event.target.value)}
              />
            )}
          </FormField>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={mutation.isPending}>
              <LibraryBigIcon />{" "}
              {mutation.isPending ? "Saving…" : editing ? "Save changes" : "Create knowledge base"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
