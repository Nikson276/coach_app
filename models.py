"""Модели SQLAlchemy: семьи (accounts), участники (members), события (events), заявки (registrations)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    """Текущее время UTC (наивное, без таймзоны — SQLite хранит ISO-строку)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Account(Base):
    """Семья: уникальный ключ — нормализованный телефон, опционально привязанный Telegram."""

    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    phone: Mapped[str] = mapped_column(String(16), unique=True, index=True)  # 79991234567
    telegram_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, unique=True, index=True, nullable=True
    )
    # PIN входа с нового устройства (CA-002): 4 цифры строкой («0042»), выдаётся
    # при создании семьи и показывается в кабинете; восстановление — через тренера
    pin_code: Mapped[Optional[str]] = mapped_column(String(4), nullable=True)
    pin_failed_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    pin_locked_until: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    members: Mapped[list["Member"]] = relationship(
        back_populates="account", cascade="all, delete-orphan", order_by="Member.id"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Account id={self.id} phone={self.phone!r}>"


class Member(Base):
    """Профиль участника (сам спортсмен или ребёнок из одной семьи)."""

    __tablename__ = "members"

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    full_name: Mapped[str] = mapped_column(String(200))
    birth_date: Mapped[Optional[str]] = mapped_column(String(10))  # ДД.ММ.ГГГГ
    belt_kyu: Mapped[Optional[str]] = mapped_column(String(50))  # например "8 кю"
    # архивный профиль (CA-003): скрыт из кабинета и форм записи, история заявок
    # сохраняется; возвращается при повторном добавлении/записи с тем же ФИО
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default=func.false())
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    account: Mapped[Account] = relationship(back_populates="members")
    registrations: Mapped[list["Registration"]] = relationship(
        back_populates="member", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Member id={self.id} full_name={self.full_name!r}>"


class Event(Base):
    """Мероприятие: турнир, сборы, заказ формы и т.п."""

    __tablename__ = "events"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(200))
    event_date: Mapped[str] = mapped_column(
        String(100)
    )  # свободный формат: "06.12" или "06–08 декабря"
    location: Mapped[Optional[str]] = mapped_column(String(300))
    description: Mapped[Optional[str]] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=func.true())
    # жизненный цикл: active (активно) | completed (завершено, в архиве) | deleted (удалено)
    status: Mapped[str] = mapped_column(String(16), default="active", server_default="active")

    # какие поля запрашивать у участников при записи
    req_age: Mapped[bool] = mapped_column(Boolean, default=False, server_default=func.false())
    req_weight: Mapped[bool] = mapped_column(Boolean, default=False, server_default=func.false())
    req_height_size: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=func.false()
    )
    req_birth_date: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=func.false()
    )
    req_belt: Mapped[bool] = mapped_column(Boolean, default=False, server_default=func.false())
    req_comment: Mapped[bool] = mapped_column(Boolean, default=False, server_default=func.false())
    # «межклубные» события: откуда спортсмен
    req_club: Mapped[bool] = mapped_column(Boolean, default=False, server_default=func.false())
    req_coach: Mapped[bool] = mapped_column(Boolean, default=False, server_default=func.false())
    req_city: Mapped[bool] = mapped_column(Boolean, default=False, server_default=func.false())

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    registrations: Mapped[list["Registration"]] = relationship(
        back_populates="event", cascade="all, delete-orphan", order_by="Registration.id"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Event id={self.id} slug={self.slug!r}>"


class Registration(Base):
    """Заявка участника на событие. Уникальность (event, member) защищает от дублей."""

    __tablename__ = "registrations"
    __table_args__ = (
        UniqueConstraint("event_id", "member_id", name="uq_registration_event_member"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"), index=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id", ondelete="CASCADE"), index=True)
    # значения на момент записи (снапшот данных события)
    age: Mapped[Optional[str]] = mapped_column(String(20))
    weight: Mapped[Optional[str]] = mapped_column(String(20))
    height_size: Mapped[Optional[str]] = mapped_column(String(50))
    birth_date: Mapped[Optional[str]] = mapped_column(String(10))
    belt_kyu: Mapped[Optional[str]] = mapped_column(String(50))
    comment: Mapped[Optional[str]] = mapped_column(String(500))
    club: Mapped[Optional[str]] = mapped_column(String(100))
    coach: Mapped[Optional[str]] = mapped_column(String(100))
    city: Mapped[Optional[str]] = mapped_column(String(100))
    source: Mapped[str] = mapped_column(String(16), default="web")  # telegram | web
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    event: Mapped[Event] = relationship(back_populates="registrations")
    member: Mapped[Member] = relationship(back_populates="registrations")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Registration id={self.id} event={self.event_id} member={self.member_id}>"
