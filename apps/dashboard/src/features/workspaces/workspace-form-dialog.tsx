import { useMutation, useQueryClient } from "@tanstack/react-query";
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
import { api, queryKeys } from "@/lib/api/endpoints";
import { isApiError } from "@/lib/api/errors";
import type { DataClassification, Workspace } from "@/lib/api/types";
import { CLASSIFICATION_LABELS } from "@/lib/permissions";
import { toastError, toastSuccess } from "@/lib/toast";
import { SLUG_PATTERN } from "@/lib/utils";

const CLASSIFICATIONS = Object.keys(CLASSIFICATION_LABELS) as DataClassification[];

const CLASSIFICATION_HINTS: Record<DataClassification, string> = {
  public: "Data that may be shared publicly.",
  internal: "Default. Internal company information.",
  confidential: "Sensitive business data with restricted distribution.",
  restricted: "Highest sensitivity; later phases restrict model providers and external retrieval.",
};

export function WorkspaceFormDialog({
  open,
  onOpenChange,
  organizationId,
  workspace,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  organizationId: string;
  /** Edit mode when provided. */
  workspace?: Workspace;
}) {
  const queryClient = useQueryClient();
  const [name, setName] = useState(workspace?.name ?? "");
  const [slug, setSlug] = useState(workspace?.slug ?? "");
  const [description, setDescription] = useState(workspace?.description ?? "");
  const [classification, setClassification] = useState<DataClassification>(
    workspace?.data_classification ?? "internal",
  );
  const [clientErrors, setClientErrors] = useState<Record<string, string[]>>({});

  const mutation = useMutation({
    mutationFn: () =>
      workspace
        ? api.updateWorkspace(workspace.id, {
            name: name.trim(),
            slug,
            description: description.trim(),
            data_classification: classification,
          })
        : api.createWorkspace(organizationId, {
            name: name.trim(),
            ...(slug ? { slug } : {}),
            description: description.trim(),
            data_classification: classification,
          }),
    onSuccess: async (result) => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.workspaces(organizationId) }),
        queryClient.invalidateQueries({ queryKey: queryKeys.organization(organizationId) }),
        queryClient.invalidateQueries({ queryKey: queryKeys.workspace(result.id) }),
      ]);
      toastSuccess(workspace ? "Workspace updated" : "Workspace created", result.name);
      onOpenChange(false);
    },
    onError: (error) => {
      if (!isApiError(error) || Object.keys(error.fieldErrors).length === 0) toastError(error);
    },
  });
  const serverErrors = isApiError(mutation.error) ? mutation.error.fieldErrors : {};
  const errors = { ...serverErrors, ...clientErrors };

  function submit(event: FormEvent) {
    event.preventDefault();
    const next: Record<string, string[]> = {};
    if (name.trim().length < 2) next.name = ["Use at least 2 characters."];
    if (slug && !SLUG_PATTERN.test(slug))
      next.slug = ["Use lowercase letters, numbers, and inner hyphens."];
    if (workspace && !slug) next.slug = ["A slug is required."];
    setClientErrors(next);
    if (Object.keys(next).length === 0) mutation.mutate();
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{workspace ? "Edit workspace" : "Create workspace"}</DialogTitle>
          <DialogDescription>
            Workspaces scope agents, knowledge, and access. Changes are recorded in the audit log.
          </DialogDescription>
        </DialogHeader>
        <form className="grid gap-4" onSubmit={submit} noValidate>
          <FormField label="Name" errors={errors.name}>
            {(props) => (
              <Input {...props} value={name} onChange={(event) => setName(event.target.value)} />
            )}
          </FormField>
          <FormField
            label={workspace ? "Slug" : "Slug (optional)"}
            errors={errors.slug}
            hint="Used in URLs."
          >
            {(props) => (
              <Input
                {...props}
                className="font-mono"
                value={slug}
                onChange={(event) => setSlug(event.target.value.toLowerCase())}
              />
            )}
          </FormField>
          <FormField label="Description" errors={errors.description}>
            {(props) => (
              <Textarea
                {...props}
                value={description}
                onChange={(event) => setDescription(event.target.value)}
              />
            )}
          </FormField>
          <FormField
            label="Data classification"
            errors={errors.data_classification}
            hint={CLASSIFICATION_HINTS[classification]}
          >
            {(props) => (
              <Select
                value={classification}
                onValueChange={(value) => setClassification(value as DataClassification)}
              >
                <SelectTrigger id={props.id} aria-invalid={props["aria-invalid"]}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {CLASSIFICATIONS.map((value) => (
                    <SelectItem key={value} value={value}>
                      {CLASSIFICATION_LABELS[value]}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            )}
          </FormField>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={mutation.isPending}>
              {mutation.isPending ? "Saving…" : workspace ? "Save changes" : "Create workspace"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
