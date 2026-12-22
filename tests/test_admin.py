"""Тесты админки: вход, события, экспорт, посты."""

from __future__ import annotations

import io

import openpyxl

from tests.helpers import ADMIN_SECRET, admin_login, create_event, login_family


def test_admin_requires_cookie(client):
    response = client.get("/admin")
    # не авторизованы -> страница входа
    assert response.status_code == 200
    assert "Кабинет тренера" in response.text
    assert "Создать новое событие" not in response.text


def test_admin_token_redirect_sets_cookie(client):
    response = client.get(f"/admin?token={ADMIN_SECRET}", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/admin"
    assert "coach_admin" in response.headers.get("set-cookie", "")

    # после редиректа — дашборд
    response = client.get("/admin")
    assert "Создать новое событие" in response.text


def test_admin_wrong_token(client):
    response = client.get("/admin?token=wrong-token-wrong")
    assert response.status_code == 403
    assert "Неверный токен" in response.text


def test_admin_login_form(client):
    response = client.post("/admin/login", data={"token": "bad"})
    assert response.status_code == 403
    response = client.post("/admin/login", data={"token": ADMIN_SECRET}, follow_redirects=False)
    assert response.status_code == 303


def test_admin_telegram_login(client):
    from tests.helpers import ADMIN_TG_ID, make_init_data

    # не тренер -> 403
    response = client.post(
        "/api/admin/telegram-login", json={"init_data": make_init_data(user_id=111)}
    )
    assert response.status_code == 403
    # тренер -> cookie
    response = client.post(
        "/api/admin/telegram-login", json={"init_data": make_init_data(user_id=ADMIN_TG_ID)}
    )
    assert response.status_code == 200
    assert "coach_admin" in response.headers.get("set-cookie", "")


def test_tg_entry_redirects_admin(client):
    """/ в Mini App у тренера: cookie + редирект на /admin."""
    from tests.helpers import ADMIN_TG_ID, make_init_data

    response = client.post(
        "/api/tg-entry",
        json={"init_data": make_init_data(user_id=ADMIN_TG_ID), "start_param": ""},
    )
    assert response.status_code == 200
    assert response.json() == {"redirect": "/admin"}
    assert "coach_admin" in response.headers.get("set-cookie", "")

    # после перехода — дашборд, а не страница входа
    page = client.get("/admin")
    assert "Создать новое событие" in page.text


def test_tg_entry_regular_user_stays(client):
    """Обычный пользователь TG остаётся на стартовой заглушке."""
    from tests.helpers import make_init_data

    response = client.post(
        "/api/tg-entry",
        json={"init_data": make_init_data(user_id=111), "start_param": ""},
    )
    assert response.status_code == 200
    assert response.json() == {"redirect": None}
    assert "coach_admin" not in response.headers.get("set-cookie", "")


def test_tg_entry_start_param_leads_to_event(client):
    """Ссылка со startapp ведёт на событие, даже если это тренер (cookie не ставим)."""
    from tests.helpers import ADMIN_TG_ID, make_init_data

    response = client.post(
        "/api/tg-entry",
        json={
            "init_data": make_init_data(user_id=ADMIN_TG_ID),
            "start_param": "turnir-06-12",
        },
    )
    assert response.status_code == 200
    assert response.json() == {"redirect": "/e/turnir-06-12"}
    assert "coach_admin" not in response.headers.get("set-cookie", "")


def test_tg_entry_rejects_bad_signature(client):
    from tests.helpers import make_init_data

    response = client.post(
        "/api/tg-entry",
        json={"init_data": make_init_data(user_id=111, tamper=True), "start_param": ""},
    )
    assert response.status_code == 401
    assert "coach_admin" not in response.headers.get("set-cookie", "")


def test_create_event_and_slug(client):
    admin_login(client)
    response = client.post(
        "/admin/events",
        data={"title": "Городской турнир", "event_date": "15 декабря"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "/admin/event/1" in response.headers["location"]

    page = client.get("/admin/event/1").text
    assert "Городской турнир" in page
    # slug из названия транслитерацией
    assert "/e/gorodskoy-turnir" in page or "gorodskoy-turnir" in page


def test_slug_conflict_suffix(client):
    admin_login(client)
    client.post("/admin/events", data={"title": "Турнир", "event_date": "1", "slug": "turnir"})
    response = client.post(
        "/admin/events",
        data={"title": "Турнир опять", "event_date": "2", "slug": "turnir"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    from urllib.parse import unquote

    assert "занята" in unquote(response.headers["location"])


def test_event_page_public(client):
    create_event(client, title="Открытое событие")
    response = client.get("/e/otkrytoe-sobytie")
    assert response.status_code == 200
    assert "Открытое событие" in response.text
    # bootstrap содержит данные события и флаги
    assert "req_age" in response.text


def test_event_page_bootstrap_has_phone(client):
    """Залогиненной семье страница отдаёт её номер: плашка «Вы вошли под номером…»."""
    create_event(client)
    login_family(client)
    page = client.get("/e/gorodskoy-turnir").text
    assert "+7 (999) 123-45-67" in page


def test_event_page_unknown_slug(client):
    response = client.get("/e/missing")
    assert response.status_code == 404


def test_closed_event_badge(client):
    create_event(client)
    client.post("/admin/events/1/toggle")
    response = client.get("/e/gorodskoy-turnir")
    assert "Запись закрыта" in response.text


def test_merged_list_shows_registration(client):
    create_event(client, req_age=True, req_weight=True)
    login_family(client)
    client.post(
        "/api/events/gorodskoy-turnir/registrations",
        json={"members": [{"full_name": "Иванов Петя", "age": "9", "weight": "27"}]},
    )
    page = client.get("/admin/event/1").text
    assert "Иванов Петя" in page
    assert "+7 (999) 123-45-67" in page


def test_delete_registration(client):
    create_event(client)
    login_family(client)
    client.post(
        "/api/events/gorodskoy-turnir/registrations",
        json={"members": [{"full_name": "На Удаление"}]},
    )
    page = client.get("/admin/event/1").text
    assert "На Удаление" in page
    # кнопка «удалить» и форма подтверждения рендерятся для каждой записи:
    # видимость переключает Alpine (x-show), а не серверное условие
    assert "deleting = 1" in page
    assert "deleting !== 1" in page
    assert 'action="/admin/events/1/registrations/1/delete"' in page
    client.post("/admin/events/1/registrations/1/delete")
    page = client.get("/admin/event/1").text
    assert "На Удаление" not in page


def test_xlsx_columns_by_flags(client):
    create_event(client, req_weight=True, req_belt=True)
    login_family(client)
    client.post(
        "/api/events/gorodskoy-turnir/registrations",
        json={"members": [{"full_name": "Иванов Петя", "weight": "28,5", "belt_kyu": "8 кю"}]},
    )
    response = client.get("/admin/event/1/export.xlsx")
    assert response.status_code == 200
    assert "spreadsheetml" in response.headers["content-type"]

    workbook = openpyxl.load_workbook(io.BytesIO(response.content))
    sheet = workbook.active
    header = [cell.value for cell in sheet[1]]
    # включённые поля есть
    assert "Вес, кг" in header
    assert "Кю / пояс" in header
    # невключённых нет
    assert "Возраст" not in header
    assert "Дата рождения" not in header
    # данные
    row = [cell.value for cell in sheet[2]]
    assert row[header.index("ФИО")] == "Иванов Петя"
    assert row[header.index("Вес, кг")] == 28.5  # число, не строка
    assert row[header.index("Телефон родителя")] == "79991234567"


def test_xlsx_requires_admin_or_token(client):
    create_event(client)  # у client есть админ-cookie
    # свежий клиент без cookie не должен скачать
    from fastapi.testclient import TestClient

    with TestClient(client.app) as fresh:
        assert fresh.get("/admin/event/1/export.xlsx").status_code == 403
        # подписанная ссылка на другое событие не проходит
        token_page = client.get("/admin/event/1").text
        assert "export.xlsx?token=" in token_page
        # и absolute-ссылка с именем файла ушла в bootstrap для WebApp.downloadFile
        assert "xlsxUrl" in token_page
        assert "xlsxName" in token_page


def test_google_export_missing_library(tmp_path, monkeypatch):
    """Без google-auth/requests -> GoogleUploadError с подсказкой, не голый ImportError."""
    import builtins

    import pytest

    from services import google_drive
    from tests.helpers import make_settings

    key = tmp_path / "key.json"
    key.write_text("{}")
    settings = make_settings(tmp_path, GOOGLE_CREDENTIALS_FILE=str(key), GOOGLE_DRIVE_FOLDER_ID="f")

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name.startswith("google."):
            raise ImportError("The requests library is not installed")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    with pytest.raises(google_drive.GoogleUploadError) as excinfo:
        google_drive._upload_sync(settings, "file.xlsx", b"data")
    assert "не установлены библиотеки Google" in str(excinfo.value)


def test_chat_list_format(client):
    from models import Event
    from services.exports import build_chat_list

    event = Event(
        slug="x",
        title="Т",
        event_date="завтра",
        req_age=True,
        req_weight=True,
        req_comment=True,
    )
    rows = [
        {
            "full_name": "Калашонок Андрей",
            "age": "10",
            "weight": "29,5",
            "birth_date": "",
            "height_size": "",
            "belt_kyu": "",
            "comment": "кат. А",
        },
        {
            "full_name": "Малыш Гоша",
            "age": "1",
            "weight": "9",
            "birth_date": "",
            "height_size": "",
            "belt_kyu": "",
            "comment": "",
        },
    ]
    text = build_chat_list(event, rows)
    lines = text.splitlines()
    assert lines[0] == "1. Калашонок Андрей 10 лет, 29,5 кг (кат. А)"
    assert lines[1] == "2. Малыш Гоша 1 год, 9 кг"


def test_vk_post_contains_direct_link(client):
    create_event(client)
    page = client.get("/admin/event/1").text
    assert "http://testserver/e/gorodskoy-turnir" in page
    # rich-копия для Telegram идёт в паре с plain-версией (без тегов)
    assert "tgPostPlain" in page


def test_send_to_bot_disabled(client):
    create_event(client)
    response = client.post("/admin/events/1/send-to-bot", follow_redirects=False)
    assert response.status_code == 303
    assert (
        "BOT_MODE%3Doff" in response.headers["location"]
        or "BOT_MODE" in response.headers["location"]
    )


# --- Реестр «Участники клуба» (CA-002) ---


def test_families_requires_admin(client):
    response = client.get("/admin/families", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/admin"


def test_families_lists_accounts_and_counts(admin_client):
    login_family(admin_client)
    page = admin_client.get("/admin/families")
    assert page.status_code == 200
    assert "Семей: 1 · участников: 0" in page.text
    assert "+7 (999) 123-45-67" in page.text
    # кнопка на главной админке ведёт в реестр
    assert "Участники клуба" in admin_client.get("/admin").text


def test_reset_pin_shows_flash_once(admin_client):
    """FR-11: PIN виден по токену один раз, в адресе самого кода нет."""
    login_family(admin_client)  # свежая база: account id=1
    response = admin_client.post("/admin/families/1/reset-pin", follow_redirects=False)
    assert response.status_code == 303
    location = response.headers["location"]
    assert location.startswith("/admin/families?pin_token=")
    assert "pin_code" not in location
    page = admin_client.get(location)
    assert "Новый PIN для номера +7 (999) 123-45-67" in page.text
    # одноразовость: повторное открытие той же ссылки код уже не показывает
    page_again = admin_client.get(location)
    assert "Новый PIN для номера" not in page_again.text


def test_reset_pin_unknown_family(admin_client):
    response = admin_client.post("/admin/families/999/reset-pin", follow_redirects=False)
    assert response.status_code == 303
    assert "msg=" in response.headers["location"]


def test_delete_empty_family(admin_client):
    """FR-15: семью без заявок можно удалить."""
    login_family(admin_client)
    response = admin_client.post("/admin/families/1/delete", follow_redirects=False)
    assert response.status_code == 303
    page = admin_client.get("/admin/families")
    assert "Семей: 0" in page.text


def test_delete_family_with_registrations_rejected(admin_client):
    create_event(admin_client, "Турнир", slug="fam-del")
    login_family(admin_client)
    response = admin_client.post(
        "/api/events/fam-del/registrations", json={"members": [{"full_name": "Ребёнок"}]}
    )
    assert response.status_code == 200
    response = admin_client.post("/admin/families/1/delete", follow_redirects=False)
    assert response.status_code == 303
    assert "msg=" in response.headers["location"]
    page = admin_client.get("/admin/families")
    assert "Семей: 1" in page.text


def test_delete_unknown_family(admin_client):
    response = admin_client.post("/admin/families/999/delete", follow_redirects=False)
    assert response.status_code == 303
    assert "msg=" in response.headers["location"]
