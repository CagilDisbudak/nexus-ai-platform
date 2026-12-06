"""Alembic environment for the agent engine database (async engine, or a connection passed by the caller)."""

from __future__ import annotations

import asyncio

from alembic import context
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from nexus_agents import models  # noqa: F401 - registers tables on the metadata
from nexus_agents.config import get_settings
from nexus_agents.db import Base

target_metadata = Base.metadata
# LangGraph's checkpointer creates and migrates its own tables (`nexus-agents migrate` runs its setup).
_CHECKPOINT_TABLES = {"checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations"}


def _include(obj: object, name: str | None, type_: str, reflected: bool, compare_to: object) -> bool:
    table = getattr(obj, "table", None)
    table_name = name if type_ == "table" else getattr(table, "name", None)
    return table_name not in _CHECKPOINT_TABLES


def _url() -> str:
    return context.config.get_main_option("sqlalchemy.url") or get_settings().async_database_url


def _run(connection: Connection) -> None:
    context.configure(
        connection=connection, target_metadata=target_metadata, compare_type=True, include_object=_include
    )
    with context.begin_transaction():
        context.run_migrations()


async def _run_async() -> None:
    engine = create_async_engine(_url())
    async with engine.connect() as connection:
        await connection.run_sync(_run)
    await engine.dispose()


if context.is_offline_mode():
    context.configure(
        url=_url(), target_metadata=target_metadata, literal_binds=True, compare_type=True, include_object=_include
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    provided = context.config.attributes.get("connection")
    if provided is not None:
        _run(provided)
    else:
        asyncio.run(_run_async())
