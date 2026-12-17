"""JSON API для родительской страницы события и входа тренера из Mini App."""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from auth import (
    clear_family_cookie,
    client_ip,
    normalize_phone,
    read_family_account_id,
    read_family_session,
    set_admin_cookie,
    set_family_cookie,
    throttle,
    validate_init_data,
    validate_init_data_detailed,
)
from config import Settings
from database import get_session
from routers.pages import family_me
from schemas import (
    AdminTelegramLoginIn,
    AuthNeededOut,
    MemberIn,
    PhoneAuthIn,
    RegistrationSubmitOut,
    TelegramAuthIn,
    TgEntryIn,
)
from services import accounts as accounts_service
from services import registrations as registrations_service
from services.events import slug_is_valid
from services.registrations import MemberNotFound, RegistrationClosed

router = APIRouter(prefix="/api")

logger = logging.getLogger(__name__)


async def _me_response(
    request: Request,
    session: AsyncSession,
    event_slug: Optional[str],
    account_id: Optional[int] = None,
):
    from sqlalchemy import select

    from models import Event

    event = None
    if event_slug:
        result = await session.execute(select(Event).where(Event.slug == event_slug))
        event = result.scalar_one_or_none()
        if event is None:
            raise HTTPException(status_code=404, detail="event_not_found")
    return await family_me(request, session, event, account_id=account_id)


def _source_from_request(request: Request) -> str:
    """Источник заявки: cookie помечается 'telegram', если вход был через Mini App."""
    settings: Settings = request.app.state.settings
    _account_id, source = read_family_session(request, settings)
    return source


@router.post("/auth/telegram")
async def auth_telegram(
    payload: TelegramAuthIn,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
):
    """Вход по initData из Mini App: авторизуем, если Telegram уже привязан к телефону."""
    settings: Settings = request.app.state.settings
    data = validate_init_data(payload.init_data, settings.BOT_TOKEN, settings.INIT_DATA_MAX_AGE)
    if data is None or data.get("user") is None:
        raise HTTPException(status_code=401, detail="invalid_init_data")

    telegram_id = data["user"]["id"]
    account = await accounts_service.find_by_telegram_id(session, telegram_id)
    if account is None:
        # Telegram не привязан: остаёмся на шаге телефона (cookie не трогаем)
        return AuthNeededOut()

    set_family_cookie(response, account.id, settings, source="telegram")
    me = await _me_response(
        request, session, request.query_params.get("event"), account_id=account.id
    )
    return {"authenticated": True, **me}


@router.post("/auth/phone")
async def auth_phone(
    payload: PhoneAuthIn,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
):
    """Вход/регистрация семьи по номеру телефона. SMS нет (MVP): номер = ключ семьи."""
    settings: Settings = request.app.state.settings
    if throttle(client_ip(request), "phone"):
        raise HTTPException(status_code=429, detail="too_many_attempts")

    phone = normalize_phone(payload.phone)
    if phone is None:
        raise HTTPException(status_code=400, detail="invalid_phone")

    init_data = payload.init_data or request.headers.get("x-tg-init-data", "")
    tg_data = validate_init_data(init_data, settings.BOT_TOKEN, settings.INIT_DATA_MAX_AGE)
    telegram_id: Optional[int] = tg_data["user"]["id"] if tg_data and tg_data.get("user") else None

    account = await accounts_service.find_by_phone(session, phone)
    if account is None:
        # телефон новый: если Telegram уже привязан к другой семье — переносим на новую
        if telegram_id is not None:
            other = await accounts_service.find_by_telegram_id(session, telegram_id)
            if other is not None:
                other.telegram_id = None
        account = await accounts_service.create_account(session, phone, telegram_id)
    elif telegram_id is not None:
        await accounts_service.bind_telegram(session, account, telegram_id)

    await session.commit()
    source = "telegram" if telegram_id is not None else "web"
    set_family_cookie(response, account.id, settings, source=source)
    me = await _me_response(
        request, session, request.query_params.get("event"), account_id=account.id
    )
    return {"authenticated": True, **me}


@router.get("/me")
async def me(
    request: Request, event: Optional[str] = None, session: AsyncSession = Depends(get_session)
):
    settings: Settings = request.app.state.settings
    account_id = read_family_account_id(request, settings)
    if account_id is None:
        raise HTTPException(status_code=401, detail="not_authenticated")
    data = await _me_response(request, session, event)
    return {"authenticated": True, **data}


@router.post("/auth/logout")
async def logout(response: Response):
    clear_family_cookie(response)
    return {"ok": True}


@router.post("/events/{slug}/registrations")
async def submit_registrations(
    slug: str,
    payload: dict,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    """Запись выбранных участников и снятие снятых галочкой.

    Дубль (event, member) не создаётся — обновляется. remove_member_ids —
    участники семьи, которых нужно удалить из заявки (пока приём открыт).
    """
    settings: Settings = request.app.state.settings
    account_id = read_family_account_id(request, settings)
    if account_id is None:
        raise HTTPException(status_code=401, detail="not_authenticated")

    raw_members = payload.get("members")
    if not isinstance(raw_members, list):
        raise HTTPException(status_code=422, detail="members_required")

    raw_remove = payload.get("remove_member_ids", [])
    if not isinstance(raw_remove, list):
        raise HTTPException(status_code=422, detail="invalid_remove_member_ids")
    remove_ids: list[int] = []
    for value in raw_remove:
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            raise HTTPException(status_code=422, detail="invalid_remove_member_ids")
        remove_ids.append(value)

    if not raw_members and not remove_ids:
        raise HTTPException(status_code=422, detail="members_required")

    items: list[MemberIn] = []
    try:
        items = [MemberIn(**member) for member in raw_members]
    except Exception:
        raise HTTPException(status_code=422, detail="invalid_members")

    from sqlalchemy import select

    from models import Event

    result = await session.execute(select(Event).where(Event.slug == slug))
    event = result.scalar_one_or_none()
    if event is None:
        raise HTTPException(status_code=404, detail="event_not_found")

    source = _source_from_request(request)
    try:
        outcome = await registrations_service.submit_registrations(
            session, event, account_id, items, source, remove_member_ids=remove_ids
        )
    except RegistrationClosed:
        raise HTTPException(status_code=409, detail="registration_closed")
    except MemberNotFound:
        raise HTTPException(status_code=404, detail="member_not_found")

    await session.commit()
    if not outcome.ok:
        return JSONResponse(
            status_code=422,
            content={
                "errors": [
                    {"index": e.index, "field": e.field, "message": e.message}
                    for e in outcome.errors
                ]
            },
        )
    return RegistrationSubmitOut(results=outcome.results, message=outcome.message)


@router.post("/admin/telegram-login")
async def admin_telegram_login(payload: AdminTelegramLoginIn, request: Request, response: Response):
    """Вход тренера из Mini App: initData должен принадлежать ADMIN_TG_ID."""
    settings: Settings = request.app.state.settings
    if throttle(client_ip(request), "admin-login"):
        raise HTTPException(status_code=429, detail="too_many_attempts")
    data = validate_init_data(payload.init_data, settings.BOT_TOKEN, settings.INIT_DATA_MAX_AGE)
    user = data.get("user") if data else None
    if user is None or user.get("id") != settings.ADMIN_TG_ID:
        raise HTTPException(status_code=403, detail="not_admin")
    set_admin_cookie(response, settings)
    return {"ok": True}


@router.post("/tg-entry")
async def tg_entry(payload: TgEntryIn, request: Request, response: Response):
    """Автомаршрут с лендинга `/` внутри Mini App (вызывает JS лендинга).

    initData приходит в URL-фрагменте и на сервер сам не попадает, поэтому
    личность проверяем здесь: ссылка со startapp ведёт на событие, тренер
    попадает в админку (ставим admin-cookie), остальные остаются на заглушке.
    """
    settings: Settings = request.app.state.settings
    data, reason = validate_init_data_detailed(
        payload.init_data, settings.BOT_TOKEN, settings.INIT_DATA_MAX_AGE
    )
    user = data.get("user") if data else None
    if user is None:
        logger.warning(
            "tg-entry: отказ (%s): init_data=%d симв., start_param=%r",
            reason,
            len(payload.init_data),
            payload.start_param or "",
        )
        raise HTTPException(status_code=401, detail="invalid_init_data")

    user_id = user.get("id")
    start_param = payload.start_param.strip()
    if start_param and slug_is_valid(start_param):
        logger.info("tg-entry: user %s -> /e/%s", user_id, start_param)
        return {"redirect": f"/e/{start_param}"}
    if user_id == settings.ADMIN_TG_ID:
        logger.info("tg-entry: user %s (админ) -> /admin", user_id)
        set_admin_cookie(response, settings)
        return {"redirect": "/admin"}
    logger.info("tg-entry: user %s -> остаётся на заглушке", user_id)
    return {"redirect": None}
