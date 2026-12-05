import {
  CircleCheckIcon,
  CircleDashedIcon,
  CircleSlashIcon,
  CloudIcon,
  FlaskConicalIcon,
  HardDriveIcon,
} from "lucide-react";

import { Badge } from "@/components/ui/badge";
import type { Circuit, CostBasis } from "@/lib/api/gateway";
import { COST_BASIS_LABELS } from "@/features/models/labels";

export function SimulatedBadge({ prominent = false }: { prominent?: boolean }) {
  return (
    <Badge variant="warning" className={prominent ? "px-2 py-1 text-[13px]" : undefined}>
      <FlaskConicalIcon /> {prominent ? "Simulated — no AI inference" : "Simulated"}
    </Badge>
  );
}

export function LocalityBadge({ local }: { local: boolean }) {
  return local ? (
    <Badge variant="secondary">
      <HardDriveIcon /> Local
    </Badge>
  ) : (
    <Badge variant="outline">
      <CloudIcon /> External
    </Badge>
  );
}

export function CostBasisBadge({ basis }: { basis: CostBasis }) {
  const variant =
    basis === "provider_price"
      ? "info"
      : basis === "operational_estimate"
        ? "secondary"
        : "outline";
  return <Badge variant={variant}>{COST_BASIS_LABELS[basis]}</Badge>;
}

export function CircuitBadge({
  circuit,
}: {
  circuit: (Pick<Circuit, "state"> & Partial<Circuit>) | null;
}) {
  const state = circuit?.state ?? "closed";
  if (state === "open")
    return (
      <Badge variant="destructive" title={circuit?.last_failure ?? undefined}>
        <CircleSlashIcon /> Circuit open
        {circuit?.retry_in_seconds !== null && circuit?.retry_in_seconds !== undefined && (
          <span className="font-normal"> · retry in {Math.ceil(circuit.retry_in_seconds)} s</span>
        )}
      </Badge>
    );
  if (state === "half_open")
    return (
      <Badge variant="warning">
        <CircleDashedIcon /> Half-open (trial)
      </Badge>
    );
  return (
    <Badge variant="success" title="Requests flow normally (state of this gateway process).">
      <CircleCheckIcon /> Circuit closed
    </Badge>
  );
}
