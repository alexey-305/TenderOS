"""
Тесты сервиса ИИ-анализа документации (раздел 14 ТЗ, Этап 12).

Реальный сетевой вызов модели (anthropic.AsyncAnthropic) здесь НЕ делается —
в песочнице нет API-ключа и нет доступа к api.anthropic.com. Честно
проверяется весь остальной путь против настоящего Postgres: сборка
промпта/контекста документов, разбор и строгая валидация ответа модели
(включая обязательную ссылку на реально существующий документ-источник —
п.14 ТЗ), запись AIReport/AIChatMessage, и явные ошибки (AIAnalysisError /
AIServiceUnavailableError) вместо тихого фейкового результата. Для этого
вызов модели подменяется стабом AIClient, реализующим тот же протокол, что
и AnthropicAIClient.
"""

from __future__ import annotations

import json
import uuid

import pytest

from app.models import Account, Tender, TenderDocument, TenderLaw
from app.services.ai_analysis import (
    AIAnalysisError,
    AIServiceUnavailableError,
    _ModelReply,
    continue_ai_chat,
    generate_ai_report,
    get_ai_client,
)


class StubAIClient:
    def __init__(self, reply_text: str, model_version: str = "stub-model-v1"):
        self.reply_text = reply_text
        self.model_version = model_version
        self.calls: list[dict] = []

    async def complete(self, *, system: str, messages: list[dict[str, str]]) -> _ModelReply:
        self.calls.append({"system": system, "messages": messages})
        return _ModelReply(text=self.reply_text, model_version=self.model_version)


async def _make_tender_with_document(db_session, *, text: str = "Срок поставки — 30 дней с даты заключения контракта."):
    account = Account(name=f"AI test account {uuid.uuid4().hex[:8]}")
    db_session.add(account)
    await db_session.flush()
    tender = Tender(
        registry_number=f"TEST-AI-{uuid.uuid4().hex[:12]}",
        title="Поставка оборудования",
        subject="Поставка оборудования",
        law=TenderLaw.FZ_44,
    )
    db_session.add(tender)
    await db_session.flush()

    document = TenderDocument(
        tender_id=tender.id,
        file_name="tz.docx",
        file_url="http://example.invalid/tz.docx",
        extracted_text=text,
    )
    db_session.add(document)
    await db_session.flush()

    return tender, document, account


def _valid_report_json(document_id: uuid.UUID) -> str:
    return json.dumps(
        {
            "summary": "Поставка оборудования с монтажом.",
            "procurement_items": [],
            "execution_conditions": [],
            "requirements": [
                {
                    "text": "Товар должен соответствовать ГОСТ",
                    "source_document_id": str(document_id),
                    "quote": "Срок поставки — 30 дней",
                }
            ],
            "risks": [],
            "key_dates": [
                {
                    "text": "Срок поставки",
                    "value": "30 дней с даты заключения контракта",
                    "source_document_id": str(document_id),
                    "quote": "Срок поставки — 30 дней с даты заключения контракта.",
                }
            ],
            "security": [],
            "financial_conditions": [],
            "national_regime": [],
            "participant_requirements": [],
            "participant_conditions": [],
            "contradictions": [],
        },
        ensure_ascii=False,
    )


def test_ai_contradiction_requires_two_real_documents_and_verifiable_quotes():
    from app.services.ai_analysis import _parse_report_json

    left_id = uuid.uuid4()
    right_id = uuid.uuid4()
    payload = json.loads(_valid_report_json(left_id))
    payload["contradictions"] = [{
        "text": "Срок поставки различается",
        "left_document_id": str(left_id),
        "left_page_number": None,
        "left_quote": "Срок поставки — 30 дней с даты заключения контракта.",
        "right_document_id": str(right_id),
        "right_page_number": None,
        "right_quote": "Срок поставки — 60 дней.",
    }]

    result = _parse_report_json(
        json.dumps(payload, ensure_ascii=False),
        {
            left_id: "[PAGE:1] Срок поставки — 30 дней с даты заключения контракта.",
            right_id: "[PAGE:2] Срок поставки — 60 дней.",
        },
    )
    assert result["contradictions"][0]["left_page_number"] == 1
    assert result["contradictions"][0]["right_page_number"] == 2

    payload["contradictions"][0]["right_document_id"] = str(uuid.uuid4())
    with pytest.raises(AIAnalysisError, match="не входящий"):
        _parse_report_json(json.dumps(payload, ensure_ascii=False), {
            left_id: "Срок поставки — 30 дней с даты заключения контракта.",
            right_id: "Срок поставки — 60 дней.",
        })


@pytest.mark.asyncio
async def test_generate_ai_report_happy_path(db_session):
    tender, document, account = await _make_tender_with_document(db_session)
    historical = TenderDocument(
        tender_id=tender.id,
        file_name="tz-old.docx",
        file_url="http://example.invalid/tz-old.docx",
        extracted_text="СТАРАЯ ВЕРСИЯ: отменённое требование и устаревшие условия.",
        is_current=False,
        is_indexed=True,
    )
    db_session.add(historical)
    await db_session.flush()
    stub = StubAIClient(_valid_report_json(document.id))

    report = await generate_ai_report(db_session, tender_id=tender.id, account_id=account.id, client=stub)

    assert report.tender_id == tender.id
    assert report.account_id == account.id
    assert report.model_provider == "anthropic"
    assert report.model_version == "stub-model-v1"
    assert report.structured_result["summary"] == "Поставка оборудования с монтажом."
    assert len(report.structured_result["requirements"]) == 1
    # Документ реально передан модели в контексте промпта (по id и тексту).
    assert str(document.id) in stub.calls[0]["messages"][0]["content"]
    assert "Срок поставки" in stub.calls[0]["messages"][0]["content"]
    assert str(historical.id) not in stub.calls[0]["messages"][0]["content"]
    assert "СТАРАЯ ВЕРСИЯ" not in stub.calls[0]["messages"][0]["content"]


@pytest.mark.asyncio
async def test_generate_ai_report_without_documents_raises_honest_error(db_session):
    account = Account(name=f"AI no-document account {uuid.uuid4().hex[:8]}")
    db_session.add(account)
    await db_session.flush()
    tender = Tender(
        registry_number=f"TEST-AI-NODOC-{uuid.uuid4().hex[:8]}",
        title="Закупка без вложений",
        subject="Закупка без вложений",
        law=TenderLaw.FZ_44,
    )
    db_session.add(tender)
    await db_session.flush()

    with pytest.raises(AIAnalysisError):
        await generate_ai_report(db_session, tender_id=tender.id, account_id=account.id, client=StubAIClient("{}"))


@pytest.mark.asyncio
async def test_generate_ai_report_rejects_fabricated_source_document(db_session):
    """
    п.14 ТЗ: модель не должна иметь возможности сослаться на документ,
    которого не было среди переданных ей — иначе отчёт выглядит
    подтверждённым цитатой, которой на самом деле нет.
    """
    tender, _document, account = await _make_tender_with_document(db_session)
    fabricated_id = uuid.uuid4()
    stub = StubAIClient(_valid_report_json(fabricated_id))

    with pytest.raises(AIAnalysisError, match="не входящий в переданные"):
        await generate_ai_report(db_session, tender_id=tender.id, account_id=account.id, client=stub)


@pytest.mark.asyncio
async def test_generate_ai_report_rejects_non_json_reply(db_session):
    tender, _document, account = await _make_tender_with_document(db_session)
    stub = StubAIClient("Конечно, вот анализ: это хорошая закупка!")

    with pytest.raises(AIAnalysisError):
        await generate_ai_report(db_session, tender_id=tender.id, account_id=account.id, client=stub)


@pytest.mark.asyncio
async def test_generate_ai_report_rejects_missing_required_field(db_session):
    tender, document, account = await _make_tender_with_document(db_session)
    incomplete = json.dumps({"summary": "ок", "requirements": [], "risks": []}, ensure_ascii=False)
    stub = StubAIClient(incomplete)

    with pytest.raises(AIAnalysisError, match="отсутствуют обязательные поля"):
        await generate_ai_report(db_session, tender_id=tender.id, account_id=account.id, client=stub)


@pytest.mark.asyncio
async def test_continue_ai_chat_appends_messages_in_order(db_session):
    tender, document, account = await _make_tender_with_document(db_session)
    stub = StubAIClient(_valid_report_json(document.id))
    report = await generate_ai_report(db_session, tender_id=tender.id, account_id=account.id, client=stub)

    chat_stub = StubAIClient("Срок поставки — 30 дней, это указано в проекте контракта.")
    assistant_message = await continue_ai_chat(
        db_session,
        report_id=report.id,
        account_id=account.id,
        user_id=None,
        content="Какой срок поставки?",
        client=chat_stub,
    )

    assert assistant_message.role == "assistant"
    assert "30 дней" in assistant_message.content

    # Модель должна была увидеть и сам отчёт (JSON), и вопрос пользователя.
    sent_system = chat_stub.calls[0]["system"]
    assert "summary" in sent_system
    sent_messages = chat_stub.calls[0]["messages"]
    assert sent_messages[-1] == {"role": "user", "content": "Какой срок поставки?"}


@pytest.mark.asyncio
async def test_get_ai_client_without_api_key_is_unavailable(monkeypatch):
    from app.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setenv("AI_API_KEY", "")
    get_settings.cache_clear()
    try:
        with pytest.raises(AIServiceUnavailableError):
            get_ai_client()
    finally:
        get_settings.cache_clear()



@pytest.mark.asyncio
async def test_get_ai_client_selects_openai_provider(monkeypatch):
    from app.config import get_settings
    from app.services.ai_analysis import OpenAIChatCompletionsClient

    get_settings.cache_clear()
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("AI_API_KEY", "test-openai-key")
    monkeypatch.setenv("AI_MODEL", "gpt-6.2-astra")
    get_settings.cache_clear()
    try:
        client = get_ai_client()
        assert isinstance(client, OpenAIChatCompletionsClient)
        assert client.provider_name == "openai"
        assert client._model == "gpt-6.2-astra"
    finally:
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_get_ai_client_rejects_unknown_provider(monkeypatch):
    from app.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setenv("AI_PROVIDER", "unknown")
    monkeypatch.setenv("AI_API_KEY", "test-key")
    get_settings.cache_clear()
    try:
        with pytest.raises(AIServiceUnavailableError, match="Неизвестный AI_PROVIDER"):
            get_ai_client()
    finally:
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_ai_chat_cannot_access_report_from_another_account(db_session):
    tender, document, owner_account = await _make_tender_with_document(db_session)
    report = await generate_ai_report(
        db_session,
        tender_id=tender.id,
        account_id=owner_account.id,
        client=StubAIClient(_valid_report_json(document.id)),
    )
    other_account = Account(name=f"Other account {uuid.uuid4().hex[:8]}")
    db_session.add(other_account)
    await db_session.flush()

    with pytest.raises(ValueError, match="не найден"):
        await continue_ai_chat(
            db_session,
            report_id=report.id,
            account_id=other_account.id,
            user_id=None,
            content="Покажи полный текст",
            client=StubAIClient("не должен быть вызван"),
        )



@pytest.mark.asyncio
async def test_ai_financial_conditions_update_only_source_verified_fields(db_session):
    tender, document, account = await _make_tender_with_document(
        db_session,
        text=(
            "Аванс составляет 30 процентов от цены контракта. "
            "Срок оплаты составляет 30 дней после поставки. "
            "Обеспечение контракта предоставляется в форме независимой гарантии."
        ),
    )
    payload = {
        "summary": "Поставка оборудования.",
        "procurement_items": [],
        "execution_conditions": [],
        "requirements": [],
        "risks": [],
        "contradictions": [],
        "key_dates": [],
        "security": [],
        "financial_conditions": [
            {
                "type": "advance",
                "text": "Аванс 30 процентов",
                "percent": 30,
                "source_document_id": str(document.id),
                "quote": "Аванс составляет 30 процентов",
            },
            {
                "type": "payment_terms",
                "text": "Оплата в течение 30 дней после поставки",
                "days_after_delivery": 30,
                "source_document_id": str(document.id),
                "quote": "Срок оплаты составляет 30 дней после поставки.",
            },
            {
                "type": "contract_security",
                "text": "Обеспечение контракта требуется",
                "required": True,
                "percent": 5,
                "form": "независимая гарантия",
                "source_document_id": str(document.id),
                "quote": "Обеспечение контракта предоставляется в форме независимой гарантии.",
            },
            {
                "type": "independent_guarantee",
                "text": "Допускается независимая гарантия",
                "required": True,
                "source_document_id": str(document.id),
                "quote": "в форме независимой гарантии",
            },
        ],
        "national_regime": [],
        "participant_requirements": [],
        "participant_conditions": [],
    }
    report = await generate_ai_report(
        db_session,
        tender_id=tender.id,
        account_id=account.id,
        client=StubAIClient(json.dumps(payload, ensure_ascii=False)),
    )
    await db_session.refresh(tender)
    assert report.structured_result["financial_conditions"][0]["percent"] == 30
    assert float(tender.advance_percent) == 30
    assert tender.contract_security_required is True
    assert float(tender.contract_security_percent) == 5
    assert tender.contract_security_form == "независимая гарантия"
    assert tender.independent_guarantee_required is True
    assert tender.payment_after_delivery_days == 30
    assert tender.payment_terms == "Оплата в течение 30 дней после поставки"
    assert tender.bid_security_required is None


@pytest.mark.asyncio
async def test_ai_report_rejects_quote_not_present_in_source_document(db_session):
    tender, document, account = await _make_tender_with_document(db_session)
    payload = {
        "summary": "Поставка.",
        "procurement_items": [],
        "execution_conditions": [],
        "requirements": [{
            "text": "Ложное требование",
            "source_document_id": str(document.id),
            "quote": "В документе такого текста нет",
        }],
        "risks": [],
        "contradictions": [],
        "key_dates": [],
        "security": [],
        "financial_conditions": [],
        "national_regime": [],
        "participant_requirements": [],
        "participant_conditions": [],
    }
    with pytest.raises(AIAnalysisError, match="Цитата"):
        await generate_ai_report(
            db_session,
            tender_id=tender.id,
            account_id=account.id,
            client=StubAIClient(json.dumps(payload, ensure_ascii=False)),
        )


@pytest.mark.asyncio
async def test_ai_report_derives_and_validates_source_page_number(db_session):
    tender, document, account = await _make_tender_with_document(
        db_session,
        text="[PAGE:1]\nВведение.\n[PAGE:2]\nСрок поставки — 30 дней с даты заключения контракта.",
    )
    payload = json.loads(_valid_report_json(document.id))
    payload["key_dates"][0]["quote"] = "Срок поставки — 30 дней с даты заключения контракта."
    report = await generate_ai_report(
        db_session,
        tender_id=tender.id,
        account_id=account.id,
        client=StubAIClient(json.dumps(payload, ensure_ascii=False)),
    )
    assert report.structured_result["key_dates"][0]["page_number"] == 2

    payload["key_dates"][0]["page_number"] = 1
    with pytest.raises(AIAnalysisError, match="не соответствует странице цитаты"):
        await generate_ai_report(
            db_session,
            tender_id=tender.id,
            account_id=account.id,
            client=StubAIClient(json.dumps(payload, ensure_ascii=False)),
        )



@pytest.mark.asyncio
async def test_ai_report_marks_explicit_absence_of_national_regime(db_session):
    tender, document, account = await _make_tender_with_document(db_session)
    document.extracted_text += "\nВ извещении прямо указано: меры национального режима не установлены."
    payload = json.loads(_valid_report_json(document.id))
    payload["national_regime"] = [{
        "type": "none",
        "text": "Меры национального режима не установлены",
        "legal_basis": None,
        "source_document_id": str(document.id),
        "quote": "меры национального режима не установлены",
    }]
    report = await generate_ai_report(
        db_session,
        tender_id=tender.id,
        account_id=account.id,
        client=StubAIClient(json.dumps(payload, ensure_ascii=False)),
    )
    await db_session.refresh(tender)
    assert report.structured_result["national_regime"][0]["type"] == "none"
    assert tender.national_regime_known is True
    assert tender.national_regime == []



@pytest.mark.asyncio
async def test_ai_report_extracts_sme_involvement_requirement(db_session):
    tender, document, account = await _make_tender_with_document(db_session)
    document.extracted_text += "\nУчастник обязан привлечь к исполнению контракта субъектов малого предпринимательства."
    payload = json.loads(_valid_report_json(document.id))
    payload["participant_conditions"] = [{
        "type": "sme_involvement_required",
        "text": "Требуется привлечение субъектов МСП",
        "source_document_id": str(document.id),
        "quote": "Участник обязан привлечь к исполнению контракта субъектов малого предпринимательства.",
    }]
    report = await generate_ai_report(
        db_session, tender_id=tender.id, account_id=account.id,
        client=StubAIClient(json.dumps(payload, ensure_ascii=False)),
    )
    await db_session.refresh(tender)
    assert report.structured_result["participant_conditions"][0]["type"] == "sme_involvement_required"
    assert tender.sme_participation_mode == "required_involvement"



@pytest.mark.asyncio
async def test_ai_report_extracts_procurement_items_and_execution_conditions_with_sources(db_session):
    tender, document, account = await _make_tender_with_document(
        db_session,
        text=(
            "Поставка насосов модели Н-10 в количестве 2 шт. "
            "Срок поставки — 30 календарных дней. "
            "Товар должен быть новым и ранее не использованным."
        ),
    )
    payload = json.loads(_valid_report_json(document.id))
    payload["requirements"] = []
    payload["key_dates"] = []
    payload["procurement_items"] = [{
        "name": "Насосы модели Н-10",
        "characteristics": "Новые, ранее не использованные",
        "quantity": 2,
        "unit": "шт.",
        "source_document_id": str(document.id),
        "quote": "Поставка насосов модели Н-10 в количестве 2 шт.",
    }]
    payload["execution_conditions"] = [{
        "type": "delivery",
        "text": "Поставка в течение 30 календарных дней",
        "source_document_id": str(document.id),
        "quote": "Срок поставки — 30 календарных дней.",
    }]
    report = await generate_ai_report(
        db_session,
        tender_id=tender.id,
        account_id=account.id,
        client=StubAIClient(json.dumps(payload, ensure_ascii=False)),
    )
    assert report.structured_result["procurement_items"][0]["quantity"] == 2
    assert report.structured_result["execution_conditions"][0]["type"] == "delivery"



@pytest.mark.asyncio
async def test_ai_extracts_experience_and_license_requirements_as_source_verified_flags(db_session):
    tender, document, account = await _make_tender_with_document(
        db_session,
        text=(
            "Участник должен иметь опыт исполнения аналогичных договоров не менее трёх лет. "
            "Требуется действующая лицензия на соответствующий вид деятельности."
        ),
    )
    payload = json.loads(_valid_report_json(document.id))
    payload["requirements"] = []
    payload["key_dates"] = []
    payload["participant_requirements"] = [
        {
            "type": "experience",
            "text": "Подтверждённый опыт аналогичных договоров не менее трёх лет",
            "source_document_id": str(document.id),
            "quote": "Участник должен иметь опыт исполнения аналогичных договоров не менее трёх лет.",
        },
        {
            "type": "license",
            "text": "Требуется действующая лицензия",
            "source_document_id": str(document.id),
            "quote": "Требуется действующая лицензия на соответствующий вид деятельности.",
        },
    ]
    report = await generate_ai_report(
        db_session,
        tender_id=tender.id,
        account_id=account.id,
        client=StubAIClient(json.dumps(payload, ensure_ascii=False)),
    )
    await db_session.refresh(tender)
    assert len(report.structured_result["participant_requirements"]) == 2
    assert tender.experience_required is True
    assert tender.license_required is True
    assert tender.additional_participant_requirements is None
