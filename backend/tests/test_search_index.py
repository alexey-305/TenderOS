"""
Регрессионный тест на реальный баг, найденный на первом живом прогоне
app.sync у пользователя: index_tender() раньше читал tender.customer.name
напрямую — обращение к незагруженной relationship вне активного
eager-load-контекста под asyncpg падает с sqlalchemy.exc.MissingGreenlet
(IO внутри ленивой подгрузки без greenlet_spawn). В тестах этого проекта
такой путь ни разу не прогонялся с реально заполненным customer_id, поэтому
баг всплыл только на реальных данных пользователя, а не здесь.

Исправление: customer_name передаётся index_tender() явным параметром,
app/sync.py достаёт его отдельным session.get(Organization, ...) в той же
сессии, пока она ещё открыта — без обращения к ленивой relationship.

В песочнице нет запущенного OpenSearch — это ожидаемо и допустимо (честный
IndexUnavailableError вместо фейкового "успеха"); важно, что до него больше
не долетает MissingGreenlet/AttributeError.
"""

from __future__ import annotations

import pytest

from app.models import Organization, Tender, TenderDocument, TenderLaw
from app.services.search_index import (
    IndexUnavailableError,
    build_documents_text,
    index_tender,
    is_available,
    reindex_tender_documents_text,
)


@pytest.mark.asyncio
async def test_index_tender_does_not_lazy_load_customer(db_session):
    organization = Organization(inn="6450000000", name="ООО Ромашка")
    db_session.add(organization)
    await db_session.flush()

    tender = Tender(
        registry_number="TEST-SEARCHIDX-0000000001",
        title="Поставка оборудования",
        subject="Поставка оборудования",
        law=TenderLaw.FZ_44,
        customer_id=organization.id,
    )
    db_session.add(tender)
    await db_session.flush()

    # Раньше здесь (до фикса) падало с sqlalchemy.exc.MissingGreenlet при
    # попытке index_tender() прочитать tender.customer.name напрямую.
    # Теперь имя передаётся явным параметром, поэтому единственный честный
    # исход в песочнице без OpenSearch — IndexUnavailableError, не крэш.
    try:
        await index_tender(tender, customer_name=organization.name)
    except IndexUnavailableError:
        pass


@pytest.mark.asyncio
async def test_is_available_returns_bool_without_raising_when_opensearch_is_down():
    """
    Регрессия на реальный живой случай (2026-11-27): app/sync.py раньше
    вызывал index_tender() отдельно на КАЖДОЙ записи синка, и при неработающем
    OpenSearch каждая попытка честно падала в IndexUnavailableError — но
    создание нового клиента на каждую из сотен записей ощутимо (на часы)
    замедляло многодневный бэкфилл. is_available() — разовая дешёвая проверка
    в начале прогона; в песочнице OpenSearch не поднят, поэтому единственный
    честный результат — False, не исключение.
    """
    result = await is_available()
    assert result is False


@pytest.mark.asyncio
async def test_build_documents_text_concatenates_only_processed_documents(db_session):
    """
    Полнотекстовый поиск по вложениям (отдельно отмеченная пользователем
    критически важная функциональность): documents_text должен склеивать
    ТОЛЬКО извлечённый текст уже обработанных документов (is_indexed=True,
    extracted_text не пуст) — ещё не обработанный документ (is_indexed=False)
    не должен попадать в индекс как "пустой" или давать AttributeError на
    extracted_text=None.
    """
    tender = Tender(
        registry_number="TEST-SEARCHIDX-0000000002",
        title="Поставка мебели",
        subject="Поставка мебели",
        law=TenderLaw.FZ_44,
    )
    db_session.add(tender)
    await db_session.flush()

    processed_1 = TenderDocument(
        tender_id=tender.id, file_name="a.docx", file_url="https://x.invalid/a.docx",
        is_indexed=True, extracted_text="Техническое задание на поставку офисных кресел",
    )
    processed_2 = TenderDocument(
        tender_id=tender.id, file_name="b.xlsx", file_url="https://x.invalid/b.xlsx",
        is_indexed=True, extracted_text="НМЦК расчёт: 500000 рублей",
    )
    pending = TenderDocument(
        tender_id=tender.id, file_name="c.pdf", file_url="https://x.invalid/c.pdf",
        is_indexed=False, extracted_text=None,
    )
    db_session.add_all([processed_1, processed_2, pending])
    await db_session.flush()

    text = await build_documents_text(db_session, tender.id)

    assert text is not None
    assert "офисных кресел" in text
    assert "500000" in text


@pytest.mark.asyncio
async def test_build_documents_text_returns_none_when_nothing_processed_yet(db_session):
    tender = Tender(
        registry_number="TEST-SEARCHIDX-0000000003",
        title="Поставка канцтоваров",
        subject="Поставка канцтоваров",
        law=TenderLaw.FZ_44,
    )
    db_session.add(tender)
    await db_session.flush()

    document = TenderDocument(
        tender_id=tender.id, file_name="d.pdf", file_url="https://x.invalid/d.pdf",
        is_indexed=False, extracted_text=None,
    )
    db_session.add(document)
    await db_session.flush()

    text = await build_documents_text(db_session, tender.id)

    # None, а не "" — честно "текста пока нет", а не "текст пустой"
    assert text is None


@pytest.mark.asyncio
async def test_reindex_tender_documents_text_honestly_fails_without_opensearch():
    try:
        await reindex_tender_documents_text("00000000-0000-0000-0000-000000000000", "какой-то текст")
    except IndexUnavailableError:
        pass
    else:
        pytest.fail("В песочнице без OpenSearch ожидается честный IndexUnavailableError")



def test_search_synonym_expansion_is_controlled_and_deduplicated():
    from app.services.search_index import expand_search_term

    assert expand_search_term("Насосное оборудование") == [
        "Насосное оборудование", "насосы", "насосная станция"
    ]
    assert expand_search_term("неизвестный термин") == ["неизвестный термин"]



def test_index_mapping_includes_all_tender_text_fields():
    from app.services.search_index import INDEX_MAPPING

    properties = INDEX_MAPPING["mappings"]["properties"]
    for field in (
        "title", "subject", "description", "customer_name", "documents_text",
        "participant_requirements", "advantages", "delivery_address", "payment_terms",
    ):
        assert properties[field]["type"] == "text"



@pytest.mark.asyncio
async def test_search_tender_ids_all_uses_scroll_past_first_batch(monkeypatch):
    from app.services import search_index

    class FakeClient:
        def __init__(self):
            self.scroll_calls = 0
            self.cleared = False
            self.closed = False

        async def search(self, **kwargs):
            assert kwargs["scroll"] == "2m"
            return {
                "_scroll_id": "scroll-1",
                "hits": {"total": {"value": 3}, "hits": [{"_id": "a"}, {"_id": "b"}]},
            }

        async def scroll(self, **kwargs):
            self.scroll_calls += 1
            return {
                "_scroll_id": "scroll-1",
                "hits": {"hits": [{"_id": "c"}] if self.scroll_calls == 1 else []},
            }

        async def clear_scroll(self, **kwargs):
            self.cleared = True

        async def close(self):
            self.closed = True

    client = FakeClient()
    monkeypatch.setattr(search_index, "_client", lambda: client)

    ids, total, truncated = await search_index.search_tender_ids_all(
        q="насосная станция", batch_size=2, max_results=10
    )

    assert ids == ["a", "b", "c"]
    assert total == 3
    assert truncated is False
    assert client.scroll_calls == 2
    assert client.cleared is True
    assert client.closed is True
