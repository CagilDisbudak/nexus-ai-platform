import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FlaskConicalIcon, KeyRoundIcon } from "lucide-react";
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
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { CLASSIFICATION_ORDER, KIND_OPTIONS, kindOption } from "@/features/models/labels";
import { isApiError } from "@/lib/api/errors";
import {
  gatewayApi,
  gatewayKeys,
  type Provider,
  type ProviderKind,
  type ProviderSettings,
} from "@/lib/api/gateway";
import type { DataClassification } from "@/lib/api/types";
import { CLASSIFICATION_LABELS } from "@/lib/permissions";
import { toastError, toastSuccess } from "@/lib/toast";

type FailureMode = NonNullable<ProviderSettings["failure_mode"]>;
type FailureError = NonNullable<ProviderSettings["failure_error"]>;

interface FormState {
  kind: ProviderKind;
  name: string;
  baseUrl: string;
  apiKey: string;
  clearApiKey: boolean;
  isLocal: boolean;
  classification: DataClassification;
  timeout: string;
  enabled: boolean;
  failureMode: FailureMode;
  failureCount: string;
  failureError: FailureError;
  latencyMs: string;
  chunkDelayMs: string;
  circuitThreshold: string;
  circuitReset: string;
}

function initialState(provider: Provider | null, kind: ProviderKind = "deterministic"): FormState {
  const option = kindOption(provider?.kind ?? kind);
  const settings = provider?.settings ?? {};
  return {
    kind: provider?.kind ?? kind,
    name: provider?.name ?? "",
    baseUrl: provider?.base_url ?? option.defaultBaseUrl ?? "",
    apiKey: "", // write-only: a stored key is never sent back to the browser
    clearApiKey: false,
    isLocal: provider?.is_local ?? option.local,
    classification: provider?.max_data_classification ?? (option.local ? "restricted" : "internal"),
    timeout: String(provider?.timeout_seconds ?? 60),
    enabled: provider?.enabled ?? true,
    failureMode: settings.failure_mode ?? "none",
    failureCount: String(settings.failure_count ?? 1),
    failureError: settings.failure_error ?? "unavailable",
    latencyMs: String(settings.latency_ms ?? 0),
    chunkDelayMs: String(settings.chunk_delay_ms ?? 15),
    circuitThreshold: settings.circuit_failure_threshold?.toString() ?? "",
    circuitReset: settings.circuit_reset_seconds?.toString() ?? "",
  };
}

function integer(value: string, min: number, max: number): number | null {
  const parsed = Number(value);
  return Number.isInteger(parsed) && parsed >= min && parsed <= max ? parsed : null;
}

export function ProviderFormDialog({
  open,
  onOpenChange,
  organizationId,
  provider,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  organizationId: string;
  /** Edit this provider; create a new one when null. */
  provider: Provider | null;
}) {
  const queryClient = useQueryClient();
  const [form, setForm] = useState<FormState>(() => initialState(provider));
  const [errors, setErrors] = useState<Record<string, string[]>>({});
  const [lastOpen, setLastOpen] = useState(open);
  if (open !== lastOpen) {
    // Reset the form whenever the dialog opens (state derived from props, without an effect).
    setLastOpen(open);
    if (open) {
      setForm(initialState(provider));
      setErrors({});
    }
  }
  const option = kindOption(form.kind);
  const editing = provider !== null;
  const set = <K extends keyof FormState>(key: K, value: FormState[K]) =>
    setForm((current) => ({ ...current, [key]: value }));

  const mutation = useMutation({
    mutationFn: (payload: { settings: ProviderSettings; timeout: number }) => {
      const common = {
        name: form.name.trim(),
        max_data_classification: form.classification,
        timeout_seconds: payload.timeout,
        settings: payload.settings,
        enabled: form.enabled,
        ...(form.kind === "openai_compatible" ? { is_local: form.isLocal } : {}),
        ...(form.kind !== "deterministic" ? { base_url: form.baseUrl.trim() || null } : {}),
      };
      const apiKey = form.apiKey.trim();
      if (editing) {
        return gatewayApi.updateProvider(organizationId, provider.id, {
          ...common,
          ...(apiKey ? { api_key: apiKey } : {}),
          ...(form.clearApiKey && !apiKey ? { clear_api_key: true } : {}),
        });
      }
      return gatewayApi.createProvider(organizationId, {
        ...common,
        kind: form.kind,
        ...(apiKey ? { api_key: apiKey } : {}),
      });
    },
    onSuccess: async (saved) => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: gatewayKeys.providers(organizationId) }),
        queryClient.invalidateQueries({ queryKey: gatewayKeys.models(organizationId) }),
      ]);
      toastSuccess(editing ? "Provider updated" : "Provider added", saved.name);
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
    const next: Record<string, string[]> = {};
    if (!form.name.trim()) next.name = ["Give the provider a name."];
    if (option.requiresBaseUrl && !form.baseUrl.trim())
      next.base_url = ["This provider needs a base URL."];
    if (form.baseUrl.trim() && !/^https?:\/\/[^\s/]+/i.test(form.baseUrl.trim()))
      next.base_url = ["Use an absolute http(s) URL."];
    const timeout = integer(form.timeout, 1, 600);
    if (timeout === null) next.timeout_seconds = ["Choose between 1 and 600 seconds."];
    const settings: ProviderSettings = {};
    if (form.circuitThreshold) {
      const value = integer(form.circuitThreshold, 1, 60_000);
      if (value === null) next.circuit_failure_threshold = ["Use a whole number from 1 to 60000."];
      else settings.circuit_failure_threshold = value;
    }
    if (form.circuitReset) {
      const value = integer(form.circuitReset, 1, 3600);
      if (value === null) next.circuit_reset_seconds = ["Use a whole number from 1 to 3600."];
      else settings.circuit_reset_seconds = value;
    }
    if (form.kind === "deterministic") {
      const count = integer(form.failureCount, 0, 60_000);
      const latency = integer(form.latencyMs, 0, 60_000);
      const chunkDelay = integer(form.chunkDelayMs, 0, 60_000);
      if (count === null) next.failure_count = ["Use a whole number between 0 and 60000."];
      if (latency === null) next.latency_ms = ["Use 0–60000 ms."];
      if (chunkDelay === null) next.chunk_delay_ms = ["Use 0–60000 ms."];
      Object.assign(settings, {
        failure_mode: form.failureMode,
        failure_error: form.failureError,
        failure_count: count ?? 1,
        latency_ms: latency ?? 0,
        chunk_delay_ms: chunkDelay ?? 15,
      });
    }
    setErrors(next);
    if (Object.keys(next).length === 0 && timeout !== null) mutation.mutate({ settings, timeout });
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90svh] max-w-2xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{editing ? `Edit ${provider.name}` : "Add model provider"}</DialogTitle>
          <DialogDescription>
            Credentials are encrypted at rest and never shown again. A provider only receives data
            up to its maximum classification, including on fallback.
          </DialogDescription>
        </DialogHeader>
        <form className="grid gap-4" onSubmit={submit} noValidate>
          <div className="grid gap-4 sm:grid-cols-2">
            <FormField label="Provider type" hint={option.description}>
              {(props) => (
                <Select
                  value={form.kind}
                  disabled={editing}
                  onValueChange={(value) => setForm(initialState(null, value as ProviderKind))}
                >
                  <SelectTrigger id={props.id} aria-describedby={props["aria-describedby"]}>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {KIND_OPTIONS.map((kind) => (
                      <SelectItem key={kind.value} value={kind.value}>
                        {kind.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )}
            </FormField>
            <FormField label="Name" errors={errors.name}>
              {(props) => (
                <Input
                  {...props}
                  placeholder={option.label}
                  value={form.name}
                  onChange={(event) => set("name", event.target.value)}
                />
              )}
            </FormField>
          </div>

          {form.kind !== "deterministic" && (
            <FormField
              label={option.requiresBaseUrl ? "Base URL" : "Base URL (optional)"}
              errors={errors.base_url}
              hint={
                option.local
                  ? "host.docker.internal reaches model servers on the machine running Docker."
                  : "Leave empty to use the provider's official endpoint."
              }
            >
              {(props) => (
                <Input
                  {...props}
                  className="font-mono text-[13px]"
                  placeholder={option.defaultBaseUrl ?? "https://"}
                  value={form.baseUrl}
                  onChange={(event) => set("baseUrl", event.target.value)}
                />
              )}
            </FormField>
          )}

          {option.acceptsApiKey && (
            <div className="grid gap-2">
              <FormField
                label={editing && provider.has_credential ? "Replace API key" : "API key"}
                errors={errors.api_key}
                hint={
                  editing && provider.has_credential
                    ? `A key ending in ${provider.credential_hint ?? "…"} is stored. Leave empty to keep it.`
                    : "Stored encrypted; it is never displayed again."
                }
              >
                {(props) => (
                  <Input
                    {...props}
                    type="password"
                    autoComplete="off"
                    placeholder={
                      editing && provider.has_credential
                        ? "Leave empty to keep the stored key"
                        : "sk-…"
                    }
                    value={form.apiKey}
                    onChange={(event) => set("apiKey", event.target.value)}
                  />
                )}
              </FormField>
              {editing && provider.has_credential && (
                <div className="flex items-center gap-2">
                  <Checkbox
                    id="clear-api-key"
                    checked={form.clearApiKey}
                    disabled={Boolean(form.apiKey.trim())}
                    onCheckedChange={(checked) => set("clearApiKey", checked === true)}
                  />
                  <Label htmlFor="clear-api-key" className="font-normal">
                    Remove the stored key
                  </Label>
                </div>
              )}
            </div>
          )}

          <div className="grid gap-4 sm:grid-cols-3">
            <FormField
              label="Max data classification"
              className="sm:col-span-2"
              hint="Workspaces above this classification can never route to this provider."
            >
              {(props) => (
                <Select
                  value={form.classification}
                  onValueChange={(value) => set("classification", value as DataClassification)}
                >
                  <SelectTrigger id={props.id} aria-describedby={props["aria-describedby"]}>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {CLASSIFICATION_ORDER.map((value) => (
                      <SelectItem key={value} value={value}>
                        Up to {CLASSIFICATION_LABELS[value]}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )}
            </FormField>
            <FormField label="Timeout (seconds)" errors={errors.timeout_seconds}>
              {(props) => (
                <Input
                  {...props}
                  type="number"
                  min={1}
                  max={600}
                  value={form.timeout}
                  onChange={(event) => set("timeout", event.target.value)}
                />
              )}
            </FormField>
          </div>

          <div className="flex flex-wrap gap-x-6 gap-y-2">
            <div className="flex items-center gap-2">
              <Checkbox
                id="provider-enabled"
                checked={form.enabled}
                onCheckedChange={(checked) => set("enabled", checked === true)}
              />
              <Label htmlFor="provider-enabled" className="font-normal">
                Enabled
              </Label>
            </div>
            {form.kind === "openai_compatible" && (
              <div className="flex items-center gap-2">
                <Checkbox
                  id="provider-local"
                  checked={form.isLocal}
                  onCheckedChange={(checked) => set("isLocal", checked === true)}
                />
                <Label htmlFor="provider-local" className="font-normal">
                  Runs inside our network (counts as local)
                </Label>
              </div>
            )}
          </div>

          <fieldset className="grid gap-3 rounded-lg border p-3">
            <legend className="px-1 text-sm font-medium">Circuit breaker</legend>
            <div className="grid gap-4 sm:grid-cols-2">
              <FormField
                label="Failures before opening"
                errors={errors.circuit_failure_threshold}
                hint="Empty uses the gateway default (3)."
              >
                {(props) => (
                  <Input
                    {...props}
                    type="number"
                    min={1}
                    value={form.circuitThreshold}
                    onChange={(event) => set("circuitThreshold", event.target.value)}
                  />
                )}
              </FormField>
              <FormField
                label="Reset after (seconds)"
                errors={errors.circuit_reset_seconds}
                hint="Empty uses the gateway default (30)."
              >
                {(props) => (
                  <Input
                    {...props}
                    type="number"
                    min={1}
                    value={form.circuitReset}
                    onChange={(event) => set("circuitReset", event.target.value)}
                  />
                )}
              </FormField>
            </div>
          </fieldset>

          {form.kind === "deterministic" && (
            <fieldset className="grid gap-3 rounded-lg border border-warning/40 p-3">
              <legend className="flex items-center gap-1.5 px-1 text-sm font-medium">
                <FlaskConicalIcon className="size-4 text-warning" /> Fault injection
              </legend>
              <Alert variant="warning" className="py-2 text-xs">
                <p>
                  Simulates provider outages to demonstrate retries, circuit breaking, and fallback.
                  The provider never performs AI inference.
                </p>
              </Alert>
              <div className="grid gap-4 sm:grid-cols-3">
                <FormField label="Failure mode">
                  {(props) => (
                    <Select
                      value={form.failureMode}
                      onValueChange={(value) => set("failureMode", value as FailureMode)}
                    >
                      <SelectTrigger id={props.id}>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="none">None (healthy)</SelectItem>
                        <SelectItem value="always">Always fail (outage)</SelectItem>
                        <SelectItem value="first_n">Fail the first N calls</SelectItem>
                        <SelectItem value="every_nth">Fail every Nth call</SelectItem>
                      </SelectContent>
                    </Select>
                  )}
                </FormField>
                <FormField label="N (failure count)" errors={errors.failure_count}>
                  {(props) => (
                    <Input
                      {...props}
                      type="number"
                      min={0}
                      value={form.failureCount}
                      onChange={(event) => set("failureCount", event.target.value)}
                    />
                  )}
                </FormField>
                <FormField label="Error to simulate">
                  {(props) => (
                    <Select
                      value={form.failureError}
                      onValueChange={(value) => set("failureError", value as FailureError)}
                    >
                      <SelectTrigger id={props.id}>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="unavailable">Unavailable (503)</SelectItem>
                        <SelectItem value="timeout">Timeout</SelectItem>
                        <SelectItem value="rate_limit">Rate limit (429)</SelectItem>
                        <SelectItem value="auth">Authentication failure</SelectItem>
                      </SelectContent>
                    </Select>
                  )}
                </FormField>
                <FormField label="Added latency (ms)" errors={errors.latency_ms}>
                  {(props) => (
                    <Input
                      {...props}
                      type="number"
                      min={0}
                      value={form.latencyMs}
                      onChange={(event) => set("latencyMs", event.target.value)}
                    />
                  )}
                </FormField>
                <FormField label="Stream chunk delay (ms)" errors={errors.chunk_delay_ms}>
                  {(props) => (
                    <Input
                      {...props}
                      type="number"
                      min={0}
                      value={form.chunkDelayMs}
                      onChange={(event) => set("chunkDelayMs", event.target.value)}
                    />
                  )}
                </FormField>
              </div>
            </fieldset>
          )}

          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={mutation.isPending}>
              <KeyRoundIcon />{" "}
              {mutation.isPending ? "Saving…" : editing ? "Save changes" : "Add provider"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
