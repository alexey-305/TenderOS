"""Data-backed suggestions for region and OKPD2 profile filters.

These are values present in the local tender catalogue, not a claim that the
full official OKPD2/region classifier has been loaded.
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.deps import get_current_account_id
from app.models import Okpd2Code, Tender, TenderLot

router = APIRouter(prefix="/api/search-metadata", tags=["search-metadata"])


@router.get("/dictionaries")
async def get_search_dictionaries(
    _account_id=Depends(get_current_account_id),
    db: AsyncSession = Depends(get_db),
):
    region_rows = await db.execute(
        select(Tender.region)
        .where(Tender.region.is_not(None), Tender.region != "")
        .distinct()
        .order_by(Tender.region)
        .limit(500)
    )
    delivery_rows = await db.execute(
        select(Tender.delivery_region)
        .where(Tender.delivery_region.is_not(None), Tender.delivery_region != "")
        .distinct()
        .order_by(Tender.delivery_region)
        .limit(500)
    )
    regions = sorted(set(region_rows.scalars().all()) | set(delivery_rows.scalars().all()))

    lot_rows = await db.execute(
        select(TenderLot.okpd2, func.min(TenderLot.subject))
        .where(TenderLot.okpd2.is_not(None), TenderLot.okpd2 != "")
        .group_by(TenderLot.okpd2)
        .order_by(TenderLot.okpd2)
        .limit(1000)
    )
    okpd2 = [
        {"code": code, "example": example}
        for code, example in lot_rows.all()
    ]
    return {"regions": regions, "okpd2": okpd2}



@router.get("/okpd2")
async def search_okpd2_codes(
    _account_id=Depends(get_current_account_id),
    db: AsyncSession = Depends(get_db),
    q: str | None = Query(default=None, min_length=1, max_length=128),
    parent_code: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=50, ge=1, le=200),
):
    """Search or browse the complete hierarchical OKPD2 directory."""
    stmt = select(Okpd2Code)
    if parent_code:
        stmt = stmt.where(Okpd2Code.parent_code == parent_code)
    elif q:
        term = q.strip()
        stmt = stmt.where(
            Okpd2Code.code.ilike(f"{term}%") | Okpd2Code.name.ilike(f"%{term}%")
        )
    else:
        stmt = stmt.where(Okpd2Code.parent_code.is_(None))
    stmt = stmt.order_by(Okpd2Code.code).limit(limit)
    rows = (await db.execute(stmt)).scalars().all()
    total = await db.scalar(select(func.count()).select_from(Okpd2Code))
    version = next((row.source_version for row in rows if row.source_version), None)
    if version is None:
        version = await db.scalar(
            select(Okpd2Code.source_version).where(Okpd2Code.source_version.is_not(None)).limit(1)
        )
    items = []
    for row in rows:
        children_count = await db.scalar(
            select(func.count()).select_from(Okpd2Code).where(Okpd2Code.parent_code == row.code)
        )
        items.append({
            "code": row.code, "name": row.name, "parent_code": row.parent_code,
            "level": row.level, "is_group": row.is_group, "has_children": bool(children_count),
        })
    return {"items": items, "total": total or 0, "source_version": version, "loaded": bool(total)}
