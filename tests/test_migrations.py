"""Миграции: старая база доезжает до схемы CA-002, PIN выдаётся существующим семьям."""

from __future__ import annotations

import re
import sqlite3

from fastapi.testclient import TestClient

from main import create_app
from tests.helpers import make_settings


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
