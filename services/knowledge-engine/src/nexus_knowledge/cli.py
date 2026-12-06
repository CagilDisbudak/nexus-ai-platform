"""Command-line entry point: ``nexus-knowledge migrate|makemigration|openapi|serve|worker|download-model``."""

from __future__ import annotations

import argparse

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
    commands.add_parser(
        "download-model", help="Download the configured embedding model into the cache."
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
