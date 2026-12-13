"""Тесты бота: пост события, кнопка, deep link. Без реального Telegram."""

from __future__ import annotations

from bot import build_dispatcher, event_keyboard
from config import Settings
from models import Event
from services.events import render_tg_post, render_vk_post


def make_settings_stub(**kwargs) -> Settings:
    from tests.helpers import ADMIN_SECRET, ADMIN_TG_ID, BOT_TOKEN

    return Settings(
        BOT_TOKEN=BOT_TOKEN,
        ADMIN_TG_ID=ADMIN_TG_ID,
        ADMIN_SECRET_TOKEN=ADMIN_SECRET,
        BASE_URL="http://testserver",
        BOT_MODE="off",
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        **kwargs,
    )


def make_event(**kwargs) -> Event:
    defaults = dict(
        id=1,
        slug="turnir-06-12",
        title="Городской турнир",
        event_date="06.12",
        location="Спортивная, 1",
        description="Вступительный взнос 500р",
        is_active=True,
    )
    defaults.update(kwargs)
    return Event(**defaults)


def test_tg_post_contains_link_and_title():
    settings = make_settings_stub(TG_BOT_USERNAME="my_coach_bot")
    event = make_event()
    post = render_tg_post(event, settings)
    assert "<b>Городской турнир</b>" in post
    assert "https://t.me/my_coach_bot?startapp=turnir-06-12" in post
    assert "http://testserver/e/turnir-06-12" in post


def test_vk_post_plain_text():
    settings = make_settings_stub()
    event = make_event()
    post = render_vk_post(event, settings)
    assert "<b>" not in post  # без HTML-разметки
    assert "http://testserver/e/turnir-06-12" in post


def test_event_keyboard_uses_tme_link():
    settings = make_settings_stub(TG_BOT_USERNAME="my_coach_bot")
    event = make_event()
    keyboard = event_keyboard(settings, event)
    assert keyboard is not None
    assert keyboard.inline_keyboard[0][0].url == "https://t.me/my_coach_bot?startapp=turnir-06-12"


def test_event_keyboard_none_without_username():
    settings = make_settings_stub()
    assert event_keyboard(settings, make_event()) is None


def test_fallback_deep_link_when_direct_disabled():
    settings = make_settings_stub(TG_DIRECT_LINK=False, TG_BOT_USERNAME="my_coach_bot")
    event = make_event()
    keyboard = event_keyboard(settings, event)
    assert keyboard.inline_keyboard[0][0].url == "https://t.me/my_coach_bot?start=ev_turnir-06-12"


def test_dispatcher_builds():
    dp = build_dispatcher()
    assert dp is not None


def test_slugify():
    from services.events import slugify, slug_is_valid

    assert slugify("Городской турнир") == "gorodskoy-turnir"
    assert slugify("Заказ формы (футболка, шорты)") == "zakaz-formy-futbolka-shorty"
    assert slug_is_valid("turnir-06-12")
    assert not slug_is_valid("Турнир!")
    assert not slug_is_valid("a")
