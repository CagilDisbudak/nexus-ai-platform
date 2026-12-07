"""Command-line entry point: ``nexus-knowledge migrate|makemigration|openapi|serve|worker|download-model``."""

from __future__ import annotations

import argparse
import uuid

from alembic import command
from alembic.config import Config

from nexus_common.logging import configure_logging
from nexus_knowledge.config import get_settings


def alembic_config(url: str | None = None) -> Config:
    config = Config()
    config.set_main_option("script_location", "nexus_knowledge:migrations")
    database_url = url or get_settings().async_database_url
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    return config


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="nexus-knowledge")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="Apply database migrations.")
    revision = commands.add_parser("makemigration", help="Autogenerate a migration (development).")
    revision.add_argument("-m", "--message", required=True)
    export = commands.add_parser("openapi", help="Write the OpenAPI document to a file.")
    export.add_argument("--output", required=True)
    serve = commands.add_parser("serve", help="Run the HTTP API.")
    serve.add_argument(
        "--host",
        default="127.0.0.1",
        help="Address to bind (default: loopback only). The container image passes 0.0.0.0.",
    )
    serve.add_argument("--port", type=int, default=8000)
    worker = commands.add_parser("worker", help="Run the Celery ingestion worker.")
    worker.add_argument("--concurrency", type=int, default=1)
    lexical = commands.add_parser(
        "rebuild-lexical",
        help="Rebuild the Elasticsearch index from PostgreSQL (enterprise profile).",
    )
    lexical.add_argument("--knowledge-base", type=uuid.UUID)
    graph = commands.add_parser(
        "rebuild-graph",
        help="Rebuild the Neo4j entity and code graphs from PostgreSQL (enterprise profile).",
    )
    target = graph.add_mutually_exclusive_group()
    target.add_argument("--knowledge-base", type=uuid.UUID)
    target.add_argument("--repository", type=uuid.UUID)
    commands.add_parser(
        "download-model",
        help="Download the configured embedding and reranking models into the cache.",
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    configure_logging(level=settings.log_level, fmt=settings.log_format)
    if args.command == "migrate":
        command.upgrade(alembic_config(), "head")
    elif args.command == "makemigration":
        command.revision(alembic_config(), message=args.message, autogenerate=True)
    elif args.command == "openapi":
        import json
        from pathlib import Path

        from nexus_knowledge.main import create_app

        document = create_app(settings).openapi()
        Path(args.output).write_text(json.dumps(document, indent=2, sort_keys=True) + "\n")
    elif args.command == "download-model":
        from nexus_knowledge.embeddings import get_embedder

        embedder = get_embedder(settings)
        embedder.embed_query("warm up")
        import structlog

        structlog.get_logger("nexus.cli").info(
            "embedding_model_ready",
            backend=embedder.backend,
            model=embedder.model,
            dimension=embedder.dimension,
        )
        from nexus_knowledge.retrieval.rerank import get_reranker

        reranker = get_reranker(settings)
        reranker.score("warm up", ["warm up"])
        structlog.get_logger("nexus.cli").info("reranking_model_ready", model=reranker.model)
    elif args.command in {"rebuild-lexical", "rebuild-graph"}:
        import json

        from nexus_knowledge.db import create_sync, sync_sessions
        from nexus_knowledge.rebuild import rebuild_graph, rebuild_lexical

        sessions = sync_sessions(create_sync(settings.sync_database_url))
        if args.command == "rebuild-lexical":
            result: object = {"chunks": rebuild_lexical(settings, sessions, args.knowledge_base)}
        else:
            result = rebuild_graph(
                settings,
                sessions,
                knowledge_base_id=args.knowledge_base,
                repository_id=args.repository,
            )
        print(json.dumps(result))  # noqa: T201 - command output
    elif args.command == "worker":
        from nexus_knowledge.jobs import INGEST_QUEUE
        from nexus_knowledge.worker import app

        app.worker_main(
            ["worker", "--loglevel", settings.log_level, "-Q", INGEST_QUEUE, "--concurrency", str(args.concurrency),
             "--pool", "prefork", "--without-gossip", "--without-mingle"]
        )  # fmt: skip
    else:
        import uvicorn

        uvicorn.run(
            "nexus_knowledge.main:app",
            host=args.host,
            port=args.port,
            loop="uvloop",
            http="httptools",
            proxy_headers=True,
            forwarded_allow_ips="*",
            log_config=None,
            access_log=False,
            timeout_graceful_shutdown=25,
        )


if __name__ == "__main__":
    main()
