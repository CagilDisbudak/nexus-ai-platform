#!/bin/sh
# Idempotently provision one login role and one database per owning service (ADR-0007).
# Runs on every `docker compose up` as a one-shot job, so services added in later phases only need a new
# provision_database call. Passwords are re-applied on every run to follow changes in .env.
set -eu

: "${PGHOST:?PGHOST is required}"
: "${PGUSER:?PGUSER is required}"
: "${PGPASSWORD:?PGPASSWORD is required}"
: "${NEXUS_CONTROL_DB_PASSWORD:?NEXUS_CONTROL_DB_PASSWORD is required}"
: "${NEXUS_GATEWAY_DB_PASSWORD:?NEXUS_GATEWAY_DB_PASSWORD is required}"
: "${NEXUS_KNOWLEDGE_DB_PASSWORD:?NEXUS_KNOWLEDGE_DB_PASSWORD is required}"
: "${NEXUS_AGENTS_DB_PASSWORD:?NEXUS_AGENTS_DB_PASSWORD is required}"
: "${NEXUS_HUB_DB_PASSWORD:?NEXUS_HUB_DB_PASSWORD is required}"
: "${NEXUS_SANDBOX_DB_PASSWORD:?NEXUS_SANDBOX_DB_PASSWORD is required}"
: "${NEXUS_WORKFLOWS_DB_PASSWORD:?NEXUS_WORKFLOWS_DB_PASSWORD is required}"
: "${NEXUS_FLOWABLE_DB_PASSWORD:?NEXUS_FLOWABLE_DB_PASSWORD is required}"
: "${NEXUS_LANGFUSE_DB_PASSWORD:?NEXUS_LANGFUSE_DB_PASSWORD is required}"
: "${NEXUS_MONITOR_DB_PASSWORD:?NEXUS_MONITOR_DB_PASSWORD is required}"

provision_database() {
  role="$1"
  password="$2"
  database="$3"
  psql --no-psqlrc --quiet --set ON_ERROR_STOP=1 --dbname postgres \
       --set role="$role" --set password="$password" --set database="$database" <<'SQL'
SELECT format('CREATE ROLE %I LOGIN', :'role')
 WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'role') \gexec
SELECT format('ALTER ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD %L', :'role', :'password') \gexec
SELECT format('CREATE DATABASE %I OWNER %I', :'database', :'role')
 WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = :'database') \gexec
SELECT format('REVOKE ALL ON DATABASE %I FROM PUBLIC', :'database') \gexec
SELECT format('GRANT ALL ON DATABASE %I TO %I', :'database', :'role') \gexec
SQL
  echo "provisioned database ${database} (owner ${role})"
}

provision_database nexus_control "$NEXUS_CONTROL_DB_PASSWORD" nexus_control
provision_database nexus_gateway "$NEXUS_GATEWAY_DB_PASSWORD" nexus_gateway
provision_database nexus_knowledge "$NEXUS_KNOWLEDGE_DB_PASSWORD" nexus_knowledge
provision_database nexus_agents "$NEXUS_AGENTS_DB_PASSWORD" nexus_agents
provision_database nexus_integrations "$NEXUS_HUB_DB_PASSWORD" nexus_integrations
provision_database nexus_sandbox "$NEXUS_SANDBOX_DB_PASSWORD" nexus_sandbox
provision_database nexus_workflows "$NEXUS_WORKFLOWS_DB_PASSWORD" nexus_workflows
# Flowable's engine tables (owned by the workflow bridge; never read by other services, ADR-0036).
provision_database nexus_flowable "$NEXUS_FLOWABLE_DB_PASSWORD" nexus_flowable
# Langfuse's own metadata (observability profile, ADR-0041).
provision_database nexus_langfuse "$NEXUS_LANGFUSE_DB_PASSWORD" nexus_langfuse

# Read-only monitoring role for postgres-exporter (pg_monitor: statistics views only, no table data).
psql --no-psqlrc --quiet --set ON_ERROR_STOP=1 --dbname postgres --set password="$NEXUS_MONITOR_DB_PASSWORD" <<'SQL'
SELECT 'CREATE ROLE nexus_monitor LOGIN' WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'nexus_monitor') \gexec
SELECT format('ALTER ROLE nexus_monitor WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD %L', :'password') \gexec
GRANT pg_monitor TO nexus_monitor;
SQL
echo "provisioned monitoring role nexus_monitor"
