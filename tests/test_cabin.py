"""Кабинет родителя на `/` (CA-002): свои события, статусы, приватность."""

from __future__ import annotations

import json
import re

from tests.helpers import admin_login, create_event, make_init_data, register_family

BOOTSTRAP_RE = re.compile(r"window\.BOOTSTRAP = (.*?);</script>", re.DOTALL)


def _bootstrap(page_text: str) -> dict:
    match = BOOTSTRAP_RE.search(page_text)
    assert match, "BOOTSTRAP не найден на странице"
    return json.loads(match.group(1))


def _submit(client, slug: str, name: str = "Иванов Петя") -> None:
    response = client.post(
        f"/api/events/{slug}/registrations", json={"members": [{"full_name": name}]}
    )
    assert response.status_code == 200, response.text


def test_index_unauthorized_shows_login_form(client):
    """FR-1: заглушка + форма входа; bootstrap без данных семьи."""
    response = client.get("/")
    assert response.status_code == 200
    assert "Войти по номеру телефона" in response.text
    data = _bootstrap(response.text)
    assert data["me"] is None


def test_index_cabinet_shows_only_own_events(client):
    """FR-3/FR-4: только события семьи; deleted скрыт, completed в архиве; PIN в данных (FR-13)."""
    admin_login(client)
    create_event(client, "Открытый турнир", slug="open-1")
    done_id = create_event(client, "Прошедший турнир", slug="done-1")
    gone_id = create_event(client, "Удалённые сборы", slug="gone-1")

    client.post("/api/auth/logout", json={})
    register_family(client)
    _submit(client, "open-1")
    _submit(client, "done-1")

    assert client.post(f"/admin/events/{done_id}/complete", follow_redirects=False).status_code == 303
    assert client.post(f"/admin/events/{gone_id}/delete", follow_redirects=False).status_code == 303

    data = _bootstrap(client.get("/").text)
    assert data["me"] is not None
    assert re.fullmatch(r"\d{4}", data["me"]["pin_code"])
    active = [c["slug"] for c in data["me"]["events"]["active"]]
    completed = [c["slug"] for c in data["me"]["events"]["completed"]]
    assert active == ["open-1"]
    assert completed == ["done-1"]
    assert "gone-1" not in active + completed
    card = data["me"]["events"]["active"][0]
    assert card["members"][0]["full_name"] == "Иванов Петя"


def test_index_hides_other_families(client):
    """FR-3: чужие события и участники не видны."""
    admin_login(client)
    create_event(client, "Турнир", slug="own-1")
    client.post("/api/auth/logout", json={})

    register_family(client, phone="89990000001")
    _submit(client, "own-1", name="Первый Ребёнок")

    # вторая семья без заявок: кабинет пуст, чужих данных нет
    register_family(client, phone="89990000002")
    page = client.get("/")
    data = _bootstrap(page.text)
    assert data["me"]["events"]["active"] == []
    assert "Первый Ребёнок" not in page.text


def test_tg_entry_authenticates_bound_family(client):
    """FR-2: привязанный Telegram авторизуется на `/` (cookie), непривязанный — нет."""
    pin = register_family(client)
    client.post("/api/auth/logout", json={})
    response = client.post(
        "/api/tg-entry", json={"init_data": make_init_data(user_id=777), "start_param": ""}
    )
    assert response.status_code == 200
    assert response.json() == {"redirect": None}
    assert "coach_session" not in response.headers.get("set-cookie", "")

    # привязка по PIN из Mini App (FR-8), затем автовход
    response = client.post(
        "/api/auth/phone",
        json={"phone": "89991234567", "pin": pin, "init_data": make_init_data(user_id=777)},
    )
    assert response.status_code == 200
    client.post("/api/auth/logout", json={})
    response = client.post(
        "/api/tg-entry", json={"init_data": make_init_data(user_id=777), "start_param": ""}
    )
    data = response.json()
    assert data["redirect"] is None
    assert data["authenticated"] is True
    assert "coach_session" in response.headers.get("set-cookie", "")


def test_startapp_redirect_untouched(client):
    """Прямая ссылка Mini App по-прежнему ведёт на событие."""
    response = client.get("/?startapp=turnir-06-12", follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["location"] == "/e/turnir-06-12"


def test_me_without_event_returns_events(client):
    """/api/me без ?event= отдаёт события семьи (кабинет из ответа API)."""
    admin_login(client)
    create_event(client, "Турнир", slug="api-me")
    client.post("/api/auth/logout", json={})
    register_family(client)
    _submit(client, "api-me")
    data = client.get("/api/me").json()
    assert [c["slug"] for c in data["events"]["active"]] == ["api-me"]
    # с ?event= — как раньше, только участники и заявка на событие
    data = client.get("/api/me?event=api-me").json()
    assert "events" not in data
    assert data["members"][0]["registered"] is True
