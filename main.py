"""Точка входа: фабрика FastAPI-приложения и lifespan, поднимающий бота.

Запуск: `uvicorn main:app --host 0.0.0.0 --port 8000`
Важно: ровно ОДИН воркер. Второй воркер = два poller'а (Telegram вернёт 409)
и гонки при webhook-режиме.
"""

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from config import Settings, get_settings
from database import create_db_engine, init_db, make_sessionmaker
from routers import admin as admin_router
from routers import api as api_router
from routers import pages as pages_router

logger = logging.getLogger("coach_app")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    engine = create_db_engine(settings)
    sessionmaker = make_sessionmaker(engine)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await init_db(engine)
        app.state.settings = settings
        app.state.engine = engine
        app.state.sessionmaker = sessionmaker
        app.state.bot = None
        app.state.bot_username = settings.TG_BOT_USERNAME
        app.state.polling_task = None

        if settings.BOT_MODE != "off":
            from bot import build_bot, build_dispatcher, store_bot_context

            bot = build_bot(settings)
            dp = build_dispatcher()
            await store_bot_context(bot, settings, sessionmaker)
            app.state.bot = bot
            try:
                me = await bot.get_me()
                app.state.bot_username = me.username or settings.TG_BOT_USERNAME
            except Exception as exc:
                logger.warning(
                    "getMe не удался (%s) — ссылки t.me могут быть неточными", type(exc).__name__
                )

            if settings.BOT_MODE == "webhook":
                await bot.set_webhook(
                    f"{settings.BASE_URL}/webhook/telegram",
                    secret_token=settings.webhook_secret,
                    allowed_updates=["message"],
                    drop_pending_updates=False,
                )
                logger.info("Webhook установлен: %s/webhook/telegram", settings.BASE_URL)
            else:  # polling
                await bot.delete_webhook(drop_pending_updates=False)
                app.state.polling_task = asyncio.create_task(
                    dp.start_polling(
                        bot,
                        handle_signals=False,  # сигналы обрабатывает uvicorn
                        close_bot_session=False,
                    )
                )
                logger.info("Бот запущен в режиме polling")

        logger.info("Приложение готово: %s", settings.public_summary())
        try:
            yield
        finally:
            if app.state.polling_task is not None:
                app.state.polling_task.cancel()
                await asyncio.gather(app.state.polling_task, return_exceptions=True)
            if app.state.bot is not None:
                if settings.BOT_MODE == "webhook":
                    try:
                        await app.state.bot.delete_webhook(drop_pending_updates=False)
                    except Exception:
                        logger.warning("Не удалось снять webhook при остановке")
                await app.state.bot.session.close()
            await engine.dispose()

    app = FastAPI(title="coach_app", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.include_router(pages_router.router)
    app.include_router(api_router.router)
    app.include_router(admin_router.router)
    app.mount("/static", StaticFiles(directory="static"), name="static")

    @app.get("/healthz")
    async def healthz():
        return {"ok": True}

    @app.post("/webhook/telegram")
    async def telegram_webhook(request: Request):
        """Приём апдейтов Telegram (BOT_MODE=webhook).

        Защита: секрет в заголовке X-Telegram-Bot-Api-Secret-Token, который
        Telegram присылает после set_webhook(secret_token=...).
        """
        settings: Settings = request.app.state.settings
        bot = request.app.state.bot
        if bot is None or settings.BOT_MODE != "webhook":
            return JSONResponse({"ok": False}, status_code=503)
        header = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        import hmac as _hmac

        if not _hmac.compare_digest(header, settings.webhook_secret):
            return JSONResponse({"ok": False}, status_code=403)
        payload = await request.json()
        from aiogram.types import Update

        from bot import build_dispatcher

        dp = getattr(app.state, "dp", None)
        if dp is None:
            dp = build_dispatcher()
            app.state.dp = dp
        update = Update.model_validate(payload, context={"bot": bot})
        await dp.feed_update(bot, update)
        return {"ok": True}

    @app.middleware("http")
    async def cache_headers(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/admin"):
            response.headers.setdefault("Cache-Control", "no-store")
            response.headers.setdefault("Referrer-Policy", "no-referrer")
        elif request.url.path.startswith("/static"):
            # webview Telegram кэширует статику агрессивно и может не
            # переспросить сервер: разрешаем хранить, но требует перепроверки
            response.headers.setdefault("Cache-Control", "no-cache")
        return response

    return app


# Для `uvicorn main:app`: приложение собираем лениво, при первом обращении
# к атрибуту. Так импорт модуля тестами не требует наличия .env.
_cached_app: FastAPI | None = None


def __getattr__(name: str):
    global _cached_app
    if name == "app":
        if _cached_app is None:
            _cached_app = create_app()
        return _cached_app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
