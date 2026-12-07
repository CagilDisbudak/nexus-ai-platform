# ADR-0039: Feature flags

- Status: Accepted
- Date: 2026-12-07

## Context

The brief asks for feature flags, deferred from Phase 1 to Phase 8. Organizations need to turn off modules that they
do not want, and risky capabilities need to stay off until an administrator enables them. The first such capability
is HTTP Request nodes calling arbitrary external APIs.

## Decision

**Storage.** Flags are stored in `nexus_control` (`FeatureFlag`):

- an organization-wide value, plus optional workspace overrides;
- a workspace override wins over the organization value, which wins over the default.

**Catalog.** Flags are a fixed catalog in code. Unknown keys are rejected.

| Key | Default | Gates |
|---|---|---|
| `workflows` | on | The workflow API in the control plane (403 `feature_disabled`). Runs already started continue. |
| `workflow_http_requests` | off | HTTP Request nodes (the worker reads it from the run context) |
| `rag_playground` | on | The knowledge engine's `GET /strategies` and `POST /playground` |
| `evaluations` | on | The knowledge engine's evaluation datasets and runs API |

**API.**

- `GET /api/v1/organizations/{id}/feature-flags` lists every flag with its effective organization value and
  workspace overrides; any member may read it.
- `PUT` the same path to change a value; it needs `feature_flag:manage` (Organization Administrator) and is audited.
- Services read flags through `GET /internal/v1/feature-flags?organization_id=&workspace_id=&key=`.
  `ControlPlaneAuthorizer.feature_enabled` caches the answer with the authorization TTL and fails closed (503).

## Alternatives

- **An external flag service (Unleash, OpenFeature provider):** another component to operate for four switches.
  OpenFeature can wrap this store later.
- **Environment variables:** per installation, not per organization or workspace, and they need a restart.

## Consequences

- Administrators turn modules off per workspace without redeploying.
- Risky capabilities start off and are enabled deliberately, with an audit record.

## Trade-offs

- Services see a change after the authorization cache TTL (10 seconds by default).

## Current implementation status

Implemented in Phase 8:

- the model and services in `nexus_control/workflows/`;
- the views (organization and internal);
- enforcement in the workflow views, the knowledge engine (`api/deps.authorize(feature=...)`), and the worker's HTTP
  Request handler.

Tests:

- `test_workflows_api.py`: flags API, overrides, and the `workflows` switch;
- `test_retrieval_strategies.py`: the playground and evaluation switches;
- `test_authorizer.py`: client contract, cache, and fail-closed behavior;
- the worker's `test_engine.py`: HTTP requests off by default.
