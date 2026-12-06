/** Invitation link types and calls (contract: docs/api/openapi/control-plane.yaml, IAM-016). */

import { apiRequest } from "@/lib/api/client";
import type { RoleGrantInput } from "@/lib/api/endpoints";
import type { ISODateTime, Organization, Paginated, UserSummary, UUID } from "@/lib/api/types";

/** `valid` means the link can still be accepted (shown as "Pending"). */
export type InvitationStatus = "valid" | "expired" | "accepted" | "revoked";

export interface Invitation {
  id: UUID;
  email: string;
  role_assignments: { role: string; workspace_id: UUID | null }[];
  status: InvitationStatus;
  created_by: UserSummary | null;
  created_at: ISODateTime;
  expires_at: ISODateTime;
  accepted_at: ISODateTime | null;
  accepted_by: UserSummary | null;
  revoked_at: ISODateTime | null;
}

export interface InvitationCreated {
  invitation: Invitation;
  /** The link token: shown only once. */
  token: string;
  /** Dashboard path of the invitation link. */
  accept_path: string;
}

/** What the public link reveals: nothing beyond these four fields. */
export interface InvitationPreview {
  organization_name: string;
  email_masked: string;
  expires_at: ISODateTime;
  status: InvitationStatus;
}

const root = (organizationId: string) => `/api/v1/organizations/${organizationId}/invitations`;

export const invitationsApi = {
  list: (organizationId: string, status?: InvitationStatus) =>
    apiRequest<Paginated<Invitation>>(
      `${root(organizationId)}?limit=100${status ? `&status=${status}` : ""}`,
    ),
  create: (organizationId: string, body: { email: string; role_assignments: RoleGrantInput[] }) =>
    apiRequest<InvitationCreated>(root(organizationId), { method: "POST", body }),
  revoke: (organizationId: string, invitationId: string) =>
    apiRequest<Invitation>(`${root(organizationId)}/${invitationId}/revoke`, { method: "POST" }),
  preview: (token: string) =>
    apiRequest<InvitationPreview>(`/api/v1/invitations/${encodeURIComponent(token)}`, {
      auth: false,
    }),
  accept: (token: string) =>
    apiRequest<Organization>(`/api/v1/invitations/${encodeURIComponent(token)}/accept`, {
      method: "POST",
    }),
};

export const invitationKeys = {
  list: (organizationId: string, status: string) =>
    ["organizations", organizationId, "invitations", status] as const,
  root: (organizationId: string) => ["organizations", organizationId, "invitations"] as const,
  preview: (token: string) => ["invitations", token] as const,
};
