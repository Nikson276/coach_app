"""Подключение к базе: асинхронный движок, прагмы SQLite, инициализация схемы."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import AsyncIterator

from fastapi import Request
from sqlalchemy import event
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from config import Settings
from models import Base

logger = logging.getLogger(__name__)


def _sqlite_connect_pragmas(dbapi_connection, _connection_record) -> None:
    """Прагмы на каждом новом соединении SQLite.

    WAL — читатели не блокируют писателя; busy_timeout — ждём блокировку вместо
    мгновенного SQLITE_BUSY; foreign_keys — SQLite по умолчанию выключает FK.
    """
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA synchronous=NORMAL")
    finally:
        cursor.close()


def create_db_engine(settings: Settings) -> AsyncEngine:
    is_sqlite = settings.DATABASE_URL.startswith("sqlite")
    engine = create_async_engine(settings.DATABASE_URL, echo=False, future=True)
    if is_sqlite:
        event.listen(engine.sync_engine, "connect", _sqlite_connect_pragmas)
        # для файловой SQLite убеждаемся, что каталог существует
        raw = settings.DATABASE_URL.split("///", 1)[-1]
        if raw and raw != ":memory:":
            Path(raw).parent.mkdir(parents=True, exist_ok=True)
    return engine


def make_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False, autoflush=False)


async def init_db(engine: AsyncEngine) -> None:
    """Создаёт таблицы, если их ещё нет."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """FastAPI-зависимость: сессия на время запроса."""
    sessionmaker: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    async with sessionmaker() as session:
        yield session
