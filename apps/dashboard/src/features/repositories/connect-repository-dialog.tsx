import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArchiveIcon, BoxIcon, GitBranchIcon, LoaderCircleIcon } from "lucide-react";
import { type FormEvent, useRef, useState } from "react";
import type * as React from "react";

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
  ARCHIVE_ACCEPT,
  formatBytes,
  SAMPLES,
  suggestName,
  validateArchive,
  validateGitRef,
  validateGitUrl,
} from "@/features/repositories/labels";
import { isApiError } from "@/lib/api/errors";
import { type Repository, repositoriesApi, repositoryKeys } from "@/lib/api/repositories";
import { toastError, toastSuccess } from "@/lib/toast";
import { cn } from "@/lib/utils";

type SourceKind = "sample" | "git" | "archive";

const SOURCES: {
  value: SourceKind;
  label: string;
  description: string;
  icon: React.ComponentType<{ className?: string }>;
}[] = [
  {
    value: "sample",
    label: "Bundled sample",
    description: "A sample repository shipped with NexusAI; works offline.",
    icon: BoxIcon,
  },
  {
    value: "git",
    label: "Git URL",
    description: "A public https:// repository, cloned shallowly without hooks or credentials.",
    icon: GitBranchIcon,
  },
  {
    value: "archive",
    label: "Archive upload",
    description: "A .zip or .tar.gz of the repository, up to 50 MiB.",
    icon: ArchiveIcon,
  },
];

interface FormState {
  source: SourceKind;
  name: string;
  /** Whether the person typed the name (otherwise it follows the source). */
  nameEdited: boolean;
  sample: string;
  url: string;
  ref: string;
  file: File | null;
}

const DEFAULT_SAMPLE = SAMPLES[0];

function initialState(): FormState {
  return {
    source: "sample",
    name: DEFAULT_SAMPLE.defaultName,
    nameEdited: false,
    sample: DEFAULT_SAMPLE.name,
    url: "",
    ref: "",
    file: null,
  };
}

/** Field a server-side problem belongs to (field errors use the API's dotted paths). */
function fieldFor(code: string, field: string | undefined): keyof FormState | "general" {
  if (field === "name" || code === "conflict") return "name";
  if (field?.endsWith("url") || code === "repository_url_not_allowed") return "url";
  if (field?.endsWith("ref") || code === "invalid_ref") return "ref";
  if (
    field === "file" ||
    ["payload_too_large", "unsupported_archive", "invalid_archive"].includes(code)
  )
    return "file";
  return "general";
}

/** Connect a repository from the bundled sample, a Git URL, or an uploaded archive. */
export function ConnectRepositoryDialog({
  open,
  onOpenChange,
  workspaceId,
  onConnected,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  workspaceId: string;
  onConnected?: (repository: Repository) => void;
}) {
  const queryClient = useQueryClient();
  const fileInput = useRef<HTMLInputElement>(null);
  const [form, setForm] = useState<FormState>(initialState);
  const [errors, setErrors] = useState<Partial<Record<keyof FormState | "general", string[]>>>({});
  const [lastOpen, setLastOpen] = useState(open);
  if (open !== lastOpen) {
    setLastOpen(open);
    if (open) {
      setForm(initialState());
      setErrors({});
    }
  }
  const set = <K extends keyof FormState>(key: K, value: FormState[K]) =>
    setForm((current) => ({ ...current, [key]: value }));

  function chooseSource(source: SourceKind) {
    setErrors({});
    setForm((current) => {
      if (current.nameEdited) return { ...current, source };
      const name =
        source === "sample"
          ? (SAMPLES.find((item) => item.name === current.sample)?.defaultName ?? "")
          : source === "git"
            ? suggestName(current.url)
            : suggestName(current.file?.name ?? "");
      return { ...current, source, name };
    });
  }

  const mutation = useMutation({
    mutationFn: () => {
      const name = form.name.trim();
      if (form.source === "archive" && form.file)
        return repositoriesApi.upload(workspaceId, name, form.file);
      return repositoriesApi.create({
        workspace_id: workspaceId,
        name,
        source:
          form.source === "git"
            ? {
                type: "git",
                url: form.url.trim(),
                ...(form.ref.trim() ? { ref: form.ref.trim() } : {}),
              }
            : { type: "sample", name: form.sample },
      });
    },
    onSuccess: async ({ repository }) => {
      await queryClient.invalidateQueries({ queryKey: repositoryKeys.list(workspaceId) });
      queryClient.setQueryData(repositoryKeys.detail(repository.id), repository);
      toastSuccess("Repository connected", `${repository.name} is being indexed.`);
      onOpenChange(false);
      onConnected?.(repository);
    },
    onError: (error) => {
      if (!isApiError(error) || error.status >= 500 || error.status === 0) {
        toastError(error);
        return;
      }
      const next: Partial<Record<keyof FormState | "general", string[]>> = {};
      const add = (key: keyof FormState | "general", message: string) =>
        (next[key] = [...(next[key] ?? []), message]);
      if (error.errors.length > 0)
        for (const item of error.errors) add(fieldFor(item.code, item.field), item.message);
      else add(fieldFor(error.code, undefined), error.detail || error.title);
      setErrors(next);
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    const next: Partial<Record<keyof FormState, string[]>> = {};
    const name = form.name.trim();
    if (!name) next.name = ["Give the repository a name."];
    else if (name.length > 120) next.name = ["Use at most 120 characters."];
    if (form.source === "git") {
      const urlError = validateGitUrl(form.url);
      if (urlError) next.url = [urlError];
      const refError = validateGitRef(form.ref);
      if (refError) next.ref = [refError];
    }
    if (form.source === "archive") {
      const fileError = validateArchive(form.file);
      if (fileError) next.file = [fileError];
    }
    setErrors(next);
    if (Object.keys(next).length === 0) mutation.mutate();
  }

  return (
    <Dialog open={open} onOpenChange={(next) => !mutation.isPending && onOpenChange(next)}>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>Connect repository</DialogTitle>
          <DialogDescription>
            The repository is snapshotted and analyzed in the background: files, symbols, endpoints,
            models, tests, a code graph, and a semantic search index.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="grid gap-4" noValidate>
          <div role="radiogroup" aria-label="Source" className="grid gap-1.5 sm:grid-cols-3">
            {SOURCES.map((item) => {
              const id = `repository-source-${item.value}`;
              return (
                <label
                  key={item.value}
                  htmlFor={id}
                  className={cn(
                    "flex cursor-pointer flex-col gap-1 rounded-md border px-3 py-2 text-sm transition-colors hover:bg-accent",
                    form.source === item.value && "border-primary/50 bg-primary/5",
                  )}
                >
                  <span className="flex items-center gap-2 font-medium">
                    <input
                      id={id}
                      type="radio"
                      name="repository-source"
                      value={item.value}
                      checked={form.source === item.value}
                      onChange={() => chooseSource(item.value)}
                      className="accent-primary"
                    />
                    <item.icon className="size-4 text-muted-foreground" />
                    {item.label}
                  </span>
                  <span className="text-xs text-muted-foreground">{item.description}</span>
                </label>
              );
            })}
          </div>

          {form.source === "sample" && (
            <div role="radiogroup" aria-label="Sample repository" className="grid gap-1.5">
              {SAMPLES.map((sample) => (
                <label
                  key={sample.name}
                  className="flex cursor-pointer items-start gap-2.5 rounded-md border px-3 py-2 text-sm"
                >
                  <input
                    type="radio"
                    name="repository-sample"
                    value={sample.name}
                    checked={form.sample === sample.name}
                    onChange={() =>
                      setForm((current) => ({
                        ...current,
                        sample: sample.name,
                        name: current.nameEdited ? current.name : sample.defaultName,
                      }))
                    }
                    className="mt-1 accent-primary"
                  />
                  <span className="grid gap-0.5">
                    <span className="font-medium">{sample.label}</span>
                    <span className="text-xs text-muted-foreground">{sample.description}</span>
                  </span>
                </label>
              ))}
            </div>
          )}

          {form.source === "git" && (
            <div className="grid gap-4 sm:grid-cols-[2fr_1fr]">
              <FormField
                label="Repository URL"
                hint="https only; private networks and embedded credentials are refused."
                errors={errors.url}
              >
                {(props) => (
                  <Input
                    {...props}
                    type="url"
                    inputMode="url"
                    maxLength={2000}
                    placeholder="https://github.com/org/repository.git"
                    value={form.url}
                    onChange={(event) => {
                      const url = event.target.value;
                      setForm((current) => ({
                        ...current,
                        url,
                        name: current.nameEdited ? current.name : suggestName(url),
                      }));
                    }}
                  />
                )}
              </FormField>
              <FormField label="Branch or tag (optional)" errors={errors.ref}>
                {(props) => (
                  <Input
                    {...props}
                    maxLength={200}
                    placeholder="main"
                    value={form.ref}
                    onChange={(event) => set("ref", event.target.value)}
                  />
                )}
              </FormField>
            </div>
          )}

          {form.source === "archive" && (
            <FormField
              label="Archive"
              hint="Links, absolute paths, and encrypted or oversized entries are refused."
              errors={errors.file}
            >
              {(props) => (
                <div className="flex flex-wrap items-center gap-2">
                  <input
                    {...props}
                    ref={fileInput}
                    type="file"
                    accept={ARCHIVE_ACCEPT}
                    className="sr-only"
                    onChange={(event) => {
                      const file = event.target.files?.[0] ?? null;
                      event.target.value = "";
                      setForm((current) => ({
                        ...current,
                        file,
                        name: current.nameEdited ? current.name : suggestName(file?.name ?? ""),
                      }));
                    }}
                  />
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => fileInput.current?.click()}
                  >
                    <ArchiveIcon /> Choose archive
                  </Button>
                  <span className="text-sm text-muted-foreground" data-testid="archive-name">
                    {form.file
                      ? `${form.file.name} · ${formatBytes(form.file.size)}`
                      : "No file chosen"}
                  </span>
                </div>
              )}
            </FormField>
          )}

          <FormField label="Name" hint="Unique in this workspace." errors={errors.name}>
            {(props) => (
              <Input
                {...props}
                maxLength={120}
                value={form.name}
                onChange={(event) =>
                  setForm((current) => ({ ...current, name: event.target.value, nameEdited: true }))
                }
              />
            )}
          </FormField>

          {errors.general && (
            <p role="alert" className="text-sm text-destructive">
              {errors.general.join(" ")}
            </p>
          )}

          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => onOpenChange(false)}
              disabled={mutation.isPending}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={mutation.isPending}>
              {mutation.isPending && <LoaderCircleIcon className="animate-spin" />}
              {mutation.isPending
                ? form.source === "archive"
                  ? "Uploading…"
                  : "Connecting…"
                : "Connect repository"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
