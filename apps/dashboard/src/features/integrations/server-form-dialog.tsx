import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRoundIcon, PlugIcon } from "lucide-react";
import { type FormEvent, useState } from "react";

import { FormField } from "@/components/common/form-field";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { CREDENTIAL_HEADER_PATTERN, SERVER_KEY_PATTERN } from "@/features/integrations/labels";
import { describeError, isApiError } from "@/lib/api/errors";
import {
  type Credential,
  type McpServer,
  type McpServerUpdate,
  type Transport,
  integrationKeys,
  integrationsApi,
} from "@/lib/api/integrations";
import { toastError, toastSuccess } from "@/lib/toast";
import { slugify } from "@/lib/utils";

const URL_PATTERN = /^https?:\/\/\S+$/i;

function timeoutError(value: string): string | null {
  const parsed = Number(value);
  return Number.isInteger(parsed) && parsed >= 1 && parsed <= 600
    ? null
    : "Use a whole number of seconds from 1 to 600.";
}

/** Field errors from the API, or the problem's detail as a general error. */
function serverErrors(error: unknown): Record<string, string[]> {
  if (!isApiError(error)) return {};
  const fields = error.fieldErrors;
  if (Object.keys(fields).length > 0) return fields;
  const { title, description } = describeError(error);
  return { general: [description ? `${title}: ${description}` : title] };
}

function GeneralError({ errors }: { errors: Record<string, string[]> }) {
  if (!errors.general?.length) return null;
  return (
    <Alert variant="destructive">
      <p>{errors.general.join(" ")}</p>
    </Alert>
  );
}

function CredentialFields({
  header,
  value,
  onHeader,
  onValue,
  errors,
}: {
  header: string;
  value: string;
  onHeader: (value: string) => void;
  onValue: (value: string) => void;
  errors: Record<string, string[]>;
}) {
  return (
    <div className="grid gap-4 sm:grid-cols-[1fr_2fr]">
      <FormField label="Credential header" errors={errors["credential.header"]}>
        {(props) => (
          <Input {...props} value={header} onChange={(event) => onHeader(event.target.value)} />
        )}
      </FormField>
      <FormField
        label="Credential value"
        errors={errors["credential.value"]}
        hint="Write-only: stored encrypted and never shown again."
      >
        {(props) => (
          <Input
            {...props}
            type="password"
            autoComplete="off"
            placeholder="Bearer …"
            value={value}
            onChange={(event) => onValue(event.target.value)}
          />
        )}
      </FormField>
    </div>
  );
}

/** Register an MCP server in a workspace; the hub discovers its tools right away (all disabled). */
export function AddServerDialog({
  open,
  onOpenChange,
  workspaceId,
  onCreated,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  workspaceId: string;
  onCreated?: (server: McpServer) => void;
}) {
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [key, setKey] = useState("");
  const [keyEdited, setKeyEdited] = useState(false);
  const [description, setDescription] = useState("");
  const [transport, setTransport] = useState<Transport>("streamable_http");
  const [url, setUrl] = useState("");
  const [stdioServer, setStdioServer] = useState("");
  const [header, setHeader] = useState("Authorization");
  const [secret, setSecret] = useState("");
  const [timeout, setTimeoutValue] = useState("30");
  const [errors, setErrors] = useState<Record<string, string[]>>({});
  const [lastOpen, setLastOpen] = useState(open);
  if (open !== lastOpen) {
    setLastOpen(open);
    if (open) {
      setName("");
      setKey("");
      setKeyEdited(false);
      setDescription("");
      setTransport("streamable_http");
      setUrl("");
      setStdioServer("");
      setHeader("Authorization");
      setSecret("");
      setTimeoutValue("30");
      setErrors({});
    }
  }
  const stdio = useQuery({
    queryKey: integrationKeys.stdioServers(workspaceId),
    queryFn: () => integrationsApi.stdioServers(workspaceId),
    enabled: open && transport === "stdio",
  });

  const mutation = useMutation({
    mutationFn: () => {
      const credential: Credential | undefined = secret
        ? { header: header.trim() || "Authorization", value: secret }
        : undefined;
      return integrationsApi.createServer({
        workspace_id: workspaceId,
        key,
        name: name.trim(),
        description: description.trim(),
        transport,
        timeout_seconds: Number(timeout),
        ...(transport === "streamable_http"
          ? { url: url.trim(), ...(credential ? { credential } : {}) }
          : { stdio_server: stdioServer }),
      });
    },
    onSuccess: async (server) => {
      // The secret leaves memory with the form.
      setSecret("");
      await queryClient.invalidateQueries({ queryKey: integrationKeys.servers(workspaceId) });
      if (server.status === "unhealthy")
        toastError(
          new Error(server.last_error ?? "The server could not be reached."),
          `${server.name} was added, but discovery failed`,
        );
      else
        toastSuccess(
          `${server.name} added`,
          `${server.tools.total} tool(s) discovered; each needs a review before it can be used.`,
        );
      onOpenChange(false);
      onCreated?.(server);
    },
    onError: (error) => setErrors(serverErrors(error)),
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    const next: Record<string, string[]> = {};
    if (!name.trim()) next.name = ["Give the server a name."];
    if (!SERVER_KEY_PATTERN.test(key))
      next.key = ["Use lowercase letters, digits, and hyphens (at most 48 characters)."];
    const timeoutProblem = timeoutError(timeout);
    if (timeoutProblem) next.timeout_seconds = [timeoutProblem];
    if (transport === "streamable_http") {
      if (!URL_PATTERN.test(url.trim())) next.url = ["Enter an http:// or https:// URL."];
      if (secret && !CREDENTIAL_HEADER_PATTERN.test(header.trim() || "Authorization"))
        next["credential.header"] = ["Use letters, digits, and hyphens."];
    } else if (!stdioServer) {
      next.stdio_server = ["Choose an operator-approved command."];
    }
    setErrors(next);
    if (Object.keys(next).length === 0) mutation.mutate();
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90svh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>Add MCP server</DialogTitle>
          <DialogDescription>
            NexusAI discovers the server's tools right away. Every tool stays disabled until someone
            reviews its risk category and enables it.
          </DialogDescription>
        </DialogHeader>
        <form className="grid gap-4" onSubmit={submit} noValidate>
          <GeneralError errors={errors} />
          <div className="grid gap-4 sm:grid-cols-2">
            <FormField label="Name" errors={errors.name}>
              {(props) => (
                <Input
                  {...props}
                  value={name}
                  maxLength={120}
                  onChange={(event) => {
                    setName(event.target.value);
                    if (!keyEdited) setKey(slugify(event.target.value).slice(0, 48));
                  }}
                  autoFocus
                />
              )}
            </FormField>
            <FormField label="Key" errors={errors.key} hint="Agents call tools as key/tool_name.">
              {(props) => (
                <Input
                  {...props}
                  className="font-mono"
                  value={key}
                  maxLength={48}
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
              <Textarea
                {...props}
                rows={2}
                maxLength={1000}
                value={description}
                onChange={(event) => setDescription(event.target.value)}
              />
            )}
          </FormField>
          <div className="grid gap-4 sm:grid-cols-[2fr_1fr]">
            <FormField label="Transport" errors={errors.transport}>
              {(props) => (
                <Select
                  value={transport}
                  onValueChange={(value) => setTransport(value as Transport)}
                >
                  <SelectTrigger id={props.id}>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="streamable_http">Streamable HTTP (remote URL)</SelectItem>
                    <SelectItem value="stdio">stdio (operator-approved command)</SelectItem>
                  </SelectContent>
                </Select>
              )}
            </FormField>
            <FormField label="Timeout (seconds)" errors={errors.timeout_seconds}>
              {(props) => (
                <Input
                  {...props}
                  inputMode="numeric"
                  value={timeout}
                  onChange={(event) => setTimeoutValue(event.target.value)}
                />
              )}
            </FormField>
          </div>
          {transport === "streamable_http" ? (
            <>
              <FormField
                label="URL"
                errors={errors.url}
                hint="Checked against the outbound network rules before every connection."
              >
                {(props) => (
                  <Input
                    {...props}
                    type="url"
                    className="font-mono"
                    placeholder="https://mcp.example.com/mcp"
                    value={url}
                    onChange={(event) => setUrl(event.target.value)}
                  />
                )}
              </FormField>
              <fieldset className="grid gap-2">
                <legend className="mb-1 flex items-center gap-1.5 text-sm font-medium">
                  <KeyRoundIcon className="size-4 text-muted-foreground" /> Credential (optional)
                </legend>
                <CredentialFields
                  header={header}
                  value={secret}
                  onHeader={setHeader}
                  onValue={setSecret}
                  errors={errors}
                />
              </fieldset>
            </>
          ) : (
            <FormField
              label="Command"
              errors={errors.stdio_server}
              hint="Workspaces can only choose among commands an operator allowed."
            >
              {(props) =>
                stdio.isPending ? (
                  <p className="text-xs text-muted-foreground">Loading allowed commands…</p>
                ) : stdio.isError ? (
                  <p role="alert" className="text-xs text-destructive">
                    {describeError(stdio.error).title}
                  </p>
                ) : stdio.data.length === 0 ? (
                  <p className="text-xs text-muted-foreground">
                    No stdio servers are allowed on this installation.
                  </p>
                ) : (
                  <Select value={stdioServer} onValueChange={setStdioServer}>
                    <SelectTrigger id={props.id}>
                      <SelectValue placeholder="Select a command" />
                    </SelectTrigger>
                    <SelectContent>
                      {stdio.data.map((item) => (
                        <SelectItem key={item.key} value={item.key}>
                          {item.key} — {item.description || item.command}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                )
              }
            </FormField>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={mutation.isPending}>
              <PlugIcon /> {mutation.isPending ? "Adding and discovering…" : "Add server"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

type CredentialMode = "keep" | "replace" | "remove";

/** Edit a server; credentials can be replaced or removed but never read back. */
export function EditServerDialog({
  open,
  onOpenChange,
  server,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  server: McpServer;
}) {
  const queryClient = useQueryClient();
  const isHttp = server.transport === "streamable_http";
  const [name, setName] = useState(server.name);
  const [description, setDescription] = useState(server.description);
  const [url, setUrl] = useState(server.url ?? "");
  const [timeout, setTimeoutValue] = useState(String(server.timeout_seconds));
  const [enabled, setEnabled] = useState(server.enabled);
  const [mode, setMode] = useState<CredentialMode>("keep");
  const [header, setHeader] = useState(server.credential_header ?? "Authorization");
  const [secret, setSecret] = useState("");
  const [errors, setErrors] = useState<Record<string, string[]>>({});
  const [lastOpen, setLastOpen] = useState(open);
  if (open !== lastOpen) {
    setLastOpen(open);
    if (open) {
      setName(server.name);
      setDescription(server.description);
      setUrl(server.url ?? "");
      setTimeoutValue(String(server.timeout_seconds));
      setEnabled(server.enabled);
      setMode("keep");
      setHeader(server.credential_header ?? "Authorization");
      setSecret("");
      setErrors({});
    }
  }

  const mutation = useMutation({
    mutationFn: (changes: McpServerUpdate) => integrationsApi.updateServer(server.id, changes),
    onSuccess: async (updated) => {
      setSecret("");
      queryClient.setQueryData(integrationKeys.server(server.id), updated);
      await queryClient.invalidateQueries({
        queryKey: integrationKeys.servers(server.workspace_id),
      });
      toastSuccess("Server updated", updated.name);
      onOpenChange(false);
    },
    onError: (error) => setErrors(serverErrors(error)),
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    const next: Record<string, string[]> = {};
    const changes: McpServerUpdate = {};
    if (!name.trim()) next.name = ["Give the server a name."];
    else if (name.trim() !== server.name) changes.name = name.trim();
    if (description.trim() !== server.description) changes.description = description.trim();
    const timeoutProblem = timeoutError(timeout);
    if (timeoutProblem) next.timeout_seconds = [timeoutProblem];
    else if (Number(timeout) !== server.timeout_seconds) changes.timeout_seconds = Number(timeout);
    if (enabled !== server.enabled) changes.enabled = enabled;
    if (isHttp) {
      if (!URL_PATTERN.test(url.trim())) next.url = ["Enter an http:// or https:// URL."];
      else if (url.trim() !== server.url) changes.url = url.trim();
      if (mode === "replace") {
        if (!secret) next["credential.value"] = ["Enter the new credential."];
        if (!CREDENTIAL_HEADER_PATTERN.test(header.trim()))
          next["credential.header"] = ["Use letters, digits, and hyphens."];
        changes.credential = { header: header.trim(), value: secret };
      } else if (mode === "remove") {
        changes.credential = null;
      }
    }
    setErrors(next);
    if (Object.keys(next).length > 0) return;
    if (Object.keys(changes).length === 0) {
      onOpenChange(false);
      return;
    }
    mutation.mutate(changes);
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90svh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>Edit {server.name}</DialogTitle>
          <DialogDescription>
            The key <span className="font-mono">{server.key}</span> and the transport cannot change.
          </DialogDescription>
        </DialogHeader>
        <form className="grid gap-4" onSubmit={submit} noValidate>
          <GeneralError errors={errors} />
          <FormField label="Name" errors={errors.name}>
            {(props) => (
              <Input
                {...props}
                value={name}
                maxLength={120}
                onChange={(event) => setName(event.target.value)}
              />
            )}
          </FormField>
          <FormField label="Description" errors={errors.description}>
            {(props) => (
              <Textarea
                {...props}
                rows={2}
                maxLength={1000}
                value={description}
                onChange={(event) => setDescription(event.target.value)}
              />
            )}
          </FormField>
          {isHttp && (
            <FormField label="URL" errors={errors.url}>
              {(props) => (
                <Input
                  {...props}
                  type="url"
                  className="font-mono"
                  value={url}
                  onChange={(event) => setUrl(event.target.value)}
                />
              )}
            </FormField>
          )}
          <div className="grid gap-4 sm:grid-cols-2">
            <FormField label="Timeout (seconds)" errors={errors.timeout_seconds}>
              {(props) => (
                <Input
                  {...props}
                  inputMode="numeric"
                  value={timeout}
                  onChange={(event) => setTimeoutValue(event.target.value)}
                />
              )}
            </FormField>
            <div className="flex items-start gap-2 pt-7">
              <Checkbox
                id="server-enabled"
                checked={enabled}
                onCheckedChange={(value) => setEnabled(value === true)}
                className="mt-0.5"
              />
              <div className="grid gap-0.5">
                <Label htmlFor="server-enabled" className="font-normal">
                  Server enabled
                </Label>
                <p className="text-xs text-muted-foreground">
                  A disabled server's tools cannot be called.
                </p>
              </div>
            </div>
          </div>
          {isHttp && (
            <fieldset className="grid gap-2">
              <legend className="mb-1 text-sm font-medium">Credential</legend>
              <p className="text-xs text-muted-foreground" data-testid="credential-state">
                {server.has_credential
                  ? `A credential is stored in the ${server.credential_header ?? "Authorization"} header${
                      server.credential_hint ? ` (ends in ${server.credential_hint})` : ""
                    }.`
                  : "No credential is stored."}
              </p>
              <Select value={mode} onValueChange={(value) => setMode(value as CredentialMode)}>
                <SelectTrigger aria-label="Credential change">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="keep">
                    {server.has_credential ? "Keep the stored credential" : "No credential"}
                  </SelectItem>
                  <SelectItem value="replace">
                    {server.has_credential ? "Replace the credential" : "Set a credential"}
                  </SelectItem>
                  {server.has_credential && (
                    <SelectItem value="remove">Remove the credential</SelectItem>
                  )}
                </SelectContent>
              </Select>
              {mode === "replace" && (
                <CredentialFields
                  header={header}
                  value={secret}
                  onHeader={setHeader}
                  onValue={setSecret}
                  errors={errors}
                />
              )}
            </fieldset>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={mutation.isPending}>
              {mutation.isPending ? "Saving…" : "Save changes"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
