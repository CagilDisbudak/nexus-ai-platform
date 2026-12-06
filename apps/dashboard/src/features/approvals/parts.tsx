import { BotIcon, KeyRoundIcon, ServerIcon, UserIcon } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { APPROVAL_STATUS_LABELS, APPROVAL_STATUS_VARIANTS } from "@/features/approvals/labels";
import type { ApprovalActor, ApprovalStatus } from "@/lib/api/approvals";

export function ApprovalStatusBadge({ status }: { status: ApprovalStatus }) {
  return (
    <Badge variant={APPROVAL_STATUS_VARIANTS[status] ?? "secondary"} data-testid="approval-status">
      {APPROVAL_STATUS_LABELS[status] ?? status}
    </Badge>
  );
}

const ACTOR_ICONS = {
  user: UserIcon,
  service_account: KeyRoundIcon,
  service: ServerIcon,
  system: BotIcon,
} as const;

const ACTOR_TYPES = {
  user: "Person",
  service_account: "Service account",
  service: "Service",
  system: "System",
} as const;

export function ActorLabel({ actor }: { actor: ApprovalActor }) {
  const Icon = ACTOR_ICONS[actor.type] ?? UserIcon;
  return (
    <span className="inline-flex min-w-0 items-center gap-1.5" title={ACTOR_TYPES[actor.type]}>
      <Icon className="size-3.5 shrink-0 text-muted-foreground" />
      <span className="truncate">{actor.label}</span>
    </span>
  );
}
