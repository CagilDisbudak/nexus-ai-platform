"""Command-line entry point: ``nexus-agents migrate|makemigration|openapi|serve|worker``."""

from __future__ import annotations

import argparse
import asyncio

from alembic import command
from alembic.config import Config

from nexus_agents.config import Settings, get_settings
from nexus_common.logging import configure_logging


def alembic_config(url: str | None = None) -> Config:
    config = Config()
    config.set_main_option("script_location", "nexus_agents:migrations")
    database_url = url or get_settings().async_database_url
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    return config


async def setup_checkpointer(settings: Settings) -> None:
    from nexus_agents.factory import checkpointer_pool

    async with checkpointer_pool(settings) as saver:
        await saver.setup()


def migrate(settings: Settings) -> None:
    command.upgrade(alembic_config(), "head")
    asyncio.run(setup_checkpointer(settings))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="nexus-agents")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser(
        "migrate", help="Apply database migrations (including the LangGraph checkpointer's)."
    )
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
    worker = commands.add_parser("worker", help="Run the Celery execution worker.")
    worker.add_argument("--concurrency", type=int, default=2)
    args = parser.parse_args(argv)

    settings = get_settings()
    configure_logging(level=settings.log_level, fmt=settings.log_format)
    if args.command == "migrate":
        migrate(settings)
    elif args.command == "makemigration":
        command.revision(alembic_config(), message=args.message, autogenerate=True)
    elif args.command == "openapi":
        import json
        from pathlib import Path

        from nexus_agents.main import create_app

        Path(args.output).write_text(
            json.dumps(create_app(settings).openapi(), indent=2, sort_keys=True) + "\n"
        )
    elif args.command == "worker":
        from nexus_agents.jobs import EXECUTE_QUEUE
        from nexus_agents.worker import app

        app.worker_main(
            ["worker", "--loglevel", settings.log_level, "-Q", EXECUTE_QUEUE, "--concurrency", str(args.concurrency),
             "--pool", "prefork", "--without-gossip", "--without-mingle"]
        )  # fmt: skip
    else:
        import uvicorn

        uvicorn.run(
            "nexus_agents.main:app",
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
