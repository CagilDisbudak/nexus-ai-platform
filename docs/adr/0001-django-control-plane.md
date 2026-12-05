# ADR-0001: Django and DRF for the control plane

- Status: Accepted
- Date: 2026-12-05

## Context

The control plane owns identity, tenancy, RBAC, API keys, audit, agent and workflow definitions, approvals,
and feature flags. This is relational, transaction-heavy CRUD with strict authorization, migrations, and a
long maintenance horizon. It does not perform long-running inference or high-fan-out streaming.

## Decision

Implement the control plane with **Django 5.2 LTS** and **Django REST Framework**, using PostgreSQL through
psycopg 3 and Redis for caching and rate-limit counters. Code is organized into domain apps
(`accounts`, `tenancy`, `iam`, `audit`, `common`) with a service/selector layer: views handle HTTP, services
own transactions and business rules, selectors own read queries. Gunicorn with threaded workers serves
WSGI. The Django admin is disabled so that every administrative action goes through audited APIs.

## Alternatives

- **FastAPI + SQLAlchemy for everything:** one framework across services, but migrations, authentication,
  validation, and admin-grade CRUD would be assembled from many libraries with more custom code to secure.
- **Spring Boot:** strong for enterprise CRUD and shares the JVM with Flowable, but splits the Python AI
  codebase from the control plane and slows iteration for a Python-centric team.
- **Node.js (NestJS):** viable, but adds a third backend language without a clear benefit.

## Consequences

- Mature ORM, migrations, password hashing, and a large security track record reduce custom security code.
- Synchronous request handling is sufficient for control-plane traffic; streaming lives in FastAPI services.
- DRF + drf-spectacular produce an OpenAPI schema from code, kept in sync by a CI drift check.

## Trade-offs

- Two Python web frameworks in the monorepo (Django, FastAPI) — accepted because their responsibilities do
  not overlap and shared code lives in framework-neutral packages.
- Django's ORM couples domain models to persistence; mitigated by keeping business rules in service
  functions with explicit transactions.
- Django 5.2 LTS instead of 6.1: see [ADR-0013](0013-dependency-version-policy.md).

## Current implementation status

Implemented in Phase 1 (`apps/control-plane`).
