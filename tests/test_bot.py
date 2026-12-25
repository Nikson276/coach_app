"""Тесты бота: пост события, кнопка, deep link. Без реального Telegram."""

from __future__ import annotations

from bot import admin_start_keyboard, build_dispatcher, event_keyboard
from config import Settings
from models import Event
from services.events import render_tg_post, render_vk_post


def make_settings_stub(**kwargs) -> Settings:
    from tests.helpers import ADMIN_SECRET, ADMIN_TG_ID, BOT_TOKEN

    defaults = dict(
        BOT_TOKEN=BOT_TOKEN,
        ADMIN_TG_ID=ADMIN_TG_ID,
        ADMIN_SECRET_TOKEN=ADMIN_SECRET,
        BASE_URL="http://testserver",
        BOT_MODE="off",
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
    )
    defaults.update(kwargs)
    return Settings(**defaults)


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


def test_strip_html_plain_post():
    """Plain-версия поста для ручной вставки: без тегов, ссылка остаётся."""
    from services.events import render_tg_post, strip_html

    settings = make_settings_stub(TG_BOT_USERNAME="my_coach_bot")
    plain = strip_html(render_tg_post(make_event(), settings))
    assert "<b>" not in plain and "</b>" not in plain
    assert "Городской турнир" in plain
    assert "https://t.me/my_coach_bot?startapp=turnir-06-12" in plain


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


def test_admin_start_keyboard_https_only():
    """web_app-кнопку Telegram принимает только на https."""
    settings = make_settings_stub(BASE_URL="http://testserver")
    assert admin_start_keyboard(settings) is None

    settings = make_settings_stub(BASE_URL="https://coach.example.com")
    keyboard = admin_start_keyboard(settings)
    assert keyboard is not None
    assert keyboard.inline_keyboard[0][0].web_app.url == "https://coach.example.com/"


def test_resolve_bot_username_priority_and_fallback():
    import asyncio

    from bot import resolve_bot_username

    settings = make_settings_stub(TG_BOT_USERNAME="env_bot")

    class NoGetMeBot:
        async def get_me(self):  # не должен вызываться: имя уже в настройках
            raise AssertionError("get_me не ожидается при заданном TG_BOT_USERNAME")

    assert asyncio.run(resolve_bot_username(NoGetMeBot(), settings)) == "env_bot"

    settings = make_settings_stub(TG_BOT_USERNAME="")

    class FailingBot:
        async def get_me(self):
            raise RuntimeError("network down")

    # сбой getMe не должен ронять отправку поста
    assert asyncio.run(resolve_bot_username(FailingBot(), settings)) == ""


def test_send_event_to_admin_uses_getme_username():
    """У aiogram Bot нет атрибута username — имя берём из getMe (иначе AttributeError)."""
    import asyncio

    from bot import send_event_to_admin

    settings = make_settings_stub(TG_BOT_USERNAME="")
    event = make_event()
    sent = {}

    class FakeMe:
        username = "coach_from_getme"

    class FakeBot:
        async def get_me(self):
            return FakeMe()

        async def send_message(self, **kwargs):
            sent.update(kwargs)

    asyncio.run(send_event_to_admin(FakeBot(), settings, event))
    link = "https://t.me/coach_from_getme?startapp=turnir-06-12"
    assert sent["chat_id"] == 4242
    assert link in sent["text"]
    assert sent["reply_markup"].inline_keyboard[0][0].url == link


def test_fallback_deep_link_when_direct_disabled():
    settings = make_settings_stub(TG_DIRECT_LINK=False, TG_BOT_USERNAME="my_coach_bot")
    event = make_event()
    keyboard = event_keyboard(settings, event)
    assert keyboard.inline_keyboard[0][0].url == "https://t.me/my_coach_bot?start=ev_turnir-06-12"


def test_dispatcher_builds():
    dp = build_dispatcher()
    assert dp is not None


def test_slugify():
    from services.events import slug_is_valid, slugify

    assert slugify("Городской турнир") == "gorodskoy-turnir"
    assert slugify("Заказ формы (футболка, шорты)") == "zakaz-formy-futbolka-shorty"
    assert slug_is_valid("turnir-06-12")
    assert not slug_is_valid("Турнир!")
    assert not slug_is_valid("a")


def test_parent_start_keyboard_https_only():
    """FR-12: кнопка «Мои заявки» — только на https, как у тренера."""
    from bot import parent_start_keyboard

    settings = make_settings_stub(BASE_URL="http://testserver")
    assert parent_start_keyboard(settings) is None

    settings = make_settings_stub(BASE_URL="https://coach.example.com")
    keyboard = parent_start_keyboard(settings)
    assert keyboard is not None
    assert keyboard.inline_keyboard[0][0].web_app.url == "https://coach.example.com/"


def test_send_pin_to_admin_message():
    import asyncio

    from bot import send_pin_to_admin

    settings = make_settings_stub()
    sent = {}

    class FakeBot:
        async def send_message(self, **kwargs):
            sent.update(kwargs)

    asyncio.run(send_pin_to_admin(FakeBot(), settings, "+7 (999) 123-45-67", "1234"))
    assert sent["chat_id"] == 4242
    assert "1234" in sent["text"]
    assert "Передайте его родителю" in sent["text"]


def test_admin_start_keyboard_has_family_button():
    """CA-004: у тренера две кнопки — кабинет (/) и его семья (/family)."""
    settings = make_settings_stub(BASE_URL="https://coach.example.com")
    keyboard = admin_start_keyboard(settings)
    assert keyboard is not None
    rows = keyboard.inline_keyboard
    assert rows[0][0].web_app.url == "https://coach.example.com/"
    assert rows[1][0].web_app.url == "https://coach.example.com/family"
