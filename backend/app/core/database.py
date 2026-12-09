from collections.abc import AsyncGenerator

from sqlalchemy import MetaData, create_engine
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.core.config import get_settings

_initial_settings = get_settings()


class Base(DeclarativeBase):
    """Base declarativa de SQLAlchemy 2.0 (soporta esquema dedicado `DB_SCHEMA`, ej. `felsv` en Supabase)."""

    metadata = MetaData(schema=_initial_settings.db_schema)


_async_engine: AsyncEngine | None = None
_async_session_factory: async_sessionmaker[AsyncSession] | None = None
_sync_session_factory: sessionmaker[Session] | None = None


def get_async_engine() -> AsyncEngine:
    global _async_engine
    if _async_engine is None:
        settings = get_settings()
        db_url = settings.normalized_async_database_url
        connect_args: dict = {}
        engine_kwargs: dict = {"echo": False}

        if db_url.startswith("sqlite"):
            connect_args = {"check_same_thread": False}
        else:
            is_pooler = (
                settings.serverless_mode
                or "pooler.supabase.com" in db_url
                or ":6543/" in db_url
            )
            if is_pooler:
                # Requerido para Vercel Serverless y Supabase Transaction Pooler (Supavisor/PgBouncer)
                engine_kwargs["poolclass"] = NullPool
                connect_args = {
                    "statement_cache_size": 0,
                    "prepared_statement_cache_size": 0,
                }
            else:
                engine_kwargs["pool_pre_ping"] = True

        _async_engine = create_async_engine(
            db_url,
            connect_args=connect_args,
            **engine_kwargs,
        )
    return _async_engine


def get_async_session_factory() -> async_sessionmaker[AsyncSession]:
    global _async_session_factory
    if _async_session_factory is None:
        _async_session_factory = async_sessionmaker(
            bind=get_async_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
    return _async_session_factory


def get_sync_session_factory() -> sessionmaker[Session]:
    """Fábrica síncrona utilizada por los workers de Celery."""
    global _sync_session_factory
    if _sync_session_factory is None:
        settings = get_settings()
        engine = create_engine(settings.sync_database_url, pool_pre_ping=True)
        _sync_session_factory = sessionmaker(
            bind=engine,
            expire_on_commit=False,
            autoflush=False,
        )
    return _sync_session_factory


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """Dependencia FastAPI que entrega una sesión asíncrona por request."""
    session_factory = get_async_session_factory()
    async with session_factory() as session:
        yield session
