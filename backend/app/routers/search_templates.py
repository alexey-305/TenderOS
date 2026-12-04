"""
Сохранённые поисковые шаблоны с мониторингом (раздел 10 ТЗ).

Модель SearchTemplate привязана к Account; account_id теперь берётся из
JWT (см. app/deps.py), а не из единственного дефолтного аккаунта.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.deps import get_current_account_id
from app.models import SearchTemplate, Tender
from app.schemas import SearchTemplateCreate, SearchTemplateOut, SearchTemplateUpdate, TenderListResponse
from app.services.search_monitoring import find_template_tenders
from app.services.document_matches import build_document_matches, profile_search_terms
from app.services.profile_relevance import build_profile_relevance

router = APIRouter(prefix="/api/search-templates", tags=["search-templates"])


@router.get("", response_model=list[SearchTemplateOut])
async def list_search_templates(
    db: AsyncSession = Depends(get_db), account_id: uuid.UUID = Depends(get_current_account_id)
):
    result = await db.execute(
        select(SearchTemplate)
        .where(SearchTemplate.account_id == account_id)
        .order_by(SearchTemplate.created_at.desc())
    )
    return result.scalars().all()


@router.post("", response_model=SearchTemplateOut, status_code=201)
async def create_search_template(
    payload: SearchTemplateCreate,
    db: AsyncSession = Depends(get_db),
    account_id: uuid.UUID = Depends(get_current_account_id),
):
    template = SearchTemplate(account_id=account_id, **payload.model_dump())
    db.add(template)
    await db.commit()
    await db.refresh(template)
    return template


@router.get("/{template_id}/tenders", response_model=TenderListResponse)
async def run_search_template(
    template_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    account_id: uuid.UUID = Depends(get_current_account_id),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
):
    """
    Прогоняет сохранённые фильтры шаблона (filters) по текущим закупкам и
    отдаёт совпадения — средняя колонка нового 3-колоночного рабочего
    пространства (клик по шаблону слева). Использует ту же
    apply_search_template_filters, что и фоновый мониторинг
    (app/services/search_monitoring.py), чтобы совпадения тут были
    ровно теми же закупками, на которые шаблон пришлёт уведомление.
    """
    template_result = await db.execute(
        select(SearchTemplate).where(SearchTemplate.id == template_id, SearchTemplate.account_id == account_id)
    )
    template = template_result.scalar_one_or_none()
    if template is None:
        raise HTTPException(status_code=404, detail="Шаблон не найден")

    matches = await find_template_tenders(db, template.filters or {})
    total = len(matches)
    matches.sort(key=lambda t: (t.submission_end_date is None, t.submission_end_date))
    page_items = matches[(page - 1) * page_size : page * page_size]
    ids = [t.id for t in page_items]
    if ids:
        stmt = (
            select(Tender)
            .where(Tender.id.in_(ids))
            .options(
                selectinload(Tender.customer),
                selectinload(Tender.platform),
                selectinload(Tender.lots),
                selectinload(Tender.winner_organization),
            )
        )
        loaded = (await db.execute(stmt)).scalars().all()
        by_id = {t.id: t for t in loaded}
        page_items = [by_id[tender_id] for tender_id in ids if tender_id in by_id]

    terms = profile_search_terms(template.filters or {})
    document_matches = await build_document_matches(db, ids, terms)
    relevance = build_profile_relevance(page_items, template.filters or {}, document_matches)
    return TenderListResponse(
        items=page_items,
        total=total,
        page=page,
        page_size=page_size,
        search_engine="profile",
        document_matches=document_matches,
        relevance=relevance,
    )


@router.patch("/{template_id}", response_model=SearchTemplateOut)
async def update_search_template(
    template_id: uuid.UUID,
    payload: SearchTemplateUpdate,
    db: AsyncSession = Depends(get_db),
    account_id: uuid.UUID = Depends(get_current_account_id),
):
    result = await db.execute(
        select(SearchTemplate).where(SearchTemplate.id == template_id, SearchTemplate.account_id == account_id)
    )
    template = result.scalar_one_or_none()
    if template is None:
        raise HTTPException(status_code=404, detail="Шаблон не найден")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(template, field, value)
    await db.commit()
    await db.refresh(template)
    return template


@router.delete("/{template_id}", status_code=204)
async def delete_search_template(
    template_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    account_id: uuid.UUID = Depends(get_current_account_id),
):
    result = await db.execute(
        # account_id в условии — иначе любой аккаунт мог бы удалить чужой
        # шаблон мониторинга, зная только его id.
        select(SearchTemplate).where(SearchTemplate.id == template_id, SearchTemplate.account_id == account_id)
    )
    template = result.scalar_one_or_none()
    if template is None:
        raise HTTPException(status_code=404, detail="Шаблон не найден")
    await db.delete(template)
    await db.commit()
