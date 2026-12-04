"""Account-scoped procurement analytics for the user's workboard."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.deps import get_current_account_id
from app.models import (
    Organization,
    ParticipantResult,
    SavedTender,
    Tender,
    TenderParticipant,
    TenderLot,
    TenderStatus,
    WorkboardStatus,
)

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


@router.get("/overview")
async def analytics_overview(
    db: AsyncSession = Depends(get_db),
    account_id: uuid.UUID = Depends(get_current_account_id),
):
    scope = (
        select(SavedTender.tender_id)
        .where(SavedTender.account_id == account_id, SavedTender.is_hidden.is_(False))
        .scalar_subquery()
    )
    totals = await db.execute(
        select(
            Tender.currency,
            func.count(Tender.id),
            func.coalesce(func.sum(Tender.nmck), 0),
            func.coalesce(func.sum(Tender.final_price), 0),
        )
        .where(Tender.id.in_(scope))
        .group_by(Tender.currency)
    )
    amount_rows = totals.all()
    tender_count = sum(int(row[1] or 0) for row in amount_rows)
    nmck_by_currency = [
        {"currency": currency or "RUB", "total": float(nmck or 0)}
        for currency, _count, nmck, _final in amount_rows
    ]
    final_price_by_currency = [
        {"currency": currency or "RUB", "total": float(final or 0)}
        for currency, _count, _nmck, final in amount_rows
        if final
    ]

    won_count = await db.scalar(
        select(func.count(SavedTender.id)).where(
            SavedTender.account_id == account_id,
            SavedTender.is_hidden.is_(False),
            SavedTender.status == WorkboardStatus.WON,
        )
    )

    category_rows = await db.execute(
        select(Tender.procurement_category, func.count(Tender.id))
        .where(Tender.id.in_(scope))
        .group_by(Tender.procurement_category)
    )
    direction_rows = await db.execute(
        select(Tender.procurement_direction, func.count(Tender.id))
        .where(Tender.id.in_(scope))
        .group_by(Tender.procurement_direction)
    )

    status_rows = await db.execute(
        select(SavedTender.status, func.count(SavedTender.id))
        .where(SavedTender.account_id == account_id, SavedTender.is_hidden.is_(False))
        .group_by(SavedTender.status)
        .order_by(func.count(SavedTender.id).desc())
    )

    customer_rows = await db.execute(
        select(
            Organization.id,
            Organization.name,
            Organization.inn,
            func.count(Tender.id).label("tenders_count"),
            Tender.currency,
            func.coalesce(func.sum(Tender.nmck), 0).label("nmck_total"),
        )
        .join(Tender, Tender.customer_id == Organization.id)
        .join(SavedTender, SavedTender.tender_id == Tender.id)
        .where(SavedTender.account_id == account_id, SavedTender.is_hidden.is_(False))
        .group_by(Organization.id, Organization.name, Organization.inn, Tender.currency)
        .order_by(func.count(Tender.id).desc(), func.sum(Tender.nmck).desc())
        .limit(10)
    )

    competitor_rows = await db.execute(
        select(
            Organization.name,
            Organization.inn,
            func.count(TenderParticipant.id).label("participations"),
            func.sum(case((TenderParticipant.result == ParticipantResult.WON, 1), else_=0)).label("wins"),
            func.sum(case((TenderParticipant.result == ParticipantResult.LOST, 1), else_=0)).label("losses"),
            func.avg(TenderParticipant.bid_price).label("average_bid"),
            Tender.currency,
        )
        .join(TenderParticipant, TenderParticipant.organization_id == Organization.id)
        .join(Tender, Tender.id == TenderParticipant.tender_id)
        .join(SavedTender, SavedTender.tender_id == Tender.id)
        .where(SavedTender.account_id == account_id, SavedTender.is_hidden.is_(False))
        .group_by(Organization.id, Organization.name, Organization.inn, Tender.currency)
        .order_by(func.count(TenderParticipant.id).desc())
        .limit(10)
    )

    return {
        "overview": {
            "tenders_count": int(tender_count or 0),
            "nmck_by_currency": nmck_by_currency,
            "final_price_by_currency": final_price_by_currency,
            "marked_won_count": int(won_count or 0),
        },
        "procurement_category_breakdown": [
            {"category": category or "unknown", "count": int(count)}
            for category, count in category_rows.all()
        ],
        "procurement_direction_breakdown": [
            {"direction": direction or "unknown", "count": int(count)}
            for direction, count in direction_rows.all()
        ],
        "status_breakdown": [
            {"status": status.value, "count": int(count)} for status, count in status_rows.all()
        ],
        "top_customers": [
            {
                "id": str(customer_id),
                "name": name,
                "inn": inn,
                "tenders_count": int(count),
                "currency": currency or "RUB",
                "nmck_total": float(total or 0),
            }
            for customer_id, name, inn, count, currency, total in customer_rows.all()
        ],
        "competitors": [
            {
                "name": name,
                "inn": inn,
                "participations": int(participations or 0),
                "wins": int(wins or 0),
                "losses": int(losses or 0),
                "average_bid": float(average_bid) if average_bid is not None else None,
                "currency": currency or "RUB",
            }
            for name, inn, participations, wins, losses, average_bid, currency in competitor_rows.all()
        ],
        "scope": "Только закупки, добавленные в «Мои тендеры» текущего аккаунта",
    }


@router.get("/customers/{customer_id}")
async def customer_analytics(
    customer_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _account_id: uuid.UUID = Depends(get_current_account_id),
):
    """Публичная аналитика закупочной активности конкретного заказчика."""
    customer = await db.get(Organization, customer_id)
    if customer is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Заказчик не найден")

    totals = await db.execute(
        select(
            Tender.currency,
            func.count(Tender.id),
            func.coalesce(func.sum(Tender.nmck), 0),
        )
        .where(Tender.customer_id == customer_id)
        .group_by(Tender.currency)
    )
    currency_rows = totals.all()
    tenders_count = sum(int(row[1] or 0) for row in currency_rows)

    reduction = case(
        (
            (Tender.nmck.is_not(None)) & (Tender.nmck > 0) & (Tender.final_price.is_not(None)),
            ((Tender.nmck - Tender.final_price) / Tender.nmck) * 100,
        ),
        else_=None,
    )
    average_reduction = await db.scalar(
        select(func.avg(reduction)).where(Tender.customer_id == customer_id)
    )
    failed_count = await db.scalar(
        select(func.count(Tender.id)).where(
            Tender.customer_id == customer_id,
            Tender.status == TenderStatus.FAILED,
        )
    )

    history_rows = await db.execute(
        select(
            func.extract("year", Tender.procedure_date).label("year"),
            Tender.currency,
            func.count(Tender.id),
            func.coalesce(func.sum(Tender.nmck), 0),
        )
        .where(Tender.customer_id == customer_id, Tender.procedure_date.is_not(None))
        .group_by(func.extract("year", Tender.procedure_date), Tender.currency)
        .order_by(func.extract("year", Tender.procedure_date))
    )

    top_procurements = await db.execute(
        select(
            TenderLot.subject,
            TenderLot.okpd2,
            TenderLot.procurement_category,
            func.count(func.distinct(TenderLot.tender_id)).label("tenders_count"),
        )
        .join(Tender, Tender.id == TenderLot.tender_id)
        .where(Tender.customer_id == customer_id)
        .group_by(TenderLot.subject, TenderLot.okpd2, TenderLot.procurement_category)
        .order_by(func.count(func.distinct(TenderLot.tender_id)).desc())
        .limit(10)
    )

    winners = await db.execute(
        select(
            Organization.id,
            Organization.name,
            Organization.inn,
            func.count(func.distinct(TenderParticipant.tender_id)).label("wins"),
            func.coalesce(func.sum(TenderParticipant.bid_price), 0).label("won_sum"),
            Tender.currency,
        )
        .join(TenderParticipant, TenderParticipant.organization_id == Organization.id)
        .join(Tender, Tender.id == TenderParticipant.tender_id)
        .where(
            Tender.customer_id == customer_id,
            TenderParticipant.result == ParticipantResult.WON,
        )
        .group_by(Organization.id, Organization.name, Organization.inn, Tender.currency)
        .order_by(func.count(func.distinct(TenderParticipant.tender_id)).desc())
        .limit(10)
    )

    return {
        "customer": {
            "id": str(customer.id),
            "name": customer.full_name or customer.name,
            "inn": customer.inn,
            "region": customer.region,
        },
        "summary": {
            "tenders_count": tenders_count,
            "nmck_by_currency": [
                {"currency": currency or "RUB", "total": float(total or 0)}
                for currency, _count, total in currency_rows
            ],
            "average_reduction_percent": float(average_reduction) if average_reduction is not None else None,
            "failed_count": int(failed_count or 0),
        },
        "history_by_year": [
            {
                "year": int(year),
                "currency": currency or "RUB",
                "tenders_count": int(count),
                "nmck_total": float(total or 0),
            }
            for year, currency, count, total in history_rows.all()
        ],
        "top_procurements": [
            {
                "subject": subject,
                "okpd2": okpd2,
                "category": category,
                "tenders_count": int(count or 0),
            }
            for subject, okpd2, category, count in top_procurements.all()
        ],
        "top_winners": [
            {
                "id": str(org_id),
                "name": name,
                "inn": inn,
                "wins": int(wins or 0),
                "won_sum": float(won_sum or 0),
                "currency": currency or "RUB",
            }
            for org_id, name, inn, wins, won_sum, currency in winners.all()
        ],
    }



@router.get("/competitors")
async def competitor_analytics(
    okpd2_prefix: str | None = Query(default=None, max_length=32),
    db: AsyncSession = Depends(get_db),
    account_id: uuid.UUID = Depends(get_current_account_id),
):
    """Статистика конкурентов по сохранённым закупкам, при необходимости — по префиксу ОКПД2."""
    scope = (
        select(SavedTender.tender_id)
        .where(SavedTender.account_id == account_id, SavedTender.is_hidden.is_(False))
        .scalar_subquery()
    )
    stmt = (
        select(
            Organization.name,
            Organization.inn,
            func.count(TenderParticipant.id).label("participations"),
            func.sum(case((TenderParticipant.result == ParticipantResult.WON, 1), else_=0)).label("wins"),
            func.sum(case((TenderParticipant.result == ParticipantResult.LOST, 1), else_=0)).label("losses"),
            func.avg(TenderParticipant.bid_price).label("average_bid"),
            func.avg(
                case(
                    (
                        (Tender.nmck.is_not(None))
                        & (Tender.nmck > 0)
                        & (TenderParticipant.bid_price.is_not(None)),
                        ((Tender.nmck - TenderParticipant.bid_price) / Tender.nmck) * 100,
                    ),
                    else_=None,
                )
            ).label("average_reduction_percent"),
            Tender.currency,
        )
        .join(TenderParticipant, TenderParticipant.organization_id == Organization.id)
        .join(Tender, Tender.id == TenderParticipant.tender_id)
        .where(Tender.id.in_(scope))
    )
    normalized_prefix = (okpd2_prefix or "").strip()
    if normalized_prefix:
        lot_matches = select(TenderLot.tender_id).where(TenderLot.okpd2.startswith(normalized_prefix))
        stmt = stmt.where(
            (Tender.okpd2.startswith(normalized_prefix))
            | (Tender.id.in_(lot_matches))
        )
    stmt = (
        stmt.group_by(Organization.id, Organization.name, Organization.inn, Tender.currency)
        .order_by(func.count(TenderParticipant.id).desc())
        .limit(100)
    )
    rows = (await db.execute(stmt)).all()
    return {
        "okpd2_prefix": normalized_prefix or None,
        "competitors": [
            {
                "name": name,
                "inn": inn,
                "participations": int(participations or 0),
                "wins": int(wins or 0),
                "losses": int(losses or 0),
                "average_bid": float(average_bid) if average_bid is not None else None,
                "average_reduction_percent": (
                    float(average_reduction) if average_reduction is not None else None
                ),
                "currency": currency or "RUB",
            }
            for name, inn, participations, wins, losses, average_bid, average_reduction, currency in rows
        ],
        "scope": "Только закупки, добавленные в «Мои тендеры» текущего аккаунта",
    }
