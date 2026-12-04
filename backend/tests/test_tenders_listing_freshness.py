"""
Реальный баг (2026-12-02), найден по жалобе пользователя "все закупки
старые" после реального импорта 223-ФЗ: список GET /api/tenders по умолчанию
сортировался строго по submission_end_date ASC — давно просроченные/
закрытые закупки (чей дедлайн прошёл много дней/месяцев назад) оказывались
НА ПЕРВОЙ СТРАНИЦЕ выше реально активных (и только что добавленных новых)
закупок. Снаружи выглядело так, будто ничего не обновилось, хотя в базе уже
были свежие данные — просто сортировка по умолчанию их не показывала.

Исправление: закупки с истёкшим сроком подачи ИЛИ статусом completed/
cancelled/failed сортируются ПОСЛЕ действительно активных, а не вперемешку с
ними по чистой дате. Ничего не скрывается по умолчанию (total/страницы не
меняются) — только порядок. Отдельно добавлен опциональный ?active_only=true
для явного исключения закрытых/просроченных закупок из выдачи целиком.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient

from app.database import get_db
from app.main import app
from app.models import Tender, TenderLaw, TenderStatus


async def _get(params: dict, db_session):
    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.get("/api/tenders", params=params)
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_default_order_puts_active_tenders_before_expired_ones(db_session):
    now = datetime.now(timezone.utc)

    long_expired = Tender(
        registry_number="TEST-FRESH-0000000001",
        title="Давно просроченная закупка",
        subject="Давно просроченная закупка",
        law=TenderLaw.FZ_44,
        status=TenderStatus.PUBLISHED,  # источник ещё не прислал финальный статус — реальный случай
        region="ТЕСТ-FRESH-РЕГИОН",
        submission_end_date=now - timedelta(days=200),
    )
    active_soon = Tender(
        registry_number="TEST-FRESH-0000000002",
        title="Активная закупка с близким дедлайном",
        subject="Активная закупка с близким дедлайном",
        law=TenderLaw.FZ_223,
        status=TenderStatus.PUBLISHED,
        region="ТЕСТ-FRESH-РЕГИОН",
        submission_end_date=now + timedelta(days=1),
    )
    active_later = Tender(
        registry_number="TEST-FRESH-0000000003",
        title="Активная закупка с дальним дедлайном",
        subject="Активная закупка с дальним дедлайном",
        law=TenderLaw.FZ_44,
        status=TenderStatus.PUBLISHED,
        region="ТЕСТ-FRESH-РЕГИОН",
        submission_end_date=now + timedelta(days=10),
    )
    closed_but_future_date = Tender(
        registry_number="TEST-FRESH-0000000004",
        title="Формально не истекла, но уже завершена",
        subject="Формально не истекла, но уже завершена",
        law=TenderLaw.FZ_44,
        status=TenderStatus.COMPLETED,
        region="ТЕСТ-FRESH-РЕГИОН",
        submission_end_date=now + timedelta(days=5),
    )
    db_session.add_all([long_expired, active_soon, active_later, closed_but_future_date])
    await db_session.commit()

    resp = await _get({"page_size": 10, "region": "ТЕСТ-FRESH-РЕГИОН"}, db_session)
    assert resp.status_code == 200
    items = resp.json()["items"]
    ids_in_order = [item["id"] for item in items]

    # Обе активные закупки (223-ФЗ и 44-ФЗ) идут раньше давно просроченной и
    # раньше формально-не-истёкшей-но-уже-завершённой — именно это раньше
    # пряталось за старой сортировкой.
    pos_active_soon = ids_in_order.index(str(active_soon.id))
    pos_active_later = ids_in_order.index(str(active_later.id))
    pos_expired = ids_in_order.index(str(long_expired.id))
    pos_closed = ids_in_order.index(str(closed_but_future_date.id))

    assert pos_active_soon < pos_expired
    assert pos_active_soon < pos_closed
    assert pos_active_later < pos_expired
    assert pos_active_later < pos_closed
    # Внутри группы активных — сортировка по возрастанию дедлайна, как и раньше.
    assert pos_active_soon < pos_active_later

    # Ничего не скрыто по умолчанию — все 4 тендера по-прежнему в выдаче.
    assert len(items) == 4


@pytest.mark.asyncio
async def test_active_only_excludes_expired_and_closed_tenders(db_session):
    now = datetime.now(timezone.utc)

    active = Tender(
        registry_number="TEST-FRESH-0000000010",
        title="Активная",
        subject="Активная",
        law=TenderLaw.FZ_223,
        status=TenderStatus.PUBLISHED,
        region="ТЕСТ-FRESH-РЕГИОН-2",
        submission_end_date=now + timedelta(days=2),
    )
    expired = Tender(
        registry_number="TEST-FRESH-0000000011",
        title="Просроченная по дате",
        subject="Просроченная по дате",
        law=TenderLaw.FZ_44,
        status=TenderStatus.PUBLISHED,
        region="ТЕСТ-FRESH-РЕГИОН-2",
        submission_end_date=now - timedelta(days=5),
    )
    cancelled = Tender(
        registry_number="TEST-FRESH-0000000012",
        title="Отменённая",
        subject="Отменённая",
        law=TenderLaw.FZ_44,
        status=TenderStatus.CANCELLED,
        region="ТЕСТ-FRESH-РЕГИОН-2",
        submission_end_date=now + timedelta(days=30),
    )
    no_deadline = Tender(
        registry_number="TEST-FRESH-0000000013",
        title="Без даты окончания подачи",
        subject="Без даты окончания подачи",
        law=TenderLaw.FZ_44,
        status=TenderStatus.PUBLISHED,
        region="ТЕСТ-FRESH-РЕГИОН-2",
        submission_end_date=None,
    )
    db_session.add_all([active, expired, cancelled, no_deadline])
    await db_session.commit()

    resp = await _get({"active_only": "true", "page_size": 10, "region": "ТЕСТ-FRESH-РЕГИОН-2"}, db_session)
    assert resp.status_code == 200
    ids = {item["id"] for item in resp.json()["items"]}

    assert str(active.id) in ids
    assert str(no_deadline.id) in ids  # нет даты -> честно не считаем просроченной
    assert str(expired.id) not in ids
    assert str(cancelled.id) not in ids
