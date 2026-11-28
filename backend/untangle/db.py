from collections.abc import AsyncIterator
from functools import lru_cache

from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from .config import settings
from .errors import ApiError


def database_engine(value: str, *, pool_size: int = 5):
    # psycopg works with transaction poolers when automatic prepares are disabled.
    url = make_url(value.replace("postgres://", "postgresql://", 1))
    url = url.set(drivername="postgresql+psycopg").difference_update_query(["pgbouncer", "schema"])
    return create_async_engine(url, pool_pre_ping=True, pool_size=pool_size, max_overflow=0, hide_parameters=True,
                               connect_args={"prepare_threshold": None, "connect_timeout": 5, "client_encoding": "UTF8"})


@lru_cache
def sessions() -> async_sessionmaker[AsyncSession]:
    if not settings().database_url:
        raise ApiError(503, "unavailable", "The workspace database is unavailable.")
    return async_sessionmaker(database_engine(settings().database_url), expire_on_commit=False)


@lru_cache
def rate_sessions() -> async_sessionmaker[AsyncSession]:
    if not settings().database_url:
        raise ApiError(503, "unavailable", "The workspace database is unavailable.")
    return async_sessionmaker(database_engine(settings().database_url, pool_size=2), expire_on_commit=False)


async def session() -> AsyncIterator[AsyncSession]:
    async with sessions().begin() as tx:
        yield tx
