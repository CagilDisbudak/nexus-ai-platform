# Third-party license inventory (PRD-006)

NexusAI's own code is MIT-licensed. This inventory was produced on 2026-12-07 for the release review. It is not legal
advice.

## Libraries linked into NexusAI images

- **Python** ([python-licenses.md](python-licenses.md), 206 packages, generated from package metadata): permissive
  (MIT, Apache-2.0, BSD, ISC, PSF, MPL-2.0) except:
  - `psycopg`, `psycopg-binary`, and `psycopg-pool` (**LGPL-3.0**): used unmodified as dynamically loaded libraries.
    This is compatible with distributing NexusAI under MIT; keep the LGPL notice and allow replacement of the
    library.
  - `py_rust_stemmers`: no license metadata in the wheel; the upstream repository declares MIT. Re-check before
    redistribution.
- **Dashboard** ([dashboard-licenses.md](dashboard-licenses.md), 139 production packages): MIT, ISC, Apache-2.0,
  BSD-3-Clause, 0BSD, MPL-2.0/Apache-2.0, and the OFL-1.1 Geist fonts. Exceptions:
  - `bpmn-js` is listed as "Unknown": it uses the **bpmn.io license**, which permits use and redistribution provided
    the bpmn.io watermark stays visible. The viewer keeps it (ADR-0036).
- **Java (workflow bridge):** Spring Boot, Flowable, and Tomcat (Apache-2.0); the PostgreSQL JDBC driver
  (BSD-2-Clause).

## Container images run alongside NexusAI (unmodified, separate processes)

| Image | License | Note |
|---|---|---|
| PostgreSQL, Redis 8 | PostgreSQL License; Redis 8 under RSALv2/SSPLv1/AGPLv3 (tri-license) | Redis is used unmodified as a cache; AGPL obligations apply only to modifications offered as a service |
| RabbitMQ | MPL-2.0 | |
| Qdrant, SeaweedFS, Kafka, Flowable, ClickHouse, Jaeger, Prometheus, OpenTelemetry Collector | Apache-2.0 | |
| Elasticsearch 9 | Elastic License 2.0 / SSPL / AGPLv3 (choice) | Enterprise profile only; ELv2 forbids offering Elasticsearch itself as a managed service |
| Neo4j Community | GPLv3 | Enterprise profile only; accessed over the network (Bolt), not linked |
| Grafana | AGPLv3 | Observability profile only; unmodified |
| Langfuse | MIT (core; enterprise directories under a separate license, not enabled) | Observability profile only |
| MinIO | — | Not used (SeaweedFS instead) |

## Conclusion

No dependency prevents distributing NexusAI's source under MIT. Operators who offer NexusAI as a hosted service
should review Elasticsearch (ELv2), Grafana (AGPLv3), Neo4j (GPLv3), and Redis (tri-license) for their deployment
model.
