"""Публичные страницы: лендинг и карточка события (работает и в TG Mini App, и в браузере)."""

import json
from typing import Optional

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from auth import format_phone, read_admin_cookie, read_family_account_id
from config import Settings
from models import Account, Event, Member, Registration
from services import registrations as registrations_service

router = APIRouter()
templates = Jinja2Templates(directory="templates")


def event_public_dict(event: Event) -> dict:
    """Данные события для страницы и bootstrap JSON: только то, что нужно родителю."""
    return {
        "slug": event.slug,
        "title": event.title,
        "event_date": event.event_date,
        "location": event.location or "",
        "description": event.description or "",
        "is_active": event.is_active,
        "status": event.status,
        "req_age": event.req_age,
        "req_weight": event.req_weight,
        "req_height_size": event.req_height_size,
        "req_birth_date": event.req_birth_date,
        "req_belt": event.req_belt,
        "req_comment": event.req_comment,
        "req_club": event.req_club,
        "req_coach": event.req_coach,
        "req_city": event.req_city,
    }


async def family_me(
    request: Request,
    session,
    event: Optional[Event],
    account_id: Optional[int] = None,
    include_events: bool = False,
) -> Optional[dict]:
    """Данные своей семьи для bootstrap: профили + заявки на это событие.

    account_id можно передать явно (только что вошедший пользователь —
    cookie на request ещё не виден). include_events добавляет события
    семьи для кабинета на `/` (FR-3/FR-4). PIN отдаётся всегда: это данные
    самого пользователя, страницы с cookie не кэшируются.
    """
    settings: Settings = request.app.state.settings
    if account_id is None:
        account_id = read_family_account_id(request, settings)
    if account_id is None:
        return None
    account = await session.get(Account, account_id)
    if account is None:
        return None

    registrations_by_member: dict[int, Registration] = {}
    if event is not None:
        result = await session.execute(
            select(Registration).where(Registration.event_id == event.id)
        )
        registrations_by_member = {r.member_id: r for r in result.scalars()}

    result = await session.execute(
        select(Member)
        .where(Member.account_id == account_id, Member.is_archived.is_(False))
        .options(selectinload(Member.registrations))
        .order_by(Member.id)
    )
    members = []
    for member in result.scalars():
        registration = registrations_by_member.get(member.id)
        members.append(
            {
                "id": member.id,
                "full_name": member.full_name,
                "birth_date": member.birth_date or "",
                "belt_kyu": member.belt_kyu or "",
                "registered": registration is not None,
                "registration": (
                    {
                        "age": registration.age or "",
                        "weight": registration.weight or "",
                        "height_size": registration.height_size or "",
                        "birth_date": registration.birth_date or "",
                        "belt_kyu": registration.belt_kyu or "",
                        "comment": registration.comment or "",
                        "club": registration.club or "",
                        "coach": registration.coach or "",
                        "city": registration.city or "",
                    }
                    if registration
                    else None
                ),
            }
        )
    data = {
        "phone": format_phone(account.phone),
        "pin_code": account.pin_code or "",
        "members": members,
    }
    if include_events:
        cards = await registrations_service.family_cabinet_events(session, account)
        # два блока кабинета (FR-4): актуальные и завершённые; deleted исключён выше
        data["events"] = {
            "active": [card for card in cards if card["status"] == "active"],
            "completed": [card for card in cards if card["status"] == "completed"],
        }
    return data


def bootstrap_json(payload: dict) -> str:
    """JSON для встраивания в <script>: `<` экранируем, чтобы строка
    вида `</script>` в названии события не разорвала тег."""
    dumped = json.dumps(payload, ensure_ascii=False)
    return dumped.replace("<", "\\u003c")


@router.get("/")
async def index(request: Request):
    """Лендинг и автоматический маршрут Mini App (CA-002/CA-004). Прямая ссылка
    Mini App открывает / с tgWebAppStartParam — сразу переходим на страницу события;
    JS лендинга всегда вызывает /api/tg-entry (mode=auto), поэтому тренер с семейной
    cookie попадает в /admin, а не в кабинет."""
    start_param = request.query_params.get("tgWebAppStartParam") or request.query_params.get(
        "startapp"
    )
    if start_param:
        return RedirectResponse(f"/e/{start_param}", status_code=302)
    return await _render_cabinet(request, entry_mode="auto")


@router.get("/family")
async def family_page(request: Request):
    """Личный кабинет родителя по постоянному адресу (CA-004): без автомаршрута
    админа — тренер открывает здесь свою семью («Моя семья» в админке и /start)."""
    start_param = request.query_params.get("tgWebAppStartParam") or request.query_params.get(
        "startapp"
    )
    if start_param:
        return RedirectResponse(f"/e/{start_param}", status_code=302)
    return await _render_cabinet(request, entry_mode="cabinet")


async def _render_cabinet(request: Request, entry_mode: str):
    """Кабинет родителя: данные семьи и событий по cookie (FR CA-002/CA-004).

    viewer_admin — есть ли админ-cookie у читателя: только по нему в шапке
    показывается ссылка «Кабинет тренера» (ADMIN_TG_ID клиенту не отдаём).
    entry_mode уходит в JS, который решает, какой mode слать в /api/tg-entry.
    """
    settings: Settings = request.app.state.settings
    me = None
    account_id = read_family_account_id(request, settings)
    if account_id is not None:
        sessionmaker = request.app.state.sessionmaker
        async with sessionmaker() as session:
            account = await session.get(Account, account_id)
            if account is not None:
                me = await family_me(
                    request, session, None, account_id=account.id, include_events=True
                )
    bootstrap = {
        "me": me,
        "viewer_admin": read_admin_cookie(request, settings),
        "entry_mode": entry_mode,
    }
    response = templates.TemplateResponse(
        request,
        "index.html",
        {"bootstrap": bootstrap_json(bootstrap)},
    )
    # лендинг — точка маршрутизации Mini App и персональные данные: не кэшируем
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/e/{slug}")
async def event_page(request: Request, slug: str):
    settings: Settings = request.app.state.settings
    sessionmaker = request.app.state.sessionmaker
    async with sessionmaker() as session:
        result = await session.execute(select(Event).where(Event.slug == slug))
        event = result.scalar_one_or_none()
        me = None
        if event is not None:
            me = await family_me(request, session, event)

    if event is None:
        return templates.TemplateResponse(
            request, "error.html", {"message": "Событие не найдено"}, status_code=404
        )
    if event.status == "deleted":
        # удалённое событие не 404: по старой ссылке — понятный текст об отмене
        return templates.TemplateResponse(
            request,
            "event_gone.html",
            {"event": event},
        )

    start_param = request.query_params.get("tgWebAppStartParam")
    bootstrap = {
        "event": event_public_dict(event),
        "me": me,
        "inTelegram": request.query_params.get("tgWebAppStartParam") is not None
        or "telegram" in request.headers.get("user-agent", "").lower(),
        "startParam": start_param,
        "tgDirectLink": settings.TG_DIRECT_LINK,
    }
    response = templates.TemplateResponse(
        request,
        "event.html",
        {"bootstrap": bootstrap_json(bootstrap), "event": event},
    )
    # страница персональная (cookie-сессия) — не кэшируем
    response.headers["Cache-Control"] = "no-store"
    return response
