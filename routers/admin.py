"""Личный кабинет тренера: события, единый список участников, экспорт и публикация."""

import json
import logging
from datetime import datetime
from typing import Optional
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import delete as sa_delete
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from auth import (
    check_admin_token,
    clear_admin_cookie,
    client_ip,
    format_phone,
    make_export_token,
    pop_pin_flash,
    put_pin_flash,
    read_admin_cookie,
    read_export_token,
    set_admin_cookie,
    throttle,
)
from config import Settings
from models import Account, Event, Member, Registration, utcnow
from routers.pages import templates
from services import accounts as accounts_service
from services import exports as exports_service
from services import google_drive
from services.events import (
    generate_unique_slug,
    render_tg_post,
    render_vk_post,
    slug_is_valid,
    strip_html,
)

router = APIRouter(prefix="/admin")

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

logger = logging.getLogger(__name__)


def is_admin(request: Request) -> bool:
    return read_admin_cookie(request, request.app.state.settings)


def admin_redirect(
    path: str, msg: Optional[str] = None, link: Optional[str] = None
) -> RedirectResponse:
    params: dict[str, str] = {}
    if msg:
        params["msg"] = msg
    if link:
        params["link"] = link
    url = path + ("?" + urlencode(params) if params else "")
    return RedirectResponse(url, status_code=303)


async def merged_rows_async(session, event: Event) -> list[dict]:
    result = await session.execute(
        select(Registration, Member, Account)
        .join(Member, Registration.member_id == Member.id)
        .join(Account, Member.account_id == Account.id)
        .where(Registration.event_id == event.id)
        .order_by(Registration.created_at, Registration.id)
    )
    rows: list[dict] = []
    for registration, member, account in result.all():
        rows.append(
            {
                "id": registration.id,
                "full_name": member.full_name,
                "age": registration.age or "",
                "weight": registration.weight or "",
                "height_size": registration.height_size or "",
                "birth_date": registration.birth_date or "",
                "belt_kyu": registration.belt_kyu or "",
                "comment": registration.comment or "",
                "club": registration.club or "",
                "coach": registration.coach or "",
                "city": registration.city or "",
                "phone": account.phone,
                "phone_pretty": format_phone(account.phone),
                "source": registration.source,
                "updated_at": registration.updated_at,
            }
        )
    return rows


def _fmt_dt(value: Optional[datetime], settings: Settings) -> str:
    """Наивное UTC из базы -> локальное время для показа."""
    if value is None:
        return ""
    try:
        tz = ZoneInfo(settings.DISPLAY_TZ)
    except Exception:
        tz = ZoneInfo("Europe/Moscow")
    local = value.replace(tzinfo=ZoneInfo("UTC")).astimezone(tz)
    return local.strftime("%d.%m %H:%M")


def _birth_year(birth_date: Optional[str]) -> str:
    """Год рождения для реестра («2015»), пусто если не распознан."""
    from services.registrations import normalize_birth_year

    return normalize_birth_year(birth_date or "") or ""


@router.get("")
async def admin_root(request: Request, token: Optional[str] = None, msg: Optional[str] = None):
    """Вход: ?token=... из ссылки -> cookie -> редирект, чтобы токен не жил в адресной строке."""
    settings: Settings = request.app.state.settings
    if token is not None:
        if throttle(client_ip(request), "admin-login"):
            return templates.TemplateResponse(
                request,
                "admin_login.html",
                {"error": "Слишком много попыток, подождите минуту"},
                status_code=429,
            )
        if check_admin_token(token, settings):
            response = RedirectResponse("/admin", status_code=303)
            set_admin_cookie(response, settings)
            return response
        return templates.TemplateResponse(
            request, "admin_login.html", {"error": "Неверный токен"}, status_code=403
        )

    if is_admin(request):
        sessionmaker = request.app.state.sessionmaker
        async with sessionmaker() as session:
            result = await session.execute(
                select(Event)
                .options(selectinload(Event.registrations))
                .where(Event.status != "deleted")
                .order_by(Event.created_at.desc(), Event.id.desc())
            )
            events = result.scalars().all()
        active = [event for event in events if event.status == "active"]
        archived_count = len(events) - len(active)
        events_view = [
            {
                "id": event.id,
                "slug": event.slug,
                "title": event.title,
                "event_date": event.event_date,
                "is_active": event.is_active,
                "count": len(event.registrations),
            }
            for event in active
        ]
        return templates.TemplateResponse(
            request,
            "admin.html",
            {"events": events_view, "msg": msg, "archived": False, "archived_count": archived_count},
        )
    return templates.TemplateResponse(request, "admin_login.html", {"error": None})


@router.get("/archive")
async def admin_archive(request: Request, msg: Optional[str] = None):
    """Архив: завершённые события. Список как на главной, но без кнопок создания."""
    if not is_admin(request):
        return RedirectResponse("/admin", status_code=303)
    sessionmaker = request.app.state.sessionmaker
    async with sessionmaker() as session:
        result = await session.execute(
            select(Event)
            .options(selectinload(Event.registrations))
            .where(Event.status == "completed")
            .order_by(Event.created_at.desc(), Event.id.desc())
        )
        events = result.scalars().all()
    events_view = [
        {
            "id": event.id,
            "slug": event.slug,
            "title": event.title,
            "event_date": event.event_date,
            "is_active": event.is_active,
            "count": len(event.registrations),
        }
        for event in events
    ]
    return templates.TemplateResponse(
        request,
        "admin.html",
        {"events": events_view, "msg": msg, "archived": True, "archived_count": 0},
    )


@router.get("/events/delete")
async def delete_event_screen(request: Request):
    """Экран выбора события на удаление (перед подтверждением)."""
    if not is_admin(request):
        return RedirectResponse("/admin", status_code=303)
    sessionmaker = request.app.state.sessionmaker
    async with sessionmaker() as session:
        result = await session.execute(
            select(Event)
            .options(selectinload(Event.registrations))
            .where(Event.status != "deleted")
            .order_by(Event.created_at.desc(), Event.id.desc())
        )
        events = result.scalars().all()
    events_view = [
        {
            "id": event.id,
            "title": event.title,
            "event_date": event.event_date,
            "archived": event.status == "completed",
            "count": len(event.registrations),
        }
        for event in events
    ]
    return templates.TemplateResponse(
        request,
        "admin_delete.html",
        {"events": events_view},
    )


@router.post("/events/delete-select")
async def delete_event_select(request: Request, event_id: int = Form(default=0)):
    """Экран подтверждения: показываем, что именно удалится и что это необратимо."""
    if not is_admin(request):
        return RedirectResponse("/admin", status_code=303)
    if not event_id:
        return admin_redirect("/admin/events/delete", msg="Сначала выберите событие")
    sessionmaker = request.app.state.sessionmaker
    async with sessionmaker() as session:
        event = await _require_event(request, event_id, session)
    if event is None or event.status == "deleted":
        return admin_redirect("/admin/events/delete", msg="Событие не найдено")
    return templates.TemplateResponse(
        request,
        "admin_delete_confirm.html",
        {"event": event, "count": len(event.registrations)},
    )


@router.post("/events/{event_id}/delete")
async def delete_event(request: Request, event_id: int):
    """Удаление мягкое: статус deleted скрывает событие из всех списков,
    а родительская ссылка продолжает открываться с сообщением об отмене."""
    if not is_admin(request):
        return RedirectResponse("/admin", status_code=303)
    sessionmaker = request.app.state.sessionmaker
    async with sessionmaker() as session:
        event = await session.get(Event, event_id)
        if event is None or event.status == "deleted":
            return admin_redirect("/admin", msg="Событие не найдено")
        event.status = "deleted"
        await session.commit()
    return admin_redirect("/admin", msg="Событие удалено")


@router.post("/events/{event_id}/complete")
async def complete_event(request: Request, event_id: int):
    """Завершить событие: уезжает в архив и закрывает приём заявок
    (чтобы у админа не висела плашка «запись открыта» на завершённом)."""
    if not is_admin(request):
        return RedirectResponse("/admin", status_code=303)
    sessionmaker = request.app.state.sessionmaker
    async with sessionmaker() as session:
        event = await session.get(Event, event_id)
        if event is None:
            return admin_redirect("/admin", msg="Событие не найдено")
        event.status = "completed"
        event.is_active = False
        await session.commit()
    return admin_redirect(
        f"/admin/event/{event.id}", msg="Событие завершено — перенесено в архив, приём заявок закрыт"
    )


@router.post("/events/{event_id}/activate")
async def activate_event(request: Request, event_id: int):
    """Вернуть из архива в активные и снова открыть приём заявок
    (зеркально к «Завершить», который приём закрывает). Участники события,
    ушедшие в архив, возвращаются — иначе скрытый профиль остался бы в списке
    активного события (CA-003, FR-8в)."""
    if not is_admin(request):
        return RedirectResponse("/admin", status_code=303)
    sessionmaker = request.app.state.sessionmaker
    async with sessionmaker() as session:
        event = await session.get(Event, event_id)
        if event is None:
            return admin_redirect("/admin", msg="Событие не найдено")
        event.status = "active"
        event.is_active = True
        archived_members = await session.execute(
            select(Member)
            .join(Registration, Registration.member_id == Member.id)
            .where(Registration.event_id == event.id, Member.is_archived.is_(True))
        )
        for member in archived_members.scalars():
            member.is_archived = False
        await session.commit()
    return admin_redirect(f"/admin/event/{event.id}", msg="Событие снова активно, приём заявок открыт")


@router.get("/families")
async def families_page(
    request: Request, pin_token: Optional[str] = None, msg: Optional[str] = None
):
    """Реестр «Участники клуба» (CA-002, FR-9/FR-10): все семьи, поиск, сброс PIN.

    Новый PIN прилетает в ?pin_token= — одноразовый случайный ключ, сам код
    лежит 60 секунд в памяти процесса (см. put_pin_flash).
    """
    if not is_admin(request):
        return RedirectResponse("/admin", status_code=303)
    sessionmaker = request.app.state.sessionmaker
    async with sessionmaker() as session:
        result = await session.execute(
            select(Account)
            .options(selectinload(Account.members).selectinload(Member.registrations))
            .order_by(Account.id)
        )
        accounts = result.unique().scalars().all()
    families_view = []
    members_total = 0
    for account in accounts:
        members_view = [
            {
                "name": member.full_name,
                "year": _birth_year(member.birth_date),
                "archived": member.is_archived,  # CA-003, FR-9: пометка «в архиве»
            }
            for member in account.members
        ]
        members_total += len(account.members)
        search_parts = [account.phone, format_phone(account.phone)]
        search_parts += [member["name"].lower() for member in members_view]
        families_view.append(
            {
                "id": account.id,
                "phone": format_phone(account.phone),
                "phone_raw": account.phone,
                "telegram": account.telegram_id is not None,
                "members": members_view,
                "has_registrations": any(m.registrations for m in account.members),
                "search": " ".join(search_parts),
            }
        )

    pin_flash = None
    if pin_token:
        popped = pop_pin_flash(pin_token)
        if popped is not None:
            account_id, pin = popped
            phone = next(
                (f["phone"] for f in families_view if f["id"] == account_id), ""
            )
            pin_flash = f"Новый PIN для номера {phone}: {pin}. Передайте его родителю."
        else:
            pin_flash = "Ссылка устарела — сгенерируйте PIN заново."
    return templates.TemplateResponse(
        request,
        "admin_families.html",
        {
            "families": families_view,
            "families_json": json.dumps(families_view, ensure_ascii=False).replace("<", "\\u003c"),
            "families_count": len(families_view),
            "members_total": members_total,
            "pin_flash": pin_flash,
            "msg": msg,
        },
    )


@router.post("/families/{account_id}/reset-pin")
async def family_reset_pin(request: Request, account_id: int):
    """Сброс PIN семьи (FR-11): новый код, снятие блокировки, плашка по токену."""
    settings: Settings = request.app.state.settings
    if not is_admin(request):
        return RedirectResponse("/admin", status_code=303)
    sessionmaker = request.app.state.sessionmaker
    async with sessionmaker() as session:
        account = await session.get(Account, account_id)
        if account is None:
            return admin_redirect("/admin/families", msg="Семья не найдена")
        pin = accounts_service.reset_pin(account)
        await session.commit()
        phone_pretty = format_phone(account.phone)
    token = put_pin_flash(account_id, pin)
    bot = request.app.state.bot
    if bot is not None:
        from bot import send_pin_to_admin

        try:
            await send_pin_to_admin(bot, settings, phone_pretty, pin)
        except Exception:
            logger.warning("Не удалось отправить PIN в Telegram (family %s)", account_id)
    return RedirectResponse(f"/admin/families?pin_token={token}", status_code=303)


@router.post("/families/{account_id}/delete")
async def family_delete(request: Request, account_id: int):
    """Удаление семьи без заявок (FR-15). Семья с заявками — отказ."""
    if not is_admin(request):
        return RedirectResponse("/admin", status_code=303)
    sessionmaker = request.app.state.sessionmaker
    async with sessionmaker() as session:
        account = await session.get(Account, account_id)
        if account is None:
            return admin_redirect("/admin/families", msg="Семья не найдена")
        if await accounts_service.family_has_registrations(session, account_id):
            return admin_redirect(
                "/admin/families", msg="У семьи есть заявки — удаление запрещено"
            )
        await session.delete(account)
        await session.commit()
    return admin_redirect("/admin/families", msg="Семья удалена")


@router.get("/login")
async def admin_login_page(request: Request):
    return templates.TemplateResponse(request, "admin_login.html", {"error": None})


@router.post("/login")
async def admin_login(request: Request, token: str = Form(default="")):
    settings: Settings = request.app.state.settings
    if throttle(client_ip(request), "admin-login"):
        return templates.TemplateResponse(
            request,
            "admin_login.html",
            {"error": "Слишком много попыток, подождите минуту"},
            status_code=429,
        )
    if not check_admin_token(token, settings):
        return templates.TemplateResponse(
            request, "admin_login.html", {"error": "Неверный токен"}, status_code=403
        )
    response = RedirectResponse("/admin", status_code=303)
    set_admin_cookie(response, settings)
    return response


@router.post("/logout")
async def admin_logout(request: Request):
    response = RedirectResponse("/admin", status_code=303)
    clear_admin_cookie(response)
    return response


async def _require_event(request: Request, event_id: int, session):
    result = await session.execute(
        select(Event).where(Event.id == event_id).options(selectinload(Event.registrations))
    )
    event = result.scalar_one_or_none()
    return event


@router.post("/events")
async def create_event(
    request: Request,
    title: str = Form(...),
    event_date: str = Form(...),
    location: str = Form(default=""),
    description: str = Form(default=""),
    slug: str = Form(default=""),
    req_age: bool = Form(default=False),
    req_weight: bool = Form(default=False),
    req_height_size: bool = Form(default=False),
    req_birth_date: bool = Form(default=False),
    req_belt: bool = Form(default=False),
    req_comment: bool = Form(default=False),
    req_club: bool = Form(default=False),
    req_coach: bool = Form(default=False),
    req_city: bool = Form(default=False),
):
    if not is_admin(request):
        return RedirectResponse("/admin", status_code=303)

    title = " ".join(title.split())
    event_date = " ".join(event_date.split())
    if not title or not event_date:
        return admin_redirect("/admin", msg="Заполните название и дату")

    slug = " ".join(slug.split()).strip().lower()
    sessionmaker = request.app.state.sessionmaker
    async with sessionmaker() as session:
        if slug:
            if not slug_is_valid(slug):
                return admin_redirect(
                    "/admin", msg="Ссылка (slug): латиница, цифры и дефисы, 3–60 символов"
                )
            from sqlalchemy import select as _select

            exists = await session.execute(_select(Event.id).where(Event.slug == slug))
            if exists.scalar_one_or_none() is not None:
                return admin_redirect("/admin", msg="Такая ссылка уже занята, выберите другую")
        else:
            slug = await generate_unique_slug(session, title)
        event = Event(
            slug=slug,
            title=title,
            event_date=event_date,
            location=" ".join(location.split()) or None,
            description=description.strip() or None,
            is_active=True,
            req_age=req_age,
            req_weight=req_weight,
            req_height_size=req_height_size,
            req_birth_date=req_birth_date,
            req_belt=req_belt,
            req_comment=req_comment,
            req_club=req_club,
            req_coach=req_coach,
            req_city=req_city,
            created_at=utcnow(),
        )
        session.add(event)
        await session.commit()
        return admin_redirect(f"/admin/event/{event.id}", msg="Событие создано")


@router.get("/event/{event_id}")
async def event_detail(
    request: Request, event_id: int, msg: Optional[str] = None, link: Optional[str] = None
):
    settings: Settings = request.app.state.settings
    if not is_admin(request):
        return RedirectResponse("/admin", status_code=303)

    sessionmaker = request.app.state.sessionmaker
    async with sessionmaker() as session:
        event = await _require_event(request, event_id, session)
        if event is None:
            return templates.TemplateResponse(
                request, "error.html", {"message": "Событие не найдено"}, status_code=404
            )
        rows = await merged_rows_async(session, event)

    bot_username = getattr(request.app.state, "bot_username", "") or ""
    xlsx_token = make_export_token(settings, event.id, "xlsx")
    xlsx_path = f"/admin/event/{event.id}/export.xlsx?token={xlsx_token}"
    chat_list = exports_service.build_chat_list(event, rows)
    vk_post = render_vk_post(event, settings, bot_username)
    tg_post = render_tg_post(event, settings, bot_username)
    # `<` экранируем: JSON встраивается в <script> (см. bootstrap_json в pages.py)
    rows_json = json.dumps(
        {
            "chatList": chat_list,
            "vkPost": vk_post,
            "tgPost": tg_post,
            # для «Скопировать пост для Telegram»: rich-text (жирный при вставке)
            # в паре с plain-версией — запасной путь для клиентов без rich-буфера
            "tgPostPlain": strip_html(tg_post),
            # абсолютный URL и имя файла для WebApp.downloadFile в Telegram
            "xlsxUrl": f"{settings.BASE_URL}{xlsx_path}",
            "xlsxName": f"{event.slug}.xlsx",
        },
        ensure_ascii=False,
    ).replace("<", "\\u003c")
    view = {
        "event": event,
        "rows": rows,
        "msg": msg,
        "link": link,
        "chat_list": chat_list,
        "xlsx_url": xlsx_path,
        "google_configured": settings.google_configured,
        "bot_configured": request.app.state.bot is not None,
        "rows_json": rows_json,
    }
    response = templates.TemplateResponse(request, "admin_event.html", view)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@router.post("/events/{event_id}/toggle")
async def toggle_event(request: Request, event_id: int):
    if not is_admin(request):
        return RedirectResponse("/admin", status_code=303)
    sessionmaker = request.app.state.sessionmaker
    async with sessionmaker() as session:
        event = await session.get(Event, event_id)
        if event is None:
            return admin_redirect("/admin", msg="Событие не найдено")
        event.is_active = not event.is_active
        await session.commit()
        state = "открыта" if event.is_active else "закрыта"
        return admin_redirect(f"/admin/event/{event.id}", msg=f"Запись {state}")


@router.post("/events/{event_id}/registrations/{registration_id}/delete")
async def delete_registration(request: Request, event_id: int, registration_id: int):
    if not is_admin(request):
        return RedirectResponse("/admin", status_code=303)
    sessionmaker = request.app.state.sessionmaker
    async with sessionmaker() as session:
        result = await session.execute(
            sa_delete(Registration).where(
                Registration.id == registration_id, Registration.event_id == event_id
            )
        )
        await session.commit()
        msg = "Запись удалена" if result.rowcount else "Запись не найдена"
        return admin_redirect(f"/admin/event/{event_id}", msg=msg)


@router.post("/events/{event_id}/send-to-bot")
async def send_to_bot(request: Request, event_id: int):
    settings: Settings = request.app.state.settings
    if not is_admin(request):
        return RedirectResponse("/admin", status_code=303)
    bot = request.app.state.bot
    if bot is None:
        return admin_redirect(
            f"/admin/event/{event_id}",
            msg="Бот выключен (BOT_MODE=off) — скопируйте пост и отправьте вручную",
        )
    sessionmaker = request.app.state.sessionmaker
    async with sessionmaker() as session:
        event = await session.get(Event, event_id)
    if event is None:
        return admin_redirect("/admin", msg="Событие не найдено")
    from bot import send_event_to_admin

    try:
        await send_event_to_admin(bot, settings, event)
    except Exception as exc:  # TelegramForbiddenError: тренер не нажал Start у бота
        name = type(exc).__name__
        if "Forbidden" in name:
            return admin_redirect(
                f"/admin/event/{event_id}",
                msg="Бот не может написать вам: откройте его в Telegram и нажмите Start",
                link=f"https://t.me/{getattr(bot, 'username', '') or ''}",
            )
        return admin_redirect(f"/admin/event/{event_id}", msg=f"Не удалось отправить: {name}")
    return admin_redirect(
        f"/admin/event/{event_id}", msg="Пост отправлен в личку — перешлите его в чат группы"
    )


@router.get("/event/{event_id}/export.xlsx")
async def export_xlsx(request: Request, event_id: int, token: Optional[str] = None):
    """Скачивание по админ-cookie ИЛИ по короткоживущей подписанной ссылке
    (внутри Telegram webview cookie на файл не действуют)."""
    settings: Settings = request.app.state.settings
    cookie_ok = is_admin(request)
    token_ok = token is not None and read_export_token(settings, token, max_age=300) == (
        event_id,
        "xlsx",
    )
    if not (cookie_ok or token_ok):
        return Response(status_code=403)

    sessionmaker = request.app.state.sessionmaker
    async with sessionmaker() as session:
        event = await _require_event(request, event_id, session)
        if event is None:
            return Response(status_code=404)
        rows = await merged_rows_async(session, event)

    content = exports_service.build_xlsx(event, rows)
    filename = f"{event.slug}.xlsx"
    return Response(
        content=content,
        media_type=XLSX_MIME,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            # для WebApp.downloadFile внутри Telegram (см. доку Mini Apps)
            "Access-Control-Allow-Origin": "https://web.telegram.org",
            "Cache-Control": "no-store",
        },
    )


@router.post("/event/{event_id}/export/google")
async def export_google(request: Request, event_id: int):
    settings: Settings = request.app.state.settings
    if not is_admin(request):
        return RedirectResponse("/admin", status_code=303)
    if not settings.google_configured:
        return admin_redirect(
            f"/admin/event/{event_id}",
            msg="Google не привязан — см. раздел «Google Drive» в README",
        )
    sessionmaker = request.app.state.sessionmaker
    async with sessionmaker() as session:
        event = await _require_event(request, event_id, session)
        if event is None:
            return admin_redirect("/admin", msg="Событие не найдено")
        rows = await merged_rows_async(session, event)

    content = exports_service.build_xlsx(event, rows)
    filename = f"{event.slug} {datetime.now().strftime('%d.%m.%Y')}.xlsx"
    try:
        url = await google_drive.upload_sheet(settings, filename, content)
    except google_drive.GoogleNotConfigured:
        return admin_redirect(f"/admin/event/{event_id}", msg="Google не привязан — см. README")
    except google_drive.GoogleUploadError as exc:
        return admin_redirect(f"/admin/event/{event_id}", msg=f"Google: {exc}")
    except Exception as exc:  # сеть, недоступность API и т.п.
        logger.exception("Не удалось выгрузить в Google (event %s)", event_id)
        return admin_redirect(
            f"/admin/event/{event_id}", msg=f"Не удалось выгрузить: {type(exc).__name__}"
        )
    return admin_redirect(
        f"/admin/event/{event_id}", msg="Таблица сохранена на Google Диск", link=url
    )
