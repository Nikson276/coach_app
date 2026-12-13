"""Настройки приложения.

Все параметры читаются из окружения и файла `.env` (см. `.env.example`).
Секреты в лог не выводятся — при старте печатается краткая сводка без значений.
"""

from __future__ import annotations

import hashlib
import re
from functools import lru_cache
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BOT_TOKEN_RE = re.compile(r"^\d+:[A-Za-z0-9_-]{30,}$")

BOT_MODES = ("polling", "webhook", "off")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- обязательные ---
    BOT_TOKEN: str
    ADMIN_TG_ID: int
    ADMIN_SECRET_TOKEN: str
    BASE_URL: str

    # --- опциональные ---
    BOT_MODE: Literal["polling", "webhook", "off"] = "polling"
    DATABASE_URL: str = "sqlite+aiosqlite:///./karate_mvp.db"
    WEBHOOK_SECRET: str | None = None
    SESSION_SECRET: str | None = None
    SESSION_TTL_DAYS: int = 180
    ADMIN_SESSION_TTL_DAYS: int = 30
    INIT_DATA_MAX_AGE: int = 86400
    TG_DIRECT_LINK: bool = True
    TG_BOT_USERNAME: str = ""  # имя бота для ссылок t.me; иначе берётся из getMe при старте
    GOOGLE_CREDENTIALS_FILE: str | None = None
    GOOGLE_DRIVE_FOLDER_ID: str | None = None
    DISPLAY_TZ: str = "Europe/Moscow"

    @field_validator("BASE_URL")
    @classmethod
    def _strip_base_url(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if not value.startswith(("http://", "https://")):
            raise ValueError("BASE_URL должен начинаться с http:// или https://")
        return value

    @model_validator(mode="after")
    def _validate(self) -> "Settings":
        if not BOT_TOKEN_RE.match(self.BOT_TOKEN):
            raise ValueError(
                "BOT_TOKEN не похож на токен бота (ожидается '1234567890:AA...'), "
                "возьмите его у @BotFather"
            )
        if len(self.ADMIN_SECRET_TOKEN) < 16:
            raise ValueError("ADMIN_SECRET_TOKEN должен быть не короче 16 символов")
        if self.ADMIN_TG_ID <= 0:
            raise ValueError("ADMIN_TG_ID должен быть положительным числом (ваш Telegram ID)")
        if self.BOT_MODE == "webhook" and not self.BASE_URL.startswith("https://"):
            raise ValueError(
                "Для BOT_MODE=webhook нужен HTTPS: Telegram присылает апдейты только на https"
            )
        return self

    # --- производные значения ---

    @property
    def webhook_secret(self) -> str:
        """Секрет для заголовка X-Telegram-Bot-Api-Secret-Token."""
        if self.WEBHOOK_SECRET:
            return self.WEBHOOK_SECRET
        return hashlib.sha256(("whk:" + self.BOT_TOKEN).encode()).hexdigest()

    @property
    def session_secret(self) -> str:
        """Ключ подписи cookie-сессий."""
        if self.SESSION_SECRET:
            return self.SESSION_SECRET
        base = f"{self.BOT_TOKEN}:{self.ADMIN_SECRET_TOKEN}"
        return hashlib.sha256(("ses:" + base).encode()).hexdigest()

    @property
    def google_configured(self) -> bool:
        return bool(self.GOOGLE_CREDENTIALS_FILE and self.GOOGLE_DRIVE_FOLDER_ID)

    def public_summary(self) -> str:
        """Сводка для лога при старте: имена и режимы, без секретов."""
        return (
            f"BASE_URL={self.BASE_URL} BOT_MODE={self.BOT_MODE} "
            f"DB={'sqlite' if self.DATABASE_URL.startswith('sqlite') else 'other'} "
            f"google={'on' if self.google_configured else 'off'} "
            f"tz={self.DISPLAY_TZ}"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # значения приходят из окружения/.env
