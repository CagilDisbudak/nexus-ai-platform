# Security Policy

## Reporting a vulnerability

Please report suspected vulnerabilities privately through GitHub Security Advisories
("Report a vulnerability" on the repository's **Security** tab). Do not open public issues for security
problems.

Include the affected component and version (commit), reproduction steps, impact, and any suggested fix. We
aim to acknowledge reports within five business days and to agree on a disclosure timeline with the
reporter. NexusAI is a community project without a bug bounty.

## Supported versions

NexusAI has not published a release yet. Security fixes are applied to the `main` branch.

## Security model

The platform's security architecture is documented in:

- [ARCHITECTURE.md §11](ARCHITECTURE.md#11-security-architecture-defense-in-depth) — defense-in-depth layers
- [docs/security/identity-and-access.md](docs/security/identity-and-access.md) — authentication, authorization, tenant isolation, audit trail
- [docs/adr](docs/adr/README.md) — decisions such as tenant isolation (ADR-0008) and token design (ADR-0009)

## Deployment guidance

- Run with `NEXUS_ENVIRONMENT=production`, which enforces secure cookies, HSTS, explicit allowed hosts, a
  strong secret key, and externally provided JWT signing keys.
- Terminate TLS in front of the edge and configure `NEXUS_TRUSTED_PROXY_COUNT` to match your proxy chain so
  client IP addresses are derived correctly.
- Never expose PostgreSQL or Redis to untrusted networks; the Compose file binds them to `127.0.0.1`.
- Docker containers alone are not a sufficient isolation boundary for executing untrusted code in a public
  multi-tenant deployment; see the sandboxing documentation once Phase 6 ships.

## Compliance

NexusAI does not claim SOC 2, ISO 27001, PCI DSS, GDPR, or any other compliance certification. Operators are
responsible for their own compliance assessments.
