import { CircleAlertIcon, WalletIcon } from "lucide-react";
import type * as React from "react";
import { Link } from "react-router";

import { Alert } from "@/components/ui/alert";
import { EXCLUSION_LABELS, formatUsd } from "@/features/models/labels";
import { RouteAttempts } from "@/features/playground/route-attempts";
import { describeError, isApiError } from "@/lib/api/errors";
import type { RouteAttempt } from "@/lib/api/gateway";
import type { DataClassification } from "@/lib/api/types";
import { CLASSIFICATION_LABELS } from "@/lib/permissions";

interface Exclusion {
  alias: string;
  reason: string;
}

function asArray<T>(value: unknown): T[] {
  return Array.isArray(value) ? (value as T[]) : [];
}

function asString(value: unknown): string | null {
  return typeof value === "string" ? value : null;
}

/** Explains a gateway problem (RFC 9457) with the next step the user can take. */
export function ChatProblem({
  error,
  classification,
  budgetsPath,
  providersPath,
}: {
  error: unknown;
  classification?: DataClassification;
  /** Link to budgets, when the user may view them. */
  budgetsPath?: string;
  /** Link to model providers, when the user may view them. */
  providersPath?: string;
}) {
  if (!isApiError(error)) {
    const { title, description } = describeError(error);
    return (
      <Alert variant="destructive">
        <CircleAlertIcon />
        <div>
          <p className="font-medium">{title}</p>
          {description && <p className="text-muted-foreground">{description}</p>}
        </div>
      </Alert>
    );
  }

  const route = asArray<RouteAttempt>(error.extra.route);
  const exclusions = asArray<Exclusion>(error.extra.exclusions);
  const reference = error.correlationId ? (
    <p className="text-xs text-muted-foreground">Reference: {error.correlationId}</p>
  ) : null;
  let title = error.title;
  let body: React.ReactNode = <p>{error.detail}</p>;
  let variant: "destructive" | "warning" = "destructive";

  if (error.code === "budget_exceeded") {
    variant = "warning";
    const scope = asString(error.extra.budget_scope);
    const available = asString(error.extra.available_usd);
    const estimated = asString(error.extra.estimated_usd);
    title =
      scope === "user" ? "Your personal budget is used up" : "The organization budget is used up";
    body = (
      <>
        <p>{error.detail}</p>
        {available !== null && estimated !== null && (
          <p>
            Remaining: <strong>{formatUsd(available)}</strong> · this request could cost up to{" "}
            <strong>{formatUsd(estimated)}</strong> (estimated before sending).
          </p>
        )}
        <p>
          Lower max tokens, choose a cheaper or local model, or ask an administrator to raise the
          budget.
          {budgetsPath && (
            <>
              {" "}
              <Link to={budgetsPath} className="font-medium underline underline-offset-2">
                Review budgets
              </Link>
            </>
          )}
        </p>
      </>
    );
  } else if (error.code === "data_classification_violation") {
    title = "Blocked by data classification";
    body = (
      <>
        <p>{error.detail}</p>
        <p>
          {classification
            ? `This workspace holds ${CLASSIFICATION_LABELS[classification]} data. `
            : ""}
          Choose a model whose provider is approved for this classification, or ask an administrator
          to review the provider&apos;s maximum classification. Data is never sent to a provider
          above its classification, including on fallback.
        </p>
      </>
    );
  } else if (error.code === "permission_denied") {
    title = "You can't use models in this workspace";
    body = (
      <>
        <p>{error.detail}</p>
        <p>Ask a workspace administrator for a role that includes model:invoke.</p>
      </>
    );
  } else if (error.code === "no_eligible_model" || error.code === "model_not_eligible") {
    title =
      error.code === "no_eligible_model"
        ? "No model can serve this request"
        : "This model can't serve this request";
    body = (
      <>
        <p>{error.detail}</p>
        {exclusions.length > 0 && (
          <ul className="list-disc space-y-0.5 pl-5">
            {exclusions.map((exclusion) => (
              <li key={`${exclusion.alias}-${exclusion.reason}`}>
                <code className="font-mono text-[12px]">{exclusion.alias}</code>:{" "}
                {EXCLUSION_LABELS[exclusion.reason] ?? exclusion.reason}
              </li>
            ))}
          </ul>
        )}
        <p>
          Adjust the routing options (local only, approved only, streaming) or the model settings.
          {providersPath && (
            <>
              {" "}
              <Link to={providersPath} className="font-medium underline underline-offset-2">
                Manage models
              </Link>
            </>
          )}
        </p>
      </>
    );
  } else if (error.code === "context_window_exceeded") {
    title = "The conversation is too long for the model";
    body = (
      <>
        <p>{error.detail}</p>
        <p>Clear the conversation, shorten the system prompt, or lower max tokens.</p>
      </>
    );
  } else if (error.code === "model_not_found") {
    title = "Model not found";
    body = (
      <>
        <p>{error.detail}</p>
        <p>The model may have been removed. Pick another model.</p>
      </>
    );
  } else if (error.code === "providers_unavailable") {
    title = "All eligible models are temporarily unavailable";
    body = (
      <>
        <p>{error.detail}</p>
        <p>Circuit breakers stop traffic to failing providers. Try again in about 10 seconds.</p>
      </>
    );
  } else if (error.code.startsWith("provider_")) {
    title = "The model provider failed";
    body = (
      <>
        <p>{error.detail}</p>
        <p>Every eligible model was tried. Check the provider on the Model providers page.</p>
      </>
    );
  } else if (error.code === "validation_error") {
    title = "The request was rejected";
    body = (
      <>
        <p>{error.detail}</p>
        {error.errors.length > 0 && (
          <ul className="list-disc space-y-0.5 pl-5">
            {error.errors.map((item, index) => (
              <li key={index}>
                {item.field ? <code className="font-mono text-[12px]">{item.field}</code> : null}
                {item.field ? ": " : ""}
                {item.message}
              </li>
            ))}
          </ul>
        )}
      </>
    );
  }

  return (
    <Alert variant={variant}>
      {variant === "warning" ? <WalletIcon /> : <CircleAlertIcon />}
      <div className="min-w-0 flex-1 space-y-1.5">
        <p className="font-medium">
          {title}
          <span className="ml-2 font-mono text-[11px] font-normal text-muted-foreground">
            {error.status} · {error.code}
          </span>
        </p>
        {body}
        {route.length > 0 && <RouteAttempts route={route} />}
        {reference}
      </div>
    </Alert>
  );
}
