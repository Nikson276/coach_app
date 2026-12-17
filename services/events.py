"""События: генерация slug (транслитерация) и тексты постов для ВК / Max / Telegram."""

from __future__ import annotations

import re
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import Settings
from models import Event

TRANSLIT = {
    "а": "a",
    "б": "b",
    "в": "v",
    "г": "g",
    "д": "d",
    "е": "e",
    "ё": "e",
    "ж": "zh",
    "з": "z",
    "и": "i",
    "й": "y",
    "к": "k",
    "л": "l",
    "м": "m",
    "н": "n",
    "о": "o",
    "п": "p",
    "р": "r",
    "с": "s",
    "т": "t",
    "у": "u",
    "ф": "f",
    "х": "h",
    "ц": "c",
    "ч": "ch",
    "ш": "sh",
    "щ": "sch",
    "ъ": "",
    "ы": "y",
    "ь": "",
    "э": "e",
    "ю": "yu",
    "я": "ya",
}

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

_TAG_RE = re.compile(r"<[^>]+>")


def strip_html(text: str) -> str:
    """HTML-пост -> обычный текст (для ручной вставки в мессенджеры)."""
    return _TAG_RE.sub("", text or "").strip()


_templates_env: dict[str, Environment] = {}


def slugify(title: str) -> str:
    """'Городской турнир' -> 'gorodskoy-turnir'."""
    lowered = (title or "").strip().lower()
    translated = "".join(TRANSLIT.get(ch, ch) for ch in lowered)
    slug = re.sub(r"[^a-z0-9]+", "-", translated).strip("-")
    return slug[:60].strip("-") or "event"


async def generate_unique_slug(session: AsyncSession, title: str) -> str:
    base = slugify(title)
    result = await session.execute(select(Event.slug).where(Event.slug.like(f"{base}%")))
    taken = {row[0] for row in result.all()}
    if base not in taken:
        return base
    counter = 2
    while f"{base}-{counter}" in taken:
        counter += 1
    return f"{base}-{counter}"


def slug_is_valid(slug: str) -> bool:
    return bool(SLUG_RE.match(slug)) and 3 <= len(slug) <= 60


def _posts_env() -> Environment:
    key = "posts"
    if key not in _templates_env:
        templates_dir = Path(__file__).resolve().parent.parent / "templates" / "posts"
        _templates_env[key] = Environment(
            loader=FileSystemLoader(templates_dir),
            autoescape=select_autoescape(["html", "jinja"]),
            trim_blocks=True,
            lstrip_blocks=True,
        )
    return _templates_env[key]


def resolve_bot_username(settings: Settings, runtime_username: str = "") -> str:
    """Имя бота для ссылок t.me: явная настройка > полученное от Telegram при старте."""
    return settings.TG_BOT_USERNAME or runtime_username or ""


def telegram_app_link(settings: Settings, slug: str | None = None, bot_username: str = "") -> str:
    """Ссылка, открывающая Mini App из Telegram.

    TG_DIRECT_LINK=true (Mini App настроен в BotFather): t.me/<bot>?startapp=<slug> —
    работает в любом чате и после пересылки. Иначе deep link на бота:
    t.me/<bot>?start=ev_<slug>, бот ответит сообщением с кнопкой.
    Если имя бота неизвестно — возвращаем пустую строку (в посте останется прямая ссылка).
    """
    username = resolve_bot_username(settings, bot_username)
    if not username:
        return ""
    if settings.TG_DIRECT_LINK:
        link = f"https://t.me/{username}?startapp"
        if slug:
            link += f"={slug}"
        return link
    return f"https://t.me/{username}?start=ev_{slug}" if slug else f"https://t.me/{username}"


def event_post_context(event: Event, settings: Settings, bot_username: str = "") -> dict:
    tg_link = telegram_app_link(settings, event.slug, bot_username)
    return {
        "event": event,
        "app_url": f"{settings.BASE_URL}/e/{event.slug}",
        "tg_link": tg_link,
    }


def render_vk_post(event: Event, settings: Settings, bot_username: str = "") -> str:
    """Пост для ВК / Max: обычный текст с прямой ссылкой."""
    template = _posts_env().get_template("post_vk.jinja")
    return template.render(**event_post_context(event, settings, bot_username)).strip()


def render_tg_post(event: Event, settings: Settings, bot_username: str = "") -> str:
    """Пост для бота: HTML с разметкой (parse_mode=HTML)."""
    template = _posts_env().get_template("post_tg.jinja")
    return template.render(**event_post_context(event, settings, bot_username)).strip()
