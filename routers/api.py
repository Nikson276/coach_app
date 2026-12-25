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
from models import Account
from routers.pages import family_me
from schemas import (
    AdminTelegramLoginIn,
    AuthNeededOut,
    MemberIn,
    MemberProfileIn,
    PhoneAuthIn,
    RegistrationSubmitOut,
    TelegramAuthIn,
    TgEntryIn,
)
from services import accounts as accounts_service
from services import members as members_service
from services import registrations as registrations_service
from services.events import slug_is_valid
from services.members import ActiveRegistrations, DuplicateName
from services.registrations import MemberNotFound, RegistrationClosed

router = APIRouter(prefix="/api")

logger = logging.getLogger(__name__)


async def _me_response(
    request: Request,
    session: AsyncSession,
    event_slug: Optional[str],
    account_id: Optional[int] = None,
    include_events: bool = False,
):
    from sqlalchemy import select

    from models import Event

    event = None
    if event_slug:
        result = await session.execute(select(Event).where(Event.slug == event_slug))
        event = result.scalar_one_or_none()
        if event is None:
            raise HTTPException(status_code=404, detail="event_not_found")
    return await family_me(
        request, session, event, account_id=account_id, include_events=include_events
    )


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
        request,
        session,
        request.query_params.get("event"),
        account_id=account.id,
        include_events=request.query_params.get("event") is None,
    )
    return {"authenticated": True, **me}


@router.post("/auth/phone")
async def auth_phone(
    payload: PhoneAuthIn,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
):
    """Вход/регистрация семьи по номеру телефона (SMS нет, MVP).

    Новый номер создаёт семью и в ответе отдаёт одноразовый pin_code
    (на `/` новых номеров нет — 404, см. login_only). Существующий номер
    требует 4-значный PIN (CA-002): 401 pin_required / invalid_pin,
    423 pin_locked. Telegram, уже привязанный к этому аккаунту, и браузер
    с его же cookie входят без PIN.
    """
    settings: Settings = request.app.state.settings
    if throttle(client_ip(request), "phone"):
        raise HTTPException(status_code=429, detail="too_many_attempts")

    phone = normalize_phone(payload.phone)
    if phone is None:
        raise HTTPException(status_code=400, detail="invalid_phone")

    pin = (payload.pin or "").strip()
    if pin and (not pin.isdigit() or len(pin) != 4):
        raise HTTPException(status_code=400, detail="invalid_pin")

    init_data = payload.init_data or request.headers.get("x-tg-init-data", "")
    tg_data = validate_init_data(init_data, settings.BOT_TOKEN, settings.INIT_DATA_MAX_AGE)
    telegram_id: Optional[int] = tg_data["user"]["id"] if tg_data and tg_data.get("user") else None

    event_slug = request.query_params.get("event")
    # кабинет на `/` рендерится из ответа без перезагрузки — без ?event= нужен список событий
    include_events = event_slug is None

    async def success_response(account: Account, source: str, is_new: bool):
        set_family_cookie(response, account.id, settings, source=source)
        me = await _me_response(
            request, session, event_slug, account_id=account.id, include_events=include_events
        )
        return {"authenticated": True, "is_new": is_new, "pin_code": account.pin_code, **me}

    account = await accounts_service.find_by_phone(session, phone)
    if account is None:
        if payload.login_only:
            # FR-14: на `/` семью не создаём — только через /e/{slug}
            raise HTTPException(status_code=404, detail="account_not_found")
        # телефон новый: если Telegram уже привязан к другой семье — переносим на новую
        if telegram_id is not None:
            other = await accounts_service.find_by_telegram_id(session, telegram_id)
            if other is not None:
                other.telegram_id = None
        account = await accounts_service.create_account(session, phone, telegram_id)
        await session.commit()
        return await success_response(
            account, "telegram" if telegram_id is not None else "web", is_new=True
        )

    # --- существующий номер ---
    source = "telegram" if telegram_id is not None else "web"

    # подписанный Telegram-владелец этого аккаунта входит без PIN
    if telegram_id is not None and account.telegram_id == telegram_id:
        return await success_response(account, source, is_new=False)

    # cookie этого же аккаунта (повторный визит того же браузера) — PIN не нужен
    cookie_account_id, _ = read_family_session(request, settings)
    if cookie_account_id == account.id:
        if telegram_id is not None:
            await accounts_service.bind_telegram(session, account, telegram_id)
            await session.commit()
        return await success_response(account, source, is_new=False)

    status, info = accounts_service.verify_pin(account, pin)
    await session.commit()  # фиксируем и счётчик промахов, и сброс при успехе
    if status == "locked":
        raise HTTPException(status_code=423, detail={"code": "pin_locked", **info})
    if status == "required":
        raise HTTPException(status_code=401, detail={"code": "pin_required"})
    if status == "wrong":
        raise HTTPException(status_code=401, detail={"code": "invalid_pin", **info})

    if telegram_id is not None:  # FR-8: вход из Mini App привязывает telegram_id
        await accounts_service.bind_telegram(session, account, telegram_id)
        await session.commit()
    return await success_response(account, source, is_new=False)


@router.get("/me")
async def me(
    request: Request, event: Optional[str] = None, session: AsyncSession = Depends(get_session)
):
    settings: Settings = request.app.state.settings
    account_id = read_family_account_id(request, settings)
    if account_id is None:
        raise HTTPException(status_code=401, detail="not_authenticated")
    # без ?event= отдаём и события семьи (кабинет на `/`)
    data = await _me_response(request, session, event, include_events=event is None)
    return {"authenticated": True, **data}


@router.post("/auth/logout")
async def logout(response: Response):
    clear_family_cookie(response)
    return {"ok": True}


# --- «Мои участники» в кабинете (CA-003) ---


async def _require_family_account(request: Request, session: AsyncSession) -> Account:
    """Cookie-сессия обязана указывать на живую семью."""
    settings: Settings = request.app.state.settings
    account_id = read_family_account_id(request, settings)
    if account_id is None:
        raise HTTPException(status_code=401, detail="not_authenticated")
    account = await session.get(Account, account_id)
    if account is None:
        raise HTTPException(status_code=401, detail="not_authenticated")
    return account


async def _cabinet_response(request: Request, session: AsyncSession, account: Account) -> dict:
    """Свежие данные кабинета: клиент обновляет экран ответом того же запроса."""
    return await family_me(
        request, session, None, account_id=account.id, include_events=True
    )


@router.post("/family/members")
async def family_add_member(
    payload: MemberProfileIn,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    """Новый профиль в «Мои участники» (FR-2); ФИО архивного возвращает его (FR-8а)."""
    account = await _require_family_account(request, session)
    errors = members_service.validate_profile(payload)
    if errors:
        return JSONResponse(status_code=422, content={"errors": errors})
    try:
        action = await members_service.add_member(session, account, payload)
    except DuplicateName:
        await session.rollback()
        return JSONResponse(
            status_code=422,
            content={"errors": [
                {"field": "full_name", "message": "Участник с таким ФИО уже есть в семье"}
            ]},
        )
    await session.commit()
    me = await _cabinet_response(request, session, account)
    return {"ok": True, "action": action, **me}


@router.post("/family/members/{member_id}/edit")
async def family_edit_member(
    member_id: int,
    payload: MemberProfileIn,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    """Правка профиля (FR-3) с синхронизацией заявок активных событий (FR-7)."""
    account = await _require_family_account(request, session)
    errors = members_service.validate_profile(payload)
    if errors:
        return JSONResponse(status_code=422, content={"errors": errors})
    try:
        await members_service.update_member(session, account.id, member_id, payload)
    except MemberNotFound:
        await session.rollback()
        raise HTTPException(status_code=404, detail="member_not_found")
    except DuplicateName:
        await session.rollback()
        return JSONResponse(
            status_code=422,
            content={"errors": [
                {"field": "full_name", "message": "Участник с таким ФИО уже есть в семье"}
            ]},
        )
    await session.commit()
    me = await _cabinet_response(request, session, account)
    return {"ok": True, **me}


@router.post("/family/members/{member_id}/delete")
async def family_delete_member(
    member_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    """Удаление/архивация профиля (FR-5); активные заявки блокируют (409 + список событий)."""
    account = await _require_family_account(request, session)
    try:
        action = await members_service.delete_or_archive(session, account.id, member_id)
    except MemberNotFound:
        await session.rollback()
        raise HTTPException(status_code=404, detail="member_not_found")
    except ActiveRegistrations as exc:
        await session.rollback()
        return JSONResponse(
            status_code=409,
            content={"code": "has_active_registrations", "events": exc.events},
        )
    await session.commit()
    me = await _cabinet_response(request, session, account)
    return {"ok": True, "action": action, **me}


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
async def tg_entry(
    payload: TgEntryIn,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
):
    """Автомаршрут с лендинга `/` или из `/family` внутри Mini App (вызывает JS).

    initData приходит в URL-фрагменте и на сервер сам не попадает, поэтому
    личность проверяем здесь. mode=auto: ссылка со startapp ведёт на событие,
    тренер попадает в админку, привязанная семья авторизуется (cookie),
    остальные остаются на заглушке с формой входа. mode=cabinet (CA-004,
    «Моя семья» тренера): админ-ветка пропускается — работает только
    родительский сценарий.
    """
    settings: Settings = request.app.state.settings
    data, reason = validate_init_data_detailed(
        payload.init_data, settings.BOT_TOKEN, settings.INIT_DATA_MAX_AGE
    )
    user = data.get("user") if data else None
    if user is None:
        logger.warning(
            "tg-entry: отказ (%s): init_data=%d симв., start_param=%r, mode=%s",
            reason,
            len(payload.init_data),
            payload.start_param or "",
            payload.mode,
        )
        raise HTTPException(status_code=401, detail="invalid_init_data")

    user_id = user.get("id")
    start_param = payload.start_param.strip()
    if payload.mode == "auto" and start_param and slug_is_valid(start_param):
        logger.info("tg-entry: user %s -> /e/%s", user_id, start_param)
        return {"redirect": f"/e/{start_param}"}
    if payload.mode == "auto" and user_id == settings.ADMIN_TG_ID:
        logger.info("tg-entry: user %s (админ) -> /admin", user_id)
        set_admin_cookie(response, settings)
        return {"redirect": "/admin"}
    # FR-2: привязанный Telegram авторизуем сразу — кабинет отрисуется после reload
    from services import accounts as accounts_service

    account = await accounts_service.find_by_telegram_id(session, user_id)
    if account is not None:
        set_family_cookie(response, account.id, settings, source="telegram")
        logger.info("tg-entry: user %s -> кабинет (family %s)", user_id, account.id)
        return {"redirect": None, "authenticated": True}
    logger.info("tg-entry: user %s -> остаётся на заглушке", user_id)
    return {"redirect": None}
