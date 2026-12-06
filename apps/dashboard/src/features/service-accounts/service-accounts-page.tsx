import { useQuery } from "@tanstack/react-query";
import { BotIcon, PlusIcon, ShieldAlertIcon } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";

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
import { useOrg } from "@/features/organizations/org-context";
import { ServiceAccountFormDialog } from "@/features/service-accounts/service-account-dialogs";
import { ServiceAccountStatusBadge } from "@/features/service-accounts/status-badge";
import { serviceAccountKeys, serviceAccountsApi } from "@/lib/api/service-accounts";
import { formatDateTime, formatRelative } from "@/lib/utils";

export function ServiceAccountsPage() {
  const { organization, orgPath, can } = useOrg();
  const navigate = useNavigate();
  const [creating, setCreating] = useState(false);
  const canRead = can("service_account:read");
  const canManage = can("service_account:manage");
  const accounts = useQuery({
    queryKey: serviceAccountKeys.list(organization.id),
    queryFn: () => serviceAccountsApi.list(organization.id),
    enabled: canRead,
  });

  if (!canRead)
    return (
      <>
        <PageHeader title="Service accounts" />
        <EmptyState
          icon={ShieldAlertIcon}
          title="You can't view service accounts"
          description="Viewing service accounts requires service_account:read in this organization."
        />
      </>
    );

  const createButton = canManage ? (
    <Button onClick={() => setCreating(true)}>
      <PlusIcon /> Create service account
    </Button>
  ) : undefined;

  return (
    <>
      <PageHeader
        title="Service accounts"
        description="Non-human identities for automation: they hold roles and API keys, but never decide approvals."
        actions={createButton}
      />
      <Card className="overflow-hidden">
        {accounts.isPending ? (
          <TableSkeleton rows={4} columns={4} />
        ) : accounts.isError ? (
          <ErrorState
            error={accounts.error}
            onRetry={() => void accounts.refetch()}
            className="m-4"
          />
        ) : accounts.data.results.length === 0 ? (
          <EmptyState
            icon={BotIcon}
            title="No service accounts yet"
            description="Create one for CI pipelines or integrations that should not act as a person."
            action={createButton}
            className="m-4 border-0"
          />
        ) : (
          <Table aria-label="Service accounts">
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead>Name</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Roles</TableHead>
                <TableHead>Created</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {accounts.data.results.map((account) => (
                <TableRow key={account.id}>
                  <TableCell className="max-w-80">
                    <Link
                      to={orgPath(`settings/service-accounts/${account.id}`)}
                      className="font-medium hover:underline focus-visible:underline"
                    >
                      {account.name}
                    </Link>
                    {account.description && (
                      <p className="line-clamp-2 text-xs text-muted-foreground">
                        {account.description}
                      </p>
                    )}
                  </TableCell>
                  <TableCell>
                    <ServiceAccountStatusBadge status={account.status} />
                  </TableCell>
                  <TableCell>
                    <div className="flex max-w-sm flex-wrap gap-1">
                      {account.role_assignments.length === 0 ? (
                        <span className="text-xs text-muted-foreground">No roles</span>
                      ) : (
                        account.role_assignments.map((assignment) => (
                          <Badge key={assignment.id} variant="outline">
                            {assignment.role_name}
                            <span className="font-normal text-muted-foreground">
                              · {assignment.workspace?.name ?? "organization"}
                            </span>
                          </Badge>
                        ))
                      )}
                    </div>
                  </TableCell>
                  <TableCell
                    className="whitespace-nowrap text-muted-foreground"
                    title={formatDateTime(account.created_at)}
                  >
                    {formatRelative(account.created_at)}
                    {account.created_by && (
                      <p className="text-xs">by {account.created_by.display_name}</p>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </Card>
      <ServiceAccountFormDialog
        open={creating}
        onOpenChange={setCreating}
        organizationId={organization.id}
        onSaved={(account) => void navigate(orgPath(`settings/service-accounts/${account.id}`))}
      />
    </>
  );
}
