"""
Полнотекстовый поиск ПО ВЛОЖЕНИЯМ закупки (отдельно отмеченная пользователем
критически важная функциональность) — раньше GET /api/tenders?q= при
недоступном OpenSearch откатывался на ILIKE только по Tender.subject,
полностью игнорируя текст уже извлечённых документов (TenderDocument.
extracted_text). В песочнице OpenSearch не поднят, поэтому эти тесты честно
проверяют именно ILIKE-путь по Postgres — ровно тот, который реально
выполнится здесь (и будет реально выполняться у пользователя тоже, пока
OpenSearch не поднят на его машине).
"""

from __future__ import annotations

import io

import openpyxl
import pytest
from httpx import ASGITransport, AsyncClient

from app.database import get_db
from app.deps import get_optional_current_account_id
from app.main import app
from app.routers import tenders as tenders_router
from app.models import Account, Organization, ProcedureType, Tender, TenderDocument, TenderFavorite, TenderLaw, TenderLot


@pytest.mark.asyncio
async def test_okpd2_filter_matches_second_nested_223_lot_item(db_session):
    matching = Tender(
        registry_number="TEST-TSEARCH-OKPD2-223-1",
        title="Поставка оборудования",
        subject="Поставка оборудования",
        law=TenderLaw.FZ_223,
    )
    other = Tender(
        registry_number="TEST-TSEARCH-OKPD2-223-2",
        title="Поставка мебели",
        subject="Поставка мебели",
        law=TenderLaw.FZ_223,
    )
    db_session.add_all([matching, other])
    await db_session.flush()
    db_session.add_all([
        TenderLot(
            tender_id=matching.id,
            lot_number="1",
            subject="Поставка оборудования",
            okpd2="31.01.11.110",
            items=[
                {"ordinal_number": "1", "name": "Стол", "okpd2": "31.01.11.110"},
                {"ordinal_number": "2", "name": "Насос", "okpd2": "28.13.14.110"},
            ],
        ),
        TenderLot(
            tender_id=other.id,
            lot_number="1",
            subject="Поставка мебели",
            okpd2="31.01.11.110",
            items=[{"ordinal_number": "1", "name": "Стол", "okpd2": "31.01.11.110"}],
        ),
    ])
    await db_session.commit()

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/api/tenders", params={"okpd2": "28.13"})
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 200
    body = resp.json()
    ids = {item["id"] for item in body["items"]}
    assert str(matching.id) in ids
    assert str(other.id) not in ids


@pytest.mark.asyncio
async def test_search_by_q_matches_text_inside_attached_document(db_session):
    # Слово "кадастр" встречается ТОЛЬКО в тексте вложения, не в названии/
    # предмете закупки — раньше такой тендер вообще не находился бы по q=.
    matching_tender = Tender(
        registry_number="TEST-TSEARCH-0000000001",
        title="Поставка канцелярских товаров",
        subject="Поставка канцелярских товаров",
        law=TenderLaw.FZ_44,
    )
    other_tender = Tender(
        registry_number="TEST-TSEARCH-0000000002",
        title="Поставка мебели",
        subject="Поставка мебели",
        law=TenderLaw.FZ_44,
    )
    db_session.add_all([matching_tender, other_tender])
    await db_session.flush()

    document = TenderDocument(
        tender_id=matching_tender.id,
        file_name="tz.docx",
        file_url="https://x.invalid/tz.docx",
        is_indexed=True,
        extracted_text="Требуется провести кадастровые работы по межеванию участка",
    )
    other_document = TenderDocument(
        tender_id=other_tender.id,
        file_name="tz2.docx",
        file_url="https://x.invalid/tz2.docx",
        is_indexed=True,
        extracted_text="Обычное техническое задание без релевантных слов",
    )
    db_session.add_all([document, other_document])
    await db_session.commit()

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/api/tenders", params={"q": "кадастров"})
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 200
    body = resp.json()
    assert body["search_engine"] == "postgres"
    ids = {item["id"] for item in body["items"]}
    assert str(matching_tender.id) in ids
    assert str(other_tender.id) not in ids
    # ILIKE-откат честно не умеет в подсветку (в отличие от OpenSearch-пути) —
    # словарь сниппетов должен оставаться пустым, а не выдумывать фрагмент.
    assert body["document_snippets"] == {}


@pytest.mark.asyncio
async def test_search_by_q_still_matches_subject_without_any_document(db_session):
    tender = Tender(
        registry_number="TEST-TSEARCH-0000000003",
        title="Поставка ноутбуков особой конфигурации",
        subject="Поставка ноутбуков особой конфигурации",
        law=TenderLaw.FZ_44,
    )
    db_session.add(tender)
    await db_session.commit()

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/api/tenders", params={"q": "ноутбуков"})
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 200
    body = resp.json()
    ids = {item["id"] for item in body["items"]}
    assert str(tender.id) in ids


@pytest.mark.asyncio
async def test_okpd2_filter_matches_group_prefix(db_session):
    # 2026-12-03: добавлен в рамках доработки "ключей" ("больше полей для
    # фильтра в шаблоне") — заодно появился и в основном GET /api/tenders,
    # для единообразия с app/services/search_monitoring.py.
    matching = Tender(
        registry_number="TEST-TSEARCH-0000000004",
        title="Ремонт кровли",
        subject="Ремонт кровли административного здания",
        law=TenderLaw.FZ_44,
        okpd2="43.91.19.000",
    )
    other_group = Tender(
        registry_number="TEST-TSEARCH-0000000005",
        title="Поставка мебели",
        subject="Поставка мебели",
        law=TenderLaw.FZ_44,
        okpd2="31.01.11.110",
    )
    db_session.add_all([matching, other_group])
    await db_session.commit()

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/api/tenders", params={"okpd2": "43.91"})
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 200
    ids = {item["id"] for item in resp.json()["items"]}
    assert str(matching.id) in ids
    assert str(other_group.id) not in ids


@pytest.mark.asyncio
async def test_procedure_type_filter_matches_exact_value(db_session):
    # 2026-12-03: добавлен вместе с okpd2/customer — ранее GET /api/tenders
    # вообще не умел фильтровать по способу определения поставщика.
    auction = Tender(
        registry_number="TEST-TSEARCH-0000000006",
        title="Электронный аукцион",
        subject="Поставка оборудования через аукцион",
        law=TenderLaw.FZ_44,
        procedure_type=ProcedureType.ELECTRONIC_AUCTION,
    )
    single_supplier = Tender(
        registry_number="TEST-TSEARCH-0000000007",
        title="Закупка у единственного поставщика",
        subject="Закупка у единственного поставщика",
        law=TenderLaw.FZ_44,
        procedure_type=ProcedureType.SINGLE_SUPPLIER,
    )
    db_session.add_all([auction, single_supplier])
    await db_session.commit()

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/api/tenders", params={"procedure_type": "электронный аукцион"})
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 200
    ids = {item["id"] for item in resp.json()["items"]}
    assert str(auction.id) in ids
    assert str(single_supplier.id) not in ids


@pytest.mark.asyncio
async def test_customer_filter_matches_by_inn_or_name(db_session):
    # Реальный найденный пробел (2026-12-03): раньше в GET /api/tenders не
    # было вообще никакого способа отфильтровать по заказчику (имени/ИНН) —
    # только selectinload для отображения, без фильтра.
    hospital = Organization(inn="6450000000", name='ГБУЗ "Областная больница №1"')
    school = Organization(inn="6450000001", name='МБОУ "Школа №5"')
    db_session.add_all([hospital, school])
    await db_session.flush()

    hospital_tender = Tender(
        registry_number="TEST-TSEARCH-0000000008",
        title="Поставка медикаментов",
        subject="Поставка медикаментов",
        law=TenderLaw.FZ_44,
        customer_id=hospital.id,
    )
    school_tender = Tender(
        registry_number="TEST-TSEARCH-0000000009",
        title="Ремонт спортзала",
        subject="Ремонт спортзала",
        law=TenderLaw.FZ_44,
        customer_id=school.id,
    )
    db_session.add_all([hospital_tender, school_tender])
    await db_session.commit()

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            by_inn = await client.get("/api/tenders", params={"customer": "6450000000"})
            by_name = await client.get("/api/tenders", params={"customer": "школа"})
    finally:
        app.dependency_overrides.clear()

    assert by_inn.status_code == 200
    inn_ids = {item["id"] for item in by_inn.json()["items"]}
    assert str(hospital_tender.id) in inn_ids
    assert str(school_tender.id) not in inn_ids

    assert by_name.status_code == 200
    name_ids = {item["id"] for item in by_name.json()["items"]}
    assert str(school_tender.id) in name_ids
    assert str(hospital_tender.id) not in name_ids



@pytest.mark.asyncio
async def test_favorites_are_isolated_by_account(db_session):
    account_a = Account(name="Favorite account A")
    account_b = Account(name="Favorite account B")
    db_session.add_all([account_a, account_b])
    await db_session.flush()
    favorite_tender = Tender(
        registry_number="TEST-FAVORITE-0001",
        title="Избранная закупка",
        subject="Избранная закупка",
        law=TenderLaw.FZ_44,
    )
    other_tender = Tender(
        registry_number="TEST-FAVORITE-0002",
        title="Обычная закупка",
        subject="Обычная закупка",
        law=TenderLaw.FZ_44,
    )
    db_session.add_all([favorite_tender, other_tender])
    await db_session.flush()
    db_session.add(TenderFavorite(account_id=account_a.id, tender_id=favorite_tender.id))
    await db_session.commit()

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_optional_current_account_id] = lambda: account_a.id
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response_a = await client.get("/api/tenders", params={"is_favorite": "true"})
            detail_a = await client.get(f"/api/tenders/{favorite_tender.id}")
        assert response_a.status_code == 200
        assert [row["id"] for row in response_a.json()["items"]] == [str(favorite_tender.id)]
        assert detail_a.json()["is_favorite"] is True

        app.dependency_overrides[get_optional_current_account_id] = lambda: account_b.id
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response_b = await client.get("/api/tenders", params={"is_favorite": "true"})
            detail_b = await client.get(f"/api/tenders/{favorite_tender.id}")
        assert response_b.status_code == 200
        assert response_b.json()["items"] == []
        assert detail_b.json()["is_favorite"] is False
    finally:
        app.dependency_overrides.clear()



@pytest.mark.asyncio
async def test_export_xlsx_respects_selected_columns_and_order(db_session):
    first = Tender(
        registry_number="TEST-EXPORT-0001",
        title="Поставка насосов",
        subject="Поставка насосов",
        law=TenderLaw.FZ_44,
        nmck=1250000,
    )
    second = Tender(
        registry_number="TEST-EXPORT-0002",
        title="Ремонт кровли",
        subject="Ремонт кровли",
        law=TenderLaw.FZ_223,
        nmck=2500000,
    )
    db_session.add_all([first, second])
    await db_session.flush()

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get(
                "/api/tenders/export.xlsx",
                params=[
                    ("ids", str(second.id)),
                    ("ids", str(first.id)),
                    ("columns", "registry_number"),
                    ("columns", "nmck"),
                ],
            )
        assert response.status_code == 200
        workbook = openpyxl.load_workbook(io.BytesIO(response.content), data_only=True)
        sheet = workbook["Закупки"]
        assert [cell.value for cell in sheet[1]] == ["Номер закупки", "НМЦК"]
        assert [sheet.cell(row=row, column=1).value for row in (2, 3)] == [
            "TEST-EXPORT-0002",
            "TEST-EXPORT-0001",
        ]
    finally:
        app.dependency_overrides.clear()



@pytest.mark.asyncio
async def test_opensearch_filters_are_applied_before_pagination(db_session, monkeypatch):
    # OpenSearch relevance order: 200k, 50k, 100k. The NMCK filter must be
    # applied before slicing pages, so page 1 and page 2 each contain one row
    # and total reflects the two rows that survive the SQL filter.
    highest = Tender(
        registry_number="TEST-OS-PAGE-0001",
        title="Поставка оборудования A",
        subject="Поставка оборудования A",
        law=TenderLaw.FZ_44,
        nmck=200000,
    )
    excluded = Tender(
        registry_number="TEST-OS-PAGE-0002",
        title="Поставка оборудования B",
        subject="Поставка оборудования B",
        law=TenderLaw.FZ_44,
        nmck=50000,
    )
    second = Tender(
        registry_number="TEST-OS-PAGE-0003",
        title="Поставка оборудования C",
        subject="Поставка оборудования C",
        law=TenderLaw.FZ_44,
        nmck=100000,
    )
    db_session.add_all([highest, excluded, second])
    await db_session.flush()

    async def fake_search_tenders(**kwargs):
        return {
            "total": 3,
            "ids": [str(highest.id), str(excluded.id), str(second.id)],
            "limit_reached": False,
            "document_snippets": {},
        }

    monkeypatch.setattr(tenders_router, "search_tenders", fake_search_tenders)

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            page_one = await client.get(
                "/api/tenders",
                params={"q": "оборудование", "min_nmck": 100000, "page": 1, "page_size": 1},
            )
            page_two = await client.get(
                "/api/tenders",
                params={"q": "оборудование", "min_nmck": 100000, "page": 2, "page_size": 1},
            )
    finally:
        app.dependency_overrides.clear()

    assert page_one.status_code == 200
    assert page_two.status_code == 200
    first_body = page_one.json()
    second_body = page_two.json()
    assert first_body["total"] == 2
    assert second_body["total"] == 2
    assert [row["id"] for row in first_body["items"]] == [str(highest.id)]
    assert [row["id"] for row in second_body["items"]] == [str(second.id)]
    assert first_body["search_engine"] == "opensearch"
    assert first_body["search_limit_reached"] is False



@pytest.mark.asyncio
async def test_postgres_fallback_searches_title_description_and_customer(db_session, monkeypatch):
    customer = Organization(inn="6450999000", name='ООО "Спецпоставка"')
    db_session.add(customer)
    await db_session.flush()
    title_match = Tender(
        registry_number="TEST-TSEARCH-FALLBACK-1",
        title="Поставка уникального оборудования",
        subject="Поставка изделий",
        law=TenderLaw.FZ_44,
    )
    description_match = Tender(
        registry_number="TEST-TSEARCH-FALLBACK-2",
        title="Комплексное обслуживание",
        subject="Комплексное обслуживание",
        description="Техническое задание: гидравлический распределитель",
        law=TenderLaw.FZ_44,
    )
    customer_match = Tender(
        registry_number="TEST-TSEARCH-FALLBACK-3",
        title="Поставка расходных материалов",
        subject="Поставка расходных материалов",
        law=TenderLaw.FZ_44,
        customer_id=customer.id,
    )
    db_session.add_all([title_match, description_match, customer_match])
    await db_session.flush()

    async def unavailable_search(**kwargs):
        raise tenders_router.IndexUnavailableError("test: OpenSearch unavailable")

    monkeypatch.setattr(tenders_router, "search_tenders", unavailable_search)

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            by_title = await client.get("/api/tenders", params={"q": "уникального"})
            by_description = await client.get("/api/tenders", params={"q": "гидравлический"})
            by_customer = await client.get("/api/tenders", params={"q": "Спецпоставка"})
    finally:
        app.dependency_overrides.clear()

    assert by_title.status_code == 200
    assert [row["id"] for row in by_title.json()["items"]] == [str(title_match.id)]
    assert by_description.status_code == 200
    assert [row["id"] for row in by_description.json()["items"]] == [str(description_match.id)]
    assert by_customer.status_code == 200
    assert [row["id"] for row in by_customer.json()["items"]] == [str(customer_match.id)]
    assert by_title.json()["search_engine"] == "postgres"
