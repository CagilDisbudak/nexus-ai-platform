import type { RouteObject } from "react-router";

import { NotFoundPage, RouteErrorPage } from "@/app/not-found-page";
import { AuthBootstrap, PublicOnlyRoute, RequireAuth } from "@/features/auth/guards";
import { LoginPage } from "@/features/auth/login-page";
import { RegisterPage } from "@/features/auth/register-page";
import { OrgIndexRedirect, OrgLayout, RootRedirect } from "@/features/organizations/org-layout";

// Feature pages are code-split per route; the shell, auth, and organization layout load eagerly.
export const routes: RouteObject[] = [
  {
    element: <AuthBootstrap />,
    errorElement: <RouteErrorPage />,
    children: [
      {
        element: <PublicOnlyRoute />,
        children: [
          { path: "login", element: <LoginPage /> },
          { path: "register", element: <RegisterPage /> },
        ],
      },
      {
        // Public invitation links work signed in (accept) and signed out (sign in or register).
        path: "invitations/:token",
        lazy: async () => ({
          Component: (await import("@/features/invitations/invitation-page")).InvitationPage,
        }),
      },
      {
        element: <RequireAuth />,
        children: [
          { index: true, element: <RootRedirect /> },
          {
            path: "onboarding",
            lazy: async () => ({
              Component: (await import("@/features/onboarding/onboarding-page")).OnboardingPage,
            }),
          },
          {
            path: "o/:orgSlug",
            element: <OrgLayout />,
            children: [
              { index: true, element: <OrgIndexRedirect /> },
              {
                path: "w/:workspaceSlug/overview",
                lazy: async () => ({
                  Component: (await import("@/features/overview/overview-page")).OverviewPage,
                }),
              },
              {
                path: "w/:workspaceSlug/playground",
                lazy: async () => ({
                  Component: (await import("@/features/playground/playground-page")).PlaygroundPage,
                }),
              },
              {
                path: "w/:workspaceSlug/knowledge",
                lazy: async () => ({
                  Component: (await import("@/features/knowledge/knowledge-page")).KnowledgePage,
                }),
              },
              {
                path: "w/:workspaceSlug/knowledge/:knowledgeBaseId",
                lazy: async () => ({
                  Component: (await import("@/features/knowledge/knowledge-base-page"))
                    .KnowledgeBasePage,
                }),
              },
              {
                path: "w/:workspaceSlug/evaluations",
                lazy: async () => ({
                  Component: (await import("@/features/evaluations/evaluations-page"))
                    .EvaluationsPage,
                }),
              },
              {
                path: "w/:workspaceSlug/evaluations/runs/:runId",
                lazy: async () => ({
                  Component: (await import("@/features/evaluations/run-page")).EvaluationRunPage,
                }),
              },
              {
                path: "w/:workspaceSlug/repositories",
                lazy: async () => ({
                  Component: (await import("@/features/repositories/repositories-page"))
                    .RepositoriesPage,
                }),
              },
              {
                path: "w/:workspaceSlug/repositories/:repositoryId",
                lazy: async () => ({
                  Component: (await import("@/features/repositories/repository-detail-page"))
                    .RepositoryDetailPage,
                }),
              },
              {
                path: "w/:workspaceSlug/agents",
                lazy: async () => ({
                  Component: (await import("@/features/agents/agents-page")).AgentsPage,
                }),
              },
              {
                path: "w/:workspaceSlug/agents/:agentId",
                lazy: async () => ({
                  Component: (await import("@/features/agents/agent-detail-page")).AgentDetailPage,
                }),
              },
              {
                path: "w/:workspaceSlug/executions",
                lazy: async () => ({
                  Component: (await import("@/features/agents/executions-page")).ExecutionsPage,
                }),
              },
              {
                path: "w/:workspaceSlug/executions/:executionId",
                lazy: async () => ({
                  Component: (await import("@/features/agents/execution-detail-page"))
                    .ExecutionDetailPage,
                }),
              },
              {
                path: "w/:workspaceSlug/skills",
                lazy: async () => ({
                  Component: (await import("@/features/agents/skills-page")).SkillsPage,
                }),
              },
              {
                path: "w/:workspaceSlug/skills/:skillId",
                lazy: async () => ({
                  Component: (await import("@/features/agents/skill-detail-page")).SkillDetailPage,
                }),
              },
              {
                path: "w/:workspaceSlug/memory",
                lazy: async () => ({
                  Component: (await import("@/features/agents/memory-page")).MemoryPage,
                }),
              },
              {
                path: "w/:workspaceSlug/integrations",
                lazy: async () => ({
                  Component: (await import("@/features/integrations/integrations-page"))
                    .IntegrationsPage,
                }),
              },
              {
                path: "w/:workspaceSlug/integrations/:serverId",
                lazy: async () => ({
                  Component: (await import("@/features/integrations/server-detail-page"))
                    .ServerDetailPage,
                }),
              },
              {
                path: "w/:workspaceSlug/workflows",
                lazy: async () => ({
                  Component: (await import("@/features/workflows/workflows-page")).WorkflowsPage,
                }),
              },
              {
                path: "w/:workspaceSlug/workflows/:workflowId",
                lazy: async () => ({
                  Component: (await import("@/features/workflows/workflow-editor-page"))
                    .WorkflowEditorPage,
                }),
              },
              {
                path: "w/:workspaceSlug/workflow-runs/:runId",
                lazy: async () => ({
                  Component: (await import("@/features/workflows/workflow-run-page"))
                    .WorkflowRunPage,
                }),
              },
              {
                path: "approvals",
                lazy: async () => ({
                  Component: (await import("@/features/approvals/approvals-page")).ApprovalsPage,
                }),
              },
              {
                path: "approvals/:approvalId",
                lazy: async () => ({
                  Component: (await import("@/features/approvals/approval-detail-page"))
                    .ApprovalDetailPage,
                }),
              },
              {
                path: "model-providers",
                lazy: async () => ({
                  Component: (await import("@/features/models/model-providers-page"))
                    .ModelProvidersPage,
                }),
              },
              {
                path: "llm-usage",
                lazy: async () => ({
                  Component: (await import("@/features/llm-usage/llm-usage-page")).LlmUsagePage,
                }),
              },
              {
                path: "workspaces",
                lazy: async () => ({
                  Component: (await import("@/features/workspaces/workspaces-page")).WorkspacesPage,
                }),
              },
              {
                path: "members",
                lazy: async () => ({
                  Component: (await import("@/features/members/members-page")).MembersPage,
                }),
              },
              {
                path: "audit",
                lazy: async () => ({
                  Component: (await import("@/features/audit/audit-page")).AuditPage,
                }),
              },
              {
                path: "settings/organization",
                lazy: async () => ({
                  Component: (await import("@/features/organizations/settings-page"))
                    .OrganizationSettingsPage,
                }),
              },
              {
                path: "settings/roles",
                lazy: async () => ({
                  Component: (await import("@/features/roles/roles-page")).RolesPage,
                }),
              },
              {
                path: "settings/api-keys",
                lazy: async () => ({
                  Component: (await import("@/features/api-keys/api-keys-page")).ApiKeysPage,
                }),
              },
              {
                path: "settings/service-accounts",
                lazy: async () => ({
                  Component: (await import("@/features/service-accounts/service-accounts-page"))
                    .ServiceAccountsPage,
                }),
              },
              {
                path: "settings/service-accounts/:serviceAccountId",
                lazy: async () => ({
                  Component: (
                    await import("@/features/service-accounts/service-account-detail-page")
                  ).ServiceAccountDetailPage,
                }),
              },
              {
                path: "settings/feature-flags",
                lazy: async () => ({
                  Component: (await import("@/features/workflows/feature-flags-page"))
                    .FeatureFlagsPage,
                }),
              },
              {
                path: "settings/security",
                lazy: async () => ({
                  Component: (await import("@/features/account/security-page")).SecurityPage,
                }),
              },
            ],
          },
        ],
      },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
];
