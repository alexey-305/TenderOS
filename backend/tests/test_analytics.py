from __future__ import annotations

from datetime import datetime

import pytest
from httpx import ASGITransport, AsyncClient

from app.database import get_db
from app.deps import get_current_account_id
from app.main import app
from app.models import (
    Account,
    Organization,
    ParticipantResult,
    SavedTender,
    Tender,
    TenderLaw,
    TenderParticipant,
    TenderLot,
    TenderStatus,
    WorkboardStatus,
)


@pytest.mark.asyncio
async def test_analytics_is_scoped_to_current_account(db_session):
    account_a = Account(name="Analytics account A")
    account_b = Account(name="Analytics account B")
    customer = Organization(inn="6459000001", name="Customer A")
    competitor = Organization(inn="6459000002", name="Competitor A")
    db_session.add_all([account_a, account_b, customer, competitor])
    await db_session.flush()

    tender_a = Tender(
        registry_number="TEST-ANALYTICS-0001",
        title="Поставка насосов",
        subject="Поставка насосов",
        law=TenderLaw.FZ_44,
        customer_id=customer.id,
        nmck=1000000,
        final_price=900000,
        procurement_category="goods",
        procurement_direction="equipment",
    )
    tender_b = Tender(
        registry_number="TEST-ANALYTICS-0002",
        title="Поставка компьютеров",
        subject="Поставка компьютеров",
        law=TenderLaw.FZ_223,
        nmck=500000,
    )
    db_session.add_all([tender_a, tender_b])
    await db_session.flush()
    db_session.add_all([
        SavedTender(account_id=account_a.id, tender_id=tender_a.id, status=WorkboardStatus.WON),
        SavedTender(account_id=account_b.id, tender_id=tender_b.id),
        TenderParticipant(
            tender_id=tender_a.id,
            organization_id=competitor.id,
            bid_price=900000,
            result=ParticipantResult.WON,
        ),
    ])
    await db_session.commit()

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_account_id] = lambda: account_a.id
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/api/analytics/overview")
        assert response.status_code == 200
        payload = response.json()
        assert payload["overview"]["tenders_count"] == 1
        assert payload["overview"]["nmck_by_currency"] == [{"currency": "RUB", "total": 1000000.0}]
        assert payload["overview"]["marked_won_count"] == 1
        assert payload["top_customers"][0]["name"] == "Customer A"
        assert payload["competitors"][0]["name"] == "Competitor A"
        assert payload["procurement_category_breakdown"] == [{"category": "goods", "count": 1}]
        assert payload["procurement_direction_breakdown"] == [{"direction": "equipment", "count": 1}]
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_customer_analytics_reports_activity_reduction_and_winners(db_session):
    account = Account(name="Customer analytics account")
    customer = Organization(inn="6459000999", name="Customer analytics", full_name="Customer analytics LLC")
    winner = Organization(inn="6459000888", name="Winner LLC")
    db_session.add_all([account, customer, winner])
    await db_session.flush()
    tender = Tender(
        registry_number="TEST-CUSTOMER-ANALYTICS-01",
        title="Поставка насосов",
        subject="Поставка насосов",
        law=TenderLaw.FZ_44,
        customer_id=customer.id,
        nmck=1000000,
        final_price=850000,
        status=TenderStatus.COMPLETED,
        procedure_date=datetime(2025, 6, 1),
    )
    failed = Tender(
        registry_number="TEST-CUSTOMER-ANALYTICS-02",
        title="Поставка двигателей",
        subject="Поставка двигателей",
        law=TenderLaw.FZ_44,
        customer_id=customer.id,
        nmck=500000,
        status=TenderStatus.FAILED,
        procedure_date=datetime(2024, 5, 1),
    )
    db_session.add_all([tender, failed])
    await db_session.flush()
    db_session.add(TenderLot(
        tender_id=tender.id,
        lot_number="1",
        subject="Поставка насосов промышленного назначения",
        procurement_category="goods",
        okpd2="28.13.14.110",
    ))
    db_session.add(TenderParticipant(
        tender_id=tender.id,
        organization_id=winner.id,
        bid_price=850000,
        result=ParticipantResult.WON,
    ))
    await db_session.commit()

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_account_id] = lambda: account.id
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/api/analytics/customers/" + str(customer.id))
        assert response.status_code == 200
        payload = response.json()
        assert payload["summary"]["tenders_count"] == 2
        assert payload["summary"]["failed_count"] == 1
        assert payload["summary"]["average_reduction_percent"] == pytest.approx(15.0)
        assert payload["top_winners"][0]["name"] == "Winner LLC"
        assert payload["top_winners"][0]["wins"] == 1
        assert [row["year"] for row in payload["history_by_year"]] == [2024, 2025]
        assert payload["top_procurements"][0]["subject"] == "Поставка насосов промышленного назначения"
        assert payload["top_procurements"][0]["okpd2"] == "28.13.14.110"
        assert payload["top_procurements"][0]["tenders_count"] == 1
    finally:
        app.dependency_overrides.clear()



@pytest.mark.asyncio
async def test_competitor_analytics_filters_by_okpd2_and_calculates_reduction(db_session):
    account = Account(name="Competitor analytics account")
    customer = Organization(inn="6459000777", name="Competitor analytics customer")
    competitor = Organization(inn="6459000666", name="Filtered competitor")
    other_competitor = Organization(inn="6459000555", name="Other competitor")
    db_session.add_all([account, customer, competitor, other_competitor])
    await db_session.flush()

    matching = Tender(
        registry_number="TEST-COMPETITOR-OKPD2-01",
        title="Поставка насосов",
        subject="Поставка насосов",
        law=TenderLaw.FZ_44,
        customer_id=customer.id,
        nmck=1000000,
        okpd2="28.13.14.110",
    )
    other = Tender(
        registry_number="TEST-COMPETITOR-OKPD2-02",
        title="Строительные работы",
        subject="Строительные работы",
        law=TenderLaw.FZ_44,
        customer_id=customer.id,
        nmck=2000000,
        okpd2="43.22.11.110",
    )
    db_session.add_all([matching, other])
    await db_session.flush()
    db_session.add_all([
        SavedTender(account_id=account.id, tender_id=matching.id),
        SavedTender(account_id=account.id, tender_id=other.id),
        TenderParticipant(tender_id=matching.id, organization_id=competitor.id, bid_price=900000, result=ParticipantResult.WON),
        TenderParticipant(tender_id=other.id, organization_id=other_competitor.id, bid_price=1700000, result=ParticipantResult.LOST),
    ])
    await db_session.commit()

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_account_id] = lambda: account.id
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/api/analytics/competitors?okpd2_prefix=28.13")
        assert response.status_code == 200
        payload = response.json()
        assert payload["okpd2_prefix"] == "28.13"
        assert len(payload["competitors"]) == 1
        assert payload["competitors"][0]["name"] == "Filtered competitor"
        assert payload["competitors"][0]["wins"] == 1
        assert payload["competitors"][0]["average_reduction_percent"] == pytest.approx(10.0)
    finally:
        app.dependency_overrides.clear()
