"""Миграции: старая база доезжает до схемы CA-002, PIN выдаётся существующим семьям."""

from __future__ import annotations

import re
import sqlite3

from fastapi.testclient import TestClient

from main import create_app
from tests.helpers import make_settings


def test_migration_adds_members_is_archived(tmp_path):
    """CA-003: старая таблица members без is_archived -> колонка добавлена, False у всех."""
    db = tmp_path / "old_members.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        """
        CREATE TABLE accounts (
            id INTEGER PRIMARY KEY,
            phone VARCHAR(16) NOT NULL UNIQUE,
            telegram_id BIGINT,
            created_at DATETIME
        );
        CREATE TABLE members (
            id INTEGER PRIMARY KEY,
            account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            full_name VARCHAR(200) NOT NULL,
            birth_date VARCHAR(10),
            belt_kyu VARCHAR(50),
            created_at DATETIME,
            updated_at DATETIME
        );
        INSERT INTO accounts (phone, created_at) VALUES ('79991234567', '2026-12-01 10:00:00.000000');
        INSERT INTO members (account_id, full_name, created_at, updated_at)
        VALUES (1, 'Иванов Петя', '2026-12-01 10:00:00.000000', '2026-12-01 10:00:00.000000');
        """
    )
    conn.commit()
    conn.close()

    settings = make_settings(tmp_path, DATABASE_URL=f"sqlite+aiosqlite:///{db}")
    with TestClient(create_app(settings)) as client:
        assert client.get("/healthz").status_code == 200

    conn = sqlite3.connect(db)
    try:
        rows = conn.execute("SELECT full_name, is_archived FROM members").fetchall()
    finally:
        conn.close()
    assert rows == [("Иванов Петя", 0)]


def test_migration_backfills_pin_for_existing_accounts(tmp_path):
    """База «до CA-002»: accounts без pin-колонок -> колонки добавлены, PIN заполнен."""
    db = tmp_path / "old.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        """
        CREATE TABLE accounts (
            id INTEGER PRIMARY KEY,
            phone VARCHAR(16) NOT NULL UNIQUE,
            telegram_id BIGINT,
            created_at DATETIME
        );
        INSERT INTO accounts (phone, created_at)
        VALUES ('79991234567', '2026-12-01 10:00:00.000000');
        """
    )
    conn.commit()
    conn.close()

    settings = make_settings(tmp_path, DATABASE_URL=f"sqlite+aiosqlite:///{db}")
    with TestClient(create_app(settings)) as client:
        assert client.get("/healthz").status_code == 200

    conn = sqlite3.connect(db)
    try:
        row = conn.execute(
            "SELECT pin_code, pin_failed_attempts, pin_locked_until FROM accounts"
        ).fetchone()
    finally:
        conn.close()
    assert row is not None
    pin, attempts, locked = row
    assert isinstance(pin, str) and re.fullmatch(r"\d{4}", pin)
    assert attempts == 0
    assert locked is None
