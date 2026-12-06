import type { BadgeVariant } from "@/features/agents/labels";
import type { ApprovalDecisionKind, ApprovalStatus } from "@/lib/api/approvals";
import { isApiError } from "@/lib/api/errors";

export const APPROVAL_STATUS_LABELS: Record<ApprovalStatus, string> = {
  pending: "Pending",
  approved: "Approved",
  rejected: "Rejected",
  changes_requested: "Changes requested",
  expired: "Expired",
  cancelled: "Cancelled",
};

export const APPROVAL_STATUS_VARIANTS: Record<ApprovalStatus, BadgeVariant> = {
  pending: "warning",
  approved: "success",
  rejected: "destructive",
  changes_requested: "info",
  expired: "secondary",
  cancelled: "secondary",
};

export const DECIDED_STATUSES: ApprovalStatus[] = [
  "approved",
  "rejected",
  "changes_requested",
  "expired",
  "cancelled",
];

export const DECISION_LABELS: Record<ApprovalDecisionKind, string> = {
  requested: "Requested",
  approve: "Approved",
  reject: "Rejected",
  request_changes: "Requested changes",
  expire: "Expired",
  cancel: "Cancelled",
  consume: "Used for the call",
};

export const DECISION_VARIANTS: Record<ApprovalDecisionKind, BadgeVariant> = {
  requested: "secondary",
  approve: "success",
  reject: "destructive",
  request_changes: "info",
  expire: "secondary",
  cancel: "secondary",
  consume: "default",
};

export function approvalStatusLabel(status: string): string {
  return status in APPROVAL_STATUS_LABELS
    ? APPROVAL_STATUS_LABELS[status as ApprovalStatus]
    : status;
}

/** A specific explanation for the approval center's refusals, or null for generic problems. */
export function decisionProblem(error: unknown): { title: string; description: string } | null {
  if (!isApiError(error)) return null;
  switch (error.code) {
    case "separation_of_duties":
      return {
        title: "You requested this action",
        description:
          "Separation of duties: the person who requested an action cannot approve, reject, or request changes to it. Another approver must decide.",
      };
    case "human_decision_required":
      return {
        title: "A signed-in person must decide",
        description:
          "API keys, service accounts, and agents cannot decide approval requests. Sign in to the dashboard and decide here.",
      };
    case "invalid_transition": {
      const status =
        typeof error.extra.approval_status === "string" ? error.extra.approval_status : "";
      return {
        title: "This request was already decided",
        description: status
          ? `It is ${approvalStatusLabel(status).toLowerCase()} now, so it can no longer change. The page shows its current state.`
          : error.detail,
      };
    }
    case "permission_denied":
      return { title: "You cannot decide this request", description: error.detail };
    default:
      return null;
  }
}
