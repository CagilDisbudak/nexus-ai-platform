import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PencilIcon, PlusIcon, Trash2Icon, WalletIcon } from "lucide-react";
import { useState } from "react";

import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { EmptyState, ErrorState } from "@/components/common/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { BudgetFormDialog } from "@/features/llm-usage/budget-form-dialog";
import { PERIOD_LABELS } from "@/features/llm-usage/labels";
import { formatUsd } from "@/features/models/labels";
import { type Budget, gatewayApi, gatewayKeys } from "@/lib/api/gateway";
import type { UserSummary } from "@/lib/api/types";
import { toastError, toastSuccess } from "@/lib/toast";
import { cn, formatDate } from "@/lib/utils";

function BudgetMeter({ budget }: { budget: Budget }) {
  const limit = Number(budget.limit_usd);
  const spent = Number(budget.spent_usd);
  const reserved = Number(budget.reserved_usd);
  const spentShare = limit > 0 ? Math.min(spent / limit, 1) : 0;
  const reservedShare = limit > 0 ? Math.min(reserved / limit, 1 - spentShare) : 0;
  const used = spentShare + reservedShare;
  // Severity rides on the fill; the track is a lighter step of the same color.
  const tone = used >= 0.9 ? "bg-destructive" : used >= 0.75 ? "bg-warning" : "bg-primary";
  return (
    <div
      role="meter"
      aria-label="Budget used"
      aria-valuemin={0}
      aria-valuemax={limit}
      aria-valuenow={Math.min(spent + reserved, limit)}
      aria-valuetext={`${formatUsd(spent)} spent and ${formatUsd(reserved)} reserved of ${formatUsd(limit)}`}
      className="flex h-2 gap-[2px] overflow-hidden rounded-full bg-muted"
    >
      {spentShare > 0 && (
        <div
          className={cn("h-full rounded-full", tone)}
          style={{ width: `${spentShare * 100}%` }}
        />
      )}
      {reservedShare > 0 && (
        <div
          className={cn("h-full rounded-full opacity-45", tone)}
          style={{ width: `${reservedShare * 100}%` }}
        />
      )}
    </div>
  );
}

export function BudgetsPanel({
  organizationId,
  canConfigure,
  members,
}: {
  organizationId: string;
  canConfigure: boolean;
  /** Organization members to name user budgets, or null when they cannot be listed. */
  members: UserSummary[] | null;
}) {
  const queryClient = useQueryClient();
  const budgets = useQuery({
    queryKey: gatewayKeys.budgets(organizationId),
    queryFn: () => gatewayApi.budgets(organizationId),
  });
  const [dialog, setDialog] = useState<{ budget: Budget | null } | null>(null);
  const [deleting, setDeleting] = useState<Budget | null>(null);
  const remove = useMutation({
    mutationFn: (budget: Budget) => gatewayApi.deleteBudget(organizationId, budget.id),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: gatewayKeys.budgets(organizationId) });
      toastSuccess("Budget deleted");
    },
    onError: (error) => toastError(error),
  });
  const scopeLabel = (budget: Budget) => {
    if (budget.scope === "organization") return "Whole organization";
    const member = members?.find((item) => item.id === budget.user_id);
    return member
      ? member.display_name || member.email
      : `Member ${budget.user_id?.slice(0, 8) ?? ""}`;
  };

  return (
    <Card>
      <CardHeader>
        <div className="space-y-1">
          <CardTitle>Budgets</CardTitle>
          <CardDescription>
            Spend is reserved when a request starts and settled when it finishes. Requests that
            could exceed a budget are rejected with 402.
          </CardDescription>
        </div>
        {canConfigure && (
          <Button size="sm" onClick={() => setDialog({ budget: null })}>
            <PlusIcon /> Add budget
          </Button>
        )}
      </CardHeader>
      <CardContent>
        {budgets.isPending ? (
          <div className="space-y-3">
            <Skeleton className="h-14" />
            <Skeleton className="h-14" />
          </div>
        ) : budgets.isError ? (
          <ErrorState error={budgets.error} onRetry={() => void budgets.refetch()} />
        ) : budgets.data.length === 0 ? (
          <EmptyState
            icon={WalletIcon}
            title="No budgets"
            description="Spending is not capped. Add an organization or per-member budget to stop runaway costs."
            className="py-8"
          />
        ) : (
          <ul className="divide-y">
            {budgets.data.map((budget) => (
              <li key={budget.id} className="grid gap-2 py-3 first:pt-0 last:pb-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{scopeLabel(budget)}</span>
                  <Badge variant="outline">{PERIOD_LABELS[budget.period]}</Badge>
                  {!budget.enabled && <Badge variant="secondary">Not enforced</Badge>}
                  <span className="flex-1" />
                  {canConfigure && (
                    <>
                      <Button
                        size="icon-sm"
                        variant="ghost"
                        aria-label={`Edit budget for ${scopeLabel(budget)}`}
                        onClick={() => setDialog({ budget })}
                      >
                        <PencilIcon />
                      </Button>
                      <Button
                        size="icon-sm"
                        variant="ghost"
                        className="text-destructive"
                        aria-label={`Delete budget for ${scopeLabel(budget)}`}
                        onClick={() => setDeleting(budget)}
                      >
                        <Trash2Icon />
                      </Button>
                    </>
                  )}
                </div>
                <BudgetMeter budget={budget} />
                <p className="flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-muted-foreground tabular-nums">
                  <span>
                    <span className="text-foreground">{formatUsd(budget.spent_usd)}</span> spent
                  </span>
                  <span>{formatUsd(budget.reserved_usd)} reserved</span>
                  <span>
                    <span className="text-foreground">{formatUsd(budget.remaining_usd)}</span> left
                    of {formatUsd(budget.limit_usd)}
                  </span>
                  {budget.period !== "total" && (
                    <span>since {formatDate(budget.period_start)}</span>
                  )}
                </p>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
      <BudgetFormDialog
        open={dialog !== null}
        onOpenChange={(open) => !open && setDialog(null)}
        organizationId={organizationId}
        budget={dialog?.budget ?? null}
        members={members}
      />
      <ConfirmDialog
        open={deleting !== null}
        onOpenChange={(open) => !open && setDeleting(null)}
        title="Delete budget?"
        description="Requests are no longer checked against this budget. Usage history is kept."
        confirmLabel="Delete budget"
        destructive
        onConfirm={() => (deleting ? remove.mutateAsync(deleting) : Promise.resolve())}
      />
    </Card>
  );
}
