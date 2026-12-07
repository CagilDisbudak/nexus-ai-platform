# NexusAI developer commands. Run `make help` for the list.
SHELL := /bin/sh
.DEFAULT_GOAL := help

COMPOSE ?= docker compose
DASHBOARD := apps/dashboard
CONTROL_PLANE := apps/control-plane
PNPM := pnpm --dir $(DASHBOARD)

# Values from .env (when present) for host-side development targets.
-include .env
NEXUS_POSTGRES_PORT ?= 55432
NEXUS_REDIS_PORT ?= 56379
NEXUS_API_PORT ?= 8301

.PHONY: help
help: ## Show available targets
	@awk 'BEGIN {FS = ":.*##"} /^[a-zA-Z0-9_-]+:.*##/ {printf "  \033[36m%-20s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

## --- Environment -------------------------------------------------------------------------------
.PHONY: env install
env: ## Create .env with generated secrets (keeps an existing .env)
	@sh scripts/bootstrap-env.sh

install: ## Install Python (uv) and dashboard (pnpm) dependencies from lockfiles
	uv sync --frozen
	$(PNPM) install --frozen-lockfile

## --- Docker Compose ----------------------------------------------------------------------------
.PHONY: up up-enterprise up-observability down logs ps restart
up: env ## Build and start the core environment (http://localhost:8300)
	$(COMPOSE) up -d --build --wait
	@echo "NexusAI is running at http://localhost:$${NEXUS_HTTP_PORT:-8300}"

up-enterprise: env ## Core plus Elasticsearch, Neo4j, Kafka, and Flowable workflows (about 4 GB more memory)
	NEXUS_KNOWLEDGE_LEXICAL_URL=http://elasticsearch:9200 NEXUS_KNOWLEDGE_GRAPH_URL=bolt://neo4j:7687 \
		NEXUS_WORKFLOW_BRIDGE_URL=http://workflow-bridge:8080 NEXUS_KAFKA_BOOTSTRAP=kafka:9092 \
		$(COMPOSE) --profile enterprise up -d --build --wait
	@echo "NexusAI (enterprise profile) is running at http://localhost:$${NEXUS_HTTP_PORT:-8300}"
	@echo "Index earlier documents: docker compose exec knowledge-worker nexus-knowledge rebuild-lexical (and rebuild-graph)"

up-observability: env ## Core plus OpenTelemetry, Prometheus, Grafana, Jaeger, and Langfuse (~4.5 GB more memory)
	NEXUS_OTEL_ENDPOINT=http://otel-collector:4318 $(COMPOSE) --profile observability up -d --build --wait
	@echo "Grafana http://127.0.0.1:$${NEXUS_GRAFANA_PORT:-8313} · Langfuse http://127.0.0.1:$${NEXUS_LANGFUSE_PORT:-8312} · Jaeger http://127.0.0.1:$${NEXUS_JAEGER_PORT:-8315} · Prometheus http://127.0.0.1:$${NEXUS_PROMETHEUS_PORT:-8314}"

down: ## Stop the environment (data volumes are kept)
	$(COMPOSE) down

logs: ## Follow logs of all services
	$(COMPOSE) logs -f --tail=200

ps: ## Show service status
	$(COMPOSE) ps

restart: ## Rebuild and restart application services
	$(COMPOSE) up -d --build --wait control-plane llm-gateway knowledge-engine knowledge-worker agent-engine agent-worker mcp-hub mcp-demo-server sandbox-runner dashboard edge

## --- Quality ----------------------------------------------------------------------------------
.PHONY: lint lint-backend lint-frontend format typecheck typecheck-backend typecheck-frontend
lint: lint-backend lint-frontend ## Run all linters

lint-backend: ## Ruff lint and format check
	uv run ruff check apps services packages
	uv run ruff format --check apps services packages

lint-frontend: ## ESLint and Prettier check
	$(PNPM) lint
	$(PNPM) format:check

format: ## Apply formatters (Ruff, Prettier)
	uv run ruff format apps services packages
	uv run ruff check --fix apps services packages
	$(PNPM) format

typecheck: typecheck-backend typecheck-frontend ## Run all type checkers

typecheck-backend: ## Mypy (strict) for Python code
	NEXUS_ENVIRONMENT=test NEXUS_GATEWAY_ENVIRONMENT=test NEXUS_KNOWLEDGE_ENVIRONMENT=test NEXUS_AGENTS_ENVIRONMENT=test NEXUS_HUB_ENVIRONMENT=test NEXUS_SANDBOX_ENVIRONMENT=test NEXUS_WORKFLOWS_ENVIRONMENT=test uv run mypy apps/control-plane/src services/llm-gateway/src services/knowledge-engine/src services/agent-engine/src services/mcp-hub/src services/mcp-demo-server/src services/sandbox-runner/src services/workflow-worker/src packages/nexus-common/src packages/nexus-service/src packages/nexus-testing/src

typecheck-frontend: ## TypeScript compiler check
	$(PNPM) typecheck

## --- Tests ------------------------------------------------------------------------------------
.PHONY: test test-backend test-frontend test-e2e build-frontend check
test: test-backend test-frontend ## Run backend and frontend tests

test-backend: ## Backend tests on real PostgreSQL (Testcontainers unless database URLs are set)
	cd $(CONTROL_PLANE) && uv run pytest --cov=nexus_control --cov-config=../../pyproject.toml --cov-report=term-missing:skip-covered
	cd services/llm-gateway && uv run pytest --cov=nexus_gateway --cov-report=term-missing:skip-covered
	cd services/knowledge-engine && uv run pytest --cov=nexus_knowledge --cov-report=term-missing:skip-covered
	cd services/agent-engine && uv run pytest --cov=nexus_agents --cov-report=term-missing:skip-covered
	cd services/mcp-hub && uv run pytest --cov=nexus_hub --cov-report=term-missing:skip-covered
	cd services/mcp-demo-server && uv run pytest --cov=nexus_mcp_demo --cov-report=term-missing:skip-covered
	cd services/sandbox-runner && uv run pytest --cov=nexus_sandbox --cov-report=term-missing:skip-covered
	cd services/workflow-worker && uv run pytest --cov=nexus_workflows --cov-report=term-missing:skip-covered

test-frontend: ## Dashboard unit and component tests (Vitest)
	$(PNPM) test

test-e2e: ## Playwright end-to-end tests against the running stack (make up first)
	$(PNPM) test:e2e

build-frontend: ## Production build of the dashboard
	$(PNPM) build

check: lint typecheck test build-frontend openapi-check ## Everything CI runs locally (except image builds)

## --- API and security -------------------------------------------------------------------------
.PHONY: openapi openapi-check security
openapi: ## Export the OpenAPI schemas of every API service to docs/api/openapi
	cd $(CONTROL_PLANE) && NEXUS_ENVIRONMENT=test uv run python manage.py spectacular --validate --fail-on-warn --file ../../docs/api/openapi/control-plane.yaml
	NEXUS_GATEWAY_ENVIRONMENT=test uv run nexus-llm-gateway openapi --output docs/api/openapi/llm-gateway.json
	NEXUS_KNOWLEDGE_ENVIRONMENT=test uv run nexus-knowledge openapi --output docs/api/openapi/knowledge-engine.json
	NEXUS_AGENTS_ENVIRONMENT=test uv run nexus-agents openapi --output docs/api/openapi/agent-engine.json
	NEXUS_HUB_ENVIRONMENT=test uv run nexus-mcp-hub openapi --output docs/api/openapi/mcp-hub.json
	NEXUS_SANDBOX_ENVIRONMENT=test uv run nexus-sandbox openapi --output docs/api/openapi/sandbox-runner.json
	NEXUS_WORKFLOWS_ENVIRONMENT=test uv run nexus-workflows openapi --output docs/api/openapi/workflow-worker.json

openapi-check: ## Fail if the committed OpenAPI schema is out of date
	cd $(CONTROL_PLANE) && NEXUS_ENVIRONMENT=test uv run python manage.py spectacular --validate --fail-on-warn --file /tmp/nexus-openapi-check.yaml
	diff -u docs/api/openapi/control-plane.yaml /tmp/nexus-openapi-check.yaml
	NEXUS_GATEWAY_ENVIRONMENT=test uv run nexus-llm-gateway openapi --output /tmp/nexus-gateway-openapi-check.json
	diff -u docs/api/openapi/llm-gateway.json /tmp/nexus-gateway-openapi-check.json
	NEXUS_KNOWLEDGE_ENVIRONMENT=test uv run nexus-knowledge openapi --output /tmp/nexus-knowledge-openapi-check.json
	diff -u docs/api/openapi/knowledge-engine.json /tmp/nexus-knowledge-openapi-check.json
	NEXUS_AGENTS_ENVIRONMENT=test uv run nexus-agents openapi --output /tmp/nexus-agents-openapi-check.json
	diff -u docs/api/openapi/agent-engine.json /tmp/nexus-agents-openapi-check.json
	NEXUS_HUB_ENVIRONMENT=test uv run nexus-mcp-hub openapi --output /tmp/nexus-hub-openapi-check.json
	diff -u docs/api/openapi/mcp-hub.json /tmp/nexus-hub-openapi-check.json
	NEXUS_SANDBOX_ENVIRONMENT=test uv run nexus-sandbox openapi --output /tmp/nexus-sandbox-openapi-check.json
	diff -u docs/api/openapi/sandbox-runner.json /tmp/nexus-sandbox-openapi-check.json
	NEXUS_WORKFLOWS_ENVIRONMENT=test uv run nexus-workflows openapi --output /tmp/nexus-workflows-openapi-check.json
	diff -u docs/api/openapi/workflow-worker.json /tmp/nexus-workflows-openapi-check.json

security: ## Bandit (Python) and Trivy filesystem scan (via Docker)
	uv run bandit -c pyproject.toml -r apps/control-plane/src services/llm-gateway/src services/knowledge-engine/src services/agent-engine/src services/mcp-hub/src services/mcp-demo-server/src services/sandbox-runner/src services/workflow-worker/src packages -q
	docker run --rm -v "$(CURDIR):/src:ro" aquasec/trivy:0.77.0 fs --scanners vuln,secret,misconfig --exit-code 1 --severity HIGH,CRITICAL --skip-dirs node_modules --skip-dirs .venv /src

## --- Host-side development --------------------------------------------------------------------
.PHONY: dev-api dev-gateway dev-knowledge dev-knowledge-worker dev-agents dev-agents-worker dev-hub dev-web
dev-api: ## Run Django on the host (port 8301) against the Compose PostgreSQL and Redis
	$(COMPOSE) up -d --wait postgres redis db-provision
	cd $(CONTROL_PLANE) && \
	NEXUS_DATABASE_URL="postgresql://nexus_control:$(NEXUS_CONTROL_DB_PASSWORD)@127.0.0.1:$(NEXUS_POSTGRES_PORT)/nexus_control" \
	NEXUS_REDIS_URL="redis://:$(NEXUS_REDIS_PASSWORD)@127.0.0.1:$(NEXUS_REDIS_PORT)/0" \
	NEXUS_LOG_FORMAT=console NEXUS_DEBUG=true \
	sh -c 'uv run python manage.py migrate --noinput && uv run python manage.py runserver 127.0.0.1:$(NEXUS_API_PORT)'

KNOWLEDGE_ENV = NEXUS_KNOWLEDGE_DATABASE_URL="postgresql://nexus_knowledge:$(NEXUS_KNOWLEDGE_DB_PASSWORD)@127.0.0.1:$(NEXUS_POSTGRES_PORT)/nexus_knowledge" \
	NEXUS_KNOWLEDGE_SERVICE_TOKEN="$(NEXUS_KNOWLEDGE_SERVICE_TOKEN)" \
	NEXUS_KNOWLEDGE_CONTROL_PLANE_URL="http://127.0.0.1:$(NEXUS_API_PORT)" \
	NEXUS_KNOWLEDGE_LLM_GATEWAY_URL="http://127.0.0.1:$(NEXUS_GATEWAY_PORT)" \
	NEXUS_KNOWLEDGE_BROKER_URL="amqp://nexus:$(NEXUS_RABBITMQ_PASSWORD)@127.0.0.1:$(NEXUS_RABBITMQ_PORT)/nexus" \
	NEXUS_KNOWLEDGE_QDRANT_URL="http://127.0.0.1:$(NEXUS_QDRANT_PORT)" NEXUS_KNOWLEDGE_QDRANT_API_KEY="$(NEXUS_QDRANT_API_KEY)" \
	NEXUS_KNOWLEDGE_S3_ENDPOINT_URL="http://127.0.0.1:$(NEXUS_S3_PORT)" \
	NEXUS_KNOWLEDGE_S3_ACCESS_KEY="$(NEXUS_S3_ACCESS_KEY)" NEXUS_KNOWLEDGE_S3_SECRET_KEY="$(NEXUS_S3_SECRET_KEY)" \
	NEXUS_KNOWLEDGE_CODE_EXAMPLES_DIR="$(CURDIR)/examples" NEXUS_KNOWLEDGE_LOG_FORMAT=console

dev-gateway: ## Run the LLM gateway on the host (port 8302) against the Compose PostgreSQL
	$(COMPOSE) up -d --wait postgres db-provision control-plane
	NEXUS_GATEWAY_DATABASE_URL="postgresql://nexus_gateway:$(NEXUS_GATEWAY_DB_PASSWORD)@127.0.0.1:$(NEXUS_POSTGRES_PORT)/nexus_gateway" \
	NEXUS_GATEWAY_ENCRYPTION_KEY="$(NEXUS_GATEWAY_ENCRYPTION_KEY)" NEXUS_GATEWAY_SERVICE_TOKEN="$(NEXUS_LLM_GATEWAY_SERVICE_TOKEN)" \
	NEXUS_GATEWAY_CONTROL_PLANE_URL="http://127.0.0.1:$(NEXUS_API_PORT)" NEXUS_GATEWAY_LOG_FORMAT=console \
	NEXUS_GATEWAY_ALLOW_LOOPBACK_PROVIDERS=true \
	sh -c 'uv run nexus-llm-gateway migrate && uv run nexus-llm-gateway serve --host 127.0.0.1 --port 8302'

dev-knowledge: ## Run the knowledge engine API on the host (port 8303) against the Compose services
	$(COMPOSE) up -d --wait postgres db-provision control-plane rabbitmq qdrant object-store
	$(KNOWLEDGE_ENV) sh -c 'uv run nexus-knowledge migrate && uv run nexus-knowledge serve --host 127.0.0.1 --port 8303'

dev-knowledge-worker: ## Run the knowledge ingestion worker on the host against the Compose services
	$(COMPOSE) up -d --wait postgres db-provision rabbitmq qdrant object-store
	$(KNOWLEDGE_ENV) uv run nexus-knowledge worker

AGENTS_ENV = NEXUS_AGENTS_DATABASE_URL="postgresql://nexus_agents:$(NEXUS_AGENTS_DB_PASSWORD)@127.0.0.1:$(NEXUS_POSTGRES_PORT)/nexus_agents" \
	NEXUS_AGENTS_SERVICE_TOKEN="$(NEXUS_AGENTS_SERVICE_TOKEN)" NEXUS_AGENTS_ENCRYPTION_KEY="$(NEXUS_AGENTS_ENCRYPTION_KEY)" \
	NEXUS_AGENTS_CONTROL_PLANE_URL="http://127.0.0.1:$(NEXUS_API_PORT)" \
	NEXUS_AGENTS_LLM_GATEWAY_URL="http://127.0.0.1:$(NEXUS_GATEWAY_PORT)" \
	NEXUS_AGENTS_KNOWLEDGE_URL="http://127.0.0.1:$(NEXUS_KNOWLEDGE_PORT)" \
	NEXUS_AGENTS_BROKER_URL="amqp://nexus:$(NEXUS_RABBITMQ_PASSWORD)@127.0.0.1:$(NEXUS_RABBITMQ_PORT)/nexus" \
	NEXUS_AGENTS_LOG_FORMAT=console

dev-agents: ## Run the agent engine API on the host (port 8304) against the Compose services
	$(COMPOSE) up -d --wait postgres db-provision control-plane rabbitmq
	$(AGENTS_ENV) sh -c 'uv run nexus-agents migrate && uv run nexus-agents serve --host 127.0.0.1 --port 8304'

dev-agents-worker: ## Run the agent execution worker on the host against the Compose services
	$(COMPOSE) up -d --wait postgres db-provision rabbitmq llm-gateway knowledge-engine
	$(AGENTS_ENV) uv run nexus-agents worker

dev-hub: ## Run the MCP hub API on the host (port 8306) against the Compose services
	$(COMPOSE) up -d --wait postgres db-provision control-plane mcp-demo-server
	NEXUS_HUB_DATABASE_URL="postgresql://nexus_integrations:$(NEXUS_HUB_DB_PASSWORD)@127.0.0.1:$(NEXUS_POSTGRES_PORT)/nexus_integrations" \
	NEXUS_HUB_ENCRYPTION_KEY="$(NEXUS_HUB_ENCRYPTION_KEY)" NEXUS_HUB_SERVICE_TOKEN="$(NEXUS_HUB_SERVICE_TOKEN)" \
	NEXUS_HUB_CONTROL_PLANE_URL="http://127.0.0.1:$(NEXUS_API_PORT)" NEXUS_HUB_ALLOW_LOOPBACK=true NEXUS_HUB_LOG_FORMAT=console \
	NEXUS_HUB_STDIO_SERVERS='{"demo-stdio": {"command": "nexus-mcp-demo", "args": ["--transport", "stdio"]}}' \
	sh -c 'uv run nexus-mcp-hub migrate && uv run nexus-mcp-hub serve --host 127.0.0.1 --port 8306'

dev-web: ## Run the dashboard dev server (port 8305, proxies /api to the control plane)
	$(PNPM) dev
