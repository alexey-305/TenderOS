"""Data-backed suggestions for region and OKPD2 profile filters.

These are values present in the local tender catalogue, not a claim that the
full official OKPD2/region classifier has been loaded.
"""

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.deps import get_current_account_id
from app.models import Tender, TenderLot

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
