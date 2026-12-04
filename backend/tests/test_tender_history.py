from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient

from app.database import get_db
from app.main import app
from app.models import ChangeKind, Tender, TenderChange, TenderLaw


@pytest.mark.asyncio
async def test_tender_history_returns_changes_but_not_initial_creation(db_session):
    tender = Tender(
        registry_number=f"TEST-HISTORY-{uuid.uuid4().hex[:8]}",
        title="Поставка насосов",
        subject="Поставка насосов",
        law=TenderLaw.FZ_44,
    )
    db_session.add(tender)
    await db_session.flush()
    db_session.add_all([
        TenderChange(
            tender_id=tender.id,
            kind=ChangeKind.CREATED,
            field_name="title",
            new_value="Поставка насосов",
        ),
        TenderChange(
            tender_id=tender.id,
            kind=ChangeKind.FIELD_UPDATED,
            field_name="nmck",
            old_value="100000",
            new_value="120000",
            detected_at=datetime.now(timezone.utc),
        ),
    ])
    await db_session.commit()

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get(f"/api/tenders/{tender.id}/changes")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload) == 1
        assert payload[0]["field_name"] == "nmck"
        assert payload[0]["old_value"] == "100000"
        assert payload[0]["new_value"] == "120000"
    finally:
        app.dependency_overrides.clear()
