"""Подключение к базе: асинхронный движок, прагмы SQLite, инициализация схемы."""

from __future__ import annotations

import logging
import secrets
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


def _migrate_sqlite(sync_conn) -> None:
    """Лёгкие миграции для уже существующей базы: добавляем недостающие колонки.

    create_all не трогает созданные ранее таблицы, поэтому новые поля
    доезжают только через ALTER TABLE (SQLite умеет только ADD COLUMN).
    """
    if sync_conn.dialect.name != "sqlite":
        return
    from sqlalchemy import inspect

    inspector = inspect(sync_conn)
    event_cols = {column["name"] for column in inspector.get_columns("events")}
    if "status" not in event_cols:
        sync_conn.exec_driver_sql(
            "ALTER TABLE events ADD COLUMN status VARCHAR(16) NOT NULL DEFAULT 'active'"
        )
    for column in ("req_club", "req_coach", "req_city"):
        if column not in event_cols:
            sync_conn.exec_driver_sql(
                f"ALTER TABLE events ADD COLUMN {column} BOOLEAN NOT NULL DEFAULT 0"
            )
    registration_cols = {column["name"] for column in inspector.get_columns("registrations")}
    for column in ("club", "coach", "city"):
        if column not in registration_cols:
            sync_conn.exec_driver_sql(
                f"ALTER TABLE registrations ADD COLUMN {column} VARCHAR(100)"
            )
    member_cols = {column["name"] for column in inspector.get_columns("members")}
    if "is_archived" not in member_cols:  # CA-003: существующим — DEFAULT 0 (False)
        sync_conn.exec_driver_sql(
            "ALTER TABLE members ADD COLUMN is_archived BOOLEAN NOT NULL DEFAULT 0"
        )
    account_cols = {column["name"] for column in inspector.get_columns("accounts")}
    pin_added = False
    if "pin_code" not in account_cols:  # CA-002
        sync_conn.exec_driver_sql("ALTER TABLE accounts ADD COLUMN pin_code VARCHAR(4)")
        pin_added = True
    if "pin_failed_attempts" not in account_cols:
        sync_conn.exec_driver_sql(
            "ALTER TABLE accounts ADD COLUMN pin_failed_attempts INTEGER NOT NULL DEFAULT 0"
        )
    if "pin_locked_until" not in account_cols:
        sync_conn.exec_driver_sql("ALTER TABLE accounts ADD COLUMN pin_locked_until DATETIME")
    if pin_added:
        # существующие семьи получили PIN, который никто не показывал: родитель
        # увидит его в кабинете на `/` (согласовано в CA-002, FR-13)
        rows = sync_conn.exec_driver_sql(
            "SELECT id FROM accounts WHERE pin_code IS NULL"
        ).fetchall()
        for (account_id,) in rows:
            pin = f"{secrets.randbelow(10000):04d}"
            sync_conn.exec_driver_sql(
                "UPDATE accounts SET pin_code = ? WHERE id = ?", (pin, account_id)
            )


async def init_db(engine: AsyncEngine) -> None:
    """Создаёт таблицы, если их ещё нет, и добавляет недостающие колонки."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(_migrate_sqlite)


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """FastAPI-зависимость: сессия на время запроса."""
    sessionmaker: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    async with sessionmaker() as session:
        yield session
