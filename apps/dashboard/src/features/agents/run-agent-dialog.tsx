import { useMutation, useQueryClient } from "@tanstack/react-query";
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
import { Textarea } from "@/components/ui/textarea";
import { useOrg } from "@/features/organizations/org-context";
import { type Agent, agentKeys, agentsApi } from "@/lib/api/agents";
import { isApiError } from "@/lib/api/errors";
import type { Workspace } from "@/lib/api/types";
import { toastError } from "@/lib/toast";
import { newRequestId } from "@/lib/utils";

/**
 * Submit a task to an agent. One idempotency key is used per opened dialog, so a double click or a
 * retried request after a network error returns the same execution instead of starting a second one.
 */
export function RunAgentDialog({
  open,
  onOpenChange,
  agent,
  workspace,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  agent: Agent;
  workspace: Workspace;
}) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const { orgPath } = useOrg();
  const [task, setTask] = useState("");
  const [error, setError] = useState<string[] | undefined>();
  const [idempotencyKey, setIdempotencyKey] = useState(() => newRequestId());
  const [lastOpen, setLastOpen] = useState(open);
  if (open !== lastOpen) {
    setLastOpen(open);
    if (open) {
      setTask("");
      setError(undefined);
      setIdempotencyKey(newRequestId());
    }
  }

  const mutation = useMutation({
    mutationFn: () =>
      agentsApi.submit(
        { workspace_id: workspace.id, agent: agent.key, task: task.trim() },
        idempotencyKey,
      ),
    onSuccess: async (execution) => {
      await queryClient.invalidateQueries({ queryKey: agentKeys.executionsRoot(workspace.id) });
      onOpenChange(false);
      void navigate(orgPath(`w/${workspace.slug}/executions/${execution.id}`));
    },
    onError: (cause) => {
      if (isApiError(cause) && cause.status === 400 && cause.fieldErrors.task)
        setError(cause.fieldErrors.task);
      else toastError(cause);
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!task.trim()) {
      setError(["Describe the task."]);
      return;
    }
    setError(undefined);
    mutation.mutate();
  }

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
          <FormField label="Task" errors={error}>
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
