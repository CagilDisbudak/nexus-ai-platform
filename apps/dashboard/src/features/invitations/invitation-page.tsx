import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { MailCheckIcon, TriangleAlertIcon } from "lucide-react";
import type * as React from "react";
import { Link, useNavigate, useParams } from "react-router";

import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { AuthLayout } from "@/features/auth/auth-layout";
import { queryKeys } from "@/lib/api/endpoints";
import { describeError, isApiError } from "@/lib/api/errors";
import {
  type InvitationPreview,
  type InvitationStatus,
  invitationKeys,
  invitationsApi,
} from "@/lib/api/invitations";
import { logout } from "@/lib/auth/actions";
import { useAuthStore } from "@/lib/auth/store";
import { formatDateTime } from "@/lib/utils";

const UNUSABLE: Record<Exclude<InvitationStatus, "valid">, { title: string; body: string }> = {
  expired: {
    title: "This invitation has expired",
    body: "Invitation links are valid for 7 days. Ask an administrator of the organization for a new one.",
  },
  accepted: {
    title: "This invitation was already used",
    body: "Each invitation link works once. If it was you, sign in to open the organization.",
  },
  revoked: {
    title: "This invitation was revoked",
    body: "An administrator withdrew it. Ask them for a new invitation if you still need access.",
  },
};

/** Messages for the accept endpoint's refusals. */
function acceptProblem(
  error: unknown,
  preview: InvitationPreview,
  email: string | undefined,
): { title: string; body: string; signOut?: boolean; home?: boolean } {
  if (isApiError(error)) {
    switch (error.code) {
      case "invitation_email_mismatch":
        return {
          title: "This invitation is for a different email address",
          body: `It was sent to ${preview.email_masked}, but you are signed in as ${email ?? "another account"}. Sign out and continue with the invited account.`,
          signOut: true,
        };
      case "already_member":
        return {
          title: `You are already a member of ${preview.organization_name}`,
          body: "Nothing changed; open your organizations to continue.",
          home: true,
        };
      case "invitation_expired":
        return UNUSABLE.expired;
      case "invitation_revoked":
        return UNUSABLE.revoked;
      case "invitation_already_accepted":
        return UNUSABLE.accepted;
      case "invitation_invalid":
        return {
          title: "This invitation is no longer valid",
          body: error.detail || "Ask an administrator for a new invitation.",
        };
    }
  }
  const { title, description } = describeError(error);
  return { title, body: description ?? "Try again in a moment." };
}

function Message({
  icon: Icon = TriangleAlertIcon,
  title,
  children,
  variant = "warning",
}: {
  icon?: React.ComponentType;
  title: string;
  children: React.ReactNode;
  variant?: "warning" | "destructive" | "info";
}) {
  return (
    <Alert variant={variant}>
      <Icon />
      <div className="space-y-1">
        <p className="font-medium">{title}</p>
        <div className="text-muted-foreground">{children}</div>
      </div>
    </Alert>
  );
}

/**
 * Public invitation link: shows only what the API reveals (organization, masked email, expiry). Signed-out
 * visitors sign in or register with the invitation; signed-in people accept it.
 */
export function InvitationPage() {
  const { token = "" } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const status = useAuthStore((state) => state.status);
  const user = useAuthStore((state) => state.user);
  const preview = useQuery({
    queryKey: invitationKeys.preview(token),
    queryFn: () => invitationsApi.preview(token),
    retry: false,
  });
  const accept = useMutation({
    mutationFn: () => invitationsApi.accept(token),
    onSuccess: async (organization) => {
      await queryClient.invalidateQueries({ queryKey: queryKeys.organizations });
      void navigate(`/o/${organization.slug}`, { replace: true });
    },
  });
  const next = encodeURIComponent(`/invitations/${token}`);

  let body: React.ReactNode;
  if (preview.isPending) {
    body = (
      <p role="status" className="text-center text-sm text-muted-foreground">
        Checking the invitation…
      </p>
    );
  } else if (preview.isError) {
    const notFound = isApiError(preview.error) && preview.error.status === 404;
    body = (
      <Message
        title={notFound ? "This invitation link is not valid" : describeError(preview.error).title}
      >
        {notFound
          ? "Check that you copied the whole link, or ask for a new invitation."
          : describeError(preview.error).description}
      </Message>
    );
  } else if (preview.data.status !== "valid") {
    const message = UNUSABLE[preview.data.status];
    body = (
      <div className="grid gap-4">
        <Message title={message.title}>{message.body}</Message>
        <Button variant="outline" asChild>
          <Link to={status === "authenticated" ? "/" : "/login"}>
            {status === "authenticated" ? "Go to my organizations" : "Sign in"}
          </Link>
        </Button>
      </div>
    );
  } else {
    const invitation = preview.data;
    const problem = accept.error ? acceptProblem(accept.error, invitation, user?.email) : null;
    body = (
      <div className="grid gap-4">
        <dl className="grid gap-2 text-sm">
          <div className="flex justify-between gap-3">
            <dt className="text-muted-foreground">Organization</dt>
            <dd className="font-medium" data-testid="invitation-organization">
              {invitation.organization_name}
            </dd>
          </div>
          <div className="flex justify-between gap-3">
            <dt className="text-muted-foreground">For</dt>
            <dd className="font-mono text-xs">{invitation.email_masked}</dd>
          </div>
          <div className="flex justify-between gap-3">
            <dt className="text-muted-foreground">Valid until</dt>
            <dd>{formatDateTime(invitation.expires_at)}</dd>
          </div>
        </dl>
        {problem && (
          <Message title={problem.title} variant="destructive">
            {problem.body}
          </Message>
        )}
        {status === "authenticated" ? (
          <>
            <p className="text-xs text-muted-foreground">
              Signed in as <span className="font-medium text-foreground">{user?.email}</span>.
            </p>
            {problem?.signOut ? (
              <Button
                variant="outline"
                onClick={() => void logout().then(() => navigate(`/login?next=${next}`))}
              >
                Sign out and switch account
              </Button>
            ) : problem?.home ? (
              <Button asChild>
                <Link to="/">Go to my organizations</Link>
              </Button>
            ) : (
              <Button onClick={() => accept.mutate()} disabled={accept.isPending}>
                <MailCheckIcon /> {accept.isPending ? "Joining…" : "Accept invitation"}
              </Button>
            )}
          </>
        ) : (
          <>
            <p className="text-xs text-muted-foreground">
              Sign in or create an account with the invited email address to join.
            </p>
            <Button asChild>
              <Link to={`/login?next=${next}`}>Sign in to accept</Link>
            </Button>
            <Button variant="outline" asChild>
              <Link to={`/register?invitation=${encodeURIComponent(token)}`}>
                Create an account
              </Link>
            </Button>
          </>
        )}
      </div>
    );
  }

  return (
    <AuthLayout
      title="You're invited"
      description={
        preview.data?.status === "valid"
          ? `Join ${preview.data.organization_name} on NexusAI.`
          : "Join an organization on NexusAI."
      }
      footer={
        status === "authenticated" ? (
          <Link to="/" className="font-medium text-primary hover:underline">
            Back to NexusAI
          </Link>
        ) : (
          <>
            Already a member?{" "}
            <Link to="/login" className="font-medium text-primary hover:underline">
              Sign in
            </Link>
          </>
        )
      }
    >
      {body}
    </AuthLayout>
  );
}
