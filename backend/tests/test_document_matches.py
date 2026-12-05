from __future__ import annotations

import uuid

import pytest

from app.models import Tender, TenderDocument, TenderLaw
from app.services.document_matches import build_document_fragment, build_document_matches, profile_search_terms


@pytest.mark.asyncio
async def test_document_match_returns_file_page_and_context(db_session):
    tender = Tender(
        registry_number=f"TEST-DOC-MATCH-{uuid.uuid4().hex[:8]}",
        title="Поставка оборудования",
        subject="Поставка оборудования",
        law=TenderLaw.FZ_44,
    )
    db_session.add(tender)
    await db_session.flush()
    document = TenderDocument(
        tender_id=tender.id,
        file_name="technical-specification.pdf",
        file_url="https://example.invalid/technical-specification.pdf",
        extracted_text=(
            "[PAGE:1]\nОбщие положения документа.\n\n"
            "[PAGE:2]\nПоставляется насосная станция с комплектом автоматики и монтажом."
        ),
        is_indexed=True,
    )
    db_session.add(document)
    await db_session.flush()

    matches = await build_document_matches(db_session, [tender.id], ["насосное оборудование"])

    rows = matches[str(tender.id)]
    assert len(rows) == 1
    assert rows[0]["document_id"] == document.id
    assert rows[0]["file_name"] == "technical-specification.pdf"
    assert rows[0]["page_number"] == 2
    assert rows[0]["match_type"] == "synonym"
    assert rows[0]["match_offset"] == document.extracted_text.index("насосная")
    assert rows[0]["match_length"] == len("насосная станция")
    assert "насосная станция" in rows[0]["snippet"]
    assert "[PAGE:" not in rows[0]["snippet"]


@pytest.mark.asyncio
async def test_document_match_finds_inflected_word_form(db_session):
    tender = Tender(
        registry_number=f"TEST-DOC-WORDFORM-{uuid.uuid4().hex[:8]}",
        title="Поставка оборудования",
        subject="Поставка оборудования",
        law=TenderLaw.FZ_44,
    )
    db_session.add(tender)
    await db_session.flush()
    db_session.add(TenderDocument(
        tender_id=tender.id,
        file_name="requirements.docx",
        file_url="https://example.invalid/requirements.docx",
        extracted_text="Участник должен иметь опыт поставки насосами аналогичной мощности.",
        is_indexed=True,
    ))
    await db_session.flush()

    matches = await build_document_matches(db_session, [tender.id], ["насос"])
    assert matches[str(tender.id)][0]["match_type"] == "wordform"
    assert "насосами" in matches[str(tender.id)][0]["snippet"]


def test_document_fragment_preserves_exact_match_range_and_page():
    text = "[PAGE:1]Вводная часть.\n[PAGE:2]Нужная формулировка о поставке насосной станции и монтаже."
    offset = text.index("насосной")
    fragment = build_document_fragment(text, offset, len("насосной"))

    assert fragment["page_number"] == 2
    assert "[PAGE:" not in fragment["text"]
    assert fragment["text"][fragment["match_start"]:fragment["match_end"]] == "насосной"


def test_profile_search_terms_supports_legacy_and_multiple_terms():
    assert profile_search_terms({
        "phrase": "насосная станция",
        "include_terms": ["комплект автоматики", "насосная станция"],
    }) == ["насосная станция", "комплект автоматики"]
