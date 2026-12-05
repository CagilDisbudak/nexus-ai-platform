import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";

import { FormField } from "@/components/common/form-field";
import { Alert } from "@/components/ui/alert";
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
import { Label } from "@/components/ui/label";
import {
  type GrantDraft,
  ORGANIZATION_SCOPE,
  toGrantPayload,
  validateGrants,
} from "@/features/members/grants";
import { RoleGrantFields } from "@/features/members/role-grant-fields";
import { api, queryKeys } from "@/lib/api/endpoints";
import { isApiError } from "@/lib/api/errors";
import type { Role, Workspace } from "@/lib/api/types";
import { toastError, toastSuccess } from "@/lib/toast";
import { EMAIL_PATTERN } from "@/lib/utils";

export function AddMemberDialog({
  open,
  onOpenChange,
  organizationId,
  roles,
  workspaces,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  organizationId: string;
  roles: Role[];
  workspaces: Workspace[];
}) {
  const queryClient = useQueryClient();
  const [email, setEmail] = useState("");
  const [grants, setGrants] = useState<GrantDraft[]>([
    { key: 1, role: "developer", scope: ORGANIZATION_SCOPE },
  ]);
  const [emailError, setEmailError] = useState<string | null>(null);
  const [grantError, setGrantError] = useState<string | null>(null);

  const mutation = useMutation({
    mutationFn: () =>
      api.addMember(organizationId, {
        email: email.trim(),
        role_assignments: grants.map(toGrantPayload),
      }),
    onSuccess: async (member) => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.membersRoot(organizationId) }),
        queryClient.invalidateQueries({ queryKey: queryKeys.organization(organizationId) }),
      ]);
      toastSuccess("Member added", `${member.user.display_name} (${member.user.email})`);
      onOpenChange(false);
    },
    onError: (error) => {
      if (!isApiError(error) || Object.keys(error.fieldErrors).length === 0) toastError(error);
    },
  });
  const serverErrors = isApiError(mutation.error) ? mutation.error.fieldErrors : {};

  function submit(event: FormEvent) {
    event.preventDefault();
    const nextEmailError = EMAIL_PATTERN.test(email.trim()) ? null : "Enter a valid email address.";
    const nextGrantError = validateGrants(grants);
    setEmailError(nextEmailError);
    setGrantError(nextGrantError);
    if (!nextEmailError && !nextGrantError) mutation.mutate();
  }

  const roleErrors = Object.entries(serverErrors)
    .filter(
      ([field]) =>
        field.startsWith("role_assignments") || field === "role" || field === "workspace_id",
    )
    .flatMap(([, messages]) => messages);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>Add member</DialogTitle>
          <DialogDescription>
            Add a person who already has a NexusAI account and choose what they can do,
            organization-wide or in specific workspaces.
          </DialogDescription>
        </DialogHeader>
        <form className="grid gap-4" onSubmit={submit} noValidate>
          <FormField label="Email" errors={emailError ? [emailError] : serverErrors.email}>
            {(props) => (
              <Input
                {...props}
                type="email"
                placeholder="teammate@company.com"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                autoFocus
              />
            )}
          </FormField>
          <div className="grid gap-1.5">
            <Label>Roles</Label>
            <RoleGrantFields
              grants={grants}
              onChange={setGrants}
              roles={roles}
              workspaces={workspaces}
            />
            {(grantError ?? roleErrors[0]) && (
              <p className="text-xs text-destructive">{grantError ?? roleErrors.join(" ")}</p>
            )}
          </div>
          <Alert variant="info">
            <p className="text-xs">
              Organization-wide roles apply to every workspace. You can only grant roles whose
              permissions you hold.
            </p>
          </Alert>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={mutation.isPending}>
              {mutation.isPending ? "Adding…" : "Add member"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
