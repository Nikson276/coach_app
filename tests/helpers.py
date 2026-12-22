"""Хелперы тестов (не фикстуры — pytest их не подбирает)."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from urllib.parse import quote

from fastapi.testclient import TestClient

from config import Settings

BOT_TOKEN = "123456789:AAEdummy_token_for_tests_0000000000"
ADMIN_SECRET = "x" * 32
ADMIN_TG_ID = 4242


def make_settings(tmp_path, **overrides) -> Settings:
    defaults = dict(
        BOT_TOKEN=BOT_TOKEN,
        ADMIN_TG_ID=ADMIN_TG_ID,
        ADMIN_SECRET_TOKEN=ADMIN_SECRET,
        BASE_URL="http://testserver",
        BOT_MODE="off",
        DATABASE_URL=f"sqlite+aiosqlite:///{tmp_path}/test.db",
    )
    defaults.update(overrides)
    return Settings(**defaults)


def make_init_data(
    bot_token: str = BOT_TOKEN,
    user_id: int = 111,
    auth_date: int | None = None,
    tamper: bool = False,
) -> str:
    """Строит валидный initData по алгоритму Telegram (для тестов)."""
    user_json = json.dumps({"id": user_id, "first_name": "Тест"}, ensure_ascii=False)
    auth_date = auth_date if auth_date is not None else int(time.time())
    fields = {"auth_date": str(auth_date), "user": user_json}
    check_string = "\n".join(f"{key}={fields[key]}" for key in sorted(fields))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    received = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    if tamper:
        received = "0" * len(received)
    return f"auth_date={auth_date}&user={quote(user_json)}&hash={received}"


def admin_login(client: TestClient) -> None:
    """Устанавливает админ-cookie на клиенте."""
    response = client.post("/admin/login", data={"token": ADMIN_SECRET}, follow_redirects=False)
    assert response.status_code == 303, getattr(response, "text", "")


# короткие имена флагов -> имена полей формы (birth -> req_birth_date)
FLAG_ALIASES = {"birth": "birth_date"}


def create_event(
    client: TestClient,
    title: str = "Городской турнир",
    slug: str = "",
    **flags,
) -> int:
    """Создаёт событие через админку (сначала логинит тренером), возвращает id.

    Флаги можно передавать с префиксом или без: req_age=True или age=True.
    """
    admin_login(client)
    data = {"title": title, "event_date": "15 декабря"}
    if slug:
        data["slug"] = slug
    for flag, value in flags.items():
        name = flag if flag.startswith("req_") else f"req_{FLAG_ALIASES.get(flag, flag)}"
        data[name] = "true" if value else "false"
    response = client.post("/admin/events", data=data, follow_redirects=False)
    assert response.status_code == 303, response.text
    location = response.headers["location"]
    return int(location.rsplit("/", 1)[1].split("?")[0])


def register_family(client: TestClient, phone: str = "89991234567") -> str:
    """Создаёт семью через /api/auth/phone (CA-002) и возвращает её PIN.

    В ответе также ставится cookie-сессия.
    """
    response = client.post("/api/auth/phone", json={"phone": phone, "init_data": ""})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["authenticated"] is True and data["is_new"] is True
    return data["pin_code"]


def login_family(client: TestClient, phone: str = "89991234567", pin: str | None = None) -> None:
    """Вход семьи: новый номер создаёт семью, существующий требует PIN.

    Повторный вход в том же браузере (куки клиента) PIN не требует.
    """
    response = client.post(
        "/api/auth/phone", json={"phone": phone, "pin": pin or "", "init_data": ""}
    )
    if response.status_code == 401:
        assert pin, "существующий номер без PIN не входит: передайте pin"
        response = client.post(
            "/api/auth/phone", json={"phone": phone, "pin": pin, "init_data": ""}
        )
    assert response.status_code == 200, response.text
