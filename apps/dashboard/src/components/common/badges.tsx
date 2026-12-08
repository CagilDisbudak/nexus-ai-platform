import { CircleCheckIcon, CircleDashedIcon, CircleXIcon, ShieldIcon } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import type { APIKeyStatus, DataClassification, HealthStatus, Outcome } from "@/lib/api/types";
import { CLASSIFICATION_LABELS } from "@/lib/permissions";

const classificationVariant = {
  public: "secondary",
  internal: "info",
  confidential: "warning",
  restricted: "destructive",
} as const;

/** `label` overrides the English label, e.g. with a translation. */
export function ClassificationBadge({
  value,
  label,
}: {
  value: DataClassification;
  label?: string;
}) {
  return (
    <Badge variant={classificationVariant[value]}>
      <ShieldIcon /> {label ?? CLASSIFICATION_LABELS[value]}
    </Badge>
  );
}

export function OutcomeBadge({ value }: { value: Outcome }) {
  const variant = value === "success" ? "success" : value === "denied" ? "destructive" : "warning";
  return <Badge variant={variant}>{value}</Badge>;
}

export function KeyStatusBadge({ value }: { value: APIKeyStatus }) {
  const variant = value === "active" ? "success" : value === "expired" ? "warning" : "secondary";
  return <Badge variant={variant}>{value}</Badge>;
}

export function HealthBadge({ value }: { value: HealthStatus }) {
  if (value === "up")
    return (
      <Badge variant="success">
        <CircleCheckIcon /> Operational
      </Badge>
    );
  if (value === "degraded")
    return (
      <Badge variant="warning">
        <CircleDashedIcon /> Degraded
      </Badge>
    );
  return (
    <Badge variant="destructive">
      <CircleXIcon /> Down
    </Badge>
  );
}

export function ScopeLabel({ workspaceName }: { workspaceName?: string | null }) {
  return workspaceName ? (
    <span className="text-muted-foreground">in {workspaceName}</span>
  ) : (
    <span className="text-muted-foreground">organization-wide</span>
  );
}
