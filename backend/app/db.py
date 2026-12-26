from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import settings


class Base(DeclarativeBase):
    pass


# Supabase allows 15 connections. Up to 7 here and 5 in app/agent/memory.py leave some for a backup
# and for the moment when a new version of the server starts next to the old one.
engine = create_async_engine(settings.database_url, pool_pre_ping=True, pool_size=2, max_overflow=5)
SessionFactory = async_sessionmaker(engine, expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionFactory() as session:
        yield session
