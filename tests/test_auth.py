"""Тесты аутентификации: телефон, initData, cookie, троттлинг."""

from __future__ import annotations

import time

from auth import (
    check_admin_token,
    format_phone,
    make_export_token,
    normalize_phone,
    read_export_token,
    validate_init_data,
    validate_init_data_detailed,
)
from tests.helpers import BOT_TOKEN, make_init_data


def test_normalize_phone():
    assert normalize_phone("+7 (999) 123-45-67") == "79991234567"
    assert normalize_phone("8 999 123 45 67") == "79991234567"
    assert normalize_phone("9991234567") == "79991234567"  # 10 цифр без кода
    assert normalize_phone("79991234567") == "79991234567"
    assert normalize_phone("+79991234567") == "79991234567"
    assert normalize_phone("") is None
    assert normalize_phone("12345") is None
    assert normalize_phone("8999123456700") is None  # слишком много цифр


def test_format_phone():
    assert format_phone("79991234567") == "+7 (999) 123-45-67"
    assert format_phone("bad") == "bad"


def test_validate_init_data_ok():
    data = validate_init_data(make_init_data(user_id=777), BOT_TOKEN)
    assert data is not None
    assert data["user"]["id"] == 777


def test_validate_init_data_bad_hash():
    assert validate_init_data(make_init_data(tamper=True), BOT_TOKEN) is None


def test_validate_init_data_stale():
    old = int(time.time()) - 3 * 86400
    assert validate_init_data(make_init_data(auth_date=old), BOT_TOKEN) is None
    # свежие в пределах max_age проходят
    fresh = int(time.time()) - 3600
    assert validate_init_data(make_init_data(auth_date=fresh), BOT_TOKEN) is not None


def test_validate_init_data_wrong_bot_token():
    assert validate_init_data(make_init_data(), "987654321:AAAanother_token_00000000000") is None


def test_validate_init_data_garbage():
    assert validate_init_data("", BOT_TOKEN) is None
    assert validate_init_data("not_a_query", BOT_TOKEN) is None
    assert validate_init_data("hash=deadbeef", BOT_TOKEN) is None


def test_validate_init_data_detailed_reasons():
    """Причины отказа нужны для логов tg-entry (что именно не так с initData)."""
    data, reason = validate_init_data_detailed(make_init_data(user_id=777), BOT_TOKEN)
    assert reason == "ok"
    assert data is not None and data["user"]["id"] == 777

    _, reason = validate_init_data_detailed(make_init_data(tamper=True), BOT_TOKEN)
    assert reason == "bad_signature"

    old = int(time.time()) - 3 * 86400
    _, reason = validate_init_data_detailed(make_init_data(auth_date=old), BOT_TOKEN)
    assert reason == "stale"

    _, reason = validate_init_data_detailed("", BOT_TOKEN)
    assert reason == "empty"

    _, reason = validate_init_data_detailed("not_a_query", BOT_TOKEN)
    assert reason == "no_hash"  # строка парсится, но полей и hash в ней нет

    _, reason = validate_init_data_detailed(
        make_init_data(), "987654321:AAAanother_token_00000000000"
    )
    assert reason == "bad_signature"


def test_admin_token_constant_time_compare():
    assert check_admin_token("x" * 32, type("S", (), {"ADMIN_SECRET_TOKEN": "x" * 32})())
    assert not check_admin_token("y" * 32, type("S", (), {"ADMIN_SECRET_TOKEN": "x" * 32})())


def test_export_token_roundtrip():
    class FakeSettings:
        session_secret = "secret"

    settings = FakeSettings()
    token = make_export_token(settings, 5, "xlsx")
    assert read_export_token(settings, token) == (5, "xlsx")
    assert read_export_token(settings, "garbage") is None


def test_phone_login_creates_account(client):
    response = client.post("/api/auth/phone", json={"phone": "89991234567", "init_data": ""})
    assert response.status_code == 200
    data = response.json()
    assert data["authenticated"] is True
    assert data["phone"] == "+7 (999) 123-45-67"
    assert data["members"] == []
    # cookie установлена
    assert "coach_session" in response.cookies


def test_phone_login_invalid(client):
    response = client.post("/api/auth/phone", json={"phone": "abc", "init_data": ""})
    assert response.status_code == 400
    assert response.json()["detail"] == "invalid_phone"


def test_me_requires_session(client):
    assert client.get("/api/me").status_code == 401


def test_me_with_session(client):
    client.post("/api/auth/phone", json={"phone": "89991234567", "init_data": ""})
    response = client.get("/api/me")
    assert response.status_code == 200
    assert response.json()["authenticated"] is True


def test_telegram_auth_unbound_needs_phone(client):
    init_data = make_init_data(user_id=777)
    response = client.post("/api/auth/telegram", json={"init_data": init_data})
    assert response.status_code == 200
    data = response.json()
    assert data["authenticated"] is False
    assert data["need_phone"] is True


def test_telegram_auth_invalid_signature(client):
    response = client.post("/api/auth/telegram", json={"init_data": make_init_data(tamper=True)})
    assert response.status_code == 401


def test_binding_phone_exists_without_telegram(client):
    """Случай 1: семья с телефоном без Telegram — привязка при вводе номера из Mini App."""
    # сначала семья создана без Telegram (зашли по ссылке из ВК)
    client.post("/api/auth/phone", json={"phone": "89991234567", "init_data": ""})
    # Telegram ещё не авторизует автоматически
    response = client.post("/api/auth/telegram", json={"init_data": make_init_data(user_id=777)})
    assert response.json()["need_phone"] is True
    # родитель вводит номер уже из Mini App -> telegram_id привязывается
    response = client.post(
        "/api/auth/phone",
        json={"phone": "89991234567", "init_data": make_init_data(user_id=777)},
    )
    assert response.status_code == 200
    # теперь вход по initData автоматический
    response = client.post("/api/auth/telegram", json={"init_data": make_init_data(user_id=777)})
    assert response.status_code == 200
    data = response.json()
    assert data["authenticated"] is True
    assert data["phone"] == "+7 (999) 123-45-67"


def test_binding_phone_with_other_telegram_not_rebound(client):
    """Случай 3: телефон уже привязан к другому Telegram — не перепривязываем."""
    client.post(
        "/api/auth/phone", json={"phone": "89991234567", "init_data": make_init_data(user_id=111)}
    )
    # другой Telegram-пользователь вводит тот же номер: входит по сессии, привязка не меняется
    response = client.post(
        "/api/auth/phone",
        json={"phone": "89991234567", "init_data": make_init_data(user_id=222)},
    )
    assert response.status_code == 200
    # привязка осталась у первого: он по-прежнему авторизуется автоматически
    response2 = client.post(
        "/api/auth/telegram",
        json={"init_data": make_init_data(user_id=111)},
    )
    assert response2.status_code == 200
    assert response2.json()["authenticated"] is True
    # а второй — нет (его Telegram ни к чему не привязан)
    response3 = client.post(
        "/api/auth/telegram",
        json={"init_data": make_init_data(user_id=222)},
    )
    assert response3.json()["need_phone"] is True
