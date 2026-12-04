from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.models import Tender, TenderDocument, TenderLaw
from app.services.dedup import _sync_documents
from app.services.search_index import build_documents_text


@pytest.mark.asyncio
async def test_new_attachment_with_same_name_is_saved_as_new_document_version(db_session):
    tender = Tender(
        registry_number=f"TEST-DOC-VERSION-{uuid.uuid4().hex[:8]}",
        title="Поставка оборудования",
        subject="Поставка оборудования",
        law=TenderLaw.FZ_44,
    )
    db_session.add(tender)
    await db_session.flush()

    await _sync_documents(
        db_session,
        tender_id=tender.id,
        documents=[{"url": "https://example.test/technical-spec-v1.pdf", "file_name": "Техническое задание.pdf"}],
    )
    await db_session.flush()
    first = (
        await db_session.execute(
            select(TenderDocument).where(TenderDocument.tender_id == tender.id)
        )
    ).scalar_one()

    await _sync_documents(
        db_session,
        tender_id=tender.id,
        documents=[{"url": "https://example.test/technical-spec-v2.pdf", "file_name": "Техническое задание.pdf"}],
    )
    await db_session.flush()
    versions = (
        await db_session.execute(
            select(TenderDocument)
            .where(TenderDocument.tender_id == tender.id)
            .order_by(TenderDocument.version_number)
        )
    ).scalars().all()

    assert len(versions) == 2
    assert versions[0].id == first.id
    assert versions[0].version_number == 1
    assert versions[0].is_current is False
    assert versions[1].version_number == 2
    assert versions[1].previous_version_id == first.id
    assert versions[1].is_current is True


@pytest.mark.asyncio
async def test_search_document_text_uses_only_current_version(db_session):
    tender = Tender(
        registry_number=f"TEST-DOC-CURRENT-{uuid.uuid4().hex[:8]}",
        title="Поставка оборудования",
        subject="Поставка оборудования",
        law=TenderLaw.FZ_44,
    )
    db_session.add(tender)
    await db_session.flush()
    db_session.add_all([
        TenderDocument(
            tender_id=tender.id,
            file_name="ТЗ.pdf",
            file_url="https://example.test/v1.pdf",
            version_number=1,
            is_current=False,
            is_indexed=True,
            extracted_text="Старая редакция: насос модели A",
        ),
        TenderDocument(
            tender_id=tender.id,
            file_name="ТЗ.pdf",
            file_url="https://example.test/v2.pdf",
            version_number=2,
            previous_version_id=None,
            is_current=True,
            is_indexed=True,
            extracted_text="Новая редакция: насос модели B",
        ),
    ])
    await db_session.flush()

    text = await build_documents_text(db_session, tender.id)
    assert "модели B" in text
    assert "модели A" not in text



@pytest.mark.asyncio
async def test_same_document_url_with_changed_source_metadata_creates_new_version(db_session):
    tender = Tender(
        registry_number=f"TEST-DOC-META-{uuid.uuid4().hex[:8]}",
        title="Поставка оборудования",
        subject="Поставка оборудования",
        law=TenderLaw.FZ_44,
    )
    db_session.add(tender)
    await db_session.flush()
    url = "https://example.test/technical-spec.pdf"

    await _sync_documents(
        db_session,
        tender_id=tender.id,
        documents=[{
            "url": url,
            "file_name": "Техническое задание.pdf",
            "file_size": 100,
            "doc_date": "2026-12-01",
        }],
    )
    await db_session.flush()
    await _sync_documents(
        db_session,
        tender_id=tender.id,
        documents=[{
            "url": url,
            "file_name": "Техническое задание.pdf",
            "file_size": 120,
            "doc_date": "2026-12-02",
        }],
    )
    await db_session.flush()

    versions = (
        await db_session.execute(
            select(TenderDocument)
            .where(TenderDocument.tender_id == tender.id)
            .order_by(TenderDocument.version_number)
        )
    ).scalars().all()
    assert len(versions) == 2
    assert versions[0].is_current is False
    assert versions[1].version_number == 2
    assert versions[1].file_url == url
    assert versions[1].source_file_size == 120
    assert versions[1].source_document_date == "2026-12-02"



@pytest.mark.asyncio
async def test_two_revisions_in_one_source_batch_keep_the_version_chain(db_session):
    tender = Tender(
        registry_number=f"TEST-DOC-BATCH-{uuid.uuid4().hex[:8]}",
        title="Поставка оборудования",
        subject="Поставка оборудования",
        law=TenderLaw.FZ_44,
    )
    db_session.add(tender)
    await db_session.flush()

    await _sync_documents(
        db_session,
        tender_id=tender.id,
        documents=[
            {"url": "https://example.test/one.pdf", "file_name": "ТЗ.pdf"},
            {"url": "https://example.test/two.pdf", "file_name": "ТЗ.pdf"},
        ],
    )
    await db_session.flush()
    versions = (
        await db_session.execute(
            select(TenderDocument)
            .where(TenderDocument.tender_id == tender.id)
            .order_by(TenderDocument.version_number)
        )
    ).scalars().all()

    assert len(versions) == 2
    assert versions[0].version_number == 1
    assert versions[1].version_number == 2
    assert versions[1].previous_version_id == versions[0].id
