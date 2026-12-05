import { useMutation, useQueryClient } from "@tanstack/react-query";
import { BoxIcon } from "lucide-react";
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
import {
  ALIAS_PATTERN,
  COST_BASIS_HINTS,
  COST_BASIS_LABELS,
  DECIMAL_PATTERN,
  REASONING_LABELS,
  suggestAlias,
  trimDecimal,
} from "@/features/models/labels";
import { isApiError } from "@/lib/api/errors";
import {
  type CostBasis,
  type DiscoveredModel,
  gatewayApi,
  gatewayKeys,
  type ModelDeployment,
  type ModelInput,
  type ModelUpdateInput,
  type Provider,
  type ReasoningEffort,
} from "@/lib/api/gateway";
import { toastError, toastSuccess } from "@/lib/toast";

type Basis = CostBasis | "auto";
type Reasoning = ReasoningEffort | "default";

interface FormState {
  providerId: string;
  alias: string;
  providerModel: string;
  displayName: string;
  /** Create only: let the gateway detect capabilities from its model catalog. */
  detect: boolean;
  streaming: boolean;
  tools: boolean;
  structured: boolean;
  vision: boolean;
  contextWindow: string;
  maxOutput: string;
  inputCost: string;
  outputCost: string;
  costBasis: Basis;
  quality: string;
  priority: string;
  maxRetries: string;
  rpmLimit: string;
  reasoning: Reasoning;
  approved: boolean;
  enabled: boolean;
}

/** Open the dialog for a new model, optionally prefilled from provider discovery. */
export interface ModelPreset {
  providerId: string;
  discovered?: DiscoveredModel;
}

function initialState(model: ModelDeployment | null, preset: ModelPreset | null): FormState {
  if (model) {
    return {
      providerId: model.provider.id,
      alias: model.alias,
      providerModel: model.provider_model,
      displayName: model.display_name,
      detect: false,
      streaming: model.supports_streaming,
      tools: model.supports_tools,
      structured: model.supports_structured_output,
      vision: model.supports_vision,
      contextWindow: String(model.context_window),
      maxOutput: String(model.max_output_tokens),
      inputCost: trimDecimal(model.input_cost_per_million),
      outputCost: trimDecimal(model.output_cost_per_million),
      costBasis: model.cost_basis,
      quality: String(model.quality_score),
      priority: String(model.priority),
      maxRetries: String(model.max_retries),
      rpmLimit: model.rpm_limit?.toString() ?? "",
      reasoning: model.default_reasoning_effort ?? "default",
      approved: model.approved,
      enabled: model.enabled,
    };
  }
  const found = preset?.discovered;
  return {
    providerId: preset?.providerId ?? "",
    alias: found ? suggestAlias(found.provider_model) : "",
    providerModel: found?.provider_model ?? "",
    displayName: found?.display_name ?? "",
    detect: !found,
    streaming: found?.supports_streaming ?? true,
    tools: found?.supports_tools ?? false,
    structured: found?.supports_structured_output ?? false,
    vision: found?.supports_vision ?? false,
    contextWindow: found?.context_window?.toString() ?? "",
    maxOutput: found?.max_output_tokens?.toString() ?? "",
    inputCost: found?.input_cost_per_million ? trimDecimal(found.input_cost_per_million) : "",
    outputCost: found?.output_cost_per_million ? trimDecimal(found.output_cost_per_million) : "",
    costBasis: "auto",
    quality: "50",
    priority: "100",
    maxRetries: "2",
    rpmLimit: "",
    reasoning: "default",
    approved: true,
    enabled: true,
  };
}

function wholeNumber(value: string, min: number, max: number): number | null {
  const parsed = Number(value);
  return value.trim() !== "" && Number.isInteger(parsed) && parsed >= min && parsed <= max
    ? parsed
    : null;
}

type Errors = Record<string, string[]>;

interface Parsed {
  contextWindow?: number;
  maxOutput?: number;
  quality: number;
  priority: number;
  maxRetries: number;
  rpmLimit?: number;
}

/** Validate the form; numbers left empty stay undefined (the gateway detects or defaults them). */
function validate(form: FormState, model: ModelDeployment | null): [Errors, Parsed] {
  const errors: Errors = {};
  const editing = model !== null;
  const optional = (
    key: string,
    value: string,
    min: number,
    max: number,
    message: string,
  ): number | undefined => {
    if (value.trim() === "") {
      if (editing && key !== "rpm_limit") errors[key] = ["Enter a value."];
      return undefined;
    }
    const parsed = wholeNumber(value, min, max);
    if (parsed === null) errors[key] = [message];
    return parsed ?? undefined;
  };
  const required = (key: string, value: string, min: number, max: number) => {
    const parsed = wholeNumber(value, min, max);
    if (parsed === null)
      errors[key] = [`Use a whole number from ${min} to ${max.toLocaleString("en")}.`];
    return parsed ?? min;
  };

  if (!editing) {
    if (!form.providerId) errors.provider_id = ["Choose a provider."];
    if (!form.alias.trim()) errors.alias = ["Enter an alias."];
    else if (!ALIAS_PATTERN.test(form.alias.trim()))
      errors.alias = [
        "Use up to 64 lowercase letters, digits, dots, dashes, or underscores, starting and ending with a letter or digit.",
      ];
  }
  if (!form.providerModel.trim())
    errors.provider_model = ["Enter the model name the provider uses."];
  else if (form.providerModel.trim().length > 200)
    errors.provider_model = ["Use at most 200 characters."];
  if (editing && !form.displayName.trim()) errors.display_name = ["Enter a display name."];
  if (form.displayName.trim().length > 120) errors.display_name = ["Use at most 120 characters."];
  for (const [key, value] of [
    ["input_cost_per_million", form.inputCost],
    ["output_cost_per_million", form.outputCost],
  ] as const) {
    if (value.trim() === "") {
      if (editing) errors[key] = ["Enter a price (0 for free)."];
    } else if (!DECIMAL_PATTERN.test(value.trim())) {
      errors[key] = ["Use a non-negative amount with up to 8 decimals."];
    }
  }
  const parsed: Parsed = {
    contextWindow: optional(
      "context_window",
      form.contextWindow,
      256,
      10_000_000,
      "Use 256 to 10,000,000 tokens.",
    ),
    maxOutput: optional(
      "max_output_tokens",
      form.maxOutput,
      1,
      1_000_000,
      "Use 1 to 1,000,000 tokens.",
    ),
    rpmLimit: optional(
      "rpm_limit",
      form.rpmLimit,
      1,
      100_000,
      "Use 1 to 100,000 requests per minute.",
    ),
    quality: required("quality_score", form.quality, 0, 100),
    priority: required("priority", form.priority, 0, 10_000),
    maxRetries: required("max_retries", form.maxRetries, 0, 5),
  };
  return [errors, parsed];
}

function createBody(form: FormState, parsed: Parsed): ModelInput {
  return {
    provider_id: form.providerId,
    alias: form.alias.trim(),
    provider_model: form.providerModel.trim(),
    ...(form.displayName.trim() ? { display_name: form.displayName.trim() } : {}),
    ...(form.detect
      ? {}
      : {
          supports_streaming: form.streaming,
          supports_tools: form.tools,
          supports_structured_output: form.structured,
          supports_vision: form.vision,
        }),
    ...(parsed.contextWindow !== undefined ? { context_window: parsed.contextWindow } : {}),
    ...(parsed.maxOutput !== undefined ? { max_output_tokens: parsed.maxOutput } : {}),
    ...(form.inputCost.trim() ? { input_cost_per_million: form.inputCost.trim() } : {}),
    ...(form.outputCost.trim() ? { output_cost_per_million: form.outputCost.trim() } : {}),
    ...(form.costBasis !== "auto" ? { cost_basis: form.costBasis } : {}),
    quality_score: parsed.quality,
    priority: parsed.priority,
    max_retries: parsed.maxRetries,
    ...(parsed.rpmLimit !== undefined ? { rpm_limit: parsed.rpmLimit } : {}),
    // Omitted unless chosen: the provider's own default applies.
    ...(form.reasoning !== "default" ? { default_reasoning_effort: form.reasoning } : {}),
    approved: form.approved,
    enabled: form.enabled,
  };
}

/** Only the fields that changed, so the audit trail records real changes. */
function updateBody(form: FormState, parsed: Parsed, model: ModelDeployment): ModelUpdateInput {
  const changes: ModelUpdateInput = {};
  if (form.displayName.trim() !== model.display_name)
    changes.display_name = form.displayName.trim();
  if (form.providerModel.trim() !== model.provider_model)
    changes.provider_model = form.providerModel.trim();
  if (form.streaming !== model.supports_streaming) changes.supports_streaming = form.streaming;
  if (form.tools !== model.supports_tools) changes.supports_tools = form.tools;
  if (form.structured !== model.supports_structured_output)
    changes.supports_structured_output = form.structured;
  if (form.vision !== model.supports_vision) changes.supports_vision = form.vision;
  if (parsed.contextWindow !== undefined && parsed.contextWindow !== model.context_window)
    changes.context_window = parsed.contextWindow;
  if (parsed.maxOutput !== undefined && parsed.maxOutput !== model.max_output_tokens)
    changes.max_output_tokens = parsed.maxOutput;
  if (trimDecimal(form.inputCost.trim()) !== trimDecimal(model.input_cost_per_million))
    changes.input_cost_per_million = form.inputCost.trim();
  if (trimDecimal(form.outputCost.trim()) !== trimDecimal(model.output_cost_per_million))
    changes.output_cost_per_million = form.outputCost.trim();
  if (form.costBasis !== "auto" && form.costBasis !== model.cost_basis)
    changes.cost_basis = form.costBasis;
  if (parsed.quality !== model.quality_score) changes.quality_score = parsed.quality;
  if (parsed.priority !== model.priority) changes.priority = parsed.priority;
  if (parsed.maxRetries !== model.max_retries) changes.max_retries = parsed.maxRetries;
  // An emptied RPM limit or "Provider default" sends null, which clears the stored value.
  const rpmLimit = parsed.rpmLimit ?? null;
  if (rpmLimit !== model.rpm_limit) changes.rpm_limit = rpmLimit;
  const reasoning = form.reasoning === "default" ? null : form.reasoning;
  if (reasoning !== (model.default_reasoning_effort ?? null))
    changes.default_reasoning_effort = reasoning;
  if (form.approved !== model.approved) changes.approved = form.approved;
  if (form.enabled !== model.enabled) changes.enabled = form.enabled;
  return changes;
}

function CheckboxField({
  id,
  label,
  checked,
  onChange,
}: {
  id: string;
  label: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
}) {
  return (
    <div className="flex items-center gap-2">
      <Checkbox id={id} checked={checked} onCheckedChange={(value) => onChange(value === true)} />
      <Label htmlFor={id} className="font-normal">
        {label}
      </Label>
    </div>
  );
}

export function ModelFormDialog({
  open,
  onOpenChange,
  organizationId,
  providers,
  model,
  preset = null,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  organizationId: string;
  providers: Provider[];
  /** Edit this model; create a new one when null. */
  model: ModelDeployment | null;
  preset?: ModelPreset | null;
}) {
  const queryClient = useQueryClient();
  const [form, setForm] = useState<FormState>(() => initialState(model, preset));
  const [errors, setErrors] = useState<Errors>({});
  const [lastOpen, setLastOpen] = useState(open);
  if (open !== lastOpen) {
    // Reset whenever the dialog opens (state derived from props, without an effect).
    setLastOpen(open);
    if (open) {
      setForm(initialState(model, preset));
      setErrors({});
    }
  }
  const editing = model !== null;
  const provider = providers.find((item) => item.id === form.providerId);
  const set = <K extends keyof FormState>(key: K, value: FormState[K]) =>
    setForm((current) => ({ ...current, [key]: value }));

  const mutation = useMutation({
    mutationFn: async (parsed: Parsed): Promise<ModelDeployment | null> => {
      if (!editing) return gatewayApi.createModel(organizationId, createBody(form, parsed));
      const changes = updateBody(form, parsed, model);
      if (Object.keys(changes).length === 0) return null;
      return gatewayApi.updateModel(organizationId, model.id, changes);
    },
    onSuccess: async (saved) => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: gatewayKeys.models(organizationId) }),
        queryClient.invalidateQueries({ queryKey: gatewayKeys.providers(organizationId) }),
        queryClient.invalidateQueries({ queryKey: ["workspaces"] }),
      ]);
      if (saved) toastSuccess(editing ? "Model updated" : "Model added", saved.alias);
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
    const [next, parsed] = validate(form, model);
    setErrors(next);
    if (Object.keys(next).length === 0) mutation.mutate(parsed);
  }

  const numberInput = (
    key: keyof FormState,
    props: { id: string; "aria-invalid": boolean; "aria-describedby"?: string },
    placeholder?: string,
  ) => (
    <Input
      {...props}
      inputMode="numeric"
      placeholder={placeholder}
      value={String(form[key])}
      onChange={(event) => set(key, event.target.value as never)}
    />
  );
  const autoPlaceholder = editing ? undefined : "Auto";

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90svh] max-w-2xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{editing ? `Edit ${model.alias}` : "Add model"}</DialogTitle>
          <DialogDescription>
            Workspaces call models by alias. Routing, fallback, budgets, and data classification are
            enforced by the gateway for every request.
          </DialogDescription>
        </DialogHeader>
        <form className="grid gap-4" onSubmit={submit} noValidate>
          <div className="grid gap-4 sm:grid-cols-2">
            {editing ? (
              <div className="grid gap-1.5">
                <span className="text-sm font-medium">Provider</span>
                <p className="flex h-9 items-center text-sm text-muted-foreground">
                  {model.provider.name}
                </p>
              </div>
            ) : (
              <FormField label="Provider" errors={errors.provider_id}>
                {(props) => (
                  <Select
                    value={form.providerId}
                    onValueChange={(value) => set("providerId", value)}
                  >
                    <SelectTrigger
                      id={props.id}
                      aria-invalid={props["aria-invalid"]}
                      aria-describedby={props["aria-describedby"]}
                    >
                      <SelectValue placeholder="Choose a provider" />
                    </SelectTrigger>
                    <SelectContent>
                      {providers.map((item) => (
                        <SelectItem key={item.id} value={item.id}>
                          {item.name} · {item.kind_label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                )}
              </FormField>
            )}
            <FormField
              label="Alias"
              errors={errors.alias}
              hint={
                editing ? "Aliases cannot be changed." : "The name workspaces use, e.g. qwen3-8b."
              }
            >
              {(props) => (
                <Input
                  {...props}
                  className="font-mono text-[13px]"
                  disabled={editing}
                  value={form.alias}
                  onChange={(event) => set("alias", event.target.value)}
                />
              )}
            </FormField>
            <FormField
              label="Provider model"
              errors={errors.provider_model}
              hint={
                provider?.kind === "deterministic"
                  ? "Any name works; the deterministic provider simulates every model."
                  : "The model identifier the provider expects."
              }
            >
              {(props) => (
                <Input
                  {...props}
                  className="font-mono text-[13px]"
                  value={form.providerModel}
                  onChange={(event) => set("providerModel", event.target.value)}
                />
              )}
            </FormField>
            <FormField
              label={editing ? "Display name" : "Display name (optional)"}
              errors={errors.display_name}
            >
              {(props) => (
                <Input
                  {...props}
                  placeholder={form.providerModel || undefined}
                  value={form.displayName}
                  onChange={(event) => set("displayName", event.target.value)}
                />
              )}
            </FormField>
          </div>

          <fieldset className="grid gap-3 rounded-lg border p-3">
            <legend className="px-1 text-sm font-medium">Capabilities and limits</legend>
            {!editing && (
              <CheckboxField
                id="model-detect"
                label="Detect capabilities automatically"
                checked={form.detect}
                onChange={(checked) => set("detect", checked)}
              />
            )}
            {form.detect ? (
              <p className="text-xs text-muted-foreground">
                The gateway uses its model catalog when it knows this model; unknown models start
                with streaming only. You can edit capabilities after adding the model.
              </p>
            ) : (
              <div className="grid gap-2 sm:grid-cols-2">
                <CheckboxField
                  id="model-streaming"
                  label="Streaming"
                  checked={form.streaming}
                  onChange={(checked) => set("streaming", checked)}
                />
                <CheckboxField
                  id="model-tools"
                  label="Tool calling"
                  checked={form.tools}
                  onChange={(checked) => set("tools", checked)}
                />
                <CheckboxField
                  id="model-structured"
                  label="Structured output (JSON schema)"
                  checked={form.structured}
                  onChange={(checked) => set("structured", checked)}
                />
                <CheckboxField
                  id="model-vision"
                  label="Vision (image input)"
                  checked={form.vision}
                  onChange={(checked) => set("vision", checked)}
                />
              </div>
            )}
            <div className="grid gap-4 sm:grid-cols-2">
              <FormField label="Context window (tokens)" errors={errors.context_window}>
                {(props) => numberInput("contextWindow", props, autoPlaceholder)}
              </FormField>
              <FormField label="Max output tokens" errors={errors.max_output_tokens}>
                {(props) => numberInput("maxOutput", props, autoPlaceholder)}
              </FormField>
            </div>
          </fieldset>

          <fieldset className="grid gap-3 rounded-lg border p-3">
            <legend className="px-1 text-sm font-medium">Pricing (USD per 1M tokens)</legend>
            <div className="grid gap-4 sm:grid-cols-3">
              <FormField label="Input" errors={errors.input_cost_per_million}>
                {(props) => (
                  <Input
                    {...props}
                    inputMode="decimal"
                    placeholder={autoPlaceholder}
                    value={form.inputCost}
                    onChange={(event) => set("inputCost", event.target.value)}
                  />
                )}
              </FormField>
              <FormField label="Output" errors={errors.output_cost_per_million}>
                {(props) => (
                  <Input
                    {...props}
                    inputMode="decimal"
                    placeholder={autoPlaceholder}
                    value={form.outputCost}
                    onChange={(event) => set("outputCost", event.target.value)}
                  />
                )}
              </FormField>
              <FormField label="Cost basis">
                {(props) => (
                  <Select
                    value={form.costBasis}
                    onValueChange={(value) => set("costBasis", value as Basis)}
                  >
                    <SelectTrigger id={props.id}>
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {!editing && <SelectItem value="auto">Automatic</SelectItem>}
                      {(Object.keys(COST_BASIS_LABELS) as CostBasis[]).map((basis) => (
                        <SelectItem key={basis} value={basis}>
                          {COST_BASIS_LABELS[basis]}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                )}
              </FormField>
            </div>
            <p className="text-xs text-muted-foreground">
              {form.costBasis === "auto"
                ? "Priced local models are recorded as an operational estimate, priced external models as a provider price."
                : COST_BASIS_HINTS[form.costBasis]}
            </p>
          </fieldset>

          <fieldset className="grid gap-3 rounded-lg border p-3">
            <legend className="px-1 text-sm font-medium">Routing</legend>
            <div className="grid gap-4 sm:grid-cols-3">
              <FormField
                label="Priority"
                errors={errors.priority}
                hint="Lower runs first with the priority strategy."
              >
                {(props) => numberInput("priority", props)}
              </FormField>
              <FormField
                label="Quality score"
                errors={errors.quality_score}
                hint="0–100, your rating."
              >
                {(props) => numberInput("quality", props)}
              </FormField>
              <FormField
                label="Retries"
                errors={errors.max_retries}
                hint="0–5 on transient errors."
              >
                {(props) => numberInput("maxRetries", props)}
              </FormField>
              <FormField
                label="RPM limit (optional)"
                errors={errors.rpm_limit}
                hint="Requests per minute across the organization."
              >
                {(props) => numberInput("rpmLimit", props, "No limit")}
              </FormField>
              <FormField
                label="Default reasoning effort"
                className="sm:col-span-2"
                errors={errors.default_reasoning_effort}
                hint="For reasoning models. Off disables hidden reasoning; reasoning text is never returned."
              >
                {(props) => (
                  <Select
                    value={form.reasoning}
                    onValueChange={(value) => set("reasoning", value as Reasoning)}
                  >
                    <SelectTrigger
                      id={props.id}
                      aria-invalid={props["aria-invalid"]}
                      aria-describedby={props["aria-describedby"]}
                    >
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="default">Provider default</SelectItem>
                      {(Object.keys(REASONING_LABELS) as ReasoningEffort[]).map((effort) => (
                        <SelectItem key={effort} value={effort}>
                          {REASONING_LABELS[effort]}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                )}
              </FormField>
            </div>
            <div className="flex flex-wrap gap-x-6 gap-y-2">
              <CheckboxField
                id="model-approved"
                label="Approved for use"
                checked={form.approved}
                onChange={(checked) => set("approved", checked)}
              />
              <CheckboxField
                id="model-enabled"
                label="Enabled"
                checked={form.enabled}
                onChange={(checked) => set("enabled", checked)}
              />
            </div>
          </fieldset>

          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={mutation.isPending}>
              <BoxIcon /> {mutation.isPending ? "Saving…" : editing ? "Save changes" : "Add model"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
