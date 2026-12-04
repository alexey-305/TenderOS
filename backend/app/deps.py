"""
Многопользовательский контекст запроса (раздел 17 ТЗ).

До этого шага здесь была временная заглушка (один дефолтный аккаунт на
весь бэкенд). Теперь аккаунт берётся из JWT, выданного /api/auth/login
или /api/auth/register — изоляция данных между аккаунтами реальна: каждый
запрос видит только свой account_id, а не "аккаунт по умолчанию".
"""

from __future__ import annotations

import uuid

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Account, AccountMember, User
from app.security import InvalidTokenError, decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)


async def get_current_account_membership(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> tuple[User, Account, AccountMember]:
    if credentials is None:
        raise HTTPException(status_code=401, detail="Не передан токен авторизации (Authorization: Bearer ...)")

    try:
        payload = decode_access_token(credentials.credentials)
    except InvalidTokenError as exc:
        raise HTTPException(status_code=401, detail=f"Невалидный или просроченный токен: {exc}") from exc

    user_id = uuid.UUID(payload["sub"])
    account_id = uuid.UUID(payload["account_id"])

    user = await db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="Пользователь не найден или деактивирован")

    account = await db.get(Account, account_id)
    if account is None or not account.is_active:
        raise HTTPException(status_code=403, detail="Аккаунт не найден или деактивирован")

    membership_result = await db.execute(
        select(AccountMember).where(AccountMember.account_id == account_id, AccountMember.user_id == user_id)
    )
    membership = membership_result.scalar_one_or_none()
    if membership is None:
        # Токен валиден по подписи, но с момента выпуска пользователя могли
        # исключить из аккаунта — не доверяем одному только содержимому токена.
        raise HTTPException(status_code=403, detail="Пользователь больше не состоит в этом аккаунте")

    return user, account, membership


async def get_current_account_id(
    current: tuple[User, Account, AccountMember] = Depends(get_current_account_membership),
) -> uuid.UUID:
    return current[1].id


def require_role(*allowed_roles) -> callable:
    """
    Фабрика зависимостей для ролевых ограничений, напр.:
    Depends(require_role(AccountRole.OWNER, AccountRole.ADMIN))
    """

    async def _check(
        current: tuple[User, Account, AccountMember] = Depends(get_current_account_membership),
    ) -> tuple[User, Account, AccountMember]:
        _, _, membership = current
        if membership.role not in allowed_roles:
            raise HTTPException(status_code=403, detail="Недостаточно прав для этого действия")
        return current

    return _check



async def get_optional_current_account_id(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> uuid.UUID | None:
    """Optional account context for public tender discovery endpoints."""
    if credentials is None:
        return None
    current = await get_current_account_membership(credentials, db)
    return current[1].id
