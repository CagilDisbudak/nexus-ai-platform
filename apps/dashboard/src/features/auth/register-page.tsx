import { useMutation } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";

import { FormField } from "@/components/common/form-field";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { AuthLayout } from "@/features/auth/auth-layout";
import { api } from "@/lib/api/endpoints";
import { describeError, isApiError } from "@/lib/api/errors";
import { acceptTokens } from "@/lib/auth/actions";
import { EMAIL_PATTERN } from "@/lib/utils";

const MIN_PASSWORD_LENGTH = 12;

export function RegisterPage() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  // An invitation link token: the new account joins the inviting organization (IAM-016).
  const invitationToken = params.get("invitation")?.trim() || undefined;
  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [clientErrors, setClientErrors] = useState<Record<string, string[]>>({});
  const register = useMutation({
    mutationFn: api.register,
    onSuccess: (tokens) => {
      acceptTokens(tokens);
      void navigate(invitationToken ? "/" : "/onboarding", { replace: true });
    },
  });

  const serverErrors = isApiError(register.error) ? register.error.fieldErrors : {};
  const errors = { ...serverErrors, ...clientErrors };
  const failure =
    register.error && Object.keys(serverErrors).length === 0 ? describeError(register.error) : null;

  function submit(event: FormEvent) {
    event.preventDefault();
    const next: Record<string, string[]> = {};
    if (!displayName.trim()) next.display_name = ["Enter your name."];
    if (!EMAIL_PATTERN.test(email.trim())) next.email = ["Enter a valid email address."];
    if (password.length < MIN_PASSWORD_LENGTH)
      next.password = [`Use at least ${MIN_PASSWORD_LENGTH} characters.`];
    setClientErrors(next);
    if (Object.keys(next).length > 0) return;
    register.mutate({
      email: email.trim(),
      password,
      display_name: displayName.trim(),
      ...(invitationToken ? { invitation_token: invitationToken } : {}),
    });
  }

  return (
    <AuthLayout
      title="Create your account"
      description="Set up NexusAI for your team in a minute."
      footer={
        <>
          Already have an account?{" "}
          <Link
            to={
              invitationToken
                ? `/login?next=${encodeURIComponent(`/invitations/${invitationToken}`)}`
                : "/login"
            }
            className="font-medium text-primary hover:underline"
          >
            Sign in
          </Link>
        </>
      }
    >
      <form onSubmit={submit} className="grid gap-4" noValidate>
        {invitationToken && (
          <Alert variant="info" data-testid="invitation-notice">
            <p>
              You are registering with an invitation. Use the email address it was sent to; you join
              the inviting organization right away.
            </p>
          </Alert>
        )}
        {failure && (
          <Alert variant="destructive">
            <div>
              <p className="font-medium">{failure.title}</p>
              {failure.description && (
                <p className="text-muted-foreground">{failure.description}</p>
              )}
            </div>
          </Alert>
        )}
        <FormField label="Full name" errors={errors.display_name}>
          {(props) => (
            <Input
              {...props}
              autoComplete="name"
              value={displayName}
              onChange={(event) => setDisplayName(event.target.value)}
            />
          )}
        </FormField>
        <FormField label="Work email" errors={errors.email}>
          {(props) => (
            <Input
              {...props}
              type="email"
              autoComplete="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          )}
        </FormField>
        <FormField
          label="Password"
          errors={errors.password}
          hint={`At least ${MIN_PASSWORD_LENGTH} characters. Avoid common or predictable passwords.`}
        >
          {(props) => (
            <Input
              {...props}
              type="password"
              autoComplete="new-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          )}
        </FormField>
        <Button type="submit" disabled={register.isPending}>
          {register.isPending ? "Creating account…" : "Create account"}
        </Button>
      </form>
    </AuthLayout>
  );
}
