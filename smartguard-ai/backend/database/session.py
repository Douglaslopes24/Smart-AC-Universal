"""Conexão com o PostgreSQL."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from backend.core.config import Settings


class Database:
    def __init__(self, settings: Settings, *, pool_size: int | None = None) -> None:
        self.engine: AsyncEngine = create_async_engine(
            settings.database_url,
            pool_size=pool_size or settings.database_pool_size,
            max_overflow=10,
            pool_pre_ping=True,
            pool_recycle=1800,
            native_inet_types=False,
            connect_args={"timeout": 10, "command_timeout": 60, "server_settings": {"timezone": "UTC"}},
        )
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        """Sessão com commit no fim e rollback em caso de erro."""
        async with self.sessions() as session:
            try:
                yield session
                await session.commit()
            except BaseException:
                await session.rollback()
                raise

    async def close(self) -> None:
        await self.engine.dispose()
