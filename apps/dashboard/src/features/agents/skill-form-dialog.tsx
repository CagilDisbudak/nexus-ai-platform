import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleCheckIcon, PlusIcon, PuzzleIcon, Trash2Icon, TriangleAlertIcon } from "lucide-react";
import { type FormEvent, useState } from "react";

import { FormField } from "@/components/common/form-field";
import { ErrorState } from "@/components/common/states";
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
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import {
  type Skill,
  type SkillFile,
  type SkillValidation,
  type SkillVersion,
  agentKeys,
  agentsApi,
} from "@/lib/api/agents";
import { SKILL_TEMPLATE, nextVersionDraft } from "@/features/agents/skill-markdown";
import { isApiError } from "@/lib/api/errors";
import { toastError, toastSuccess } from "@/lib/toast";

function ValidationResult({ result }: { result: SkillValidation }) {
  return (
    <div
      role="status"
      aria-label="Validation result"
      className="space-y-2 rounded-md border px-3 py-2 text-sm"
    >
      {result.valid ? (
        <p className="flex items-center gap-1.5 text-success">
          <CircleCheckIcon className="size-4" /> The package is valid.
        </p>
      ) : (
        <ul className="list-disc space-y-1 pl-5 text-destructive">
          {result.errors.map((error) => (
            <li key={error}>{error}</li>
          ))}
        </ul>
      )}
      {result.warnings.length > 0 && (
        <ul className="space-y-1 text-warning">
          {result.warnings.map((warning) => (
            <li key={warning} className="flex items-start gap-1.5">
              <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" /> {warning}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

interface FormProps {
  workspaceId: string;
  skill: Skill | null;
  initialMarkdown: string;
  initialFiles: SkillFile[];
  hint: string;
  onOpenChange: (open: boolean) => void;
  onCreated?: (skill: Skill) => void;
}

/** The editable package; mounted each time the dialog opens, so it starts from the given draft. */
function SkillForm({
  workspaceId,
  skill,
  initialMarkdown,
  initialFiles,
  hint,
  onOpenChange,
  onCreated,
}: FormProps) {
  const queryClient = useQueryClient();
  const [markdown, setMarkdown] = useState(initialMarkdown);
  const [files, setFiles] = useState<SkillFile[]>(initialFiles);
  const [validation, setValidation] = useState<SkillValidation | null>(null);
  const [error, setError] = useState<string[] | undefined>();
  const payload = () => ({
    skill_md: markdown,
    files: files.filter((file) => file.path.trim() !== ""),
  });

  const validate = useMutation({
    mutationFn: () => agentsApi.validateSkill(payload()),
    onSuccess: (result) => setValidation(result),
    onError: (cause) => toastError(cause),
  });
  const save = useMutation({
    mutationFn: async (): Promise<Skill | SkillVersion> =>
      skill
        ? agentsApi.createSkillVersion(skill.id, payload())
        : agentsApi.createSkill({ workspace_id: workspaceId, ...payload() }),
    onSuccess: async (saved) => {
      await queryClient.invalidateQueries({ queryKey: agentKeys.skills(workspaceId) });
      await queryClient.invalidateQueries({ queryKey: agentKeys.catalog(workspaceId) });
      if (skill) {
        await queryClient.invalidateQueries({ queryKey: agentKeys.skill(skill.id) });
        await queryClient.invalidateQueries({ queryKey: agentKeys.skillVersions(skill.id) });
        toastSuccess(`Version ${(saved as SkillVersion).version} added`, skill.name);
      } else {
        toastSuccess("Skill created", (saved as Skill).name);
        onCreated?.(saved as Skill);
      }
      onOpenChange(false);
    },
    onError: (cause) => {
      if (isApiError(cause) && (cause.status === 400 || cause.status === 409)) {
        const messages = [cause.detail, ...cause.errors.map((item) => item.message)].filter(
          Boolean,
        );
        setError(messages);
      } else toastError(cause);
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!markdown.trim()) {
      setError(["Paste the SKILL.md content."]);
      return;
    }
    setError(undefined);
    save.mutate();
  }

  const updateFile = (index: number, change: Partial<SkillFile>) =>
    setFiles((current) =>
      current.map((file, position) => (position === index ? { ...file, ...change } : file)),
    );

  return (
    <form onSubmit={submit} className="grid gap-4" noValidate>
      <FormField label="SKILL.md" errors={error} hint={hint}>
        {(props) => (
          <Textarea
            {...props}
            rows={14}
            className="font-mono text-xs"
            value={markdown}
            onChange={(event) => {
              setMarkdown(event.target.value);
              setValidation(null);
            }}
          />
        )}
      </FormField>
      <fieldset className="grid gap-2">
        <legend className="mb-1 text-sm font-medium">Additional files (optional)</legend>
        {files.map((file, index) => (
          <div key={index} className="grid gap-2 rounded-md border p-2">
            <div className="flex gap-2">
              <Input
                aria-label={`File ${index + 1} path`}
                placeholder="docs/checklist.md"
                className="font-mono text-xs"
                value={file.path}
                onChange={(event) => {
                  updateFile(index, { path: event.target.value });
                  setValidation(null);
                }}
              />
              <Button
                type="button"
                variant="ghost"
                size="icon"
                aria-label={`Remove file ${index + 1}`}
                onClick={() => {
                  setFiles((current) => current.filter((_, position) => position !== index));
                  setValidation(null);
                }}
              >
                <Trash2Icon />
              </Button>
            </div>
            <Textarea
              aria-label={`File ${index + 1} content`}
              rows={3}
              className="font-mono text-xs"
              value={file.content}
              onChange={(event) => {
                updateFile(index, { content: event.target.value });
                setValidation(null);
              }}
            />
          </div>
        ))}
        <Button
          type="button"
          variant="outline"
          size="sm"
          className="w-fit"
          disabled={files.length >= 20}
          onClick={() => setFiles((current) => [...current, { path: "", content: "" }])}
        >
          <PlusIcon /> Add file
        </Button>
      </fieldset>
      {validation && <ValidationResult result={validation} />}
      <DialogFooter>
        <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
          Cancel
        </Button>
        <Button
          type="button"
          variant="outline"
          disabled={validate.isPending || !markdown.trim()}
          onClick={() => validate.mutate()}
        >
          {validate.isPending ? "Validating…" : "Validate"}
        </Button>
        <Button type="submit" disabled={save.isPending}>
          <PuzzleIcon /> {save.isPending ? "Saving…" : skill ? "Create version" : "Create skill"}
        </Button>
      </DialogFooter>
    </form>
  );
}

/** Loads the latest version as submitted (SKILL.md and file contents) as the next version's draft. */
function NextVersionForm({
  skill,
  versionId,
  ...props
}: Omit<FormProps, "initialMarkdown" | "initialFiles" | "hint" | "skill"> & {
  skill: Skill;
  versionId: string;
}) {
  const detail = useQuery({
    queryKey: agentKeys.skillVersion(skill.id, versionId),
    queryFn: () => agentsApi.skillVersion(skill.id, versionId),
  });
  if (detail.isPending)
    return (
      <div className="space-y-3" role="status" aria-label="Loading the latest version">
        <Skeleton className="h-64" />
        <Skeleton className="h-9 w-32" />
      </div>
    );
  if (detail.isError)
    return <ErrorState error={detail.error} onRetry={() => void detail.refetch()} />;
  const draft = nextVersionDraft(detail.data);
  return (
    <SkillForm
      {...props}
      skill={skill}
      initialMarkdown={draft.skillMd}
      initialFiles={draft.files}
      hint={`Version ${detail.data.version} as submitted, with the patch number raised; the new version must be newer.`}
    />
  );
}

/**
 * Create a skill from a pasted SKILL.md (with optional extra files), or add a version to `skill`.
 * Validate shows every problem and warning before anything is stored.
 */
export function SkillFormDialog({
  open,
  onOpenChange,
  workspaceId,
  skill,
  onCreated,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  workspaceId: string;
  /** Add a version to this skill; create a new skill when null. */
  skill: Skill | null;
  onCreated?: (skill: Skill) => void;
}) {
  const latest = skill?.latest_version ?? null;
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90svh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{skill ? `New version of ${skill.name}` : "Create skill"}</DialogTitle>
          <DialogDescription>
            A skill adds instructions to an agent. Its allowed tools are a request: they never grant
            an agent tools it does not have, and scripts are stored but never executed.
          </DialogDescription>
        </DialogHeader>
        {skill && latest ? (
          <NextVersionForm
            key={latest.id}
            skill={skill}
            versionId={latest.id}
            workspaceId={workspaceId}
            onOpenChange={onOpenChange}
          />
        ) : (
          <SkillForm
            workspaceId={workspaceId}
            skill={skill}
            initialMarkdown={SKILL_TEMPLATE}
            initialFiles={[]}
            hint="YAML frontmatter (name, version, description, allowed_tools, security_classification) and Markdown instructions."
            onOpenChange={onOpenChange}
            onCreated={onCreated}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}
