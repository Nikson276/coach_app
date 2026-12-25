"""Профили участников семьи: добавление, правка, удаление/архивация (CA-003).

Дедубликация по ФИО — только внутри одной семьи (у разных семей одинаковые ФИО
— норма). Правка синхронизирует заявки активных событий: обновляются те значения
года рождения и пояса, которые совпадали со старым значением профиля.
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from models import Account, Event, Member, Registration, utcnow
from schemas import MemberProfileIn
from services.registrations import MemberNotFound, normalize_birth_year


class DuplicateName(Exception):
    """В семье уже есть участник (в том числе архивный) с таким же ФИО."""


class ActiveRegistrations(Exception):
    """Участник записан на активные события: удаление блокируется (FR-5)."""

    def __init__(self, events: list[dict]) -> None:
        super().__init__("has_active_registrations")
        # [{slug, title, is_open}] — для ссылок на карточки событий
        self.events = events


def name_key(full_name: str) -> str:
    """Нормализованное ФИО для сравнения внутри семьи (как в антидубле записи)."""
    return " ".join((full_name or "").split()).lower()


def validate_profile(item: MemberProfileIn) -> list[dict]:
    """Ошибки формы профиля: [{field, message}] — тот же формат, что у подачи заявки."""
    errors: list[dict] = []
    if not item.full_name:
        errors.append({"field": "full_name", "message": "Укажите ФИО участника"})
    if item.birth_date and normalize_birth_year(item.birth_date) is None:
        errors.append({"field": "birth_date", "message": "Формат: год, 4 цифры (например, 2015)"})
    return errors


def _profile_values(item: MemberProfileIn) -> dict:
    return {
        "full_name": item.full_name,
        # полная дата сворачивается в год, как и при записи на событие
        "birth_date": (normalize_birth_year(item.birth_date) or None) if item.birth_date else None,
        "belt_kyu": item.belt_kyu or None,
    }


async def _find_same_name(
    session: AsyncSession, account_id: int, key: str, exclude_id: Optional[int] = None
) -> Optional[Member]:
    result = await session.execute(select(Member).where(Member.account_id == account_id))
    for member in result.scalars():
        if member.id != exclude_id and name_key(member.full_name) == key:
            return member
    return None


async def add_member(session: AsyncSession, account: Account, item: MemberProfileIn) -> str:
    """Создаёт профиль участника. ФИО архивного участника семьи возвращает его
    из архива (FR-8а), обновляя профиль непустыми значениями из формы.

    Возвращает 'created' | 'revived'. Вызывающий код делает commit.
    """
    await session.execute(text("BEGIN IMMEDIATE"))
    key = name_key(item.full_name)
    existing = await _find_same_name(session, account.id, key)
    values = _profile_values(item)
    if existing is not None:
        if not existing.is_archived:
            raise DuplicateName()
        existing.is_archived = False
        if values["full_name"]:
            existing.full_name = values["full_name"]
        if values["birth_date"]:
            existing.birth_date = values["birth_date"]
        if values["belt_kyu"]:
            existing.belt_kyu = values["belt_kyu"]
        existing.updated_at = utcnow()
        await session.flush()
        return "revived"
    member = Member(account_id=account.id, is_archived=False, **values)
    session.add(member)
    await session.flush()
    return "created"


async def update_member(
    session: AsyncSession, account_id: int, member_id: int, item: MemberProfileIn
) -> None:
    """Правка профиля (FR-3) с синхронизацией заявок активных событий (FR-7):
    в заявке обновляется значение, совпадавшее со старым значением профиля;
    специально введённое при записи и завершённые события не трогаются.
    """
    await session.execute(text("BEGIN IMMEDIATE"))
    member = await session.get(Member, member_id)
    if member is None or member.account_id != account_id:
        raise MemberNotFound()
    same = await _find_same_name(session, account_id, name_key(item.full_name), exclude_id=member.id)
    if same is not None:
        raise DuplicateName()

    old_birth, old_belt = member.birth_date, member.belt_kyu
    values = _profile_values(item)
    member.full_name = values["full_name"]
    member.birth_date = values["birth_date"]
    member.belt_kyu = values["belt_kyu"]
    member.updated_at = utcnow()

    result = await session.execute(
        select(Registration, Event)
        .join(Event, Registration.event_id == Event.id)
        .where(Registration.member_id == member.id, Event.status == "active")
    )
    for registration, _event in result.all():
        if values["birth_date"] != old_birth and registration.birth_date == old_birth:
            registration.birth_date = values["birth_date"]
            registration.updated_at = utcnow()
        if values["belt_kyu"] != old_belt and registration.belt_kyu == old_belt:
            registration.belt_kyu = values["belt_kyu"]
            registration.updated_at = utcnow()
    await session.flush()


async def delete_or_archive(session: AsyncSession, account_id: int, member_id: int) -> str:
    """Удаление профиля (FR-5): без заявок — физически; с заявками в завершённых/
    удалённых событиях — архивация; с заявками на активные события — отказ.

    Возвращает 'deleted' | 'archived'. Вызывающий код делает commit.
    """
    await session.execute(text("BEGIN IMMEDIATE"))
    member = await session.get(Member, member_id)
    if member is None or member.account_id != account_id:
        raise MemberNotFound()

    result = await session.execute(
        select(Registration, Event)
        .join(Event, Registration.event_id == Event.id)
        .where(Registration.member_id == member.id, Event.status == "active")
        .order_by(Event.created_at.desc(), Event.id.desc())
    )
    active_rows = result.all()
    if active_rows:
        raise ActiveRegistrations(
            [
                {"slug": event.slug, "title": event.title, "is_open": event.is_active}
                for _registration, event in active_rows
            ]
        )

    any_registration = await session.execute(
        select(Registration.id).where(Registration.member_id == member.id).limit(1)
    )
    if any_registration.scalar_one_or_none() is None:
        await session.delete(member)
        await session.flush()
        return "deleted"
    member.is_archived = True
    member.updated_at = utcnow()
    await session.flush()
    return "archived"
