import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { MailIcon } from "lucide-react";
import { useState } from "react";

import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import type { BadgeVariant } from "@/features/agents/labels";
import {
  type Invitation,
  type InvitationStatus,
  invitationKeys,
  invitationsApi,
} from "@/lib/api/invitations";
import type { Role, Workspace } from "@/lib/api/types";
import { toastError, toastSuccess } from "@/lib/toast";
import { formatDateTime, formatRelative } from "@/lib/utils";

const STATUS_LABELS: Record<InvitationStatus, string> = {
  valid: "Pending",
  accepted: "Accepted",
  revoked: "Revoked",
  expired: "Expired",
};

const STATUS_VARIANTS: Record<InvitationStatus, BadgeVariant> = {
  valid: "warning",
  accepted: "success",
  revoked: "secondary",
  expired: "secondary",
};

const ALL = "all";

/** Invitations of the organization (link tokens are never listed), with revocation. */
export function InvitationsPanel({
  organizationId,
  roles,
  workspaces,
}: {
  organizationId: string;
  roles: Role[];
  workspaces: Workspace[];
}) {
  const queryClient = useQueryClient();
  const [status, setStatus] = useState<InvitationStatus | typeof ALL>(ALL);
  const [revoking, setRevoking] = useState<Invitation | null>(null);
  const invitations = useQuery({
    queryKey: invitationKeys.list(organizationId, status),
    queryFn: () => invitationsApi.list(organizationId, status === ALL ? undefined : status),
  });
  const revoke = useMutation({
    mutationFn: (invitation: Invitation) => invitationsApi.revoke(organizationId, invitation.id),
    onSuccess: async (invitation) => {
      await queryClient.invalidateQueries({ queryKey: invitationKeys.root(organizationId) });
      toastSuccess("Invitation revoked", invitation.email);
    },
    onError: (error) => toastError(error),
  });
  const roleName = (key: string) => roles.find((role) => role.key === key)?.name ?? key;
  const scopeName = (workspaceId: string | null) =>
    workspaceId
      ? (workspaces.find((workspace) => workspace.id === workspaceId)?.name ?? "workspace")
      : "organization";

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2">
        <Select
          value={status}
          onValueChange={(value) => setStatus(value as InvitationStatus | typeof ALL)}
        >
          <SelectTrigger aria-label="Invitation status" className="w-44">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>All invitations</SelectItem>
            {(Object.keys(STATUS_LABELS) as InvitationStatus[]).map((value) => (
              <SelectItem key={value} value={value}>
                {STATUS_LABELS[value]}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <Card className="overflow-hidden">
        {invitations.isPending ? (
          <TableSkeleton rows={4} columns={5} />
        ) : invitations.isError ? (
          <ErrorState
            error={invitations.error}
            onRetry={() => void invitations.refetch()}
            className="m-4"
          />
        ) : invitations.data.results.length === 0 ? (
          <EmptyState
            icon={MailIcon}
            title="No invitations"
            description="Invite people who do not have access yet; they join with the roles you choose."
            className="m-4 border-0"
          />
        ) : (
          <Table aria-label="Invitations">
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead>Email</TableHead>
                <TableHead>Roles</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Invited</TableHead>
                <TableHead>Expires</TableHead>
                <TableHead className="w-24">
                  <span className="sr-only">Actions</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {invitations.data.results.map((invitation) => (
                <TableRow key={invitation.id}>
                  <TableCell>
                    <p className="font-medium">{invitation.email}</p>
                    {invitation.accepted_by && (
                      <p className="text-xs text-muted-foreground">
                        Accepted by {invitation.accepted_by.display_name}
                      </p>
                    )}
                  </TableCell>
                  <TableCell>
                    <div className="flex max-w-sm flex-wrap gap-1">
                      {invitation.role_assignments.map((grant) => (
                        <Badge key={`${grant.role}@${grant.workspace_id ?? ""}`} variant="outline">
                          {roleName(grant.role)}
                          <span className="font-normal text-muted-foreground">
                            · {scopeName(grant.workspace_id)}
                          </span>
                        </Badge>
                      ))}
                    </div>
                  </TableCell>
                  <TableCell>
                    <Badge variant={STATUS_VARIANTS[invitation.status]}>
                      {STATUS_LABELS[invitation.status]}
                    </Badge>
                  </TableCell>
                  <TableCell
                    className="whitespace-nowrap text-muted-foreground"
                    title={formatDateTime(invitation.created_at)}
                  >
                    {formatRelative(invitation.created_at)}
                    {invitation.created_by && (
                      <p className="text-xs">by {invitation.created_by.display_name}</p>
                    )}
                  </TableCell>
                  <TableCell
                    className="whitespace-nowrap text-muted-foreground"
                    title={formatDateTime(invitation.expires_at)}
                  >
                    {invitation.status === "valid" ? formatRelative(invitation.expires_at) : "—"}
                  </TableCell>
                  <TableCell className="text-right">
                    {invitation.status === "valid" && (
                      <Button
                        variant="ghost"
                        size="sm"
                        className="text-destructive"
                        aria-label={`Revoke invitation for ${invitation.email}`}
                        onClick={() => setRevoking(invitation)}
                      >
                        Revoke
                      </Button>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </Card>
      <ConfirmDialog
        open={revoking !== null}
        onOpenChange={(open) => !open && setRevoking(null)}
        title="Revoke invitation?"
        description={`The link for ${revoking?.email ?? ""} stops working immediately.`}
        confirmLabel="Revoke invitation"
        destructive
        onConfirm={() => (revoking ? revoke.mutateAsync(revoking) : Promise.resolve())}
      />
    </div>
  );
}
