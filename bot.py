"""Telegram-бот на aiogram 3: хендлеры и отправка поста события тренеру.

Бот живёт в одном процессе с FastAPI (см. lifespan в main.py):
- polling — по умолчанию, удобно локально (не нужен HTTPS);
- webhook — на сервере, апдейты приходят на POST /webhook/telegram;
- off — бот выключен (тесты, сайт без Telegram).
"""

from __future__ import annotations

import logging
from html import escape

from aiogram import Bot, Dispatcher, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import CommandObject, CommandStart
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    WebAppInfo,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import Settings
from models import Event
from services.events import render_tg_post

logger = logging.getLogger(__name__)

DEEP_LINK_PREFIX = "ev_"

_bot_context: dict = {}


def build_bot(settings: Settings) -> Bot:
    return Bot(
        token=settings.BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )


def build_dispatcher() -> Dispatcher:
    dp = Dispatcher()
    dp.include_router(router)
    return dp


def event_keyboard(
    settings: Settings, event: Event, bot_username: str = ""
) -> InlineKeyboardMarkup | None:
    """Кнопка поста. Ставим только ссылку на Mini App (t.me?startapp=...):
    кнопку web_app нельзя показать в группе, а пересланные сообщения —
    самый частый путь доставки поста. Без t.me-ссылки (имя бота неизвестно)
    кнопки нет — в тексте поста остаётся прямая ссылка BASE_URL/e/<slug>."""
    from services.events import telegram_app_link

    link = telegram_app_link(settings, event.slug, bot_username)
    if not link:
        return None
    button = InlineKeyboardButton(text="✍️ Записаться", url=link)
    return InlineKeyboardMarkup(inline_keyboard=[[button]])


def admin_start_keyboard(settings: Settings) -> InlineKeyboardMarkup | None:
    """Кнопки под /start тренера (CA-004): кабинет и его семья как родитель.

    Ведут на корень Mini App (автомаршрут определит тренера и откроет /admin)
    и на родительский ЛК /family (без автомаршрута). Telegram принимает
    web_app-кнопки только на https, поэтому при http (локальный запуск)
    кнопки нет.
    """
    if not settings.BASE_URL.startswith("https://"):
        return None
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🛠 Открыть кабинет",
                    web_app=WebAppInfo(url=f"{settings.BASE_URL}/"),
                )
            ],
            [
                InlineKeyboardButton(
                    text="🏠 Моя семья",
                    web_app=WebAppInfo(url=f"{settings.BASE_URL}/family"),
                )
            ],
        ]
    )


def parent_start_keyboard(settings: Settings) -> InlineKeyboardMarkup | None:
    """Кнопка «Мои заявки» под /start родителя (CA-002, FR-12).

    Как и web_app-кнопку тренера, Telegram принимает только на https:
    при http (локальный запуск) кнопки нет.
    """
    if not settings.BASE_URL.startswith("https://"):
        return None
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📋 Мои заявки",
                    web_app=WebAppInfo(url=f"{settings.BASE_URL}/"),
                )
            ]
        ]
    )


router = Router()


@router.message(CommandStart())
async def cmd_start(message: Message, command: CommandObject, bot: Bot) -> None:
    """/start и deep link /start ev_<slug>.

    По deep link бот присылает пост события с кнопкой: это запасной путь
    для TG_DIRECT_LINK=false и удобный способ переслать событие из бота.
    """
    settings: Settings = _bot_context.get("settings")  # type: ignore[union-attr]
    payload = (command.args or "").strip()

    if payload.startswith(DEEP_LINK_PREFIX):
        slug = payload[len(DEEP_LINK_PREFIX) :]
        session: AsyncSession = _bot_context.get("sessionmaker")()  # type: ignore[union-attr]
        try:
            result = await session.execute(select(Event).where(Event.slug == slug))
            event = result.scalar_one_or_none()
        finally:
            await session.close()
        if event is None:
            await message.answer("Событие не найдено — уточните ссылку у тренера.")
            return
        if not event.is_active:
            await message.answer(f"«{escape(event.title)}»: запись закрыта.")
            return
        username = await resolve_bot_username(bot, settings)
        await message.answer(
            render_tg_post(event, settings, username),
            reply_markup=event_keyboard(settings, event, username),
            disable_web_page_preview=True,
        )
        return

    is_admin = message.from_user is not None and message.from_user.id == settings.ADMIN_TG_ID
    if is_admin:
        await message.answer(
            "Привет! Это бот секции карате.\n\n"
            f"• Админка: {settings.BASE_URL}/admin\n"
            f"• Моя семья (как родитель): {settings.BASE_URL}/family\n"
            "• «Опубликовать» в админке пришлёт пост сюда — переслать его в чат группы можно двумя тапами.\n\n"
            "Ссылку на запись родителям можно брать прямо из админки.",
            reply_markup=admin_start_keyboard(settings),
            disable_web_page_preview=True,
        )
    else:
        await message.answer(
            "Привет! Здесь запись на мероприятия секции карате.\n"
            "Нажмите «Мои заявки», чтобы увидеть свои записи,\n"
            "или откройте ссылку на событие из чата группы.",
            reply_markup=parent_start_keyboard(settings),
            disable_web_page_preview=True,
        )


async def resolve_bot_username(bot: Bot, settings: Settings) -> str:
    """Имя бота для ссылок t.me: настройка из .env > getMe.

    Важно: атрибута `bot.username` в aiogram 3 НЕТ — обращение к нему
    падает с AttributeError. Сбой getMe не должен ронять отправку поста:
    вернём пустую строку — пост уйдёт с прямой ссылкой, без t.me-кнопки.
    """
    if settings.TG_BOT_USERNAME:
        return settings.TG_BOT_USERNAME
    try:
        me = await bot.get_me()
        return me.username or ""
    except Exception:
        logger.warning("getMe не удался — пост уйдёт без t.me-кнопки", exc_info=True)
        return ""


async def send_event_to_admin(bot: Bot, settings: Settings, event: Event) -> None:
    """«Отправить мне в Telegram»: пост в личку тренеру для пересылки в чат группы."""
    username = await resolve_bot_username(bot, settings)
    await bot.send_message(
        chat_id=settings.ADMIN_TG_ID,
        text=render_tg_post(event, settings, username),
        reply_markup=event_keyboard(settings, event, username),
        disable_web_page_preview=True,
    )


async def send_pin_to_admin(bot: Bot, settings: Settings, phone_pretty: str, pin: str) -> None:
    """Новый PIN семьи в ЛС тренеру (CA-002, FR-11).

    Вызывающий код ловит исключения: сбой Telegram не должен ронять сброс PIN
    (плашка в админке — основной канал).
    """
    await bot.send_message(
        chat_id=settings.ADMIN_TG_ID,
        text=f"Новый PIN для номера {phone_pretty}: <b>{pin}</b>. Передайте его родителю.",
        disable_web_page_preview=True,
    )


async def store_bot_context(bot: Bot, settings: Settings, sessionmaker) -> None:
    """Кладём настройки и фабрику сессий в конфиг бота — доступны в хендлерах."""
    _bot_context["settings"] = settings
    _bot_context["sessionmaker"] = sessionmaker
