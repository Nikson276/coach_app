"""Тесты записи на события: антидубли, валидация, права, закрытая запись."""

from __future__ import annotations

import asyncio
import io

import httpx
import openpyxl

from tests.helpers import login_family


def submit(client, slug: str, members: list[dict]):
    return client.post(f"/api/events/{slug}/registrations", json={"members": members})


def _create_event_with_slug(client, title: str, slug: str, **flags) -> str:
    from tests.helpers import admin_login

    admin_login(client)
    data = {"title": title, "event_date": "15 декабря", "slug": slug}
    data.update({f"req_{flag}": "true" for flag in flags})
    response = client.post("/admin/events", data=data, follow_redirects=False)
    assert response.status_code == 303, response.text
    return slug


def _admin_login(client):
    """Админ-cookie на том же клиенте (живут вместе с cookie семьи)."""
    from tests.helpers import ADMIN_SECRET

    response = client.post("/admin/login", data={"token": ADMIN_SECRET}, follow_redirects=False)
    assert response.status_code == 303


def test_submit_requires_auth(client):
    response = client.post(
        "/api/events/nope/registrations", json={"members": [{"full_name": "Иван"}]}
    )
    assert response.status_code == 401


def test_submit_unknown_event(client):
    login_family(client)
    response = submit(client, "no-such-event", [{"full_name": "Иван"}])
    assert response.status_code == 404


def test_registration_lifecycle(client):
    slug = _create_event_with_slug(client, "Турнир", "turnir-01", age=True, weight=True)
    login_family(client)

    # первая запись: новый участник
    response = submit(
        client, slug, [{"full_name": "Калашонок Андрей", "age": "10", "weight": "29,5"}]
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["message"] == "Вы записаны!"
    assert data["results"][0]["status"] == "created"
    member_id = data["results"][0]["member_id"]

    # повторная отправка: дубль не создаётся, заявка обновляется
    response = submit(
        client,
        slug,
        [{"member_id": member_id, "full_name": "Калашонок Андрей", "age": "11", "weight": "31"}],
    )
    assert response.status_code == 200
    data = response.json()
    assert data["message"] == "Заявка обновлена"
    assert data["results"][0]["status"] == "updated"
    assert data["results"][0]["member_id"] == member_id

    # профиль обновился из заявки
    me = client.get(f"/api/me?event={slug}").json()
    member = me["members"][0]
    assert member["registered"] is True
    assert member["registration"]["age"] == "11"


def test_new_member_added_inline(client):
    slug = _create_event_with_slug(client, "Сборы", "sbory", belt=True)
    login_family(client)

    response = submit(
        client,
        slug,
        [
            {"full_name": "Калашонок Андрей", "belt_kyu": "8 кю"},
            {"full_name": "Калашонок Илья", "belt_kyu": "10 кю"},
        ],
    )
    assert response.status_code == 200
    assert response.json()["message"] == "Вы записаны!"
    me = client.get(f"/api/me?event={slug}").json()
    assert len(me["members"]) == 2


def test_same_name_reuses_profile(client):
    """Повторное ФИО в другой подаче — тот же профиль, без дублей."""
    slug = _create_event_with_slug(client, "Заказ формы", "forma")
    login_family(client)
    submit(client, slug, [{"full_name": "Андрей"}])
    # то же имя с лишними пробелами и другим регистом
    submit(client, slug, [{"full_name": "  андрей "}])
    me = client.get(f"/api/me?event={slug}").json()
    assert len(me["members"]) == 1


def test_foreign_member_returns_404(client):
    slug = _create_event_with_slug(client, "Событие А", "event-a")
    login_family(client, phone="89990000001")
    response = submit(client, slug, [{"full_name": "Чужой Ребёнок"}])
    member_id = response.json()["results"][0]["member_id"]

    # другая семья пытается записать чужой member_id
    client.post("/api/auth/logout", json={})
    login_family(client, phone="89990000002")
    response = submit(client, slug, [{"member_id": member_id, "full_name": "Чужой Ребёнок"}])
    assert response.status_code == 404


def test_closed_event_returns_409(client):
    _admin_login(client)
    slug = _create_event_with_slug(client, "Закрытое", "closed-event")
    login_family(client)
    response = client.post("/admin/events/1/toggle", follow_redirects=False)
    assert response.status_code == 303
    response = submit(client, slug, [{"full_name": "Опоздавший"}])
    assert response.status_code == 409
    assert response.json()["detail"] == "registration_closed"


def test_required_fields_validated(client):
    slug = _create_event_with_slug(
        client, "Турнир B", "turnir-b", age=True, weight=True, birth=True
    )
    login_family(client)
    response = submit(
        client, slug, [{"full_name": "Иван", "weight": "30", "birth_date": "32.13.2020"}]
    )
    assert response.status_code == 422
    errors = response.json()["errors"]
    fields = {(e["field"], e["index"]) for e in errors}
    assert ("age", 0) in fields
    assert ("birth_date", 0) in fields


def test_optional_comment_can_be_empty(client):
    slug = _create_event_with_slug(client, "Форма C", "forma-c", comment=True)
    login_family(client)
    response = submit(client, slug, [{"full_name": "Иван"}])
    assert response.status_code == 200


def test_source_web_by_default(client):
    _admin_login(client)
    slug = _create_event_with_slug(client, "Источник", "istochnik")
    login_family(client)
    submit(client, slug, [{"full_name": "Иван"}])

    xlsx_bytes = client.get("/admin/event/1/export.xlsx").content
    workbook = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
    sheet = workbook.active
    header = [cell.value for cell in sheet[1]]
    source_col = header.index("Источник")
    assert sheet.cell(row=2, column=source_col + 1).value == "Сайт"


async def test_concurrent_submit_single_registration(tmp_path):
    """Гонка: две одновременные подачи одного участника -> одна заявка."""
    from sqlalchemy import func, select

    from database import create_db_engine
    from main import create_app
    from models import Registration
    from tests.helpers import make_settings

    settings = make_settings(tmp_path)
    app = create_app(settings)

    transport = httpx.ASGITransport(app=app)
    # ASGITransport не запускает lifespan — запускаем вручную (state, БД)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            await client.post("/admin/login", data={"token": settings.ADMIN_SECRET_TOKEN})
            await client.post(
                "/admin/events",
                data={"title": "Гонка", "event_date": "1 января", "slug": "gonka"},
                follow_redirects=False,
            )
            await client.post("/api/auth/phone", json={"phone": "89990000009", "init_data": ""})

            payload = {"members": [{"full_name": "Гонщик"}]}
            responses = await asyncio.gather(
                client.post("/api/events/gonka/registrations", json=payload),
                client.post("/api/events/gonka/registrations", json=payload),
            )
            assert [r.status_code for r in responses] == [200, 200], [r.text for r in responses]
            results = [r.json()["results"] for r in responses]
            created = sum(1 for rs in results for r in rs if r["status"] == "created")
            assert created == 1

        # в базе ровно одна заявка
        engine = create_db_engine(settings)
        async with engine.connect() as conn:
            count = (await conn.execute(select(func.count()).select_from(Registration))).scalar()
        await engine.dispose()
        assert count == 1
