"""Where LangGraph keeps conversations: its own tables in the same database."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool


@asynccontextmanager
async def open_memory(database_url: str) -> AsyncIterator[AsyncPostgresSaver]:
    pool = AsyncConnectionPool(
        database_url.replace("+psycopg", ""),
        min_size=1,
        max_size=5,
        open=False,
        # The database may close a quiet connection. Without this the next question would fail.
        check=AsyncConnectionPool.check_connection,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    )
    async with pool:
        memory = AsyncPostgresSaver(pool)
        await memory.setup()
        yield memory
