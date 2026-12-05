import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRoundIcon, PlusIcon } from "lucide-react";
import { useState } from "react";

import { KeyStatusBadge } from "@/components/common/badges";
import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { Mono } from "@/components/common/mono";
import { PageHeader } from "@/components/common/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { CreateApiKeyDialog } from "@/features/api-keys/create-api-key-dialog";
import { useOrg } from "@/features/organizations/org-context";
import { api, queryKeys } from "@/lib/api/endpoints";
import type { APIKey } from "@/lib/api/types";
import { useAuthStore } from "@/lib/auth/store";
import { toastError, toastSuccess } from "@/lib/toast";
import { formatDate, formatRelative } from "@/lib/utils";

export function ApiKeysPage() {
  const queryClient = useQueryClient();
  const { organization, workspaces, can } = useOrg();
  const currentUser = useAuthStore((state) => state.user);
  const [creating, setCreating] = useState(false);
  const [revoking, setRevoking] = useState<APIKey | null>(null);
  const seesAll = can("api_key:read");

  const keys = useQuery({
    queryKey: queryKeys.apiKeys(organization.id),
    queryFn: () => api.apiKeys(organization.id, { limit: 200 }),
  });
  const revoke = useMutation({
    mutationFn: (key: APIKey) => api.revokeApiKey(organization.id, key.id),
    onSuccess: async (_, key) => {
      await queryClient.invalidateQueries({ queryKey: queryKeys.apiKeys(organization.id) });
      toastSuccess("API key revoked", `${key.name} (nxs_${key.prefix})`);
    },
    onError: (error) => toastError(error),
  });
  const workspaceName = (id: string | null) =>
    id ? (workspaces.find((workspace) => workspace.id === id)?.name ?? "Workspace") : null;

  return (
    <>
      <PageHeader
        title="API keys"
        description={
          seesAll
            ? "All API keys in this organization. Secrets are never shown after creation."
            : "Your personal API keys for this organization. Secrets are never shown after creation."
        }
        actions={
          can("api_key:create") && (
            <Button onClick={() => setCreating(true)}>
              <PlusIcon /> Create API key
            </Button>
          )
        }
      />
      <Card className="overflow-hidden">
        {keys.isPending ? (
          <TableSkeleton rows={4} columns={5} />
        ) : keys.isError ? (
          <ErrorState error={keys.error} onRetry={() => void keys.refetch()} className="m-4" />
        ) : keys.data.results.length === 0 ? (
          <EmptyState
            icon={KeyRoundIcon}
            title="No API keys yet"
            description="Create a key to call the NexusAI API from scripts, CI pipelines, or SDKs."
            className="m-4 border-0"
          />
        ) : (
          <Table>
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead>Name</TableHead>
                <TableHead>Key</TableHead>
                <TableHead>Scopes</TableHead>
                {seesAll && <TableHead>Owner</TableHead>}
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
                const canRevoke =
                  key.status === "active" &&
                  (key.owner.id === currentUser?.id || can("api_key:manage"));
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
                        {key.scopes.slice(0, 3).map((scope) => (
                          <Badge key={scope} variant="outline" className="font-mono text-[11px]">
                            {scope}
                          </Badge>
                        ))}
                        {key.scopes.length > 3 && (
                          <Badge variant="secondary">+{key.scopes.length - 3}</Badge>
                        )}
                      </div>
                    </TableCell>
                    {seesAll && (
                      <TableCell className="text-muted-foreground">{key.owner.email}</TableCell>
                    )}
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
                      {canRevoke && (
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
      </Card>
      <CreateApiKeyDialog
        open={creating}
        onOpenChange={setCreating}
        organizationId={organization.id}
        heldPermissions={organization.my_permissions}
        workspaces={workspaces}
      />
      <ConfirmDialog
        open={revoking !== null}
        onOpenChange={(open) => !open && setRevoking(null)}
        title="Revoke API key?"
        description={`Requests using ${revoking ? `nxs_${revoking.prefix}` : "this key"} will be rejected immediately. This cannot be undone.`}
        confirmLabel="Revoke key"
        destructive
        onConfirm={() => (revoking ? revoke.mutateAsync(revoking) : Promise.resolve())}
      />
    </>
  );
}
