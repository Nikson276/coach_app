"""Общие фикстуры: приложение с временной SQLite-базой и выключенным ботом."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from main import create_app
from tests.helpers import admin_login, make_settings


@pytest.fixture(autouse=True)
def _reset_throttle():
    """Лимитер в памяти процесса — между тестами очищаем."""
    from auth import _throttle_buckets

    _throttle_buckets.clear()
    yield
    _throttle_buckets.clear()


@pytest.fixture()
def settings(tmp_path):
    return make_settings(tmp_path)


@pytest.fixture()
def client(settings) -> TestClient:
    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def admin_client(client) -> TestClient:
    """Клиент с активной админ-сессией."""
    admin_login(client)
    return client
