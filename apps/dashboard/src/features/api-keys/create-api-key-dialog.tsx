import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRoundIcon, TriangleAlertIcon } from "lucide-react";
import { type FormEvent, useState } from "react";

import { CopyButton } from "@/components/common/copy-button";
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
import { api, queryKeys } from "@/lib/api/endpoints";
import { isApiError } from "@/lib/api/errors";
import type { APIKeyCreated, Workspace } from "@/lib/api/types";
import { toastError } from "@/lib/toast";

const ORGANIZATION_WIDE = "organization";
const MAX_DAYS = 365;

export function CreateApiKeyDialog({
  open,
  onOpenChange,
  organizationId,
  heldPermissions,
  workspaces,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  organizationId: string;
  heldPermissions: string[];
  workspaces: Workspace[];
}) {
  const queryClient = useQueryClient();
  const permissions = useQuery({
    queryKey: queryKeys.permissions,
    queryFn: api.permissions,
    enabled: open,
  });
  const [name, setName] = useState("");
  const [restriction, setRestriction] = useState(ORGANIZATION_WIDE);
  const [scopes, setScopes] = useState<string[]>([]);
  const [days, setDays] = useState("90");
  const [errors, setErrors] = useState<Record<string, string[]>>({});
  const [created, setCreated] = useState<APIKeyCreated | null>(null);

  const held = new Set(heldPermissions);
  const workspaceRestricted = restriction !== ORGANIZATION_WIDE;
  const available = (permissions.data ?? []).filter(
    (permission) =>
      permission.grantable_to_api_keys &&
      permission.scope_level !== "platform" &&
      held.has(permission.code) &&
      (!workspaceRestricted || permission.scope_level === "workspace"),
  );
  const selected = scopes.filter((scope) =>
    available.some((permission) => permission.code === scope),
  );

  const mutation = useMutation({
    mutationFn: () =>
      api.createApiKey(organizationId, {
        name: name.trim(),
        scopes: selected,
        workspace_id: workspaceRestricted ? restriction : null,
        expires_in_days: Number(days),
      }),
    onSuccess: async (result) => {
      setCreated(result);
      await queryClient.invalidateQueries({ queryKey: queryKeys.apiKeys(organizationId) });
    },
    onError: (error) => {
      if (isApiError(error) && Object.keys(error.fieldErrors).length > 0)
        setErrors(error.fieldErrors);
      else toastError(error);
    },
  });

  function close(next: boolean) {
    if (!next) {
      // The secret is discarded from memory when the dialog closes; it can never be shown again.
      setCreated(null);
      setName("");
      setScopes([]);
      setErrors({});
    }
    onOpenChange(next);
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    const next: Record<string, string[]> = {};
    const dayCount = Number(days);
    if (!name.trim()) next.name = ["Give the key a descriptive name."];
    if (selected.length === 0) next.scopes = ["Select at least one scope."];
    if (!Number.isInteger(dayCount) || dayCount < 1 || dayCount > MAX_DAYS)
      next.expires_in_days = [`Choose between 1 and ${MAX_DAYS} days.`];
    setErrors(next);
    if (Object.keys(next).length === 0) mutation.mutate();
  }

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent className="max-w-xl">
        {created ? (
          <>
            <DialogHeader>
              <DialogTitle>API key created</DialogTitle>
              <DialogDescription>
                {created.api_key.name} · expires{" "}
                {created.api_key.expires_at
                  ? new Date(created.api_key.expires_at).toLocaleDateString()
                  : "never"}
              </DialogDescription>
            </DialogHeader>
            <Alert variant="warning">
              <TriangleAlertIcon />
              <p>
                Copy this key now. It is shown <strong>only once</strong> and NexusAI stores only a
                hash of it.
              </p>
            </Alert>
            <div className="flex items-center gap-2 rounded-lg border bg-muted/40 p-3">
              <code
                data-testid="api-key-token"
                className="min-w-0 flex-1 font-mono text-[12.5px] break-all"
              >
                {created.token}
              </code>
              <CopyButton value={created.token} />
            </div>
            <DialogFooter>
              <Button onClick={() => close(false)}>I have stored the key</Button>
            </DialogFooter>
          </>
        ) : (
          <>
            <DialogHeader>
              <DialogTitle>Create API key</DialogTitle>
              <DialogDescription>
                Personal keys act on your behalf with a subset of your permissions. They stop
                working if you lose those permissions.
              </DialogDescription>
            </DialogHeader>
            <form className="grid gap-4" onSubmit={submit} noValidate>
              <FormField label="Name" errors={errors.name}>
                {(props) => (
                  <Input
                    {...props}
                    placeholder="ci-pipeline"
                    value={name}
                    onChange={(event) => setName(event.target.value)}
                  />
                )}
              </FormField>
              <div className="grid gap-4 sm:grid-cols-2">
                <FormField label="Restriction" errors={errors.workspace_id}>
                  {(props) => (
                    <Select value={restriction} onValueChange={setRestriction}>
                      <SelectTrigger id={props.id}>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value={ORGANIZATION_WIDE}>Organization-wide</SelectItem>
                        {workspaces.map((workspace) => (
                          <SelectItem key={workspace.id} value={workspace.id}>
                            Workspace: {workspace.name}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  )}
                </FormField>
                <FormField
                  label="Expires in (days)"
                  errors={errors.expires_in_days}
                  hint={`Maximum ${MAX_DAYS} days.`}
                >
                  {(props) => (
                    <Input
                      {...props}
                      type="number"
                      min={1}
                      max={MAX_DAYS}
                      value={days}
                      onChange={(event) => setDays(event.target.value)}
                    />
                  )}
                </FormField>
              </div>
              <fieldset className="grid gap-2">
                <legend className="mb-1 text-sm font-medium">Scopes</legend>
                {permissions.isPending ? (
                  <p className="text-xs text-muted-foreground">Loading permissions…</p>
                ) : available.length === 0 ? (
                  <p className="text-xs text-muted-foreground">
                    You hold no permissions that can be granted to{" "}
                    {workspaceRestricted ? "a workspace-restricted" : "an"} API key.
                  </p>
                ) : (
                  <div className="grid max-h-56 gap-1 overflow-y-auto rounded-lg border p-2">
                    {available.map((permission) => {
                      const id = `scope-${permission.code}`;
                      return (
                        <div
                          key={permission.code}
                          className="flex items-start gap-2.5 rounded-md px-1.5 py-1 hover:bg-accent"
                        >
                          <Checkbox
                            id={id}
                            checked={selected.includes(permission.code)}
                            onCheckedChange={(checked) =>
                              setScopes((current) =>
                                checked === true
                                  ? [...current, permission.code]
                                  : current.filter((code) => code !== permission.code),
                              )
                            }
                            className="mt-0.5"
                          />
                          <Label htmlFor={id} className="grid gap-0.5 font-normal">
                            <code className="font-mono text-[12px]">{permission.code}</code>
                            <span className="text-xs text-muted-foreground">
                              {permission.description}
                            </span>
                          </Label>
                        </div>
                      );
                    })}
                  </div>
                )}
                {errors.scopes && (
                  <p className="text-xs text-destructive">{errors.scopes.join(" ")}</p>
                )}
              </fieldset>
              <DialogFooter>
                <Button type="button" variant="outline" onClick={() => close(false)}>
                  Cancel
                </Button>
                <Button type="submit" disabled={mutation.isPending}>
                  <KeyRoundIcon /> {mutation.isPending ? "Creating…" : "Create key"}
                </Button>
              </DialogFooter>
            </form>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
