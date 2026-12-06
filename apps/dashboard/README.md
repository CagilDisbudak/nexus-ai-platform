# NexusAI Dashboard

React single-page application for NexusAI: authentication, organizations, workspaces, members, invitations
and roles, API keys, service accounts, audit log, account security, the LLM gateway (providers, Playground,
usage), knowledge bases, agents and executions, MCP integrations, and the approval center.

## Stack

React 19 · TypeScript 6 · Vite 8 · Tailwind CSS 4 · shadcn/ui-style components on Radix · TanStack Query ·
Zustand · React Router 8 · Vitest · Playwright.

## Commands

| Command                                              | Purpose                                                                                                                                                                                           |
| ---------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `pnpm install --frozen-lockfile`                     | Install dependencies from the lockfile                                                                                                                                                            |
| `pnpm dev`                                           | Dev server on <http://localhost:8305>; proxies the APIs like the edge does (control plane `NEXUS_API_PROXY_TARGET`, default `http://127.0.0.1:8301`; see `vite.config.ts` for the other services) |
| `pnpm lint` · `pnpm format:check` · `pnpm typecheck` | ESLint (type-aware), Prettier, TypeScript                                                                                                                                                         |
| `pnpm test`                                          | Vitest unit and component tests (jsdom, mocked `fetch`)                                                                                                                                           |
| `pnpm build`                                         | Type-check and production build to `dist/` (set `NEXUS_SOURCEMAP=true` for source maps)                                                                                                           |
| `pnpm test:e2e`                                      | Playwright against a running stack (`NEXUS_E2E_BASE_URL`, default `http://localhost:8300`)                                                                                                        |

## Security model in the browser

- The access token lives only in memory (Zustand); it is never written to storage.
- The refresh token is an `HttpOnly`, `SameSite=Strict` cookie scoped to `/api/v1/auth`; on load the app calls
  `POST /api/v1/auth/refresh` to restore the session. A 401 from that call is expected when signed out.
- Concurrent 401 responses share one refresh request (single flight) and each request is retried once.
- Errors are parsed from RFC 9457 problem details; the correlation ID is shown to the user for support.
- Permission-aware UI uses `my_permissions` from the API; the control plane remains the enforcement point.
- Only the theme preference is persisted (`localStorage["nexus.theme"]`).

## Structure

```text
src/
├── app/            # router, providers, error pages
├── components/     # ui/ primitives, layout/ shell, common/ states and helpers, brand/
├── features/       # auth, onboarding, organizations, overview, workspaces, members, invitations,
│                   # roles, api-keys, service-accounts, audit, account, models, playground,
│                   # llm-usage, knowledge, agents, integrations, approvals
├── lib/            # API client and types, auth store, query client, theme, utilities
└── test/           # Vitest setup and helpers
e2e/                # Playwright specs
nginx/              # NGINX configuration for the container image
```

## Container

`docker build -t nexus/dashboard:local .` produces a non-root NGINX image (port 8080) that serves the SPA with a
strict Content Security Policy, immutable caching for hashed assets, and an SPA fallback. It is designed to
run with a read-only root filesystem and a tmpfs at `/tmp`.
