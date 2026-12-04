"""Административный экран состояния источников данных (раздел 3, раздел 16 ТЗ)."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.deps import get_current_account_membership
from app.models import AccountRole, TenderSource, User, Account, AccountMember
from app.schemas import TenderSourceOut
from app.sync import sync_source

CurrentMembership = tuple[User, Account, AccountMember]


def require_source_admin(current: CurrentMembership) -> None:
    if current[2].role not in (AccountRole.OWNER, AccountRole.ADMIN):
        raise HTTPException(status_code=403, detail="Управлять источниками могут только владелец или администратор")

router = APIRouter(prefix="/api/sources", tags=["sources"])


@router.get("", response_model=list[TenderSourceOut])
async def list_sources(
    db: AsyncSession = Depends(get_db),
    current: CurrentMembership = Depends(get_current_account_membership),
):
    require_source_admin(current)
    result = await db.execute(select(TenderSource).order_by(TenderSource.name))
    return result.scalars().all()


@router.post("/{code}/sync", response_model=TenderSourceOut)
async def trigger_sync(
    code: str,
    db: AsyncSession = Depends(get_db),
    current: CurrentMembership = Depends(get_current_account_membership),
):
    require_source_admin(current)
    """
    Ручной запуск синхронизации источника из админ-панели.
    Тело той же функции (app.sync.sync_source) с этапа 8 будет вызываться
    по расписанию через Celery — сейчас это синхронный вызов по кнопке.
    """
    result = await db.execute(select(TenderSource).where(TenderSource.code == code))
    source = result.scalar_one_or_none()
    if source is None:
        raise HTTPException(status_code=404, detail="Источник не найден")

    await sync_source(code)

    await db.refresh(source)
    return source
