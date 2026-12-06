/** Labels and policy explanations for MCP integrations (ADR-0026, ADR-0027). */

import type { BadgeVariant } from "@/features/agents/labels";
import type { ReviewState, RiskCategory } from "@/lib/api/integrations";

export interface RiskOption {
  value: RiskCategory;
  label: string;
  /** What kind of tool belongs in this category. */
  description: string;
  permission: "tool:execute_read" | "tool:execute_write";
  /** `always`, `never`, or `policy` (internal writes: per-tool setting). */
  approval: "always" | "never" | "policy";
  variant: BadgeVariant;
}

/** The five categories with the hub's fixed rules (mirrors `nexus_hub/policy.py`). */
export const RISK_CATEGORIES: RiskOption[] = [
  {
    value: "read_only",
    label: "Read-only",
    description: "Only reads data and changes nothing, for example searching tickets.",
    permission: "tool:execute_read",
    approval: "never",
    variant: "success",
  },
  {
    value: "internal_write",
    label: "Internal write",
    description:
      "Changes data inside the company's own systems, for example commenting on a ticket.",
    permission: "tool:execute_write",
    approval: "policy",
    variant: "info",
  },
  {
    value: "external_write",
    label: "External write",
    description:
      "Reaches people or systems outside the company, for example messaging a customer or opening an external issue.",
    permission: "tool:execute_write",
    approval: "always",
    variant: "warning",
  },
  {
    value: "privileged",
    label: "Privileged",
    description:
      "Changes access, infrastructure, or security settings, for example Kubernetes or IAM actions.",
    permission: "tool:execute_write",
    approval: "always",
    variant: "destructive",
  },
  {
    value: "destructive",
    label: "Destructive",
    description: "Deletes or irreversibly overwrites data.",
    permission: "tool:execute_write",
    approval: "always",
    variant: "destructive",
  },
];

export const RISK_BY_VALUE: Record<RiskCategory, RiskOption> = Object.fromEntries(
  RISK_CATEGORIES.map((option) => [option.value, option]),
) as Record<RiskCategory, RiskOption>;

export function riskLabel(value: string): string {
  return value in RISK_BY_VALUE ? RISK_BY_VALUE[value as RiskCategory].label : value;
}

/** A plain sentence describing who may call a tool in this category and when an approval is needed. */
export function riskExplanation(value: RiskCategory, approvalRequired = false): string {
  const option = RISK_BY_VALUE[value];
  const approval =
    option.approval === "always"
      ? "Every call needs an approval of its exact arguments."
      : option.approval === "never"
        ? "No approval is needed."
        : approvalRequired
          ? "Calls need an approval of their exact arguments (set below)."
          : "No approval is needed unless you require one below.";
  return `Callers need ${option.permission}. ${approval}`;
}

export function requiresApproval(value: RiskCategory, approvalRequired: boolean): boolean {
  const rule = RISK_BY_VALUE[value].approval;
  return rule === "always" || (rule === "policy" && approvalRequired);
}

export const REVIEW_STATE_LABELS: Record<ReviewState, string> = {
  new: "Needs review",
  reviewed: "Reviewed",
  changed: "Changed since review",
};

export const REVIEW_STATE_VARIANTS: Record<ReviewState, BadgeVariant> = {
  new: "secondary",
  reviewed: "success",
  changed: "destructive",
};

export const TRANSPORT_LABELS: Record<string, string> = {
  streamable_http: "Streamable HTTP",
  stdio: "stdio",
};

export const SERVER_KEY_PATTERN = /^[a-z0-9](?:[a-z0-9-]{0,46}[a-z0-9])?$/;
export const CREDENTIAL_HEADER_PATTERN = /^[A-Za-z0-9-]{1,64}$/;

export const INVOCATION_STATUS_VARIANTS: Record<string, BadgeVariant> = {
  completed: "success",
  tool_error: "warning",
  failed: "destructive",
  denied: "destructive",
  approval_required: "warning",
};

/** Human explanations for the hub's approval problems (409 unless noted). */
export const APPROVAL_PROBLEMS: Record<string, string> = {
  approval_pending: "The approval has not been decided yet.",
  approval_rejected: "An approver rejected this call.",
  approval_changes_requested: "An approver asked for changes; a changed call needs a new approval.",
  approval_expired: "The approval expired before it was used. Request a new one.",
  approval_cancelled: "The approval request was cancelled.",
  approval_already_used: "This approval was already used; each approval allows exactly one call.",
  approval_mismatch:
    "The approval was granted for different arguments, another workspace, or another requester.",
};
