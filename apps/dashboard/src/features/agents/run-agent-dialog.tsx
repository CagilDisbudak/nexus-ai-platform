import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PlayIcon } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useNavigate } from "react-router";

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
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { TOOLS } from "@/features/agents/labels";
import { useOrg } from "@/features/organizations/org-context";
import { type Agent, agentKeys, agentsApi } from "@/lib/api/agents";
import { describeError, isApiError } from "@/lib/api/errors";
import { repositoriesApi, repositoryKeys } from "@/lib/api/repositories";
import type { Workspace } from "@/lib/api/types";
import { toastError } from "@/lib/toast";
import { newRequestId } from "@/lib/utils";

/** The Agentic SDLC lead (ADR-0032): it always works on a repository. */
export const SDLC_AGENT_KEY = "sdlc";
export const SDLC_SAMPLE_TASK =
  "Add a secure endpoint to update an account's daily transaction limit, following docs/requirements/daily-limit-update.md.";

const NO_REPOSITORY = "none";
const REPOSITORY_TOOLS = new Set(
  TOOLS.filter((tool) => tool.group !== "general").map((tool) => tool.value as string),
);

/**
 * Submit a task to an agent. One idempotency key is used per opened dialog, so a double click or a
 * retried request after a network error returns the same execution instead of starting a second one.
 */
export function RunAgentDialog({
  open,
  onOpenChange,
  agent,
  workspace,
  canReadRepositories = false,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  agent: Agent;
  workspace: Workspace;
  /** Whether the caller holds repository:read, needed to list repositories for the run context. */
  canReadRepositories?: boolean;
}) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const { orgPath } = useOrg();
  const isSdlc = agent.key === SDLC_AGENT_KEY;
  const usesCode = (agent.effective_tools?.tools ?? []).some((tool) => REPOSITORY_TOOLS.has(tool));
  const [task, setTask] = useState(isSdlc ? SDLC_SAMPLE_TASK : "");
  const [repositoryId, setRepositoryId] = useState(NO_REPOSITORY);
  const [errors, setErrors] = useState<{ task?: string[]; repository?: string[] }>({});
  const [idempotencyKey, setIdempotencyKey] = useState(() => newRequestId());
  const [lastOpen, setLastOpen] = useState(open);
  if (open !== lastOpen) {
    setLastOpen(open);
    if (open) {
      setTask(isSdlc ? SDLC_SAMPLE_TASK : "");
      setRepositoryId(NO_REPOSITORY);
      setErrors({});
      setIdempotencyKey(newRequestId());
    }
  }

  const repositories = useQuery({
    queryKey: repositoryKeys.list(workspace.id),
    queryFn: () => repositoriesApi.list(workspace.id),
    enabled: open && canReadRepositories,
    // A repository may have finished indexing since the list was cached: always read it fresh on open.
    staleTime: 0,
    refetchOnMount: "always",
  });
  // Only repositories with an analyzed (ready) version can be worked on.
  const ready = (repositories.data ?? []).filter((repository) => repository.current_version);
  // The SDLC lead needs a repository: preselect the first ready one.
  const firstReady = ready[0];
  if (isSdlc && repositoryId === NO_REPOSITORY && firstReady) setRepositoryId(firstReady.id);

  const mutation = useMutation({
    mutationFn: () =>
      agentsApi.submit(
        {
          workspace_id: workspace.id,
          agent: agent.key,
          task: task.trim(),
          ...(repositoryId !== NO_REPOSITORY ? { context: { repository_id: repositoryId } } : {}),
        },
        idempotencyKey,
      ),
    onSuccess: async (execution) => {
      await queryClient.invalidateQueries({ queryKey: agentKeys.executionsRoot(workspace.id) });
      onOpenChange(false);
      void navigate(orgPath(`w/${workspace.slug}/executions/${execution.id}`));
    },
    onError: (cause) => {
      if (isApiError(cause) && cause.status >= 400 && cause.status < 500) {
        const fields = cause.fieldErrors;
        const repository = Object.entries(fields)
          .filter(([field]) => field.startsWith("context"))
          .flatMap(([, messages]) => messages);
        if (fields.task || repository.length) {
          setErrors({ task: fields.task, repository: repository.length ? repository : undefined });
          return;
        }
        if (cause.code.includes("repository")) {
          setErrors({ repository: [cause.detail || cause.title] });
          return;
        }
      }
      toastError(cause);
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    const next: { task?: string[]; repository?: string[] } = {};
    if (!task.trim()) next.task = ["Describe the task."];
    if (isSdlc && repositoryId === NO_REPOSITORY)
      next.repository = ["Choose a repository: the SDLC agents change code in one."];
    setErrors(next);
    if (Object.keys(next).length === 0) mutation.mutate();
  }

  let repositoryHint: string;
  if (!canReadRepositories) repositoryHint = "Listing repositories requires repository:read.";
  else if (repositories.isPending) repositoryHint = "Loading repositories…";
  else if (repositories.isError)
    repositoryHint = `Repositories are unavailable (${describeError(repositories.error).title}).`;
  else if (ready.length === 0)
    repositoryHint = "No repository is ready yet. Connect one under Repositories.";
  else
    repositoryHint = isSdlc
      ? "The agents analyze this repository and change an isolated sandbox copy of it."
      : usesCode
        ? "Code and sandbox tools of this agent work on this repository."
        : "Optional: gives code tools a repository to work on.";

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Run {agent.name}</DialogTitle>
          <DialogDescription>
            Runs version {agent.current_version?.version ?? "—"} in the background with your
            permissions. You can follow, pause, or cancel it live.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="grid gap-4" noValidate>
          <FormField label="Task" errors={errors.task}>
            {(props) => (
              <Textarea
                {...props}
                rows={5}
                maxLength={20_000}
                placeholder="How long do refunds take?"
                value={task}
                onChange={(event) => setTask(event.target.value)}
              />
            )}
          </FormField>
          <FormField
            label={isSdlc ? "Repository" : "Repository (optional)"}
            hint={repositoryHint}
            errors={errors.repository}
          >
            {(props) => (
              <Select
                value={repositoryId}
                onValueChange={setRepositoryId}
                disabled={!canReadRepositories || ready.length === 0}
              >
                <SelectTrigger {...props}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={NO_REPOSITORY}>
                    {isSdlc ? "Choose a repository" : "No repository"}
                  </SelectItem>
                  {ready.map((repository) => (
                    <SelectItem key={repository.id} value={repository.id}>
                      {repository.name}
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
              <PlayIcon /> {mutation.isPending ? "Starting…" : "Run agent"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
