import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ShieldCheckIcon, TriangleAlertIcon } from "lucide-react";
import { type FormEvent, useState } from "react";

import { FormField } from "@/components/common/form-field";
import { Alert } from "@/components/ui/alert";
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
  RISK_BY_VALUE,
  RISK_CATEGORIES,
  requiresApproval,
  riskExplanation,
} from "@/features/integrations/labels";
import { JsonBlock, RiskBadge, UntrustedText } from "@/features/integrations/parts";
import { describeError, isApiError } from "@/lib/api/errors";
import {
  type McpTool,
  type McpToolUpdate,
  type RiskCategory,
  integrationKeys,
  integrationsApi,
} from "@/lib/api/integrations";
import { toastSuccess } from "@/lib/toast";
import { cn } from "@/lib/utils";

function optionalInteger(
  value: string,
  { min, max }: { min: number; max: number },
): { value: number | null; error: string | null } {
  if (value.trim() === "") return { value: null, error: null };
  const parsed = Number(value);
  if (!Number.isInteger(parsed) || parsed < min || parsed > max)
    return {
      value: null,
      error: `Use a whole number from ${min.toLocaleString("en")} to ${max.toLocaleString("en")}.`,
    };
  return { value: parsed, error: null };
}

/**
 * Review a discovered tool: confirm its risk category (the server's suggestion is only a hint), set the
 * internal-write approval policy and limits, and enable or disable it (`integration:manage`).
 */
export function ToolReviewDialog({
  tool,
  workspaceId,
  onOpenChange,
}: {
  tool: McpTool;
  workspaceId: string;
  onOpenChange: (open: boolean) => void;
}) {
  const queryClient = useQueryClient();
  const [risk, setRisk] = useState<RiskCategory>(tool.risk_category);
  const [approvalRequired, setApprovalRequired] = useState(tool.approval_required);
  const [enabled, setEnabled] = useState(
    !tool.missing && (tool.enabled || tool.review_state !== "reviewed"),
  );
  const [maxOutput, setMaxOutput] = useState(
    tool.max_output_bytes === null ? "" : String(tool.max_output_bytes),
  );
  const [timeout, setTimeoutValue] = useState(
    tool.timeout_seconds === null ? "" : String(tool.timeout_seconds),
  );
  const [errors, setErrors] = useState<Record<string, string[]>>({});

  const mutation = useMutation({
    mutationFn: (changes: McpToolUpdate) => integrationsApi.updateTool(tool.id, changes),
    onSuccess: async (updated) => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: integrationKeys.toolsRoot(workspaceId) }),
        queryClient.invalidateQueries({ queryKey: integrationKeys.servers(workspaceId) }),
        queryClient.invalidateQueries({ queryKey: integrationKeys.server(updated.server_id) }),
        queryClient.invalidateQueries({ queryKey: integrationKeys.catalog(workspaceId) }),
      ]);
      toastSuccess(
        updated.enabled ? `${updated.name} reviewed and enabled` : `${updated.name} saved`,
        updated.enabled ? undefined : "The tool stays disabled.",
      );
      onOpenChange(false);
    },
    onError: (error) => {
      if (isApiError(error) && Object.keys(error.fieldErrors).length > 0)
        setErrors(error.fieldErrors);
      else {
        const { title, description } = describeError(error);
        setErrors({ general: [description ? `${title}: ${description}` : title] });
      }
    },
  });

  const option = RISK_BY_VALUE[risk];
  const needsApproval = requiresApproval(risk, approvalRequired);

  function submit(event: FormEvent) {
    event.preventDefault();
    const output = optionalInteger(maxOutput, { min: 1024, max: 1_048_576 });
    const seconds = optionalInteger(timeout, { min: 1, max: 600 });
    const next: Record<string, string[]> = {};
    if (output.error) next.max_output_bytes = [output.error];
    if (seconds.error) next.timeout_seconds = [seconds.error];
    setErrors(next);
    if (Object.keys(next).length > 0) return;
    const changes: McpToolUpdate = {
      risk_category: risk,
      enabled,
      approval_required: risk === "internal_write" ? approvalRequired : tool.approval_required,
    };
    if (output.value !== tool.max_output_bytes) changes.max_output_bytes = output.value;
    if (seconds.value !== tool.timeout_seconds) changes.timeout_seconds = seconds.value;
    mutation.mutate(changes);
  }

  return (
    <Dialog open onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90svh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Review {tool.name}</DialogTitle>
          <DialogDescription>
            Confirm what this tool can do before anyone (person or agent) can call it as{" "}
            <span className="font-mono">{tool.qualified_name}</span>.
          </DialogDescription>
        </DialogHeader>
        {tool.review_state === "changed" && (
          <Alert variant="destructive">
            <TriangleAlertIcon />
            <p>
              The server changed this tool's description, input schema, or annotations after it was
              reviewed, so it was disabled. Check the details again before enabling it.
            </p>
          </Alert>
        )}
        {tool.missing && (
          <Alert variant="warning">
            <TriangleAlertIcon />
            <p>The server no longer offers this tool, so it cannot be enabled.</p>
          </Alert>
        )}
        <form className="grid gap-4" onSubmit={submit} noValidate>
          {errors.general && (
            <Alert variant="destructive">
              <p>{errors.general.join(" ")}</p>
            </Alert>
          )}
          <UntrustedText>{tool.description || "No description."}</UntrustedText>
          <fieldset className="grid gap-2">
            <legend className="mb-1 text-sm font-medium">Risk category</legend>
            <p className="text-xs text-muted-foreground">
              Suggested from the server's annotations (an untrusted hint):{" "}
              <RiskBadge value={tool.suggested_risk} />
            </p>
            <div role="radiogroup" aria-label="Risk category" className="grid gap-1.5">
              {RISK_CATEGORIES.map((item) => {
                const id = `risk-${item.value}`;
                return (
                  <label
                    key={item.value}
                    htmlFor={id}
                    className={cn(
                      "flex cursor-pointer items-start gap-2.5 rounded-md border px-3 py-2 text-sm transition-colors hover:bg-accent",
                      risk === item.value && "border-primary/50 bg-primary/5",
                    )}
                  >
                    <input
                      id={id}
                      type="radio"
                      name="risk-category"
                      value={item.value}
                      checked={risk === item.value}
                      onChange={() => setRisk(item.value)}
                      className="mt-1 accent-primary"
                    />
                    <span className="grid gap-0.5">
                      <span className="font-medium">{item.label}</span>
                      <span className="text-xs text-muted-foreground">{item.description}</span>
                    </span>
                  </label>
                );
              })}
            </div>
          </fieldset>
          {risk === "internal_write" && (
            <div className="flex items-start gap-2">
              <Checkbox
                id="tool-approval-required"
                checked={approvalRequired}
                onCheckedChange={(value) => setApprovalRequired(value === true)}
                className="mt-0.5"
              />
              <div className="grid gap-0.5">
                <Label htmlFor="tool-approval-required" className="font-normal">
                  Require an approval for every call
                </Label>
                <p className="text-xs text-muted-foreground">
                  External writes, privileged, and destructive tools always need one.
                </p>
              </div>
            </div>
          )}
          <Alert variant={needsApproval ? "warning" : "info"}>
            <ShieldCheckIcon />
            <p data-testid="risk-explanation">
              <strong>{option.label}:</strong> {riskExplanation(risk, approvalRequired)}
            </p>
          </Alert>
          <div className="grid gap-4 sm:grid-cols-2">
            <FormField
              label="Output limit in bytes (optional)"
              errors={errors.max_output_bytes}
              hint="Default 16 KiB. Longer text is truncated."
            >
              {(props) => (
                <Input
                  {...props}
                  inputMode="numeric"
                  placeholder="16384"
                  value={maxOutput}
                  onChange={(event) => setMaxOutput(event.target.value)}
                />
              )}
            </FormField>
            <FormField
              label="Timeout in seconds (optional)"
              errors={errors.timeout_seconds}
              hint="Defaults to the server's timeout (at most 120 s per call)."
            >
              {(props) => (
                <Input
                  {...props}
                  inputMode="numeric"
                  placeholder="Server default"
                  value={timeout}
                  onChange={(event) => setTimeoutValue(event.target.value)}
                />
              )}
            </FormField>
          </div>
          <details className="text-sm">
            <summary className="cursor-pointer font-medium">Input schema</summary>
            <JsonBlock value={tool.input_schema} label="Input schema" className="mt-2" />
          </details>
          {Object.keys(tool.annotations).length > 0 && (
            <details className="text-sm">
              <summary className="cursor-pointer font-medium">
                Annotations (untrusted hints from the server)
              </summary>
              <JsonBlock value={tool.annotations} label="Annotations" className="mt-2" />
            </details>
          )}
          <div className="flex items-start gap-2 rounded-md border px-3 py-2">
            <Checkbox
              id="tool-enabled"
              checked={enabled}
              disabled={tool.missing}
              onCheckedChange={(value) => setEnabled(value === true)}
              className="mt-0.5"
            />
            <div className="grid gap-0.5">
              <Label htmlFor="tool-enabled" className="font-normal">
                Enable this tool
              </Label>
              <p className="text-xs text-muted-foreground">
                Enabling records you as the reviewer. Agents only see enabled tools.
              </p>
            </div>
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={mutation.isPending}>
              {mutation.isPending ? "Saving…" : enabled ? "Save and enable" : "Save review"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
