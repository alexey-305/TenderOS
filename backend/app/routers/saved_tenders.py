"""Рабочая доска (канбан) закупок, взятых в работу — раздел 11 ТЗ."""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.deps import get_current_account_id
from app.models import SavedTender, Tender
from app.schemas import SavedTenderCreate, SavedTenderOut, SavedTenderUpdate, TenderOut
from app.services.workboard import compute_stage

router = APIRouter(prefix="/api/saved-tenders", tags=["saved-tenders"])

_LOAD_OPTIONS = (
    selectinload(SavedTender.tender).selectinload(Tender.customer),
    selectinload(SavedTender.tender).selectinload(Tender.platform),
    selectinload(SavedTender.tender).selectinload(Tender.lots),
    selectinload(SavedTender.tender).selectinload(Tender.winner_organization),
)


def _to_out(saved: SavedTender) -> SavedTenderOut:
    return SavedTenderOut(
        id=saved.id,
        status=saved.status,
        labels=saved.labels,
        is_hidden=saved.is_hidden,
        tender=TenderOut.model_validate(saved.tender),
        created_at=saved.created_at,
        stage=compute_stage(saved),
    )


@router.get("", response_model=list[SavedTenderOut])
async def list_saved_tenders(
    db: AsyncSession = Depends(get_db), account_id: uuid.UUID = Depends(get_current_account_id)
):
    stmt = (
        select(SavedTender)
        .where(SavedTender.account_id == account_id, SavedTender.is_hidden.is_(False))
        .options(*_LOAD_OPTIONS)
        .order_by(SavedTender.created_at.desc())
    )
    result = await db.execute(stmt)
    return [_to_out(saved) for saved in result.scalars().all()]


@router.post("", response_model=SavedTenderOut, status_code=201)
async def add_to_workboard(
    payload: SavedTenderCreate,
    db: AsyncSession = Depends(get_db),
    account_id: uuid.UUID = Depends(get_current_account_id),
):
    existing = await db.execute(
        select(SavedTender).where(
            SavedTender.account_id == account_id, SavedTender.tender_id == payload.tender_id
        )
    )
    saved = existing.scalar_one_or_none()
    if saved is None:
        tender_exists = await db.execute(select(Tender.id).where(Tender.id == payload.tender_id))
        if tender_exists.scalar_one_or_none() is None:
            raise HTTPException(status_code=404, detail="Тендер не найден")
        saved = SavedTender(account_id=account_id, tender_id=payload.tender_id)
        db.add(saved)
        await db.commit()
    elif saved.is_hidden:
        # Тендер уже когда-то был на доске и убран оттуда (is_hidden=True) —
        # повторное добавление (например, выбор статуса в выпадающем списке
        # карточки) должно вернуть его на доску, а не молча обновлять статус
        # у невидимой записи. Без этого статус "ставился", но карточка никогда
        # не появлялась в GET /saved-tenders (он фильтрует is_hidden=False),
        # и выпадающий список после перезагрузки снова показывал "Не на доске".
        saved.is_hidden = False
        await db.commit()

    stmt = select(SavedTender).where(SavedTender.id == saved.id).options(*_LOAD_OPTIONS)
    result = await db.execute(stmt)
    return _to_out(result.scalar_one())


@router.patch("/{saved_tender_id}", response_model=SavedTenderOut)
async def update_saved_tender(
    saved_tender_id: uuid.UUID,
    payload: SavedTenderUpdate,
    db: AsyncSession = Depends(get_db),
    account_id: uuid.UUID = Depends(get_current_account_id),
):
    stmt = (
        select(SavedTender)
        # account_id в условии — без этого один аккаунт мог бы менять статус
        # чужой карточки на канбане, зная только её id (раздел 17: изоляция данных).
        .where(SavedTender.id == saved_tender_id, SavedTender.account_id == account_id)
        .options(*_LOAD_OPTIONS)
    )
    result = await db.execute(stmt)
    saved = result.scalar_one_or_none()
    if saved is None:
        raise HTTPException(status_code=404, detail="Запись не найдена")

    if payload.status is not None:
        saved.status = payload.status
    if payload.labels is not None:
        saved.labels = payload.labels
    if payload.is_hidden is not None:
        saved.is_hidden = payload.is_hidden

    await db.commit()
    await db.refresh(saved, attribute_names=["tender"])
    return _to_out(saved)
