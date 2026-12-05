import { useMutation, useQueryClient } from "@tanstack/react-query";
import { WalletIcon } from "lucide-react";
import { type FormEvent, useState } from "react";

import { FormField } from "@/components/common/form-field";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { type BudgetFormState, validateBudget } from "@/features/llm-usage/budget-validation";
import { PERIOD_LABELS } from "@/features/llm-usage/labels";
import { trimDecimal } from "@/features/models/labels";
import { isApiError } from "@/lib/api/errors";
import {
  type Budget,
  type BudgetPeriod,
  type BudgetScope,
  gatewayApi,
  gatewayKeys,
} from "@/lib/api/gateway";
import type { UserSummary } from "@/lib/api/types";
import { toastError, toastSuccess } from "@/lib/toast";

function initialState(budget: Budget | null): BudgetFormState {
  return {
    scope: budget?.scope ?? "organization",
    userId: budget?.user_id ?? "",
    period: budget?.period ?? "monthly",
    limit: budget ? trimDecimal(budget.limit_usd) : "",
    enabled: budget?.enabled ?? true,
  };
}

export function BudgetFormDialog({
  open,
  onOpenChange,
  organizationId,
  budget,
  members,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  organizationId: string;
  /** Edit this budget; create a new one when null. */
  budget: Budget | null;
  /** Organization members for the user picker, or null when they cannot be listed. */
  members: UserSummary[] | null;
}) {
  const queryClient = useQueryClient();
  const [form, setForm] = useState<BudgetFormState>(() => initialState(budget));
  const [errors, setErrors] = useState<Record<string, string[]>>({});
  const [lastOpen, setLastOpen] = useState(open);
  if (open !== lastOpen) {
    // Reset whenever the dialog opens (state derived from props, without an effect).
    setLastOpen(open);
    if (open) {
      setForm(initialState(budget));
      setErrors({});
    }
  }
  const editing = budget !== null;
  const set = <K extends keyof BudgetFormState>(key: K, value: BudgetFormState[K]) =>
    setForm((current) => ({ ...current, [key]: value }));
  const memberLabel = (userId: string | null) => {
    const member = members?.find((item) => item.id === userId);
    return member ? `${member.display_name || member.email} (${member.email})` : (userId ?? "");
  };

  const mutation = useMutation({
    mutationFn: async (): Promise<Budget | null> => {
      const limit = form.limit.trim();
      if (editing) {
        const changes = {
          ...(trimDecimal(limit) !== trimDecimal(budget.limit_usd) ? { limit_usd: limit } : {}),
          ...(form.enabled !== budget.enabled ? { enabled: form.enabled } : {}),
        };
        if (Object.keys(changes).length === 0) return null;
        return gatewayApi.updateBudget(organizationId, budget.id, changes);
      }
      return gatewayApi.createBudget(organizationId, {
        scope: form.scope,
        period: form.period,
        limit_usd: limit,
        enabled: form.enabled,
        ...(form.scope === "user" ? { user_id: form.userId.trim() } : {}),
      });
    },
    onSuccess: async (saved) => {
      await queryClient.invalidateQueries({ queryKey: gatewayKeys.budgets(organizationId) });
      if (saved) toastSuccess(editing ? "Budget updated" : "Budget created");
      onOpenChange(false);
    },
    onError: (error) => {
      if (isApiError(error) && Object.keys(error.fieldErrors).length > 0)
        setErrors(error.fieldErrors);
      else toastError(error);
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    const next = validateBudget(form, members !== null);
    setErrors(next);
    if (Object.keys(next).length === 0) mutation.mutate();
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>{editing ? "Edit budget" : "Create budget"}</DialogTitle>
          <DialogDescription>
            Requests that could exceed the remaining budget are rejected before they reach a
            provider.
          </DialogDescription>
        </DialogHeader>
        <form className="grid gap-4" onSubmit={submit} noValidate>
          {editing ? (
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 rounded-lg border p-3 text-sm">
              <dt className="text-muted-foreground">Applies to</dt>
              <dd>
                {budget.scope === "organization"
                  ? "Whole organization"
                  : memberLabel(budget.user_id)}
              </dd>
              <dt className="text-muted-foreground">Period</dt>
              <dd>{PERIOD_LABELS[budget.period]}</dd>
            </dl>
          ) : (
            <div className="grid gap-4 sm:grid-cols-2">
              <FormField label="Applies to">
                {(props) => (
                  <Select
                    value={form.scope}
                    onValueChange={(value) => set("scope", value as BudgetScope)}
                  >
                    <SelectTrigger id={props.id}>
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="organization">Whole organization</SelectItem>
                      <SelectItem value="user">One member</SelectItem>
                    </SelectContent>
                  </Select>
                )}
              </FormField>
              <FormField label="Period">
                {(props) => (
                  <Select
                    value={form.period}
                    onValueChange={(value) => set("period", value as BudgetPeriod)}
                  >
                    <SelectTrigger id={props.id}>
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {(Object.keys(PERIOD_LABELS) as BudgetPeriod[]).map((period) => (
                        <SelectItem key={period} value={period}>
                          {PERIOD_LABELS[period]}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                )}
              </FormField>
              {form.scope === "user" && (
                <FormField
                  label="Member"
                  className="sm:col-span-2"
                  errors={errors.user_id}
                  hint={
                    members === null
                      ? "Viewing members requires member:read; enter the user ID."
                      : undefined
                  }
                >
                  {(props) =>
                    members === null ? (
                      <Input
                        {...props}
                        className="font-mono text-[13px]"
                        placeholder="00000000-0000-0000-0000-000000000000"
                        value={form.userId}
                        onChange={(event) => set("userId", event.target.value)}
                      />
                    ) : (
                      <Select value={form.userId} onValueChange={(value) => set("userId", value)}>
                        <SelectTrigger
                          id={props.id}
                          aria-invalid={props["aria-invalid"]}
                          aria-describedby={props["aria-describedby"]}
                        >
                          <SelectValue placeholder="Choose a member" />
                        </SelectTrigger>
                        <SelectContent>
                          {members.map((member) => (
                            <SelectItem key={member.id} value={member.id}>
                              {member.display_name || member.email} · {member.email}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    )
                  }
                </FormField>
              )}
            </div>
          )}
          <FormField
            label="Limit (USD)"
            errors={errors.limit_usd}
            hint="Counts provider prices and operational estimates of local models."
          >
            {(props) => (
              <Input
                {...props}
                inputMode="decimal"
                placeholder="50.00"
                value={form.limit}
                onChange={(event) => set("limit", event.target.value)}
              />
            )}
          </FormField>
          <div className="flex items-center gap-2">
            <Checkbox
              id="budget-enabled"
              checked={form.enabled}
              onCheckedChange={(checked) => set("enabled", checked === true)}
            />
            <Label htmlFor="budget-enabled" className="font-normal">
              Enforce this budget
            </Label>
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={mutation.isPending}>
              <WalletIcon />{" "}
              {mutation.isPending ? "Saving…" : editing ? "Save changes" : "Create budget"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
