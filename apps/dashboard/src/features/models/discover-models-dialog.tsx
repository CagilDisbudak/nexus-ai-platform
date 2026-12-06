import { useQuery } from "@tanstack/react-query";
import { CheckIcon, PlusIcon, SearchIcon } from "lucide-react";

import { Mono } from "@/components/common/mono";
import { EmptyState, ErrorState, TableSkeleton } from "@/components/common/states";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { CapabilityBadges } from "@/features/models/capability-badges";
import { formatPricing, formatTokens } from "@/features/models/labels";
import { type DiscoveredModel, gatewayApi, gatewayKeys, type Provider } from "@/lib/api/gateway";

export function DiscoverModelsDialog({
  open,
  onOpenChange,
  organizationId,
  provider,
  canConfigure,
  onAdd,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  organizationId: string;
  provider: Provider | null;
  canConfigure: boolean;
  onAdd: (provider: Provider, model: DiscoveredModel) => void;
}) {
  const discovery = useQuery({
    queryKey: [...gatewayKeys.providers(organizationId), provider?.id, "discover"],
    queryFn: () => gatewayApi.discoverModels(organizationId, provider?.id ?? ""),
    enabled: open && provider !== null,
    staleTime: 0,
  });
  const fromCatalog = discovery.data?.some((model) => model.source === "catalog") ?? false;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90svh] max-w-3xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Models on {provider?.name ?? "provider"}</DialogTitle>
          <DialogDescription>
            Detected capabilities, context window, and pricing are prefilled when you add a model.
          </DialogDescription>
        </DialogHeader>
        {discovery.isPending ? (
          <TableSkeleton rows={3} columns={4} />
        ) : discovery.isError ? (
          <ErrorState error={discovery.error} onRetry={() => void discovery.refetch()} />
        ) : discovery.data.length === 0 ? (
          <EmptyState
            icon={SearchIcon}
            title="No models found"
            description="Load or pull a model on the provider, then search again."
            action={
              <Button variant="outline" size="sm" onClick={() => void discovery.refetch()}>
                Search again
              </Button>
            }
          />
        ) : (
          <div className="grid gap-3">
            {fromCatalog && (
              <Alert variant="info" className="text-xs">
                <p>
                  These models come from the gateway&apos;s built-in catalog. Availability for your
                  account is only verified when a request is made.
                </p>
              </Alert>
            )}
            <div className="rounded-lg border">
              <Table>
                <TableHeader>
                  <TableRow className="hover:bg-transparent">
                    <TableHead>Model</TableHead>
                    <TableHead>Capabilities</TableHead>
                    <TableHead>Context</TableHead>
                    <TableHead>Pricing</TableHead>
                    <TableHead className="w-28">
                      <span className="sr-only">Actions</span>
                    </TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {discovery.data.map((model) => (
                    <TableRow key={model.provider_model}>
                      <TableCell>
                        <p className="font-medium">{model.display_name}</p>
                        <div className="flex flex-wrap items-center gap-1.5">
                          <Mono>{model.provider_model}</Mono>
                          {model.loaded !== null && (
                            <Badge variant={model.loaded ? "success" : "outline"}>
                              {model.loaded ? "Loaded" : "Not loaded"}
                            </Badge>
                          )}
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
                        {model.context_window ? formatTokens(model.context_window) : "—"}
                      </TableCell>
                      <TableCell className="whitespace-nowrap text-muted-foreground">
                        {model.input_cost_per_million === null &&
                        model.output_cost_per_million === null
                          ? "Unknown"
                          : formatPricing(
                              model.input_cost_per_million ?? "0",
                              model.output_cost_per_million ?? "0",
                            )}
                      </TableCell>
                      <TableCell className="text-right">
                        {model.already_configured ? (
                          <Badge variant="secondary">
                            <CheckIcon /> Added
                          </Badge>
                        ) : (
                          canConfigure &&
                          provider && (
                            <Button
                              size="sm"
                              variant="outline"
                              aria-label={`Add model ${model.provider_model}`}
                              onClick={() => onAdd(provider, model)}
                            >
                              <PlusIcon /> Add model
                            </Button>
                          )
                        )}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
