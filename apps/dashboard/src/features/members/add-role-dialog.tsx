import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  type GrantDraft,
  ORGANIZATION_SCOPE,
  toGrantPayload,
  validateGrants,
} from "@/features/members/grants";
import { RoleGrantFields } from "@/features/members/role-grant-fields";
import { api, queryKeys } from "@/lib/api/endpoints";
import type { Member, Role, Workspace } from "@/lib/api/types";
import { toastError, toastSuccess } from "@/lib/toast";

export function AddRoleDialog({
  member,
  onOpenChange,
  organizationId,
  roles,
  workspaces,
}: {
  member: Member;
  onOpenChange: (open: boolean) => void;
  organizationId: string;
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
      api.createRoleAssignment(organizationId, {
        user_id: member.user.id,
        ...toGrantPayload(grant),
      }),
    onSuccess: async (assignment) => {
      await queryClient.invalidateQueries({ queryKey: queryKeys.membersRoot(organizationId) });
      toastSuccess("Role granted", `${assignment.role_name} for ${member.user.display_name}`);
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
            Add a role for {member.user.display_name} ({member.user.email}).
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
