"""Работа с семьями (accounts): привязка Telegram и PIN входа (CA-002)."""

from __future__ import annotations

import hmac
import secrets
from datetime import timedelta
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models import Account, utcnow

# защита от перебора PIN (FR-7): 5 промахов -> блокировка проверки на 10 минут
PIN_MAX_ATTEMPTS = 5
PIN_LOCK_MINUTES = 10


def generate_pin() -> str:
    """Случайный 4-значный код строкой («0042»): ведущие нули сохраняются."""
    return f"{secrets.randbelow(10000):04d}"


async def find_by_phone(session: AsyncSession, phone: str) -> Optional[Account]:
    result = await session.execute(select(Account).where(Account.phone == phone))
    return result.scalar_one_or_none()


async def find_by_telegram_id(session: AsyncSession, telegram_id: int) -> Optional[Account]:
    result = await session.execute(select(Account).where(Account.telegram_id == telegram_id))
    return result.scalar_one_or_none()


async def create_account(
    session: AsyncSession, phone: str, telegram_id: Optional[int] = None
) -> Account:
    account = Account(phone=phone, telegram_id=telegram_id, pin_code=generate_pin())
    session.add(account)
    await session.flush()
    return account


async def bind_telegram(session: AsyncSession, account: Account, telegram_id: int) -> None:
    """Привязывает Telegram-аккаунт к семье по правилам из плана:

    1. телефон без Telegram -> привязываем;
    2. Telegram уже у этой семьи -> ничего не делаем;
    3. Telegram привязан к другой семье -> НЕ перепривязываем (второй родитель
       не должен «отбирать» аккаунт); вызывающий код просто впускает по сессии;
    4. семьи с таким телефоном нет -> создаём; если Telegram был привязан к
       другой семье, переносим привязку на новую (родитель сменил номер).
    """
    current = account.telegram_id
    if current == telegram_id:
        return
    if current is None:
        # случай 3: убеждаемся, что этот Telegram не занят другой семьёй
        other = await find_by_telegram_id(session, telegram_id)
        if other is not None and other.id != account.id:
            return
        account.telegram_id = telegram_id
        await session.flush()


def verify_pin(account: Account, pin: str) -> tuple[str, dict]:
    """Проверяет PIN семьи (CA-002, FR-7). Статусы:

    ok      — верный: счётчик промахов и блокировка сброшены;
    wrong   — неверный: попытка засчитана, info['attempts_left'] — остаток;
    locked  — аккаунт временно заблокирован (проверка не выполняется, даже
              верный PIN не принимается), info['minutes'] — сколько ждать;
    required — PIN не передан (первый шаг формы входа).

    Изменения счётчика в базе фиксирует вызывающий код (чтобы засчитать
    и неверную попытку).
    """
    now = utcnow()
    if account.pin_locked_until is not None and account.pin_locked_until > now:
        remaining = account.pin_locked_until - now
        minutes = max(1, -(-remaining.total_seconds() // 60))  # ceil, минимум 1
        return "locked", {"minutes": int(minutes)}
    if not pin:
        return "required", {}
    if account.pin_code is None or not hmac.compare_digest(account.pin_code, pin):
        account.pin_failed_attempts = (account.pin_failed_attempts or 0) + 1
        if account.pin_failed_attempts >= PIN_MAX_ATTEMPTS:
            account.pin_locked_until = now + timedelta(minutes=PIN_LOCK_MINUTES)
            # после отработки блокировки счётчик начинается заново
            account.pin_failed_attempts = 0
            return "locked", {"minutes": PIN_LOCK_MINUTES}
        return "wrong", {"attempts_left": PIN_MAX_ATTEMPTS - account.pin_failed_attempts}
    account.pin_failed_attempts = 0
    account.pin_locked_until = None
    return "ok", {}


def reset_pin(account: Account) -> str:
    """Новый PIN и снятие блокировки (сброс тренером, FR-11). Возвращает код."""
    account.pin_code = generate_pin()
    account.pin_failed_attempts = 0
    account.pin_locked_until = None
    return account.pin_code


async def family_has_registrations(session: AsyncSession, account_id: int) -> bool:
    """Есть ли у участников семьи хотя бы одна заявка (FR-15: пустые семьи можно удалять)."""
    from models import Member, Registration

    result = await session.execute(
        select(Registration.id)
        .join(Member, Registration.member_id == Member.id)
        .where(Member.account_id == account_id)
        .limit(1)
    )
    return result.scalar_one_or_none() is not None
