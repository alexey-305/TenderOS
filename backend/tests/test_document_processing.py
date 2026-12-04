"""
Реальный тест полного пайплайна обработки вложения (скачать -> распознать
текст -> сохранить) против настоящего Postgres и настоящей сети — без
моков. zakupki.gov.ru из песочницы недоступен (см. остальной проект), но
transport-слой (EisClient.download — curl + заголовок individualPerson_token)
не завязан на конкретный домен, поэтому поднимаем настоящий локальный
HTTP-сервер и скачиваем с него по-настоящему: curl реально делает TCP-запрос
на 127.0.0.1, а не возвращает заранее заготовленный ответ.
"""

from __future__ import annotations

import http.server
import io
import threading

import openpyxl
import pytest
from sqlalchemy import select
from httpx import ASGITransport, AsyncClient

from app.config import get_settings
from app.database import get_db
from app.main import app
from app.models import ChangeKind, Tender, TenderChange, TenderDocument, TenderLaw
from app.services.document_processing import process_document, process_pending_documents


@pytest.fixture
def local_file_server(tmp_path):
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.append(["Позиция", "Цена"])
    sheet.append(["Ноутбук", 89990])
    file_path = tmp_path / "nmck.xlsx"
    workbook.save(file_path)

    handler = http.server.SimpleHTTPRequestHandler

    class _Handler(handler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(tmp_path), **kwargs)

        def log_message(self, format, *args):  # noqa: A002 - сигнатура стандартной библиотеки
            pass  # тихо — не засорять вывод pytest

    server = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        yield f"http://127.0.0.1:{port}/nmck.xlsx"
    finally:
        server.shutdown()
        thread.join(timeout=5)


@pytest.fixture(autouse=True)
def _ensure_curl_transport(monkeypatch):
    # process_document идёт через EisClient.download, которому нужны
    # EIS_TOKEN и EIS_CURL_BINARY (см. _require_transport) — токен для
    # настоящего zakupki.gov.ru здесь не нужен (локальный сервер его не
    # проверяет), но сам EisClient требует, чтобы он был непустым.
    get_settings.cache_clear()
    monkeypatch.setenv("EIS_TOKEN", "test-token-for-local-http-fixture")
    monkeypatch.setenv("EIS_CURL_BINARY", "curl")
    yield
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_process_document_downloads_and_extracts_text(db_session, local_file_server):
    tender = Tender(
        registry_number="TEST-DOC-0000000001",
        title="Поставка ноутбуков",
        subject="Поставка ноутбуков",
        law=TenderLaw.FZ_44,
    )
    db_session.add(tender)
    await db_session.flush()

    document = TenderDocument(
        tender_id=tender.id,
        file_name="nmck.xlsx",
        file_url=local_file_server,
        document_type="Обоснование начальной (максимальной) цены контракта",
    )
    db_session.add(document)
    await db_session.flush()

    ok = await process_document(db_session, document)

    assert ok is True
    assert document.is_indexed is True
    assert document.extracted_text is not None
    assert "Ноутбук" in document.extracted_text
    assert "89990" in document.extracted_text
    assert document.needs_reprocessing is False
    changes = (
        await db_session.execute(
            select(TenderChange).where(
                TenderChange.tender_id == tender.id,
                TenderChange.field_name == "document_indexed",
            )
        )
    ).scalars().all()
    assert len(changes) == 1
    assert changes[0].kind == ChangeKind.FIELD_UPDATED


@pytest.mark.asyncio
async def test_process_pending_documents_processes_only_unindexed(db_session, local_file_server, monkeypatch):
    tender = Tender(
        registry_number="TEST-DOC-0000000002",
        title="Поставка ноутбуков 2",
        subject="Поставка ноутбуков 2",
        law=TenderLaw.FZ_44,
    )
    db_session.add(tender)
    await db_session.flush()

    pending_doc = TenderDocument(
        tender_id=tender.id, file_name="nmck.xlsx", file_url=local_file_server, is_indexed=False
    )
    already_done_doc = TenderDocument(
        tender_id=tender.id,
        file_name="old.xlsx",
        file_url="http://example.invalid/old.xlsx",
        is_indexed=True,
        extracted_text="уже обработан раньше",
    )
    superseded_doc = TenderDocument(
        tender_id=tender.id,
        file_name="superseded.xlsx",
        file_url="http://example.invalid/superseded.xlsx",
        is_indexed=False,
        is_current=False,
        version_number=1,
    )
    db_session.add_all([pending_doc, already_done_doc, superseded_doc])
    await db_session.flush()

    from app.services import document_processing as processing

    original_fetch = processing.fetch_document_bytes
    fetched_urls = []

    async def guarded_fetch(url):
        fetched_urls.append(url)
        if "superseded" in url:
            raise AssertionError("Старая версия документа не должна повторно скачиваться")
        return await original_fetch(url)

    monkeypatch.setattr(processing, "fetch_document_bytes", guarded_fetch)

    # process_pending_documents теперь ещё и пытается переиндексировать
    # documents_text в OpenSearch для каждой затронутой закупки (полнотекстовый
    # поиск по вложениям) — в песочнице OpenSearch не поднят, и это должно
    # honestly заканчиваться предупреждением в лог, а не падением всей задачи
    # (иначе один недоступный OpenSearch ломал бы сохранение уже извлечённого
    # текста в Postgres, которое к этому моменту уже закоммичено).
    processed = await process_pending_documents(db_session)

    assert processed == 1
    assert pending_doc.is_indexed is True
    assert "Ноутбук" in pending_doc.extracted_text
    changes = (
        await db_session.execute(
            select(TenderChange).where(
                TenderChange.tender_id == tender.id,
                TenderChange.field_name == "document_indexed",
            )
        )
    ).scalars().all()
    assert len(changes) == 1
    # уже обработанный документ process_pending_documents не должен был трогать повторно
    assert already_done_doc.extracted_text == "уже обработан раньше"
    # Предыдущие версии сохраняются, но не гоняются повторно через OCR и не
    # участвуют в актуальном поисковом индексе.
    assert superseded_doc.is_indexed is False
    assert fetched_urls == [local_file_server]


@pytest.mark.asyncio
async def test_documents_endpoint_returns_truncated_preview(db_session):
    tender = Tender(
        registry_number="TEST-DOC-0000000003",
        title="Поставка ноутбуков 3",
        subject="Поставка ноутбуков 3",
        law=TenderLaw.FZ_44,
    )
    db_session.add(tender)
    await db_session.flush()

    long_text = "А" * 600
    document = TenderDocument(
        tender_id=tender.id,
        file_name="tz.docx",
        file_url="https://example.invalid/tz.docx",
        document_type="Описание объекта закупки",
        is_indexed=True,
        extracted_text=long_text,
        conditions_evidence={"advance_percent": "Аванс составляет 30 процентов."},
        processing_error="Повторное извлечение не удалось",
        needs_reprocessing=True,
    )
    db_session.add(document)
    await db_session.flush()

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get(f"/api/tenders/{tender.id}/documents")
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 200
    body = resp.json()
    assert len(body) == 1
    assert body[0]["file_name"] == "tz.docx"
    assert body[0]["is_indexed"] is True
    assert body[0]["version_number"] == 1
    assert body[0]["is_current"] is True
    assert body[0]["processing_error"] == "Повторное извлечение не удалось"
    assert body[0]["conditions_evidence"]["advance_percent"] == "Аванс составляет 30 процентов."
    assert body[0]["needs_reprocessing"] is True
    assert len(body[0]["extracted_text_preview"]) == 501  # 500 символов + "…"
    assert body[0]["extracted_text_preview"].endswith("…")



@pytest.mark.asyncio
async def test_mark_documents_for_reprocessing_preserves_existing_text(db_session):
    from app.services.document_processing import mark_documents_for_reprocessing

    tender = Tender(
        registry_number="TEST-DOC-REPROCESS-01",
        title="Поставка насосов",
        subject="Поставка насосов",
        law=TenderLaw.FZ_44,
    )
    db_session.add(tender)
    await db_session.flush()
    current = TenderDocument(
        tender_id=tender.id,
        file_name="tz.pdf",
        file_url="https://example.invalid/tz.pdf",
        is_current=True,
        is_indexed=True,
        extracted_text="Старый извлечённый текст",
    )
    old_version = TenderDocument(
        tender_id=tender.id,
        file_name="tz.pdf",
        file_url="https://example.invalid/tz-old.pdf",
        is_current=False,
        is_indexed=True,
        extracted_text="Историческая редакция",
    )
    db_session.add_all([current, old_version])
    await db_session.flush()

    queued = await mark_documents_for_reprocessing(db_session, tender_id=tender.id)

    assert queued == 1
    assert current.needs_reprocessing is True
    assert current.is_indexed is True
    assert current.extracted_text == "Старый извлечённый текст"
    assert old_version.needs_reprocessing is False


@pytest.mark.asyncio
async def test_unsupported_document_is_not_marked_indexed_or_retried_forever(db_session, monkeypatch):
    tender = Tender(
        registry_number="TEST-DOC-UNSUPPORTED-0001",
        title="Закупка с архивом",
        subject="Закупка с архивом",
        law=TenderLaw.FZ_223,
    )
    db_session.add(tender)
    await db_session.flush()
    document = TenderDocument(
        tender_id=tender.id,
        file_name="technical_documents.zip",
        file_url="https://example.invalid/technical_documents.zip",
    )
    db_session.add(document)
    await db_session.flush()

    from app.services import document_processing as processing

    async def fake_fetch(_url):
        return b"PK\\x03\\x04archive-bytes"

    monkeypatch.setattr(processing, "fetch_document_bytes", fake_fetch)
    assert await processing.process_document(db_session, document) is False
    assert document.is_indexed is False
    assert document.extracted_text is None
    assert document.processing_error == "Неподдерживаемый формат файла: .zip"

    await db_session.commit()
    processed = await processing.process_pending_documents(db_session)
    assert processed == 0

    # Явный повторный прогон очищает терминальную ошибку и возвращает файл в очередь.
    assert await processing.mark_documents_for_reprocessing(db_session, tender_id=tender.id) == 1
    await db_session.refresh(document)
    assert document.processing_error is None
    assert document.needs_reprocessing is True
