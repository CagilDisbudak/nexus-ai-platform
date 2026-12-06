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
