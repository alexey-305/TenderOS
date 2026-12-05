from __future__ import annotations

import io
import uuid

import openpyxl
import pytest
from httpx import ASGITransport, AsyncClient

from app.database import get_db
from app.main import app
from app.models import Tender, TenderLaw


@pytest.mark.asyncio
async def test_export_selected_tenders_with_selected_columns(db_session):
    tender = Tender(
        registry_number=f"TEST-EXPORT-{uuid.uuid4().hex[:8]}",
        title="Поставка насосов",
        subject="Поставка насосов",
        law=TenderLaw.FZ_44,
        nmck=1250000,
    )
    db_session.add(tender)
    await db_session.flush()

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/api/tenders/export.xlsx",
                json={"ids": [str(tender.id)], "columns": ["registry_number", "subject", "nmck"]},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    workbook = openpyxl.load_workbook(io.BytesIO(response.content), read_only=True)
    sheet = workbook["Закупки"]
    assert list(next(sheet.iter_rows(values_only=True))) == ["Номер закупки", "Предмет закупки", "НМЦК"]
    values = list(next(sheet.iter_rows(min_row=2, values_only=True)))
    assert values == [tender.registry_number, "Поставка насосов", 1250000.0]


@pytest.mark.asyncio
async def test_export_rejects_unknown_column(db_session):
    tender = Tender(
        registry_number=f"TEST-EXPORT-INVALID-{uuid.uuid4().hex[:8]}",
        title="Поставка насосов",
        subject="Поставка насосов",
        law=TenderLaw.FZ_44,
    )
    db_session.add(tender)
    await db_session.flush()

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.post(
                "/api/tenders/export.xlsx",
                json={"ids": [str(tender.id)], "columns": ["not_a_real_column"]},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert "Неизвестные столбцы" in response.json()["detail"]


def test_export_request_accepts_every_available_export_column():
    from app.routers.tenders import EXPORT_COLUMNS
    from app.schemas import TenderExportRequest

    payload = TenderExportRequest(ids=[uuid.uuid4()], columns=list(EXPORT_COLUMNS))

    assert len(payload.columns) == len(EXPORT_COLUMNS)
    assert set(payload.columns) == set(EXPORT_COLUMNS)
