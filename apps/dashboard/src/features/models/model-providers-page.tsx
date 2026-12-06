import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BoxIcon,
  CircleAlertIcon,
  CircleCheckIcon,
  CpuIcon,
  FlaskConicalIcon,
  PencilIcon,
  PlugZapIcon,
  PlusIcon,
  SearchIcon,
  ShieldAlertIcon,
  Trash2Icon,
  TriangleAlertIcon,
} from "lucide-react";
import { useState } from "react";

import { ClassificationBadge } from "@/components/common/badges";
import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { Mono } from "@/components/common/mono";
import { PageHeader } from "@/components/common/page-header";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/common/states";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { CapabilityBadges } from "@/features/models/capability-badges";
import { DiscoverModelsDialog } from "@/features/models/discover-models-dialog";
import {
  CircuitBadge,
  CostBasisBadge,
  LocalityBadge,
  SimulatedBadge,
} from "@/features/models/gateway-badges";
import {
  formatMs,
  formatPricing,
  formatTokens,
  kindOption,
  OUTCOME_LABELS,
  REASONING_LABELS,
} from "@/features/models/labels";
import { ModelFormDialog, type ModelPreset } from "@/features/models/model-form-dialog";
import { ProviderFormDialog } from "@/features/models/provider-form-dialog";
import { useOrg } from "@/features/organizations/org-context";
import { describeError } from "@/lib/api/errors";
import {
  gatewayApi,
  gatewayKeys,
  type ModelDeployment,
  type Provider,
  type ProviderSettings,
} from "@/lib/api/gateway";
import { toastError, toastSuccess } from "@/lib/toast";

const FAILURE_ERRORS: Record<NonNullable<ProviderSettings["failure_error"]>, string> = {
  unavailable: "outage",
  timeout: "timeout",
  rate_limit: "rate limit",
  auth: "authentication failure",
};

/** Human summary of the deterministic provider's fault injection, or null when healthy. */
function faultSummary(settings: ProviderSettings): string | null {
  const mode = settings.failure_mode ?? "none";
  if (mode === "none") return null;
  const error = FAILURE_ERRORS[settings.failure_error ?? "unavailable"];
  const count = settings.failure_count ?? 1;
  if (mode === "always") return `Every call fails (simulated ${error}).`;
  if (mode === "first_n")
    return `The first ${count} call${count === 1 ? "" : "s"} fail (simulated ${error}).`;
  return `Every call number divisible by ${count} fails (simulated ${error}).`;
}

function ProviderCard({
  provider,
  organizationId,
  canConfigure,
  onEdit,
  onDelete,
  onDiscover,
}: {
  provider: Provider;
  organizationId: string;
  canConfigure: boolean;
  onEdit: () => void;
  onDelete: () => void;
  onDiscover: () => void;
}) {
  const queryClient = useQueryClient();
  const option = kindOption(provider.kind);
  const faults = provider.simulated ? faultSummary(provider.settings) : null;
  const test = useMutation({
    mutationFn: () => gatewayApi.testProvider(organizationId, provider.id),
    onSettled: () =>
      queryClient.invalidateQueries({ queryKey: gatewayKeys.providers(organizationId) }),
  });

  return (
    <Card>
      <CardHeader className="pb-2">
        <div className="min-w-0 space-y-1">
          <CardTitle className="truncate">{provider.name}</CardTitle>
          <p className="text-xs text-muted-foreground">{provider.kind_label}</p>
        </div>
        <CircuitBadge circuit={provider.circuit} />
      </CardHeader>
      <CardContent className="grid gap-3">
        <div className="flex flex-wrap gap-1.5">
          {provider.simulated && <SimulatedBadge />}
          <LocalityBadge local={provider.is_local} />
          <span className="flex items-center gap-1 text-xs text-muted-foreground">
            up to <ClassificationBadge value={provider.max_data_classification} />
          </span>
          {!provider.enabled && <Badge variant="outline">Disabled</Badge>}
        </div>
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
          <dt className="text-muted-foreground">Endpoint</dt>
          <dd className="min-w-0 truncate">
            {provider.base_url ? (
              <Mono>{provider.base_url}</Mono>
            ) : (
              <span className="text-muted-foreground">
                {provider.simulated ? "Built into the gateway" : "Official endpoint"}
              </span>
            )}
          </dd>
          <dt className="text-muted-foreground">Credential</dt>
          <dd>
            {provider.has_credential ? (
              <span>
                API key <Mono>{provider.credential_hint ?? "…"}</Mono>
              </span>
            ) : (
              <span className="text-muted-foreground">
                {option.acceptsApiKey ? "No API key stored" : "Not required"}
              </span>
            )}
          </dd>
          <dt className="text-muted-foreground">Timeout</dt>
          <dd className="tabular-nums">{provider.timeout_seconds} s</dd>
          <dt className="text-muted-foreground">Models</dt>
          <dd className="tabular-nums">{provider.model_count}</dd>
        </dl>
        {!provider.verified_integration && (
          <p className="flex items-start gap-1.5 text-xs text-muted-foreground">
            <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0 text-warning" />
            Not live-verified: this integration is implemented but has not been tested against the
            real service.
          </p>
        )}
        {faults && (
          <p className="flex items-start gap-1.5 text-xs text-warning">
            <FlaskConicalIcon className="mt-0.5 size-3.5 shrink-0" />
            Fault injection: {faults}
          </p>
        )}
        {provider.circuit?.state === "open" && provider.circuit.last_failure && (
          <p className="text-xs text-destructive">
            Last failure:{" "}
            {OUTCOME_LABELS[provider.circuit.last_failure] ?? provider.circuit.last_failure}
          </p>
        )}
        {test.isSuccess && (
          <Alert variant={test.data.reachable ? "default" : "destructive"} className="py-2 text-xs">
            {test.data.reachable ? (
              <CircleCheckIcon className="text-success" />
            ) : (
              <CircleAlertIcon />
            )}
            <div>
              <p className="font-medium">
                {test.data.reachable
                  ? `Reachable · ${formatMs(test.data.latency_ms)} · ${test.data.models_found} model${test.data.models_found === 1 ? "" : "s"} found`
                  : "Not reachable"}
              </p>
              <p className="text-muted-foreground">{test.data.detail}</p>
            </div>
          </Alert>
        )}
        {test.isError && (
          <Alert variant="destructive" className="py-2 text-xs">
            <CircleAlertIcon />
            <div>
              <p className="font-medium">{describeError(test.error).title}</p>
              <p className="text-muted-foreground">{describeError(test.error).description}</p>
            </div>
          </Alert>
        )}
      </CardContent>
      {canConfigure && (
        <CardFooter className="mt-auto flex-wrap">
          <Button
            size="sm"
            variant="outline"
            disabled={test.isPending}
            aria-label={`Test connection to ${provider.name}`}
            onClick={() => test.mutate()}
          >
            <PlugZapIcon /> {test.isPending ? "Testing…" : "Test connection"}
          </Button>
          <Button
            size="sm"
            variant="outline"
            aria-label={`Discover models on ${provider.name}`}
            onClick={onDiscover}
          >
            <SearchIcon /> Discover models
          </Button>
          <span className="flex-1" />
          <Button
            size="icon-sm"
            variant="ghost"
            aria-label={`Edit ${provider.name}`}
            onClick={onEdit}
          >
            <PencilIcon />
          </Button>
          <Button
            size="icon-sm"
            variant="ghost"
            className="text-destructive"
            aria-label={`Delete ${provider.name}`}
            onClick={onDelete}
          >
            <Trash2Icon />
          </Button>
        </CardFooter>
      )}
    </Card>
  );
}

function ModelsTable({
  models,
  canConfigure,
  onEdit,
  onDelete,
}: {
  models: ModelDeployment[];
  canConfigure: boolean;
  onEdit: (model: ModelDeployment) => void;
  onDelete: (model: ModelDeployment) => void;
}) {
  return (
    <Table>
      <TableHeader>
        <TableRow className="hover:bg-transparent">
          <TableHead>Alias</TableHead>
          <TableHead>Provider</TableHead>
          <TableHead>Capabilities</TableHead>
          <TableHead>Context</TableHead>
          <TableHead>Pricing (per 1M tokens)</TableHead>
          <TableHead className="text-right">Priority</TableHead>
          <TableHead className="text-right">Quality</TableHead>
          <TableHead>Status</TableHead>
          {canConfigure && (
            <TableHead className="w-20">
              <span className="sr-only">Actions</span>
            </TableHead>
          )}
        </TableRow>
      </TableHeader>
      <TableBody>
        {models.map((model) => (
          <TableRow key={model.id}>
            <TableCell>
              <p className="font-mono text-[13px] font-medium">{model.alias}</p>
              <p className="max-w-56 truncate text-xs text-muted-foreground">
                {model.display_name}
                {model.display_name !== model.provider_model && ` · ${model.provider_model}`}
              </p>
              {model.default_reasoning_effort && (
                <p className="text-xs text-muted-foreground">
                  Reasoning: {REASONING_LABELS[model.default_reasoning_effort]}
                </p>
              )}
            </TableCell>
            <TableCell>
              <p className="whitespace-nowrap">{model.provider.name}</p>
              <div className="mt-1 flex flex-wrap gap-1">
                {model.simulated && <SimulatedBadge />}
                <LocalityBadge local={model.provider.is_local} />
              </div>
            </TableCell>
            <TableCell>
              <CapabilityBadges
                streaming={model.supports_streaming}
                tools={model.supports_tools}
                structured={model.supports_structured_output}
                vision={model.supports_vision}
              />
            </TableCell>
            <TableCell className="whitespace-nowrap tabular-nums">
              {formatTokens(model.context_window)}
              <p className="text-xs text-muted-foreground">
                max out {formatTokens(model.max_output_tokens)}
              </p>
            </TableCell>
            <TableCell>
              <p className="whitespace-nowrap tabular-nums">
                {formatPricing(model.input_cost_per_million, model.output_cost_per_million)}
              </p>
              <div className="mt-1">
                <CostBasisBadge basis={model.cost_basis} />
              </div>
            </TableCell>
            <TableCell className="text-right tabular-nums">{model.priority}</TableCell>
            <TableCell className="text-right tabular-nums">{model.quality_score}</TableCell>
            <TableCell>
              <div className="flex flex-wrap gap-1">
                {model.enabled && model.provider.enabled ? (
                  <Badge variant="success">Enabled</Badge>
                ) : (
                  <Badge variant="outline">
                    {model.enabled ? "Provider disabled" : "Disabled"}
                  </Badge>
                )}
                {model.approved ? (
                  <Badge variant="secondary">Approved</Badge>
                ) : (
                  <Badge variant="warning">Not approved</Badge>
                )}
                {model.rpm_limit !== null && <Badge variant="outline">{model.rpm_limit} RPM</Badge>}
              </div>
            </TableCell>
            {canConfigure && (
              <TableCell className="text-right whitespace-nowrap">
                <Button
                  size="icon-sm"
                  variant="ghost"
                  aria-label={`Edit model ${model.alias}`}
                  onClick={() => onEdit(model)}
                >
                  <PencilIcon />
                </Button>
                <Button
                  size="icon-sm"
                  variant="ghost"
                  className="text-destructive"
                  aria-label={`Delete model ${model.alias}`}
                  onClick={() => onDelete(model)}
                >
                  <Trash2Icon />
                </Button>
              </TableCell>
            )}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

export function ModelProvidersPage() {
  const queryClient = useQueryClient();
  const { organization, can } = useOrg();
  const canRead = can("model:read");
  const canConfigure = can("model:configure");
  const orgId = organization.id;

  const providers = useQuery({
    queryKey: gatewayKeys.providers(orgId),
    queryFn: () => gatewayApi.providers(orgId),
    enabled: canRead,
    // Circuit state is live operational data: refetch on every visit, and poll (faster while a
    // circuit is open, so the retry countdown stays current).
    staleTime: 0,
    refetchInterval: (query) =>
      query.state.data?.some((provider) => provider.circuit?.state === "open") ? 5_000 : 30_000,
  });
  const models = useQuery({
    queryKey: gatewayKeys.models(orgId),
    queryFn: () => gatewayApi.models(orgId),
    enabled: canRead,
  });

  const [providerDialog, setProviderDialog] = useState<{ provider: Provider | null } | null>(null);
  const [modelDialog, setModelDialog] = useState<{
    model: ModelDeployment | null;
    preset: ModelPreset | null;
  } | null>(null);
  const [discovering, setDiscovering] = useState<Provider | null>(null);
  const [deletingProvider, setDeletingProvider] = useState<Provider | null>(null);
  const [deletingModel, setDeletingModel] = useState<ModelDeployment | null>(null);

  const invalidateAll = () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: gatewayKeys.providers(orgId) }),
      queryClient.invalidateQueries({ queryKey: gatewayKeys.models(orgId) }),
      queryClient.invalidateQueries({ queryKey: ["workspaces"] }),
    ]);
  const deleteProvider = useMutation({
    mutationFn: (provider: Provider) => gatewayApi.deleteProvider(orgId, provider.id),
    onSuccess: async (_, provider) => {
      await invalidateAll();
      toastSuccess("Provider deleted", provider.name);
    },
    onError: (error) => toastError(error),
  });
  const deleteModel = useMutation({
    mutationFn: (model: ModelDeployment) => gatewayApi.deleteModel(orgId, model.id),
    onSuccess: async (_, model) => {
      await invalidateAll();
      toastSuccess("Model deleted", model.alias);
    },
    onError: (error) => toastError(error),
  });

  if (!canRead) {
    return (
      <>
        <PageHeader title="Model providers" />
        <EmptyState
          icon={ShieldAlertIcon}
          title="Model management is restricted"
          description="Viewing model providers requires the model:read permission."
        />
      </>
    );
  }

  const providerList = providers.data ?? [];
  return (
    <>
      <PageHeader
        title="Model providers"
        description="Connect local and cloud model providers and publish models to your workspaces. Every request goes through the NexusAI gateway, which enforces data classification, budgets, retries, and fallback."
        actions={
          canConfigure && (
            <>
              <Button
                variant="outline"
                disabled={providerList.length === 0}
                onClick={() => setModelDialog({ model: null, preset: null })}
              >
                <BoxIcon /> Add model
              </Button>
              <Button onClick={() => setProviderDialog({ provider: null })}>
                <PlusIcon /> Add provider
              </Button>
            </>
          )
        }
      />

      <section aria-labelledby="providers-heading" className="space-y-3">
        <h2 id="providers-heading" className="text-sm font-semibold">
          Providers
        </h2>
        {providers.isPending ? (
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {Array.from({ length: 3 }, (_, index) => (
              <Skeleton key={index} className="h-56 rounded-xl" />
            ))}
          </div>
        ) : providers.isError ? (
          <ErrorState error={providers.error} onRetry={() => void providers.refetch()} />
        ) : providerList.length === 0 ? (
          <EmptyState
            icon={CpuIcon}
            title="No model providers yet"
            description={
              canConfigure
                ? "Add LM Studio or Ollama for local models, a cloud provider, or the deterministic provider to try the platform without AI inference."
                : "An administrator has not connected any model provider yet."
            }
            action={
              canConfigure && (
                <Button onClick={() => setProviderDialog({ provider: null })}>
                  <PlusIcon /> Add provider
                </Button>
              )
            }
          />
        ) : (
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {providerList.map((provider) => (
              <ProviderCard
                key={provider.id}
                provider={provider}
                organizationId={orgId}
                canConfigure={canConfigure}
                onEdit={() => setProviderDialog({ provider })}
                onDelete={() => setDeletingProvider(provider)}
                onDiscover={() => setDiscovering(provider)}
              />
            ))}
          </div>
        )}
        {providers.data && providers.data.some((provider) => provider.circuit) && (
          <p className="text-xs text-muted-foreground">
            Circuit state is tracked per gateway process and resets when the gateway restarts.
          </p>
        )}
      </section>

      <section aria-labelledby="models-heading" className="space-y-3">
        <h2 id="models-heading" className="text-sm font-semibold">
          Models
        </h2>
        <Card className="overflow-hidden">
          {models.isPending ? (
            <TableSkeleton rows={3} columns={6} />
          ) : models.isError ? (
            <ErrorState
              error={models.error}
              onRetry={() => void models.refetch()}
              className="m-4"
            />
          ) : models.data.length === 0 ? (
            <EmptyState
              icon={BoxIcon}
              title="No models yet"
              description={
                providerList.length === 0
                  ? "Add a provider first, then discover or add its models."
                  : "Use Discover models on a provider to add one with detected capabilities and pricing."
              }
              className="m-4 border-0"
            />
          ) : (
            <ModelsTable
              models={models.data}
              canConfigure={canConfigure}
              onEdit={(model) => setModelDialog({ model, preset: null })}
              onDelete={setDeletingModel}
            />
          )}
        </Card>
      </section>

      <ProviderFormDialog
        open={providerDialog !== null}
        onOpenChange={(open) => !open && setProviderDialog(null)}
        organizationId={orgId}
        provider={providerDialog?.provider ?? null}
      />
      <ModelFormDialog
        open={modelDialog !== null}
        onOpenChange={(open) => !open && setModelDialog(null)}
        organizationId={orgId}
        providers={providerList}
        model={modelDialog?.model ?? null}
        preset={modelDialog?.preset ?? null}
      />
      <DiscoverModelsDialog
        open={discovering !== null}
        onOpenChange={(open) => !open && setDiscovering(null)}
        organizationId={orgId}
        provider={discovering}
        canConfigure={canConfigure}
        onAdd={(provider, discovered) => {
          setDiscovering(null);
          setModelDialog({ model: null, preset: { providerId: provider.id, discovered } });
        }}
      />
      <ConfirmDialog
        open={deletingProvider !== null}
        onOpenChange={(open) => !open && setDeletingProvider(null)}
        title={`Delete ${deletingProvider?.name ?? "provider"}?`}
        description={
          deletingProvider && deletingProvider.model_count > 0
            ? `Its ${deletingProvider.model_count} model${deletingProvider.model_count === 1 ? "" : "s"} will be deleted too, and the stored credential is destroyed. Requests that name those models will fail.`
            : "The stored credential is destroyed. This cannot be undone."
        }
        confirmLabel="Delete provider"
        destructive
        onConfirm={() =>
          deletingProvider ? deleteProvider.mutateAsync(deletingProvider) : Promise.resolve()
        }
      />
      <ConfirmDialog
        open={deletingModel !== null}
        onOpenChange={(open) => !open && setDeletingModel(null)}
        title={`Delete ${deletingModel?.alias ?? "model"}?`}
        description="Requests that name this alias will fail, and it is removed from automatic routing. Usage history is kept."
        confirmLabel="Delete model"
        destructive
        onConfirm={() =>
          deletingModel ? deleteModel.mutateAsync(deletingModel) : Promise.resolve()
        }
      />
    </>
  );
}
