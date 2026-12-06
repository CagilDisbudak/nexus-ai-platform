import { useQuery } from "@tanstack/react-query";
import type * as React from "react";

import { FormField } from "@/components/common/form-field";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { TOOL_GROUP_LABELS, TOOLS, type ToolGroup } from "@/features/agents/labels";
import { type ConfigFormState, DEFAULT_EFFORT } from "@/features/agents/agent-config";
import { ApprovalRequiredBadge, RiskBadge } from "@/features/integrations/parts";
import { agentKeys, agentsApi } from "@/lib/api/agents";
import { describeError, isApiError } from "@/lib/api/errors";
import { integrationKeys, integrationsApi } from "@/lib/api/integrations";
import { knowledgeApi, knowledgeKeys } from "@/lib/api/knowledge";
import { shortId } from "@/lib/utils";

const TOOL_GROUPS: ToolGroup[] = ["general", "code", "sandbox"];

function toggle<T>(values: T[], value: T, on: boolean): T[] {
  return on
    ? values.includes(value)
      ? values
      : [...values, value]
    : values.filter((v) => v !== value);
}

function CheckboxRow({
  id,
  checked,
  onCheckedChange,
  label,
  description,
}: {
  id: string;
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
  label: React.ReactNode;
  description?: React.ReactNode;
}) {
  return (
    <div className="flex items-start gap-2">
      <Checkbox
        id={id}
        checked={checked}
        onCheckedChange={(value) => onCheckedChange(value === true)}
        className="mt-0.5"
      />
      <div className="grid gap-0.5">
        <Label htmlFor={id} className="font-normal">
          {label}
        </Label>
        {description && <p className="text-xs text-muted-foreground">{description}</p>}
      </div>
    </div>
  );
}

function FieldErrors({ messages }: { messages?: string[] }) {
  if (!messages?.length) return null;
  return <p className="text-xs text-destructive">{messages.join(" ")}</p>;
}

/**
 * MCP tools from the hub's catalog (enabled tools only). Descriptions come from the MCP servers and are
 * untrusted; the catalog may be unavailable or forbidden, in which case configured tools are kept.
 */
function McpToolsField({
  workspaceId,
  selected,
  onChange,
  canRead,
  errors,
}: {
  workspaceId: string;
  selected: string[];
  onChange: (next: string[]) => void;
  canRead: boolean;
  errors?: string[];
}) {
  const catalog = useQuery({
    queryKey: integrationKeys.catalog(workspaceId),
    queryFn: () => integrationsApi.catalog(workspaceId),
    enabled: canRead,
  });
  const available = catalog.data ?? [];
  const unknown = selected.filter((name) => !available.some((tool) => tool.name === name));
  let notice: string | null = null;
  if (!canRead)
    notice =
      "Browsing MCP tools needs integration:read in this workspace. Configured tools are kept.";
  else if (catalog.isPending) notice = "Loading MCP tools…";
  else if (catalog.isError)
    notice =
      isApiError(catalog.error) && catalog.error.status === 403
        ? "You can't browse MCP tools in this workspace. Configured tools are kept."
        : `The MCP tool catalog is unavailable (${describeError(catalog.error).title}). Configured tools are kept.`;
  else if (available.length === 0 && unknown.length === 0)
    notice =
      "No MCP tools are enabled in this workspace. Review and enable tools under Integrations.";

  return (
    <fieldset className="grid gap-2">
      <legend className="mb-1 text-sm font-medium">MCP tools (optional)</legend>
      <p className="text-xs text-muted-foreground">
        Enabled tools from the workspace's MCP servers. The hub checks permissions on every call,
        and sensitive tools wait for an approval.
      </p>
      {notice && (
        <p className="text-xs text-muted-foreground" role={catalog.isError ? "alert" : undefined}>
          {notice}
        </p>
      )}
      {(available.length > 0 || unknown.length > 0) && (
        <div className="grid gap-2">
          {available.map((tool) => (
            <CheckboxRow
              key={tool.name}
              id={`mcp-tool-${tool.name}`}
              checked={selected.includes(tool.name)}
              onCheckedChange={(on) => onChange(toggle(selected, tool.name, on))}
              label={
                <span className="inline-flex flex-wrap items-center gap-1.5">
                  <span className="font-mono text-xs">{tool.name}</span>
                  <RiskBadge value={tool.risk_category} />
                  {tool.requires_approval && <ApprovalRequiredBadge />}
                </span>
              }
              description={
                tool.description ? (
                  <span className="line-clamp-2" title="Reported by the MCP server (untrusted)">
                    <span className="font-medium">Server says (untrusted):</span> {tool.description}
                  </span>
                ) : undefined
              }
            />
          ))}
          {unknown.map((name) => (
            <CheckboxRow
              key={name}
              id={`mcp-tool-${name}`}
              checked
              onCheckedChange={(on) => onChange(toggle(selected, name, on))}
              label={<span className="font-mono text-xs">{name}</span>}
              description={
                canRead && catalog.isSuccess
                  ? "Not enabled in the hub any more; the new version is refused until you remove it."
                  : "Configured earlier."
              }
            />
          ))}
        </div>
      )}
      <FieldErrors messages={errors} />
    </fieldset>
  );
}

export function AgentConfigFields({
  form,
  onChange,
  errors,
  workspaceId,
  selfKey,
  canReadKnowledge,
  canReadIntegrations = false,
}: {
  form: ConfigFormState;
  onChange: (next: ConfigFormState) => void;
  errors: Record<string, string[]>;
  workspaceId: string;
  /** The agent being edited; it cannot be its own sub-agent. */
  selfKey?: string;
  canReadKnowledge: boolean;
  /** Whether the caller holds integration:read (the MCP tool catalog). */
  canReadIntegrations?: boolean;
}) {
  const agents = useQuery({
    queryKey: agentKeys.agents(workspaceId),
    queryFn: () => agentsApi.agents(workspaceId),
  });
  const skills = useQuery({
    queryKey: agentKeys.skills(workspaceId),
    queryFn: () => agentsApi.skills(workspaceId),
  });
  const bases = useQuery({
    queryKey: knowledgeKeys.bases(workspaceId),
    queryFn: () => knowledgeApi.bases(workspaceId),
    enabled: canReadKnowledge,
  });
  const set = <K extends keyof ConfigFormState>(key: K, value: ConfigFormState[K]) =>
    onChange({ ...form, [key]: value });
  const error = (field: string) => errors[`config.${field}`];

  const subAgentOptions = (agents.data ?? []).filter((agent) => agent.key !== selfKey);
  const knownSkillVersions = new Set(
    (skills.data ?? []).flatMap((skill) => (skill.latest_version ? [skill.latest_version.id] : [])),
  );
  const pinnedSkillVersions = form.skills.filter((id) => !knownSkillVersions.has(id));

  return (
    <div className="grid gap-4">
      <FormField
        label="System prompt"
        errors={error("system_prompt")}
        hint="The agent's role and rules. Skills add guidance; they never change tools or permissions."
      >
        {(props) => (
          <Textarea
            {...props}
            rows={5}
            maxLength={20_000}
            value={form.systemPrompt}
            onChange={(event) => set("systemPrompt", event.target.value)}
          />
        )}
      </FormField>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField
          label="Model alias (optional)"
          errors={error("model")}
          hint="Leave empty to route automatically."
        >
          {(props) => (
            <Input
              {...props}
              placeholder="automatic"
              value={form.model}
              onChange={(event) => set("model", event.target.value)}
            />
          )}
        </FormField>
        <FormField label="Reasoning effort" errors={error("reasoning_effort")}>
          {(props) => (
            <Select
              value={form.reasoningEffort}
              onValueChange={(value) =>
                set("reasoningEffort", value as ConfigFormState["reasoningEffort"])
              }
            >
              <SelectTrigger id={props.id} aria-describedby={props["aria-describedby"]}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={DEFAULT_EFFORT}>Model default</SelectItem>
                <SelectItem value="none">None</SelectItem>
                <SelectItem value="low">Low</SelectItem>
                <SelectItem value="medium">Medium</SelectItem>
                <SelectItem value="high">High</SelectItem>
              </SelectContent>
            </Select>
          )}
        </FormField>
      </div>
      <div className="grid gap-4 sm:grid-cols-4">
        <FormField label="Temperature" errors={error("temperature")}>
          {(props) => (
            <Input
              {...props}
              inputMode="decimal"
              value={form.temperature}
              onChange={(event) => set("temperature", event.target.value)}
            />
          )}
        </FormField>
        <FormField label="Max output tokens" errors={error("max_output_tokens")}>
          {(props) => (
            <Input
              {...props}
              inputMode="numeric"
              value={form.maxOutputTokens}
              onChange={(event) => set("maxOutputTokens", event.target.value)}
            />
          )}
        </FormField>
        <FormField label="Max iterations" errors={error("max_iterations")}>
          {(props) => (
            <Input
              {...props}
              inputMode="numeric"
              value={form.maxIterations}
              onChange={(event) => set("maxIterations", event.target.value)}
            />
          )}
        </FormField>
        <FormField label="Timeout (seconds)" errors={error("timeout_seconds")}>
          {(props) => (
            <Input
              {...props}
              inputMode="numeric"
              value={form.timeoutSeconds}
              onChange={(event) => set("timeoutSeconds", event.target.value)}
            />
          )}
        </FormField>
      </div>

      <fieldset className="grid gap-2">
        <legend className="mb-1 text-sm font-medium">Tools</legend>
        <p className="text-xs text-muted-foreground">
          The agent may use only these. Every call is re-authorized with the requester's
          permissions.
        </p>
        {TOOL_GROUPS.map((group) => (
          <div key={group} className="grid gap-2">
            {group !== "general" && (
              <p className="pt-1 text-xs font-medium text-muted-foreground">
                {TOOL_GROUP_LABELS[group]}
              </p>
            )}
            <div className="grid gap-2 sm:grid-cols-2">
              {TOOLS.filter((tool) => tool.group === group).map((tool) => (
                <CheckboxRow
                  key={tool.value}
                  id={`tool-${tool.value}`}
                  checked={form.tools.includes(tool.value)}
                  onCheckedChange={(on) => set("tools", toggle(form.tools, tool.value, on))}
                  label={tool.label}
                  description={tool.description}
                />
              ))}
            </div>
          </div>
        ))}
        <FieldErrors messages={error("tools")} />
      </fieldset>

      <McpToolsField
        workspaceId={workspaceId}
        selected={form.mcpTools}
        onChange={(next) => set("mcpTools", next)}
        canRead={canReadIntegrations}
        errors={error("mcp_tools")}
      />

      {form.tools.includes("delegate_to_agent") && (
        <fieldset className="grid gap-2">
          <legend className="mb-1 text-sm font-medium">Sub-agents</legend>
          {agents.isPending ? (
            <p className="text-xs text-muted-foreground">Loading agents…</p>
          ) : subAgentOptions.length === 0 && form.subAgents.length === 0 ? (
            <p className="text-xs text-muted-foreground">
              Create another agent first; this one can then delegate to it.
            </p>
          ) : (
            <div className="grid gap-2 sm:grid-cols-2">
              {[
                ...subAgentOptions.map((agent) => ({ key: agent.key, name: agent.name })),
                ...form.subAgents
                  .filter((key) => !subAgentOptions.some((agent) => agent.key === key))
                  .map((key) => ({ key, name: key })),
              ].map((agent) => (
                <CheckboxRow
                  key={agent.key}
                  id={`sub-agent-${agent.key}`}
                  checked={form.subAgents.includes(agent.key)}
                  onCheckedChange={(on) => set("subAgents", toggle(form.subAgents, agent.key, on))}
                  label={
                    <>
                      {agent.name} <span className="font-mono text-xs">({agent.key})</span>
                    </>
                  }
                />
              ))}
            </div>
          )}
          <FieldErrors messages={error("sub_agents")} />
        </fieldset>
      )}

      <fieldset className="grid gap-2">
        <legend className="mb-1 text-sm font-medium">Skills (optional)</legend>
        {skills.isPending ? (
          <p className="text-xs text-muted-foreground">Loading skills…</p>
        ) : (skills.data ?? []).length === 0 && pinnedSkillVersions.length === 0 ? (
          <p className="text-xs text-muted-foreground">
            No skills are installed in this workspace.
          </p>
        ) : (
          <div className="grid gap-2 sm:grid-cols-2">
            {(skills.data ?? []).map((skill) =>
              skill.latest_version ? (
                <CheckboxRow
                  key={skill.id}
                  id={`skill-${skill.id}`}
                  checked={form.skills.includes(skill.latest_version.id)}
                  onCheckedChange={(on) =>
                    set("skills", toggle(form.skills, skill.latest_version?.id ?? "", on))
                  }
                  label={
                    <>
                      {skill.name}{" "}
                      <span className="font-mono text-xs">{skill.latest_version.version}</span>
                    </>
                  }
                  description={skill.description}
                />
              ) : null,
            )}
            {pinnedSkillVersions.map((id) => (
              <CheckboxRow
                key={id}
                id={`skill-version-${id}`}
                checked
                onCheckedChange={(on) => set("skills", toggle(form.skills, id, on))}
                label={<span className="font-mono text-xs">Pinned version {shortId(id)}</span>}
                description="An earlier skill version used by this configuration."
              />
            ))}
          </div>
        )}
        <FieldErrors messages={error("skills")} />
      </fieldset>

      {canReadKnowledge && (bases.data ?? []).length > 0 && (
        <fieldset className="grid gap-2">
          <legend className="mb-1 text-sm font-medium">Knowledge bases (optional)</legend>
          <p className="text-xs text-muted-foreground">
            Knowledge search uses all knowledge bases of the workspace when none is selected.
          </p>
          <div className="grid gap-2 sm:grid-cols-2">
            {(bases.data ?? []).map((base) => (
              <CheckboxRow
                key={base.id}
                id={`kb-${base.id}`}
                checked={form.knowledgeBaseIds.includes(base.id)}
                onCheckedChange={(on) =>
                  set("knowledgeBaseIds", toggle(form.knowledgeBaseIds, base.id, on))
                }
                label={base.name}
              />
            ))}
          </div>
        </fieldset>
      )}

      <div className="grid gap-4 sm:grid-cols-2">
        <div className="grid gap-2">
          <CheckboxRow
            id="recall-at-start"
            checked={form.recallAtStart}
            onCheckedChange={(on) => set("recallAtStart", on)}
            label="Recall approved memories at the start"
            description="Only memories a person approved are ever used."
          />
          <FieldErrors messages={error("memory")} />
        </div>
        {form.recallAtStart && (
          <FormField label="Memories to recall" errors={error("memory.max_recalled")}>
            {(props) => (
              <Input
                {...props}
                inputMode="numeric"
                value={form.maxRecalled}
                onChange={(event) => set("maxRecalled", event.target.value)}
              />
            )}
          </FormField>
        )}
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField
          label="Token budget (optional)"
          errors={error("token_budget")}
          hint="For the whole execution tree, including sub-agents."
        >
          {(props) => (
            <Input
              {...props}
              inputMode="numeric"
              placeholder="No limit"
              value={form.tokenBudget}
              onChange={(event) => set("tokenBudget", event.target.value)}
            />
          )}
        </FormField>
        <FormField label="Cost budget in USD (optional)" errors={error("cost_budget_usd")}>
          {(props) => (
            <Input
              {...props}
              inputMode="decimal"
              placeholder="No limit"
              value={form.costBudget}
              onChange={(event) => set("costBudget", event.target.value)}
            />
          )}
        </FormField>
      </div>
      <FormField
        label="Output schema (optional JSON Schema)"
        errors={error("output_schema")}
        hint="The final answer must be JSON matching it; the agent gets one chance to correct itself."
      >
        {(props) => (
          <Textarea
            {...props}
            rows={4}
            className="font-mono text-xs"
            placeholder='{"type": "object", "required": ["answer"]}'
            value={form.outputSchema}
            onChange={(event) => set("outputSchema", event.target.value)}
          />
        )}
      </FormField>
    </div>
  );
}
