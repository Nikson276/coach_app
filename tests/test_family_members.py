"""«Мои участники» в кабинете (CA-003): добавление, правка, удаление/архивация."""

from __future__ import annotations

import json
import re

from tests.helpers import admin_login, create_event, register_family

BOOTSTRAP_RE = re.compile(r"window\.BOOTSTRAP = (.*?);</script>", re.DOTALL)


def _bootstrap(page_text: str) -> dict:
    match = BOOTSTRAP_RE.search(page_text)
    assert match, "BOOTSTRAP не найден на странице"
    return json.loads(match.group(1))


def _add(client, full_name="Иванов Петя", birth_date="", belt_kyu=""):
    return client.post(
        "/api/family/members",
        json={"full_name": full_name, "birth_date": birth_date, "belt_kyu": belt_kyu},
    )


def _edit(client, member_id, **fields):
    payload = {"full_name": "Иванов Петя", "birth_date": "", "belt_kyu": ""}
    payload.update(fields)
    return client.post(f"/api/family/members/{member_id}/edit", json=payload)


def _delete(client, member_id):
    return client.post(f"/api/family/members/{member_id}/delete", json={})


def _submit(client, slug, member_id=None, full_name="Иванов Петя", **extra):
    item = {"full_name": full_name}
    if member_id is not None:
        item["member_id"] = member_id
    item.update(extra)
    return client.post(f"/api/events/{slug}/registrations", json={"members": [item]})


def _member(client, full_name="Иванов Петя", event=None) -> dict:
    """Профиль из /api/me по ФИО."""
    url = "/api/me" if event is None else f"/api/me?event={event}"
    me = client.get(url).json()
    found = [m for m in me["members"] if m["full_name"] == full_name]
    assert found, me
    return found[0]


# --- доступ и добавление (FR-1/FR-2) ---


def test_add_requires_session(client):
    assert client.post("/api/family/members", json={"full_name": "X"}).status_code == 401


def test_add_member_visible_everywhere(client):
    """Новый профиль: в /api/me, в bootstrap кабинета и на странице события."""
    register_family(client)
    response = _add(client, birth_date="2015", belt_kyu="8 кю")
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True and data["action"] == "created"
    assert data["members"][0]["full_name"] == "Иванов Петя"
    assert data["members"][0]["birth_date"] == "2015"

    cabinet = _bootstrap(client.get("/").text)
    assert cabinet["me"]["members"][0]["birth_date"] == "2015"

    # admin-cookie не мешает семейной: событие открывается с теми же куки
    admin_login(client)
    create_event(client, "Турнир", slug="add-1")
    page = client.get("/e/add-1")
    members = _bootstrap(page.text)["me"]["members"]
    assert [m["full_name"] for m in members] == ["Иванов Петя"]


def test_add_validation(client):
    register_family(client)
    response = _add(client, full_name="")
    assert response.status_code == 422
    assert response.json()["errors"][0]["field"] == "full_name"

    response = _add(client, full_name="Тест Тест", birth_date="20a15")
    assert response.status_code == 422
    assert response.json()["errors"][0]["field"] == "birth_date"

    # полная дата сворачивается в год (как при записи)
    assert _add(client, full_name="Месяц Май", birth_date="15.03.2015").status_code == 200
    member = _member(client, "Месяц Май")
    assert member["birth_date"] == "2015"


def test_add_duplicate_name_rejected(client):
    """FR-3: дубль ФИО в семье — отказ, включая регистр и лишние пробелы."""
    register_family(client)
    assert _add(client, full_name="Иванов Петя").status_code == 200
    response = _add(client, full_name="Иванов Петя")
    assert response.status_code == 422
    assert response.json()["errors"][0]["field"] == "full_name"
    response = _add(client, full_name="  иванов   петя ")
    assert response.status_code == 422


# --- правка (FR-3/FR-7) ---


def test_edit_updates_profile(client):
    register_family(client)
    _add(client)
    member = _member(client)
    response = _edit(
        client, member["id"], full_name="Иванов Пётр", birth_date="2016", belt_kyu="7 кю"
    )
    assert response.status_code == 200
    data = client.get("/api/me").json()["members"][0]
    assert data["full_name"] == "Иванов Пётр"
    assert data["birth_date"] == "2016"
    assert data["belt_kyu"] == "7 кю"


def test_edit_duplicate_name_rejected(client):
    register_family(client)
    _add(client, full_name="Иванов Петя")
    _add(client, full_name="Петров Саша")
    sasha = _member(client, "Петров Саша")
    response = _edit(client, sasha["id"], full_name="иванов петя")
    assert response.status_code == 422


def test_edit_foreign_member_404(client):
    register_family(client, phone="89990000001")
    _add(client, full_name="Первый Ребёнок")
    client.post("/api/auth/logout", json={})
    register_family(client, phone="89990000002")
    response = _edit(client, 1, full_name="Захват Чужой")
    assert response.status_code == 404
    assert response.json()["detail"] == "member_not_found"


def test_edit_syncs_active_registrations(client):
    """FR-7: правка профиля обновляет год и пояс в заявках активных событий
    (значение в заявке совпадало со старым значением профиля, включая пустое);
    заявка завершённого события не меняется; список тренера видит новое."""
    register_family(client)
    _add(client, birth_date="2010")
    member = _member(client)

    admin_login(client)
    open_id = create_event(client, "Активный турнир", slug="sync-open", birth=True)
    done_id = create_event(client, "Завершённый турнир", slug="sync-done", birth=True)

    assert _submit(client, "sync-open", member["id"], birth_date="2010").status_code == 200
    assert _submit(client, "sync-done", member["id"], birth_date="2010").status_code == 200
    assert client.post(
        f"/admin/events/{done_id}/complete", follow_redirects=False
    ).status_code == 303

    # правка года: активная заявка следует за профилем, завершённая — нет
    assert _edit(client, member["id"], birth_date="2011").status_code == 200
    reg = client.get("/api/me?event=sync-open").json()["members"][0]["registration"]
    assert reg["birth_date"] == "2011"
    reg_done = client.get("/api/me?event=sync-done").json()["members"][0]["registration"]
    assert reg_done["birth_date"] == "2010"

    # правка пояса «включая пустое»: в заявке было пусто — заполнится;
    # год передаём явно — пустое значение в форме тоже синхронизируется
    assert _edit(
        client, member["id"], birth_date="2011", belt_kyu="7 кю"
    ).status_code == 200
    reg = client.get("/api/me?event=sync-open").json()["members"][0]["registration"]
    assert reg["belt_kyu"] == "7 кю"
    assert reg["birth_date"] == "2011"

    # список тренера видит обновлённый год
    assert "2011" in client.get(f"/admin/event/{open_id}").text


# --- удаление и архивация (FR-4/FR-5/FR-8) ---


def test_delete_without_registrations_removes_row(client):
    register_family(client)
    _add(client)
    member = _member(client)
    response = _delete(client, member["id"])
    assert response.status_code == 200
    assert response.json()["action"] == "deleted"
    assert client.get("/api/me").json()["members"] == []
    # строка удалена из базы: повторное добавление — «created», не «revived»
    response = _add(client)
    assert response.json()["action"] == "created"


def test_delete_blocked_with_active_registrations(client):
    """FR-5: активные заявки блокируют удаление (409 + события со ссылками,
    is_open различает открытый приём); после отмены заявки удаление работает,
    но закрытое событие держит участника до завершения тренером."""
    register_family(client)
    _add(client)
    member = _member(client)

    admin_login(client)
    create_event(client, "Открытый турнир", slug="del-open")
    closed_id = create_event(client, "Закрытый турнир", slug="del-closed")

    assert _submit(client, "del-open", member["id"]).status_code == 200
    assert _submit(client, "del-closed", member["id"]).status_code == 200
    assert client.post(
        f"/admin/events/{closed_id}/toggle", follow_redirects=False
    ).status_code == 303  # приём закрыт, событие ещё active

    response = _delete(client, member["id"])
    assert response.status_code == 409
    data = response.json()
    assert data["code"] == "has_active_registrations"
    by_slug = {ev["slug"]: ev for ev in data["events"]}
    assert by_slug["del-open"]["is_open"] is True
    assert by_slug["del-closed"]["is_open"] is False

    # родитель снял участника с открытого события; закрытое держит
    assert client.post(
        "/api/events/del-open/registrations",
        json={"members": [], "remove_member_ids": [member["id"]]},
    ).status_code == 200
    assert _delete(client, member["id"]).status_code == 409

    # тренер завершил закрытое событие — удаление срабатывает
    assert client.post(
        f"/admin/events/{closed_id}/complete", follow_redirects=False
    ).status_code == 303
    response = _delete(client, member["id"])
    assert response.status_code == 200
    assert response.json()["action"] == "archived"
    assert client.get("/api/me").json()["members"] == []


def test_delete_archives_keeps_coach_lists(client):
    """Архивация: у родителя скрыт, в списке и реестре тренера — на месте."""
    admin_login(client)
    done_id = create_event(client, "Прошедший турнир", slug="arch-1")
    client.post("/api/auth/logout", json={})
    register_family(client)
    _add(client)
    member = _member(client)
    assert _submit(client, "arch-1", member["id"]).status_code == 200
    assert client.post(
        f"/admin/events/{done_id}/complete", follow_redirects=False
    ).status_code == 303

    response = _delete(client, member["id"])
    assert response.status_code == 200
    assert response.json()["action"] == "archived"
    assert client.get("/api/me").json()["members"] == []

    # тренер видит участника в архивном списке события и в реестре с пометкой
    page = client.get(f"/admin/event/{done_id}")
    assert "Иванов Петя" in page.text
    families = client.get("/admin/families")
    assert "Иванов Петя" in families.text
    assert "в архиве" in families.text


def test_archive_hidden_from_event_page(client):
    """FR-6: архивного участника нет ни в кабинете, ни в форме события
    (в отрисовке профилей)."""
    admin_login(client)
    done_id = create_event(client, "Прошедший", slug="arch-hidden")
    create_event(client, "Активный", slug="open-hidden")
    register_family(client)
    _add(client)
    member = _member(client)
    assert _submit(client, "arch-hidden", member["id"]).status_code == 200
    client.post(f"/admin/events/{done_id}/complete", follow_redirects=False)
    _delete(client, member["id"])

    assert _bootstrap(client.get("/").text)["me"]["members"] == []
    assert _bootstrap(client.get("/e/open-hidden").text)["me"]["members"] == []
    # возвращение заявкой по member_id — отдельный сценарий FR-8б (ниже)


def test_add_same_name_revives_archived(client):
    """FR-8а: добавление с ФИО архивного возвращает профиль с историей."""
    admin_login(client)
    done_id = create_event(client, "Прошедший", slug="revive-1")
    client.post("/api/auth/logout", json={})
    register_family(client)
    _add(client, birth_date="2014")
    member = _member(client)
    assert _submit(client, "revive-1", member["id"]).status_code == 200
    client.post(f"/admin/events/{done_id}/complete", follow_redirects=False)
    _delete(client, member["id"])

    response = _add(client, full_name="Иванов Петя", birth_date="2015")
    assert response.status_code == 200
    assert response.json()["action"] == "revived"
    revived = client.get("/api/me").json()["members"][0]
    assert revived["id"] == member["id"]  # тот же профиль, история на месте
    assert revived["birth_date"] == "2015"  # непустое значение из формы применилось

    # заявка в завершённом событии сохранена (admin-cookie ещё на клиенте)
    assert "Иванов Петя" in client.get(f"/admin/event/{done_id}").text


def test_submit_revives_by_member_id(client):
    """FR-8б: заявка по member_id архивного профиля возвращает его из архива."""
    admin_login(client)
    done_id = create_event(client, "Прошедший", slug="revive-tab-1")
    create_event(client, "Активный", slug="revive-tab-2")
    client.post("/api/auth/logout", json={})
    register_family(client)
    _add(client)
    member = _member(client)
    assert _submit(client, "revive-tab-1", member["id"]).status_code == 200
    client.post(f"/admin/events/{done_id}/complete", follow_redirects=False)
    _delete(client, member["id"])

    assert _submit(client, "revive-tab-2", member["id"]).status_code == 200
    revived = _member(client, event="revive-tab-2")
    assert revived["id"] == member["id"]
    assert revived["registered"] is True


def test_activate_event_revives_archived_members(client):
    """FR-8в: «Активировать» возвращает участников события из архива."""
    register_family(client)
    _add(client)
    member = _member(client)

    admin_login(client)
    done_id = create_event(client, "Прошедший", slug="re-act")
    assert _submit(client, "re-act", member["id"]).status_code == 200
    assert client.post(
        f"/admin/events/{done_id}/complete", follow_redirects=False
    ).status_code == 303
    _delete(client, member["id"])
    assert client.get("/api/me").json()["members"] == []

    assert client.post(
        f"/admin/events/{done_id}/activate", follow_redirects=False
    ).status_code == 303

    revived = _member(client)
    assert revived["id"] == member["id"]
