import { useQuery } from "@tanstack/react-query";

import { useOrg } from "@/features/organizations/org-context";
import { workflowKeys, workflowsApi } from "@/lib/api/workflows";

/** The organization's feature flags (ADR-0039); any member may read them. */
export function useFeatureFlags() {
  const { organization } = useOrg();
  return useQuery({
    queryKey: workflowKeys.flags(organization.id),
    queryFn: () => workflowsApi.flags(organization.id),
    staleTime: 30_000,
  });
}
