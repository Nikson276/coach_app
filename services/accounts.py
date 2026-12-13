"""Работа с семьями (accounts) и привязкой Telegram."""

from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models import Account


async def find_by_phone(session: AsyncSession, phone: str) -> Optional[Account]:
    result = await session.execute(select(Account).where(Account.phone == phone))
    return result.scalar_one_or_none()


async def find_by_telegram_id(session: AsyncSession, telegram_id: int) -> Optional[Account]:
    result = await session.execute(select(Account).where(Account.telegram_id == telegram_id))
    return result.scalar_one_or_none()


async def create_account(
    session: AsyncSession, phone: str, telegram_id: Optional[int] = None
) -> Account:
    account = Account(phone=phone, telegram_id=telegram_id)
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
