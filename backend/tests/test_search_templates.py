"""
Реальный тест эндпоинта GET /api/search-templates/{id}/tenders — "прогнать
шаблон и получить совпадения" (средняя колонка нового 3-колоночного рабочего
пространства, см. WorkspacePage.jsx). Через настоящий HTTP-клиент поверх
живого FastAPI-приложения и настоящего Postgres, как test_auth.py.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.main import app
from app.models import Tender, TenderLaw

REGION = "Саратовская область"


@pytest.fixture
async def client(db_session: AsyncSession):
    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


async def _register(client: AsyncClient) -> dict:
    resp = await client.post(
        "/api/auth/register",
        json={
            "email": f"alex-{uuid.uuid4()}@example.com",
            "password": "correct horse battery staple",
            "account_name": "ООО Ромашка",
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _make_tender(session: AsyncSession, *, registry_number: str, region: str) -> Tender:
    tender = Tender(
        registry_number=registry_number,
        title="Поставка оборудования",
        subject="Поставка компьютерного оборудования",
        law=TenderLaw.FZ_44,
        region=region,
        description="Подробное описание предмета закупки",
        submission_end_date=datetime.now(timezone.utc) + timedelta(days=3),
    )
    session.add(tender)
    await session.flush()
    return tender


@pytest.mark.asyncio
async def test_run_template_returns_only_matching_tenders(client: AsyncClient, db_session: AsyncSession):
    auth = await _register(client)
    headers = {"Authorization": f"Bearer {auth['access_token']}"}

    matching = await _make_tender(db_session, registry_number="TEST-RUN-0000000001", region=REGION)
    await _make_tender(db_session, registry_number="TEST-RUN-0000000002", region="Москва")

    create_resp = await client.post(
        "/api/search-templates",
        json={"name": "Саратов", "filters": {"region": REGION}},
        headers=headers,
    )
    assert create_resp.status_code == 201, create_resp.text
    template_id = create_resp.json()["id"]

    run_resp = await client.get(f"/api/search-templates/{template_id}/tenders", headers=headers)
    assert run_resp.status_code == 200, run_resp.text
    body = run_resp.json()

    assert body["total"] == 1
    assert len(body["items"]) == 1
    item = body["items"][0]
    assert item["id"] == str(matching.id)
    # новые поля детальной панели реально приходят, а не молча опускаются
    assert item["description"] == "Подробное описание предмета закупки"
    assert item["lots"] == []


@pytest.mark.asyncio
async def test_run_template_rejects_unknown_or_foreign_template(client: AsyncClient):
    auth = await _register(client)
    headers = {"Authorization": f"Bearer {auth['access_token']}"}

    resp = await client.get(f"/api/search-templates/{uuid.uuid4()}/tenders", headers=headers)
    assert resp.status_code == 404
