import { Badge } from "@/components/ui/badge";
import type { ServiceAccountStatus } from "@/lib/api/service-accounts";

export function ServiceAccountStatusBadge({ status }: { status: ServiceAccountStatus }) {
  return (
    <Badge variant={status === "active" ? "success" : "secondary"} data-testid="sa-status">
      {status === "active" ? "Active" : "Disabled"}
    </Badge>
  );
}
