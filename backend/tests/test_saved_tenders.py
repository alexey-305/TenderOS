"""
Реальный тест рабочей доски (/api/saved-tenders) — в частности регрессия на
баг "статус слетает на 'Не на доске'": POST /saved-tenders на тендер, который
уже когда-то был на доске и убран (is_hidden=True), должен вернуть его на
доску, а не молча оставить скрытым. Через настоящий HTTP-клиент поверх живого
FastAPI-приложения и настоящего Postgres, как test_auth.py.
"""

import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.main import app
from app.models import Tender, TenderLaw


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


async def _make_tender(session: AsyncSession) -> Tender:
    tender = Tender(
        registry_number=f"TEST-SAVED-{uuid.uuid4().hex[:10]}",
        title="Поставка оборудования",
        subject="Поставка компьютерного оборудования",
        law=TenderLaw.FZ_44,
    )
    session.add(tender)
    await session.flush()
    return tender


@pytest.mark.asyncio
async def test_re_adding_a_removed_tender_unhides_it_and_keeps_new_status(
    client: AsyncClient, db_session: AsyncSession
):
    auth = await _register(client)
    headers = {"Authorization": f"Bearer {auth['access_token']}"}
    tender = await _make_tender(db_session)

    add_resp = await client.post(
        "/api/saved-tenders", json={"tender_id": str(tender.id)}, headers=headers
    )
    assert add_resp.status_code == 201, add_resp.text
    saved_id = add_resp.json()["id"]

    # Пользователь убирает тендер с доски (как кнопка/пункт "Не на доске").
    hide_resp = await client.patch(
        f"/api/saved-tenders/{saved_id}", json={"is_hidden": True}, headers=headers
    )
    assert hide_resp.status_code == 200
    assert (await client.get("/api/saved-tenders", headers=headers)).json() == []

    # Позже пользователь снова выбирает статус в карточке — это POST
    # /saved-tenders (как делает quickSetStatus на фронте), затем PATCH статуса.
    re_add_resp = await client.post(
        "/api/saved-tenders", json={"tender_id": str(tender.id)}, headers=headers
    )
    assert re_add_resp.status_code == 201, re_add_resp.text
    assert re_add_resp.json()["id"] == saved_id
    assert re_add_resp.json()["is_hidden"] is False

    patch_resp = await client.patch(
        f"/api/saved-tenders/{saved_id}", json={"status": "won"}, headers=headers
    )
    assert patch_resp.status_code == 200

    listed = (await client.get("/api/saved-tenders", headers=headers)).json()
    assert len(listed) == 1
    assert listed[0]["id"] == saved_id
    assert listed[0]["status"] == "won"
