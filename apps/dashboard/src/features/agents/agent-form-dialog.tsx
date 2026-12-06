import { useMutation, useQueryClient } from "@tanstack/react-query";
import { BotIcon, HistoryIcon } from "lucide-react";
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
import { Textarea } from "@/components/ui/textarea";
import {
  type ConfigFormState,
  configToForm,
  validateConfigForm,
} from "@/features/agents/agent-config";
import { AgentConfigFields } from "@/features/agents/agent-config-form";
import { type Agent, agentKeys, agentsApi } from "@/lib/api/agents";
import { isApiError } from "@/lib/api/errors";
import { toastError, toastSuccess } from "@/lib/toast";
import { slugify } from "@/lib/utils";

export const AGENT_KEY_PATTERN = /^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$/;

/** Field errors from the API; problems without field errors are shown as a general error. */
function serverErrors(error: unknown): Record<string, string[]> | null {
  if (!isApiError(error) || error.status !== 400) return null;
  const fields = error.fieldErrors;
  if (Object.keys(fields).length > 0) return fields;
  return { config: [error.detail] };
}

function GeneralErrors({ errors }: { errors: Record<string, string[]> }) {
  const general = errors.config;
  if (!general?.length) return null;
  return (
    <p role="alert" className="text-sm text-destructive">
      {general.join(" ")}
    </p>
  );
}

/** Create an agent (version 1 of its configuration). */
export function AgentFormDialog({
  open,
  onOpenChange,
  workspaceId,
  canReadKnowledge,
  canReadIntegrations = false,
  onCreated,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  workspaceId: string;
  canReadKnowledge: boolean;
  canReadIntegrations?: boolean;
  onCreated?: (agent: Agent) => void;
}) {
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [key, setKey] = useState("");
  const [keyEdited, setKeyEdited] = useState(false);
  const [description, setDescription] = useState("");
  const [config, setConfig] = useState<ConfigFormState>(() => configToForm());
  const [errors, setErrors] = useState<Record<string, string[]>>({});
  const [lastOpen, setLastOpen] = useState(open);
  if (open !== lastOpen) {
    setLastOpen(open);
    if (open) {
      setName("");
      setKey("");
      setKeyEdited(false);
      setDescription("");
      setConfig(configToForm());
      setErrors({});
    }
  }

  const mutation = useMutation({
    mutationFn: (body: Parameters<typeof agentsApi.createAgent>[0]) => agentsApi.createAgent(body),
    onSuccess: async (agent) => {
      await queryClient.invalidateQueries({ queryKey: agentKeys.agents(workspaceId) });
      toastSuccess("Agent created", `${agent.name} (${agent.key})`);
      onOpenChange(false);
      onCreated?.(agent);
    },
    onError: (error) => {
      const fields = serverErrors(error);
      if (fields) setErrors(fields);
      else if (isApiError(error) && error.status === 409) setErrors({ key: [error.detail] });
      else toastError(error);
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    const { config: validated, errors: next } = validateConfigForm(config);
    if (!name.trim()) next.name = ["Give the agent a name."];
    if (!AGENT_KEY_PATTERN.test(key))
      next.key = ["Use lowercase letters, digits, and hyphens (it identifies the agent)."];
    setErrors(next);
    if (Object.keys(next).length > 0 || validated === null) return;
    mutation.mutate({
      workspace_id: workspaceId,
      key,
      name: name.trim(),
      description: description.trim(),
      config: validated,
    });
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90svh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Create agent</DialogTitle>
          <DialogDescription>
            Every change creates a new immutable version; executions record the version they used.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="grid gap-4" noValidate>
          <div className="grid gap-4 sm:grid-cols-2">
            <FormField label="Name" errors={errors.name}>
              {(props) => (
                <Input
                  {...props}
                  maxLength={120}
                  placeholder="Support researcher"
                  value={name}
                  onChange={(event) => {
                    setName(event.target.value);
                    if (!keyEdited) setKey(slugify(event.target.value));
                  }}
                />
              )}
            </FormField>
            <FormField label="Key" errors={errors.key} hint="Used to run and delegate to it.">
              {(props) => (
                <Input
                  {...props}
                  maxLength={64}
                  className="font-mono"
                  value={key}
                  onChange={(event) => {
                    setKey(event.target.value);
                    setKeyEdited(true);
                  }}
                />
              )}
            </FormField>
          </div>
          <FormField label="Description (optional)" errors={errors.description}>
            {(props) => (
              <Input
                {...props}
                maxLength={1000}
                value={description}
                onChange={(event) => setDescription(event.target.value)}
              />
            )}
          </FormField>
          <AgentConfigFields
            form={config}
            onChange={setConfig}
            errors={errors}
            workspaceId={workspaceId}
            selfKey={key}
            canReadKnowledge={canReadKnowledge}
            canReadIntegrations={canReadIntegrations}
          />
          <GeneralErrors errors={errors} />
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={mutation.isPending}>
              <BotIcon /> {mutation.isPending ? "Creating…" : "Create agent"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

/** Create a new version of an agent's configuration, prefilled from the current one. */
export function AgentVersionDialog({
  open,
  onOpenChange,
  agent,
  canReadKnowledge,
  canReadIntegrations = false,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  agent: Agent;
  canReadKnowledge: boolean;
  canReadIntegrations?: boolean;
}) {
  const queryClient = useQueryClient();
  const current = agent.current_version?.config ?? null;
  const [config, setConfig] = useState<ConfigFormState>(() => configToForm(current));
  const [notes, setNotes] = useState("");
  const [errors, setErrors] = useState<Record<string, string[]>>({});
  const [lastOpen, setLastOpen] = useState(open);
  if (open !== lastOpen) {
    setLastOpen(open);
    if (open) {
      setConfig(configToForm(current));
      setNotes("");
      setErrors({});
    }
  }

  const mutation = useMutation({
    mutationFn: (body: Parameters<typeof agentsApi.createVersion>[1]) =>
      agentsApi.createVersion(agent.id, body),
    onSuccess: async (version) => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: agentKeys.agent(agent.id) }),
        queryClient.invalidateQueries({ queryKey: agentKeys.agents(agent.workspace_id) }),
      ]);
      toastSuccess(`Version ${version.version} created`, agent.name);
      onOpenChange(false);
    },
    onError: (error) => {
      const fields = serverErrors(error);
      if (fields) setErrors(fields);
      else toastError(error);
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    const { config: validated, errors: next } = validateConfigForm(config, current);
    setErrors(next);
    if (validated === null) return;
    mutation.mutate({ config: validated, notes: notes.trim() });
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90svh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>New version of {agent.name}</DialogTitle>
          <DialogDescription>
            New executions use the new version; earlier versions stay unchanged and can still be
            inspected.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="grid gap-4" noValidate>
          <AgentConfigFields
            form={config}
            onChange={setConfig}
            errors={errors}
            workspaceId={agent.workspace_id}
            selfKey={agent.key}
            canReadKnowledge={canReadKnowledge}
            canReadIntegrations={canReadIntegrations}
          />
          <FormField label="Change notes (optional)" errors={errors.notes}>
            {(props) => (
              <Textarea
                {...props}
                rows={2}
                maxLength={500}
                value={notes}
                onChange={(event) => setNotes(event.target.value)}
              />
            )}
          </FormField>
          <GeneralErrors errors={errors} />
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={mutation.isPending}>
              <HistoryIcon /> {mutation.isPending ? "Saving…" : "Create version"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
