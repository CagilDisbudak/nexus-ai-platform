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
import { Textarea } from "@/components/ui/textarea";
import {
  type GrantDraft,
  ORGANIZATION_SCOPE,
  toGrantPayload,
  validateGrants,
} from "@/features/members/grants";
import { RoleGrantFields } from "@/features/members/role-grant-fields";
import { useWorkspaceDetail } from "@/features/organizations/queries";
import { accountPermissions, grantableScopes } from "@/features/service-accounts/permissions";
import { api, queryKeys } from "@/lib/api/endpoints";
import { isApiError } from "@/lib/api/errors";
import {
  type ServiceAccount,
  type ServiceAccountAPIKeyCreated,
  serviceAccountKeys,
  serviceAccountsApi,
} from "@/lib/api/service-accounts";
import type { Role, Workspace } from "@/lib/api/types";
import { toastError, toastSuccess } from "@/lib/toast";

const ORGANIZATION_WIDE = "organization";
const MAX_DAYS = 365;

/** Create a service account, or rename it and change its description. */
export function ServiceAccountFormDialog({
  open,
  onOpenChange,
  organizationId,
  account,
  onSaved,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  organizationId: string;
  /** Present when editing. */
  account?: ServiceAccount;
  onSaved?: (account: ServiceAccount) => void;
}) {
  const queryClient = useQueryClient();
  const [name, setName] = useState(account?.name ?? "");
  const [description, setDescription] = useState(account?.description ?? "");
  const [errors, setErrors] = useState<Record<string, string[]>>({});
  const [lastOpen, setLastOpen] = useState(open);
  if (open !== lastOpen) {
    setLastOpen(open);
    if (open) {
      setName(account?.name ?? "");
      setDescription(account?.description ?? "");
      setErrors({});
    }
  }
  const mutation = useMutation({
    mutationFn: () => {
      const body = { name: name.trim(), description: description.trim() };
      return account
        ? serviceAccountsApi.update(organizationId, account.id, body)
        : serviceAccountsApi.create(organizationId, body);
    },
    onSuccess: async (saved) => {
      queryClient.setQueryData(serviceAccountKeys.detail(organizationId, saved.id), saved);
      await queryClient.invalidateQueries({ queryKey: serviceAccountKeys.list(organizationId) });
      toastSuccess(account ? "Service account updated" : "Service account created", saved.name);
      onOpenChange(false);
      onSaved?.(saved);
    },
    onError: (error) => {
      if (isApiError(error) && Object.keys(error.fieldErrors).length > 0)
        setErrors(error.fieldErrors);
      else toastError(error);
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!name.trim()) {
      setErrors({ name: ["Give the service account a name."] });
      return;
    }
    setErrors({});
    mutation.mutate();
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{account ? `Edit ${account.name}` : "Create service account"}</DialogTitle>
          <DialogDescription>
            A non-human identity for automation. It has no permissions until you assign roles, and
            it can never decide approvals.
          </DialogDescription>
        </DialogHeader>
        <form className="grid gap-4" onSubmit={submit} noValidate>
          <FormField label="Name" errors={errors.name}>
            {(props) => (
              <Input
                {...props}
                maxLength={120}
                placeholder="ci-deployer"
                value={name}
                onChange={(event) => setName(event.target.value)}
                autoFocus
              />
            )}
          </FormField>
          <FormField label="Description (optional)" errors={errors.description}>
            {(props) => (
              <Textarea
                {...props}
                rows={3}
                maxLength={2000}
                value={description}
                onChange={(event) => setDescription(event.target.value)}
              />
            )}
          </FormField>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={mutation.isPending}>
              {mutation.isPending ? "Saving…" : account ? "Save changes" : "Create"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

/** Grant one role to a service account, organization-wide or in one workspace. */
export function GrantServiceAccountRoleDialog({
  onOpenChange,
  organizationId,
  account,
  roles,
  workspaces,
}: {
  onOpenChange: (open: boolean) => void;
  organizationId: string;
  account: ServiceAccount;
  roles: Role[];
  workspaces: Workspace[];
}) {
  const queryClient = useQueryClient();
  const [grants, setGrants] = useState<GrantDraft[]>([
    { key: 1, role: "", scope: ORGANIZATION_SCOPE },
  ]);
  const [error, setError] = useState<string | null>(null);
  const mutation = useMutation({
    mutationFn: (grant: GrantDraft) =>
      serviceAccountsApi.addRole(organizationId, account.id, toGrantPayload(grant)),
    onSuccess: async (assignment) => {
      await queryClient.invalidateQueries({
        queryKey: serviceAccountKeys.detail(organizationId, account.id),
      });
      await queryClient.invalidateQueries({ queryKey: serviceAccountKeys.list(organizationId) });
      toastSuccess("Role granted", `${assignment.role_name} for ${account.name}`);
      onOpenChange(false);
    },
    onError: (failure) => toastError(failure),
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    const validation = validateGrants(grants);
    setError(validation);
    const grant = grants[0];
    if (!validation && grant) mutation.mutate(grant);
  }

  return (
    <Dialog open onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Grant a role</DialogTitle>
          <DialogDescription>
            Add a role for {account.name}. You can only grant roles whose permissions you hold.
          </DialogDescription>
        </DialogHeader>
        <form className="grid gap-4" onSubmit={submit} noValidate>
          <RoleGrantFields
            grants={grants}
            onChange={setGrants}
            roles={roles}
            workspaces={workspaces}
            allowMultiple={false}
          />
          {error && <p className="text-xs text-destructive">{error}</p>}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={mutation.isPending}>
              {mutation.isPending ? "Granting…" : "Grant role"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

/**
 * Create an API key that authenticates as the service account. Scopes must be held by the account and
 * by you; the secret is shown once and discarded from memory when the dialog closes.
 */
export function CreateServiceAccountKeyDialog({
  open,
  onOpenChange,
  organizationId,
  account,
  heldPermissions,
  workspaces,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  organizationId: string;
  account: ServiceAccount;
  /** Your organization-wide permissions. */
  heldPermissions: string[];
  workspaces: Workspace[];
}) {
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [restriction, setRestriction] = useState(ORGANIZATION_WIDE);
  const [scopes, setScopes] = useState<string[]>([]);
  const [days, setDays] = useState("90");
  const [errors, setErrors] = useState<Record<string, string[]>>({});
  const [created, setCreated] = useState<ServiceAccountAPIKeyCreated | null>(null);
  const workspaceRestricted = restriction !== ORGANIZATION_WIDE;
  const permissions = useQuery({
    queryKey: queryKeys.permissions,
    queryFn: api.permissions,
    enabled: open,
  });
  const roles = useQuery({ queryKey: queryKeys.roles, queryFn: api.roles, enabled: open });
  const workspaceDetail = useWorkspaceDetail(workspaceRestricted ? restriction : undefined);

  const catalog = permissions.data ?? [];
  const accountHeld = accountPermissions(
    account.role_assignments,
    roles.data ?? [],
    catalog,
    workspaceRestricted ? restriction : null,
  );
  const creator = new Set(
    workspaceRestricted ? (workspaceDetail.data?.my_permissions ?? []) : heldPermissions,
  );
  const available = grantableScopes(catalog, accountHeld, creator, workspaceRestricted);
  const selected = scopes.filter((scope) => available.some((item) => item.code === scope));
  const loading =
    permissions.isPending || roles.isPending || (workspaceRestricted && workspaceDetail.isPending);

  const mutation = useMutation({
    mutationFn: () =>
      serviceAccountsApi.createKey(organizationId, account.id, {
        name: name.trim(),
        scopes: selected,
        workspace_id: workspaceRestricted ? restriction : null,
        expires_in_days: Number(days),
      }),
    onSuccess: async (result) => {
      setCreated(result);
      await queryClient.invalidateQueries({
        queryKey: serviceAccountKeys.keys(organizationId, account.id),
      });
    },
    onError: (error) => {
      if (isApiError(error) && Object.keys(error.fieldErrors).length > 0)
        setErrors(error.fieldErrors);
      else toastError(error);
    },
  });

  function close(next: boolean) {
    if (!next) {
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
                {created.api_key.name} authenticates as {account.name} · expires{" "}
                {created.api_key.expires_at
                  ? new Date(created.api_key.expires_at).toLocaleDateString("en")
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
              <DialogTitle>Create API key for {account.name}</DialogTitle>
              <DialogDescription>
                The key acts as the service account with the scopes you choose: only permissions the
                account holds and you hold too.
              </DialogDescription>
            </DialogHeader>
            <form className="grid gap-4" onSubmit={submit} noValidate>
              <FormField label="Name" errors={errors.name}>
                {(props) => (
                  <Input
                    {...props}
                    maxLength={120}
                    placeholder="deploy-pipeline"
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
                {loading ? (
                  <p className="text-xs text-muted-foreground">Loading permissions…</p>
                ) : available.length === 0 ? (
                  <p className="text-xs text-muted-foreground">
                    {account.name} holds no permissions you can grant to{" "}
                    {workspaceRestricted ? "a key restricted to this workspace" : "an API key"}.
                    Assign it a role first.
                  </p>
                ) : (
                  <div className="grid max-h-56 gap-1 overflow-y-auto rounded-lg border p-2">
                    {available.map((permission) => {
                      const id = `sa-scope-${permission.code}`;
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
