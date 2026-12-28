from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.config.env import Config

engine = create_async_engine(Config.DATABASE_URL, **Config.ENGINE_ARGS)
_sessions = async_sessionmaker(engine, expire_on_commit=False)


@asynccontextmanager
async def session() -> AsyncIterator[AsyncSession]:
    async with _sessions() as db, db.begin():
        yield db
