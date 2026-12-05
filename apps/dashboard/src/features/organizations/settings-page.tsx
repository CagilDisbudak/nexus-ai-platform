import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";

import { CopyButton } from "@/components/common/copy-button";
import { FormField } from "@/components/common/form-field";
import { Mono } from "@/components/common/mono";
import { PageHeader } from "@/components/common/page-header";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useOrg } from "@/features/organizations/org-context";
import { api, queryKeys } from "@/lib/api/endpoints";
import { isApiError } from "@/lib/api/errors";
import { toastError, toastSuccess } from "@/lib/toast";
import { formatDateTime } from "@/lib/utils";

export function OrganizationSettingsPage() {
  const queryClient = useQueryClient();
  const { organization, can } = useOrg();
  const [name, setName] = useState(organization.name);
  const canUpdate = can("organization:update");
  const update = useMutation({
    mutationFn: () => api.updateOrganization(organization.id, { name: name.trim() }),
    onSuccess: async (updated) => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.organizations }),
        queryClient.invalidateQueries({ queryKey: queryKeys.organization(organization.id) }),
      ]);
      toastSuccess("Organization updated", updated.name);
    },
    onError: (error) => {
      if (!isApiError(error) || Object.keys(error.fieldErrors).length === 0) toastError(error);
    },
  });
  const errors = isApiError(update.error) ? update.error.fieldErrors : {};

  function submit(event: FormEvent) {
    event.preventDefault();
    update.mutate();
  }

  return (
    <>
      <PageHeader
        title="Organization"
        description="Profile and identifiers of this organization."
      />
      <Card>
        <CardHeader>
          <div className="space-y-1">
            <CardTitle>General</CardTitle>
            <CardDescription>
              {canUpdate
                ? "Changes are recorded in the audit log."
                : "Only Organization Administrators can edit these settings."}
            </CardDescription>
          </div>
        </CardHeader>
        <form onSubmit={submit} noValidate>
          <CardContent className="grid gap-4 sm:grid-cols-2">
            <FormField label="Name" errors={errors.name}>
              {(props) => (
                <Input
                  {...props}
                  value={name}
                  disabled={!canUpdate}
                  onChange={(event) => setName(event.target.value)}
                />
              )}
            </FormField>
            <FormField label="Slug" hint="Slugs are permanent identifiers used in URLs.">
              {(props) => (
                <Input
                  {...props}
                  className="font-mono"
                  value={organization.slug}
                  disabled
                  readOnly
                />
              )}
            </FormField>
          </CardContent>
          {canUpdate && (
            <CardFooter className="justify-end">
              <Button
                type="submit"
                disabled={
                  update.isPending || name.trim().length < 2 || name.trim() === organization.name
                }
              >
                {update.isPending ? "Saving…" : "Save changes"}
              </Button>
            </CardFooter>
          )}
        </form>
      </Card>
      <Card>
        <CardHeader>
          <div className="space-y-1">
            <CardTitle>Details</CardTitle>
            <CardDescription>Use the organization ID when calling the API.</CardDescription>
          </div>
        </CardHeader>
        <CardContent>
          <dl className="grid gap-3 text-sm sm:grid-cols-2">
            <div>
              <dt className="text-muted-foreground">Organization ID</dt>
              <dd className="mt-1 flex items-center gap-2">
                <Mono className="break-all">{organization.id}</Mono>
                <CopyButton value={organization.id} />
              </dd>
            </div>
            <div>
              <dt className="text-muted-foreground">Created</dt>
              <dd className="mt-1">{formatDateTime(organization.created_at)}</dd>
            </div>
            <div>
              <dt className="text-muted-foreground">Members</dt>
              <dd className="mt-1 tabular-nums">{organization.member_count}</dd>
            </div>
            <div>
              <dt className="text-muted-foreground">Workspaces</dt>
              <dd className="mt-1 tabular-nums">{organization.workspace_count}</dd>
            </div>
          </dl>
        </CardContent>
      </Card>
    </>
  );
}
