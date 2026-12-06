import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeftIcon,
  BanIcon,
  CircleCheckIcon,
  KeyRoundIcon,
  PencilIcon,
  PlusIcon,
  ShieldAlertIcon,
  ShieldPlusIcon,
  XIcon,
} from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router";

import { KeyStatusBadge } from "@/components/common/badges";
import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { Mono } from "@/components/common/mono";
import { PageHeader } from "@/components/common/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useOrg } from "@/features/organizations/org-context";
import {
  CreateServiceAccountKeyDialog,
  GrantServiceAccountRoleDialog,
  ServiceAccountFormDialog,
} from "@/features/service-accounts/service-account-dialogs";
import { ServiceAccountStatusBadge } from "@/features/service-accounts/status-badge";
import { api, queryKeys } from "@/lib/api/endpoints";
import {
  type ServiceAccount,
  type ServiceAccountAPIKey,
  type ServiceAccountRoleAssignment,
  serviceAccountKeys,
  serviceAccountsApi,
} from "@/lib/api/service-accounts";
import { toastError, toastSuccess } from "@/lib/toast";
import { formatDate, formatDateTime, formatRelative } from "@/lib/utils";

function KeysCard({
  account,
  canManage,
  onCreate,
}: {
  account: ServiceAccount;
  canManage: boolean;
  onCreate: () => void;
}) {
  const { organization, workspaces } = useOrg();
  const queryClient = useQueryClient();
  const [revoking, setRevoking] = useState<ServiceAccountAPIKey | null>(null);
  const keys = useQuery({
    queryKey: serviceAccountKeys.keys(organization.id, account.id),
    queryFn: () => serviceAccountsApi.keys(organization.id, account.id),
  });
  const revoke = useMutation({
    mutationFn: (key: ServiceAccountAPIKey) =>
      serviceAccountsApi.revokeKey(organization.id, account.id, key.id),
    onSuccess: async (_, key) => {
      await queryClient.invalidateQueries({
        queryKey: serviceAccountKeys.keys(organization.id, account.id),
      });
      toastSuccess("API key revoked", `${key.name} (nxs_${key.prefix})`);
    },
    onError: (error) => toastError(error),
  });
  const workspaceName = (id: string | null) =>
    id ? (workspaces.find((workspace) => workspace.id === id)?.name ?? "Workspace") : null;
  const active = account.status === "active";

  return (
    <Card className="overflow-hidden">
      <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2">
        <div className="space-y-1">
          <CardTitle>API keys</CardTitle>
          <CardDescription>
            Keys authenticate as the service account. Secrets are shown only once.
          </CardDescription>
        </div>
        {canManage && (
          <Button size="sm" onClick={onCreate} disabled={!active}>
            <PlusIcon /> Create API key
          </Button>
        )}
      </CardHeader>
      <CardContent className="p-0">
        {keys.isPending ? (
          <TableSkeleton rows={3} columns={5} />
        ) : keys.isError ? (
          <ErrorState error={keys.error} onRetry={() => void keys.refetch()} className="m-4" />
        ) : keys.data.results.length === 0 ? (
          <EmptyState
            icon={KeyRoundIcon}
            title="No API keys"
            description={
              active
                ? "Create a key for the automation that uses this account."
                : "Enable the account before creating keys."
            }
            className="m-4 border-0"
          />
        ) : (
          <Table aria-label="Service account API keys">
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead>Name</TableHead>
                <TableHead>Key</TableHead>
                <TableHead>Scopes</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Expires</TableHead>
                <TableHead>Last used</TableHead>
                <TableHead className="w-24">
                  <span className="sr-only">Actions</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {keys.data.results.map((key) => {
                const restricted = workspaceName(key.workspace_id);
                return (
                  <TableRow key={key.id}>
                    <TableCell>
                      <p className="font-medium">{key.name}</p>
                      <p className="text-xs text-muted-foreground">
                        {restricted ? `Restricted to ${restricted}` : "Organization-wide"}
                      </p>
                    </TableCell>
                    <TableCell>
                      <Mono>nxs_{key.prefix}_…</Mono>
                    </TableCell>
                    <TableCell>
                      <div className="flex max-w-xs flex-wrap gap-1">
                        {key.scopes.map((scope) => (
                          <Badge key={scope} variant="outline" className="font-mono text-[11px]">
                            {scope}
                          </Badge>
                        ))}
                      </div>
                    </TableCell>
                    <TableCell>
                      <KeyStatusBadge value={key.status} />
                    </TableCell>
                    <TableCell className="whitespace-nowrap text-muted-foreground">
                      {formatDate(key.expires_at)}
                    </TableCell>
                    <TableCell className="whitespace-nowrap text-muted-foreground">
                      {formatRelative(key.last_used_at)}
                    </TableCell>
                    <TableCell className="text-right">
                      {canManage && key.status === "active" && (
                        <Button
                          variant="ghost"
                          size="sm"
                          className="text-destructive"
                          onClick={() => setRevoking(key)}
                        >
                          Revoke
                        </Button>
                      )}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        )}
      </CardContent>
      <ConfirmDialog
        open={revoking !== null}
        onOpenChange={(open) => !open && setRevoking(null)}
        title="Revoke API key?"
        description={`Requests using ${revoking ? `nxs_${revoking.prefix}` : "this key"} are rejected immediately. This cannot be undone.`}
        confirmLabel="Revoke key"
        destructive
        onConfirm={() => (revoking ? revoke.mutateAsync(revoking) : Promise.resolve())}
      />
    </Card>
  );
}

export function ServiceAccountDetailPage() {
  const { serviceAccountId = "" } = useParams();
  const { organization, workspaces, orgPath, can } = useOrg();
  const queryClient = useQueryClient();
  const canRead = can("service_account:read");
  const canManage = can("service_account:manage");
  const [editing, setEditing] = useState(false);
  const [granting, setGranting] = useState(false);
  const [creatingKey, setCreatingKey] = useState(false);
  const [disabling, setDisabling] = useState(false);
  const [removingRole, setRemovingRole] = useState<ServiceAccountRoleAssignment | null>(null);
  const detailKey = serviceAccountKeys.detail(organization.id, serviceAccountId);
  const account = useQuery({
    queryKey: detailKey,
    queryFn: () => serviceAccountsApi.get(organization.id, serviceAccountId),
    enabled: canRead,
  });
  const roles = useQuery({ queryKey: queryKeys.roles, queryFn: api.roles, enabled: canManage });
  const invalidate = async () => {
    await queryClient.invalidateQueries({ queryKey: detailKey });
    await queryClient.invalidateQueries({ queryKey: serviceAccountKeys.list(organization.id) });
  };
  const toggle = useMutation({
    mutationFn: (enable: boolean) =>
      enable
        ? serviceAccountsApi.enable(organization.id, serviceAccountId)
        : serviceAccountsApi.disable(organization.id, serviceAccountId),
    onSuccess: async (updated) => {
      queryClient.setQueryData(detailKey, updated);
      await invalidate();
      toastSuccess(
        updated.status === "active" ? "Service account enabled" : "Service account disabled",
        updated.status === "active" ? updated.name : "Its API keys stopped working immediately.",
      );
    },
    onError: (error) => toastError(error),
  });
  const removeRole = useMutation({
    mutationFn: (assignment: ServiceAccountRoleAssignment) =>
      serviceAccountsApi.removeRole(organization.id, serviceAccountId, assignment.id),
    onSuccess: async (_, assignment) => {
      await invalidate();
      toastSuccess("Role removed", assignment.role_name);
    },
    onError: (error) => toastError(error),
  });
  const back = orgPath("settings/service-accounts");

  if (!canRead)
    return (
      <EmptyState
        icon={ShieldAlertIcon}
        title="You can't view service accounts"
        description="Viewing service accounts requires service_account:read in this organization."
      />
    );
  if (account.isPending)
    return (
      <div className="space-y-4" role="status" aria-label="Loading">
        <Skeleton className="h-16" />
        <Skeleton className="h-48" />
      </div>
    );
  if (account.isError)
    return (
      <div className="space-y-4">
        <Button variant="ghost" size="sm" asChild>
          <Link to={back}>
            <ArrowLeftIcon /> Service accounts
          </Link>
        </Button>
        <ErrorState error={account.error} onRetry={() => void account.refetch()} />
      </div>
    );
  const data = account.data;
  const active = data.status === "active";

  return (
    <>
      <PageHeader
        eyebrow={
          <Link to={back} className="inline-flex items-center gap-1 hover:text-foreground">
            <ArrowLeftIcon className="size-3" /> Service accounts
          </Link>
        }
        title={data.name}
        description={data.description || undefined}
        actions={
          canManage && (
            <>
              <Button variant="outline" onClick={() => setEditing(true)}>
                <PencilIcon /> Edit
              </Button>
              {active ? (
                <Button variant="outline" onClick={() => setDisabling(true)}>
                  <BanIcon /> Disable
                </Button>
              ) : (
                <Button onClick={() => toggle.mutate(true)} disabled={toggle.isPending}>
                  <CircleCheckIcon /> Enable
                </Button>
              )}
            </>
          )
        }
      />
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <ServiceAccountStatusBadge status={data.status} />
        <span className="text-muted-foreground" title={formatDateTime(data.created_at)}>
          Created {formatRelative(data.created_at)}
          {data.created_by ? ` by ${data.created_by.display_name}` : ""}
        </span>
        {data.disabled_at && (
          <span className="text-muted-foreground">Disabled {formatRelative(data.disabled_at)}</span>
        )}
      </div>
      <Card>
        <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2">
          <div className="space-y-1">
            <CardTitle>Roles</CardTitle>
            <CardDescription>
              What the account can do, organization-wide or in specific workspaces.
            </CardDescription>
          </div>
          {canManage && (
            <Button
              size="sm"
              variant="outline"
              onClick={() => setGranting(true)}
              disabled={!roles.data}
            >
              <ShieldPlusIcon /> Grant role
            </Button>
          )}
        </CardHeader>
        <CardContent>
          {data.role_assignments.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              No roles yet: the account has only baseline access and its keys cannot get scopes.
            </p>
          ) : (
            <ul aria-label="Role assignments" className="flex flex-wrap gap-1.5">
              {data.role_assignments.map((assignment) => (
                <li key={assignment.id}>
                  <Badge variant="outline">
                    {assignment.role_name}
                    <span className="font-normal text-muted-foreground">
                      · {assignment.workspace?.name ?? "organization"}
                    </span>
                    {canManage && (
                      <button
                        type="button"
                        aria-label={`Remove ${assignment.role_name} from ${data.name}`}
                        className="ml-0.5 rounded-sm opacity-60 hover:opacity-100 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                        onClick={() => setRemovingRole(assignment)}
                      >
                        <XIcon />
                      </button>
                    )}
                  </Badge>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
      <KeysCard account={data} canManage={canManage} onCreate={() => setCreatingKey(true)} />

      {canManage && (
        <>
          <ServiceAccountFormDialog
            open={editing}
            onOpenChange={setEditing}
            organizationId={organization.id}
            account={data}
          />
          {granting && roles.data && (
            <GrantServiceAccountRoleDialog
              onOpenChange={setGranting}
              organizationId={organization.id}
              account={data}
              roles={roles.data}
              workspaces={workspaces}
            />
          )}
          <CreateServiceAccountKeyDialog
            open={creatingKey}
            onOpenChange={setCreatingKey}
            organizationId={organization.id}
            account={data}
            heldPermissions={organization.my_permissions}
            workspaces={workspaces}
          />
        </>
      )}
      <ConfirmDialog
        open={disabling}
        onOpenChange={setDisabling}
        title={`Disable ${data.name}?`}
        description="Its API keys stop authenticating immediately. You can enable it again later."
        confirmLabel="Disable"
        destructive
        onConfirm={() => toggle.mutateAsync(false)}
      />
      <ConfirmDialog
        open={removingRole !== null}
        onOpenChange={(open) => !open && setRemovingRole(null)}
        title="Remove role?"
        description={
          removingRole
            ? `${data.name} loses ${removingRole.role_name} (${removingRole.workspace?.name ?? "organization-wide"}).`
            : ""
        }
        confirmLabel="Remove role"
        destructive
        onConfirm={() => (removingRole ? removeRole.mutateAsync(removingRole) : Promise.resolve())}
      />
    </>
  );
}
