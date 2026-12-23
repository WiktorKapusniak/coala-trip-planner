import asyncio

from alembic import context
from sqlalchemy import Connection
from sqlalchemy.ext.asyncio import create_async_engine

import app.models  # noqa: F401  registers the tables
from app.config import settings
from app.db import Base


def ours(name: str | None, kind: str, _: dict) -> bool:
    """LangGraph creates and updates its own checkpoint tables, so leave them alone."""
    return not (kind == "table" and name and name.startswith("checkpoint"))


def run(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata, include_name=ours)
    with context.begin_transaction():
        context.run_migrations()


async def main() -> None:
    engine = create_async_engine(settings.database_url)
    async with engine.connect() as connection:
        await connection.run_sync(run)
    await engine.dispose()


asyncio.run(main())
