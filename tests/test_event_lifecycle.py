"""CA-001: завершение/активация/архив/удаление событий + поля «клуб, тренер, город»."""

from __future__ import annotations

import io

import openpyxl

from tests.helpers import admin_login, create_event, login_family


def _submit(client, slug: str, members: list[dict], **extra):
    return client.post(
        f"/api/events/{slug}/registrations", json={"members": members, **extra}
    )


def test_complete_and_activate_roundtrip(admin_client):
    event_id = create_event(admin_client, "Турнир осень")

    # завершаем: кнопка меняется, статус виден, приём заявок закрылся сам
    response = admin_client.post(f"/admin/events/{event_id}/complete", follow_redirects=False)
    assert response.status_code == 303
    page = admin_client.get(f"/admin/event/{event_id}")
    assert "Завершить" not in page.text
    assert "Активировать" in page.text
    assert "Завершено" in page.text
    assert "запись открыта" not in page.text
    assert "запись закрыта" in page.text
    assert "Открыть приём заявок" in page.text

    # с главного список исчез, в архиве появился
    main = admin_client.get("/admin")
    assert "Турнир осень" not in main.text
    assert "Архив событий" in main.text
    archive = admin_client.get("/admin/archive")
    assert "Турнир осень" in archive.text
    assert "завершено" in archive.text

    # активируем обратно: снова на главном, кнопка «Завершить» на месте
    response = admin_client.post(f"/admin/events/{event_id}/activate", follow_redirects=False)
    assert response.status_code == 303
    main = admin_client.get("/admin")
    assert "Турнир осень" in main.text
    archive = admin_client.get("/admin/archive")
    assert "Турнир осень" not in archive.text
    page = admin_client.get(f"/admin/event/{event_id}")
    assert "Завершить" in page.text
    assert "Активировать" not in page.text
    assert "Активно" in page.text
    # активация зеркальна завершению: приём заявок открывается снова
    assert "запись открыта" in page.text
    assert "Закрыть приём заявок" in page.text


def test_complete_is_idempotent(admin_client):
    event_id = create_event(admin_client, "Сборы")
    for _ in range(2):
        response = admin_client.post(f"/admin/events/{event_id}/complete", follow_redirects=False)
        assert response.status_code == 303
    page = admin_client.get(f"/admin/event/{event_id}")
    assert "Завершено" in page.text
    # в архиве ровно один раз
    archive = admin_client.get("/admin/archive")
    assert archive.text.count(">Сборы<") == 1


def test_delete_flow_requires_confirmation(admin_client):
    event_id = create_event(admin_client, "Ошибочное событие")

    # экран выбора: список с предупреждением
    screen = admin_client.get("/admin/events/delete")
    assert screen.status_code == 200
    assert "Ошибочное событие" in screen.text
    assert "Восстановить будет нельзя" in screen.text

    # выбор -> экран подтверждения
    response = admin_client.post(
        "/admin/events/delete-select", data={"event_id": event_id}, follow_redirects=False
    )
    assert response.status_code == 200
    assert "Удалить событие?" in response.text
    assert "Ошибочное событие" in response.text
    assert "Да, удалить событие" in response.text

    # подтверждение -> событие пропадает из всех списков и экрана удаления
    response = admin_client.post(f"/admin/events/{event_id}/delete", follow_redirects=False)
    assert response.status_code == 303
    assert "Ошибочное событие" not in admin_client.get("/admin").text
    assert "Ошибочное событие" not in admin_client.get("/admin/archive").text
    assert "Ошибочное событие" not in admin_client.get("/admin/events/delete").text


def test_deleted_event_public_page_and_submission(admin_client):
    event_id = create_event(admin_client, "Отменённый турнир", slug="cancelled", age=True)
    admin_client.post(f"/admin/events/{event_id}/delete", follow_redirects=False)

    page = admin_client.get("/e/cancelled")
    assert page.status_code == 200
    assert "отменено тренером" in page.text

    login_family(admin_client)
    response = _submit(admin_client, "cancelled", [{"full_name": "Иван"}])
    assert response.status_code == 409


def test_completed_event_rejects_new_registrations(admin_client):
    create_event(admin_client, "Закрытый турнир", slug="done", age=True)
    login_family(admin_client)
    ok = _submit(admin_client, "done", [{"full_name": "Первый", "age": "10"}])
    assert ok.status_code == 200

    # завершаем событие -> запись уже не принимается, даже если приём открыт
    event_id = 1  # в тесте ровно одно событие — оно и первое в чистой базе
    admin_client.post(f"/admin/events/{event_id}/complete", follow_redirects=False)

    late = _submit(admin_client, "done", [{"full_name": "Второй", "age": "11"}])
    assert late.status_code == 409

    # родительская страница получает статус в bootstrap
    page = admin_client.get("/e/done")
    assert '"status": "completed"' in page.text


def test_new_fields_create_form_and_export(admin_client):
    event_id = create_event(
        admin_client, "Межклубный турнир", slug="inter", club=True, coach=True, city=True
    )

    # чекбоксы на форме создания
    main = admin_client.get("/admin")
    for name in ("req_club", "req_coach", "req_city"):
        assert f'name="{name}"' in main.text

    login_family(admin_client)
    response = _submit(
        admin_client,
        "inter",
        [{"full_name": "Андреев Андрей", "club": "СК Восход", "coach": "Петров Пётр", "city": "Тула"}],
    )
    assert response.status_code == 200, response.text

    # колонки в таблице админки + значения
    page = admin_client.get(f"/admin/event/{event_id}")
    for header in ("<th>Клуб</th>", "<th>Тренер</th>", "<th>Город</th>"):
        assert header in page.text
    assert "СК Восход" in page.text
    assert "Петров Пётр" in page.text
    assert "Тула" in page.text

    # xlsx: заголовки и значения на месте
    admin_login(admin_client)
    xlsx = admin_client.get(f"/admin/event/{event_id}/export.xlsx")
    assert xlsx.status_code == 200
    book = openpyxl.load_workbook(io.BytesIO(xlsx.content))
    sheet = book.active
    header = [cell.value for cell in sheet[1]]
    assert "Клуб" in header and "Тренер" in header and "Город" in header
    row = [cell.value for cell in sheet[2]]
    assert "СК Восход" in row and "Петров Пётр" in row and "Тула" in row


def test_required_new_fields_validated(client):
    create_event(client, "Межклубный", slug="need-cc", club=True, coach=True, city=True)
    login_family(client)
    response = _submit(client, "need-cc", [{"full_name": "Иван"}])
    assert response.status_code == 422
    fields = {error["field"] for error in response.json()["errors"]}
    assert fields == {"club", "coach", "city"}
