"""Запись участников на события: валидация по флагам события и атомарный upsert."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy import delete as sa_delete
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from models import Account, Event, Member, Registration, utcnow
from schemas import MemberIn

logger = logging.getLogger(__name__)


class RegistrationClosed(Exception):
    """Приём заявок на событие закрыт."""


class MemberNotFound(Exception):
    """member_id из запроса не принадлежит этой семье."""


@dataclass
class ItemError:
    index: int
    field: str
    message: str


@dataclass
class SubmitOutcome:
    results: list[dict] = field(default_factory=list)  # {member_id, full_name, status}
    errors: list[ItemError] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors and bool(self.results)

    @property
    def message(self) -> str:
        if not self.results:
            return ""
        if all(r["status"] == "removed" for r in self.results):
            if len(self.results) == 1:
                return "Участник удалён из заявки"
            return "Участники удалены из заявки"
        if any(r["status"] == "updated" for r in self.results):
            return "Заявка обновлена"
        return "Вы записаны!"


def normalize_birth_year(value: str) -> Optional[str]:
    """«2015» или «15.03.2015» (старые данные) -> год «2015»; иначе None.

    Полная дата принимается, но сохраняем только год: поле в форме —
    «Год рождения» (CA-001), полная дата решена не запрашивать.
    """
    match = re.search(r"(\d{4})\s*$", value or "")
    if match is None:
        return None
    year = int(match.group(1))
    if not 1900 <= year <= utcnow().year:
        return None
    return match.group(1)


def validate_items(event: Event, items: list[MemberIn]) -> list[ItemError]:
    """Проверяет каждое поле, включённое тренером для события."""
    errors: list[ItemError] = []
    for index, item in enumerate(items):
        if not item.full_name:
            errors.append(ItemError(index, "full_name", "Укажите ФИО участника"))

        if event.req_birth_date and not item.birth_date:
            errors.append(ItemError(index, "birth_date", "Укажите год рождения"))
        elif item.birth_date and normalize_birth_year(item.birth_date) is None:
            errors.append(
                ItemError(index, "birth_date", "Формат: год, 4 цифры (например, 2015)")
            )

        if event.req_age and not item.age:
            errors.append(ItemError(index, "age", "Укажите возраст"))
        elif item.age and not item.age.isdigit():
            errors.append(ItemError(index, "age", "Возраст — целое число лет"))

        if event.req_weight and not item.weight:
            errors.append(ItemError(index, "weight", "Укажите вес"))
        if event.req_height_size and not item.height_size:
            errors.append(ItemError(index, "height_size", "Укажите рост или размер формы"))
        if event.req_belt and not item.belt_kyu:
            errors.append(ItemError(index, "belt_kyu", "Укажите пояс (кю)"))
        if event.req_club and not item.club:
            errors.append(ItemError(index, "club", "Укажите клуб"))
        if event.req_coach and not item.coach:
            errors.append(ItemError(index, "coach", "Укажите тренера"))
        if event.req_city and not item.city:
            errors.append(ItemError(index, "city", "Укажите город"))
        # комментарий — необязательное поле, даже если включено
    return errors


def _update_member_profile(member: Member, item: MemberIn) -> None:
    """Обновляет профиль участника непустыми значениями из заявки."""
    changed = False
    if item.full_name and item.full_name != member.full_name:
        member.full_name = item.full_name
        changed = True
    if item.birth_date and item.birth_date != member.birth_date:
        member.birth_date = item.birth_date
        changed = True
    if item.belt_kyu and item.belt_kyu != member.belt_kyu:
        member.belt_kyu = item.belt_kyu
        changed = True
    if changed:
        member.updated_at = utcnow()


async def _find_member_by_name(
    session: AsyncSession, account_id: int, full_name: str
) -> Optional[Member]:
    """Ищет профиль семьи с тем же ФИО (без учёта регистра), чтобы не плодить дубли."""
    result = await session.execute(select(Member).where(Member.account_id == account_id))
    target = " ".join(full_name.split()).lower()
    for member in result.scalars():
        if " ".join(member.full_name.split()).lower() == target:
            return member
    return None


async def _upsert_registration(
    session: AsyncSession,
    event: Event,
    member: Member,
    item: MemberIn,
    source: str,
) -> str:
    """Создаёт или обновляет заявку. Возвращает 'created' | 'updated'.

    Вызывается под BEGIN IMMEDIATE (write-блокировка), поэтому гонки
    «SELECT не нашёл -> кто-то вставил -> INSERT падает» не бывает:
    второй писатель ждёт на busy_timeout. IntegrityError здесь возможен
    только как защита от бага — обрабатываем на уровне всей подачи.
    """
    result = await session.execute(
        select(Registration).where(
            Registration.event_id == event.id, Registration.member_id == member.id
        )
    )
    registration = result.scalar_one_or_none()

    values = dict(
        age=item.age or None,
        weight=item.weight or None,
        height_size=item.height_size or None,
        birth_date=item.birth_date or None,
        belt_kyu=item.belt_kyu or None,
        comment=item.comment or None,
        club=item.club or None,
        coach=item.coach or None,
        city=item.city or None,
    )
    if registration is not None:
        for key, value in values.items():
            setattr(registration, key, value)
        registration.updated_at = utcnow()
        await session.flush()
        return "updated"

    registration = Registration(
        event_id=event.id,
        member_id=member.id,
        source=source,
        **values,
    )
    session.add(registration)
    await session.flush()
    return "created"


async def _remove_registrations(
    session: AsyncSession, event: Event, account_id: int, member_ids: list[int]
) -> list[dict]:
    """Снимает участников семьи с события (удаляет их заявки).

    Чужой (несуществующий) member_id — MemberNotFound: 404 вместо 403,
    чтобы не раскрывать существование чужих профилей. Участник семьи без
    заявки на это событие считается успешно обработанным (идемпотентность):
    после подачи он точно не в заявке.
    """
    results: list[dict] = []
    for member_id in member_ids:
        member = await session.get(Member, member_id)
        if member is None or member.account_id != account_id:
            raise MemberNotFound()
        await session.execute(
            sa_delete(Registration).where(
                Registration.event_id == event.id, Registration.member_id == member.id
            )
        )
        results.append({"member_id": member_id, "full_name": member.full_name, "status": "removed"})
    return results


async def _process(
    session: AsyncSession,
    event: Event,
    account_id: int,
    items: list[MemberIn],
    source: str,
    remove_ids: list[int],
) -> SubmitOutcome:
    outcome = SubmitOutcome()
    await session.execute(text("BEGIN IMMEDIATE"))
    for index, item in enumerate(items):
        member: Optional[Member]
        if item.member_id is not None:
            member = await session.get(Member, item.member_id)
            if member is None or member.account_id != account_id:
                # 404 вместо 403: не раскрываем существование чужих профилей
                raise MemberNotFound()
        else:
            member = await _find_member_by_name(session, account_id, item.full_name)
            if member is None:
                member = Member(
                    account_id=account_id,
                    full_name=item.full_name,
                    birth_date=item.birth_date or None,
                    belt_kyu=item.belt_kyu or None,
                )
                session.add(member)
                await session.flush()

        if member.is_archived:
            # архивный профиль снова записан (active-событие): возвращаем (CA-003, FR-6/8)
            member.is_archived = False
            member.updated_at = utcnow()

        # храним только год (полная дата, если ввели, сворачивается в год)
        if item.birth_date:
            item.birth_date = normalize_birth_year(item.birth_date) or item.birth_date
        _update_member_profile(member, item)
        status = await _upsert_registration(session, event, member, item, source)
        outcome.results.append(
            {"member_id": member.id, "full_name": member.full_name, "status": status}
        )
    # удаление после upsert: если клиент по ошибке прислал участника и в записях,
    # и в remove_member_ids, выигрывает намерение «убрать»
    outcome.results.extend(await _remove_registrations(session, event, account_id, remove_ids))
    return outcome


async def submit_registrations(
    session: AsyncSession,
    event: Event,
    account_id: int,
    items: list[MemberIn],
    source: str,
    remove_member_ids: Optional[list[int]] = None,
) -> SubmitOutcome:
    """Главная точка записи. Вся работа с БД — в одной транзакции под write-блокировкой.

    remove_member_ids — участники семьи, которых нужно снять с события
    (заявки удаляются); используется, пока приём заявок открыт.
    """
    remove_ids = remove_member_ids or []
    # свежие данные события: is_active и status могли измениться с момента
    # отрисовки страницы; завершённое или удалённое событие приём не открывает
    fresh = await session.get(Event, event.id)
    if fresh is None or not fresh.is_active or fresh.status != "active":
        raise RegistrationClosed()
    event = fresh

    errors = validate_items(event, items)
    if errors:
        return SubmitOutcome(errors=errors)

    try:
        return await _process(session, event, account_id, items, source, remove_ids)
    except IntegrityError:
        # теоретически недостижимо под IMMEDIATE; на всякий случай повторяем подачу целиком
        logger.warning("IntegrityError при записи, повторяю транзакцию целиком")
        await session.rollback()
        return await _process(session, event, account_id, items, source, remove_ids)


async def get_event_with_registrations(session: AsyncSession, event_id: int) -> Optional[Event]:
    result = await session.execute(
        select(Event).where(Event.id == event_id).options(selectinload(Event.registrations))
    )
    return result.scalar_one_or_none()


async def family_cabinet_events(session: AsyncSession, account: Account) -> list[dict]:
    """События для кабинета на `/` (CA-002, FR-3/FR-4): только те, где у участников
    семьи есть заявки, удалённые исключаются, свежие сверху. В карточке — записанные
    участники семьи с данными их заявок (чужие семьи и участники не попадают)."""
    result = await session.execute(
        select(Registration, Member, Event)
        .join(Member, Registration.member_id == Member.id)
        .join(Event, Registration.event_id == Event.id)
        .where(Member.account_id == account.id, Event.status != "deleted")
        .order_by(Event.created_at.desc(), Event.id.desc(), Registration.id)
    )
    cards: dict[int, dict] = {}
    for registration, member, event in result.all():
        card = cards.get(event.id)
        if card is None:
            card = {
                "slug": event.slug,
                "title": event.title,
                "event_date": event.event_date,
                "location": event.location or "",
                "status": event.status,
                "is_active": event.is_active,
                "members": [],
            }
            cards[event.id] = card
        card["members"].append(
            {
                "member_id": member.id,  # для бейджа «записан» в «Моих участниках» (CA-003)
                "full_name": member.full_name,
                "age": registration.age or "",
                "weight": registration.weight or "",
                "height_size": registration.height_size or "",
                "birth_date": registration.birth_date or "",
                "belt_kyu": registration.belt_kyu or "",
            }
        )
    return list(cards.values())
