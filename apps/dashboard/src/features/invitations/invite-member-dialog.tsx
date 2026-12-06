import { useMutation, useQueryClient } from "@tanstack/react-query";
import { MailPlusIcon, TriangleAlertIcon } from "lucide-react";
import { type FormEvent, useState } from "react";

import { CopyButton } from "@/components/common/copy-button";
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
import { isApiError } from "@/lib/api/errors";
import { type InvitationCreated, invitationKeys, invitationsApi } from "@/lib/api/invitations";
import type { Role, Workspace } from "@/lib/api/types";
import { toastError } from "@/lib/toast";
import { EMAIL_PATTERN, formatDateTime } from "@/lib/utils";

/** The full link for an invitation's dashboard path, on this dashboard's origin. */
function invitationLink(acceptPath: string): string {
  return `${window.location.origin}${acceptPath}`;
}

/**
 * Invite someone by email with role assignments. The response is the same whether or not the address
 * belongs to an account; the link is shown once and must be shared by you (no email is sent).
 */
export function InviteMemberDialog({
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
  const [errors, setErrors] = useState<Record<string, string[]>>({});
  const [created, setCreated] = useState<InvitationCreated | null>(null);

  const mutation = useMutation({
    mutationFn: () =>
      invitationsApi.create(organizationId, {
        email: email.trim(),
        role_assignments: grants.map(toGrantPayload),
      }),
    onSuccess: async (result) => {
      setCreated(result);
      await queryClient.invalidateQueries({ queryKey: invitationKeys.root(organizationId) });
    },
    onError: (error) => {
      if (isApiError(error) && Object.keys(error.fieldErrors).length > 0)
        setErrors(error.fieldErrors);
      else toastError(error);
    },
  });

  function close(next: boolean) {
    if (!next) {
      // The link token leaves memory with the dialog; it can never be shown again.
      setCreated(null);
      setEmail("");
      setGrants([{ key: 1, role: "developer", scope: ORGANIZATION_SCOPE }]);
      setErrors({});
    }
    onOpenChange(next);
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    const next: Record<string, string[]> = {};
    if (!EMAIL_PATTERN.test(email.trim())) next.email = ["Enter a valid email address."];
    const grantError = validateGrants(grants);
    if (grantError) next.role_assignments = [grantError];
    setErrors(next);
    if (Object.keys(next).length === 0) mutation.mutate();
  }

  const roleErrors = Object.entries(errors)
    .filter(([field]) => field.startsWith("role_assignments"))
    .flatMap(([, messages]) => messages);

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent className="max-w-xl">
        {created ? (
          <>
            <DialogHeader>
              <DialogTitle>Invitation link created</DialogTitle>
              <DialogDescription>
                For {created.invitation.email} · valid until{" "}
                {formatDateTime(created.invitation.expires_at)}
              </DialogDescription>
            </DialogHeader>
            <Alert variant="warning">
              <TriangleAlertIcon />
              <p>
                Copy this link now and send it to the person yourself. It is shown{" "}
                <strong>only once</strong>, works once, and only for an account with that email
                address.
              </p>
            </Alert>
            <div className="flex items-center gap-2 rounded-lg border bg-muted/40 p-3">
              <code
                data-testid="invitation-link"
                className="min-w-0 flex-1 font-mono text-[12px] break-all"
              >
                {invitationLink(created.accept_path)}
              </code>
              <CopyButton value={invitationLink(created.accept_path)} label="Copy link" />
            </div>
            <DialogFooter>
              <Button onClick={() => close(false)}>Done</Button>
            </DialogFooter>
          </>
        ) : (
          <>
            <DialogHeader>
              <DialogTitle>Invite member</DialogTitle>
              <DialogDescription>
                Create a single-use link valid for 7 days. The person signs in or registers with the
                invited email address and joins with these roles.
              </DialogDescription>
            </DialogHeader>
            <form className="grid gap-4" onSubmit={submit} noValidate>
              <FormField label="Email" errors={errors.email}>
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
                {roleErrors.length > 0 && (
                  <p className="text-xs text-destructive">{roleErrors.join(" ")}</p>
                )}
              </div>
              <DialogFooter>
                <Button type="button" variant="outline" onClick={() => close(false)}>
                  Cancel
                </Button>
                <Button type="submit" disabled={mutation.isPending}>
                  <MailPlusIcon /> {mutation.isPending ? "Creating…" : "Create invitation"}
                </Button>
              </DialogFooter>
            </form>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
