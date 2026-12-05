import { DECIMAL_PATTERN } from "@/features/models/labels";
import type { BudgetPeriod, BudgetScope } from "@/lib/api/gateway";

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export interface BudgetFormState {
  scope: BudgetScope;
  userId: string;
  period: BudgetPeriod;
  limit: string;
  enabled: boolean;
}

/** Client-side checks mirroring the gateway's BudgetCreate/BudgetUpdate rules. */
export function validateBudget(
  form: BudgetFormState,
  membersListed: boolean,
): Record<string, string[]> {
  const errors: Record<string, string[]> = {};
  const limit = form.limit.trim();
  if (!limit) errors.limit_usd = ["Enter a limit in USD."];
  else if (!DECIMAL_PATTERN.test(limit) || Number(limit) <= 0)
    errors.limit_usd = ["Use an amount greater than 0 with up to 8 decimals."];
  if (form.scope === "user") {
    if (!form.userId.trim()) errors.user_id = ["Choose the member this budget applies to."];
    else if (!membersListed && !UUID_PATTERN.test(form.userId.trim()))
      errors.user_id = ["Enter the member's user ID (a UUID)."];
  }
  return errors;
}
