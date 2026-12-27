from collections.abc import AsyncIterator

from fastapi import Request
from mtt_core.db import Base, create_engine, create_sessionmaker
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

__all__ = ["Base", "create_engine", "create_sessionmaker", "get_session"]


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    sessionmaker: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    async with sessionmaker() as session:
        yield session
