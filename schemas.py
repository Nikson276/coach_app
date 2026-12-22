"""Pydantic-схемы запросов и ответов публичного API."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field, field_validator


class TelegramAuthIn(BaseModel):
    init_data: str = ""


class PhoneAuthIn(BaseModel):
    # валидность номера проверяет normalize_phone (400 invalid_phone)
    phone: str = Field(max_length=32)
    # PIN входа для существующего номера (CA-002); на первом шаге пустой
    pin: str = Field(default="", max_length=8)
    # вход на `/`: новых номеров не создаём (404 account_not_found)
    login_only: bool = False
    init_data: str = ""


class LogoutIn(BaseModel):
    pass


class AdminTelegramLoginIn(BaseModel):
    init_data: str = ""


class TgEntryIn(BaseModel):
    """Вход из Mini App на лендинг `/`: initData + параметр startapp (если был)."""

    init_data: str = ""
    start_param: str = Field(default="", max_length=64)


class MemberIn(BaseModel):
    """Одна строка формы записи: существующий профиль или новый участник."""

    member_id: Optional[int] = None
    full_name: str = Field(default="", max_length=200)
    birth_date: str = Field(default="", max_length=10)
    belt_kyu: str = Field(default="", max_length=50)
    age: str = Field(default="", max_length=20)
    weight: str = Field(default="", max_length=20)
    height_size: str = Field(default="", max_length=50)
    comment: str = Field(default="", max_length=500)
    club: str = Field(default="", max_length=100)
    coach: str = Field(default="", max_length=100)
    city: str = Field(default="", max_length=100)

    @field_validator(
        "full_name", "birth_date", "belt_kyu", "age", "weight", "height_size", "comment",
        "club", "coach", "city",
    )
    @classmethod
    def _strip(cls, value: str) -> str:
        return " ".join(value.split())


class RegistrationItemOut(BaseModel):
    member_id: int
    full_name: str
    status: str  # created | updated


class RegistrationSubmitOut(BaseModel):
    results: list[RegistrationItemOut]
    message: str


class FieldErrorOut(BaseModel):
    index: int
    field: str
    message: str


class MemberOut(BaseModel):
    id: int
    full_name: str
    birth_date: Optional[str] = None
    belt_kyu: Optional[str] = None
    # заявка на текущее событие, если уже записан
    registered: bool = False
    registration: Optional[dict] = None


class MeOut(BaseModel):
    authenticated: bool = True
    phone: str
    members: list[MemberOut]


class AuthNeededOut(BaseModel):
    authenticated: bool = False
    need_phone: bool = True
