import { PlusIcon, Trash2Icon } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import type { Role, Workspace } from "@/lib/api/types";

import { type GrantDraft, ORGANIZATION_SCOPE } from "@/features/members/grants";

export function RoleGrantFields({
  grants,
  onChange,
  roles,
  workspaces,
  allowMultiple = true,
}: {
  grants: GrantDraft[];
  onChange: (grants: GrantDraft[]) => void;
  roles: Role[];
  workspaces: Workspace[];
  allowMultiple?: boolean;
}) {
  const assignable = roles.filter((role) => role.scope_level === "organization");

  function update(key: number, patch: Partial<GrantDraft>) {
    onChange(grants.map((grant) => (grant.key === key ? { ...grant, ...patch } : grant)));
  }

  return (
    <div className="grid gap-2">
      {grants.map((grant, index) => (
        <div key={grant.key} className="flex items-center gap-2">
          <Select value={grant.role} onValueChange={(role) => update(grant.key, { role })}>
            <SelectTrigger aria-label={`Role ${index + 1}`} className="flex-1">
              <SelectValue placeholder="Select a role" />
            </SelectTrigger>
            <SelectContent>
              {assignable.map((role) => (
                <SelectItem key={role.key} value={role.key}>
                  {role.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Select value={grant.scope} onValueChange={(scope) => update(grant.key, { scope })}>
            <SelectTrigger aria-label={`Scope ${index + 1}`} className="flex-1">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={ORGANIZATION_SCOPE}>Organization-wide</SelectItem>
              {workspaces.map((workspace) => (
                <SelectItem key={workspace.id} value={workspace.id}>
                  Workspace: {workspace.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          {allowMultiple && grants.length > 1 && (
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              aria-label={`Remove role ${index + 1}`}
              onClick={() => onChange(grants.filter((item) => item.key !== grant.key))}
            >
              <Trash2Icon />
            </Button>
          )}
        </div>
      ))}
      {allowMultiple && (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="justify-self-start"
          onClick={() =>
            onChange([
              ...grants,
              {
                key: Math.max(0, ...grants.map((g) => g.key)) + 1,
                role: "",
                scope: ORGANIZATION_SCOPE,
              },
            ])
          }
        >
          <PlusIcon /> Add another role
        </Button>
      )}
    </div>
  );
}
