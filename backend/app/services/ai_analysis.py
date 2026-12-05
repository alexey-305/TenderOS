"""
ИИ-анализ документации закупки (раздел 14 ТЗ, Этап 12).

Берёт уже извлечённый текст вложений (TenderDocument.extracted_text, заполняется
Этапом 7 — документы + OCR) и отправляет его модели с просьбой вернуть
структурированный отчёт: требования, риски, обеспечение, сроки и т.д. — КАЖДОЕ
поле обязано нести ссылку на документ-источник (п.14 ТЗ, "критически важно":
нельзя представлять как факт то, чего модель сама не вычитала из конкретного
файла). Формат ответа модели жёстко задан промптом и проверяется при разборе:
поле без ссылки на источник или ссылка на несуществующий документ — это
честная ошибка разбора (AIAnalysisError), а не тихо принятый "почти правильный"
отчёт.

Если ключ API не задан или сам вызов модели падает (сеть, лимиты, невалидный
ключ) — поднимается AIServiceUnavailableError, вызывающий код обязан показать
это честно, а не выдать пустой/фейковый отчёт.

Собственно HTTP-клиент к модели инкапсулирован в get_ai_client(), чтобы тесты
могли подменить его стабом и проверить весь путь (промпт -> разбор ответа ->
запись AIReport/AIChatMessage) без реального сетевого вызова и без API-ключа
(честно отражено в тестах и в README: сама отправка реального запроса модели
живьём в песочнице не проверялась — для неё нужен настоящий ключ).
"""

from __future__ import annotations

import json
import re
import uuid

import httpx
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import get_settings
from app.models import AIChatMessage, AIReport, Tender, TenderDocument

REPORT_SYSTEM_PROMPT = """\
Ты — ассистент по анализу документации государственных/коммерческих закупок \
(44-ФЗ/223-ФЗ). Тебе дан текст, извлечённый из документов одной конкретной \
закупки (техническое задание, проект контракта, извещение и т.п.), каждый \
блок помечен тегом вида [DOC id="<uuid>" name="<имя файла>"].

Верни ЧИСТЫЙ JSON (без markdown-обёртки, без пояснений вне JSON) со следующей \
структурой:
{
  "summary": "краткое резюме предмета закупки, 2-4 предложения",
  "requirements": [
    {"text": "конкретное требование к участнику/товару/услуге",
     "source_document_id": "<uuid документа, из которого это требование>",
     "page_number": 2,
     "quote": "короткая дословная цитата-подтверждение из этого документа"}
  ],
  "risks": [
    {"text": "конкретный риск для участника (формулировки, допускающие \
отклонение заявки, нестандартные сроки, завышенные требования к опыту и т.п.)",
     "source_document_id": "<uuid документа>",
     "page_number": 2,
     "quote": "короткая дословная цитата-подтверждение"}
  ],
  "contradictions": [
    {"text": "конкретное противоречие между двумя документами одной закупки",
     "left_document_id": "<uuid первого документа>",
     "left_page_number": 2,
     "left_quote": "дословная цитата из первого документа",
     "right_document_id": "<uuid второго документа>",
     "right_page_number": 3,
     "right_quote": "дословная цитата из второго документа"}
  ],
  "key_dates": [
    {"text": "что за дата/срок", "value": "дата или срок как написано в \
документе", "source_document_id": "<uuid документа>", "page_number": 2, "quote": "цитата"}
  ],
  "execution_conditions": [
    {"type": "delivery | location | quality | warranty | acceptance | other",
     "text": "сроки поставки, место исполнения, качество, гарантия или приёмка",
     "source_document_id": "<uuid документа>",
     "page_number": 2,
     "quote": "дословная цитата"}
  ],
  "security": [
    {"text": "требование по обеспечению заявки/контракта (сумма, форма)",
     "source_document_id": "<uuid документа>", "page_number": 2, "quote": "цитата"}
  ],
  "financial_conditions": [
    {"type": "advance | bid_security | contract_security | warranty_security | independent_guarantee | payment_terms",
     "text": "условие своими словами",
     "percent": 30.0,
     "amount": 10000.0,
     "days_after_delivery": 30,
     "required": true,
     "form": "независимая гарантия или денежные средства",
     "source_document_id": "<uuid документа>",
     "page_number": 2,
     "quote": "дословная цитата"}
  ],
  "national_regime": [
    {"type": "prohibition | restriction | preference | exception | none",
     "text": "установленная мера или явное отсутствие мер",
     "legal_basis": "нормативное основание, если оно прямо указано",
     "source_document_id": "<uuid документа>",
     "page_number": 2,
     "quote": "дословная цитата"}
  ],
  "participant_conditions": [
    {"type": "sme_only | sme_involvement_required | unrestricted",
     "text": "условие участия субъектов МСП",
     "source_document_id": "<uuid документа>",
     "page_number": 2,
     "quote": "дословная цитата"}
  ]
}

КРИТИЧЕСКИ ВАЖНО: каждый элемент procurement_items/requirements/risks/key_dates/execution_conditions/security/financial_conditions/national_regime/participant_conditions обязан \
иметь source_document_id, РЕАЛЬНО присутствующий среди переданных тебе [DOC id=...], \
и quote — дословную (или близкую к дословной) цитату, которую действительно можно \
найти в тексте этого документа. Если в тексте есть маркеры [PAGE:n], укажи page_number \
по странице, на которой находится цитата; если маркеров страниц нет, укажи null. \
Не придумывай требований и рисков, которых нет в тексте. Для contradictions обязательно \
приведи две разные существующие source_document_id и две проверяемые цитаты; \
не называй противоречием простое отсутствие условия в одном из документов. \
Если прямых противоречий между документами нет — верни пустой список. Если по какой-то категории \
в документах ничего нет — верни для неё пустой список, а не выдуманные пункты."""

CHAT_SYSTEM_PROMPT = """\
Ты продолжаешь разговор с пользователем по уже сформированному отчёту об \
анализе документации закупки (JSON отчёта передан ниже). Отвечай по существу, \
опираясь на отчёт и на исходные документы, которые ты уже видел. Если ответа \
на вопрос в документах нет — честно скажи, что это не следует из переданных \
документов, не придумывай."""


class AIAnalysisError(RuntimeError):
    """Модель вернула ответ, который не удалось честно разобрать (не JSON,
    отсутствуют обязательные поля, ссылка на несуществующий документ и т.п.)."""


class AIServiceUnavailableError(RuntimeError):
    """Нет ключа API либо сам вызов модели не удался (сеть/лимиты/авторизация)."""


@dataclass
class _ModelReply:
    text: str
    model_version: str


class AIClient(Protocol):
    async def complete(self, *, system: str, messages: list[dict[str, str]]) -> _ModelReply: ...


class AnthropicAIClient:
    """Реальный клиент — тонкая обёртка над anthropic.AsyncAnthropic."""

    provider_name = "anthropic"

    def __init__(self, api_key: str, model: str) -> None:
        self._api_key = api_key
        self._model = model

    async def complete(self, *, system: str, messages: list[dict[str, str]]) -> _ModelReply:
        try:
            import anthropic
        except ImportError as exc:  # pragma: no cover - зависимость всегда в requirements.txt
            raise AIServiceUnavailableError(
                "Пакет anthropic не установлен (pip install anthropic)"
            ) from exc

        client = anthropic.AsyncAnthropic(api_key=self._api_key)
        try:
            response = await client.messages.create(
                model=self._model,
                max_tokens=4096,
                system=system,
                messages=messages,
            )
        except anthropic.APIError as exc:
            raise AIServiceUnavailableError(f"Ошибка обращения к модели: {exc}") from exc
        finally:
            await client.close()

        text = "".join(block.text for block in response.content if getattr(block, "type", None) == "text")
        return _ModelReply(text=text, model_version=response.model)


class OpenAIChatCompletionsClient:
    """OpenAI Chat Completions client; uses the existing httpx dependency."""

    provider_name = "openai"

    def __init__(self, api_key: str, model: str) -> None:
        self._api_key = api_key
        self._model = model

    async def complete(self, *, system: str, messages: list[dict[str, str]]) -> _ModelReply:
        payload = {
            "model": self._model,
            "messages": [{"role": "system", "content": system}, *messages],
            "max_completion_tokens": 4096,
        }
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=20.0)) as client:
                response = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    json=payload,
                )
                response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            detail = exc.response.text[:700]
            raise AIServiceUnavailableError(
                f"OpenAI API вернул HTTP {exc.response.status_code}: {detail}"
            ) from exc
        except httpx.HTTPError as exc:
            raise AIServiceUnavailableError(f"Ошибка соединения с OpenAI API: {exc}") from exc

        try:
            data = response.json()
            content = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise AIServiceUnavailableError("OpenAI API вернул ответ неожиданного формата") from exc
        if not isinstance(content, str) or not content.strip():
            raise AIServiceUnavailableError("OpenAI API вернул пустой текстовый ответ")
        return _ModelReply(text=content, model_version=str(data.get("model") or self._model))


def get_ai_client() -> AIClient:
    settings = get_settings()
    if not settings.ai_api_key:
        provider_hint = (
            "platform.openai.com/api-keys" if settings.ai_provider.lower() == "openai"
            else "console.anthropic.com"
        )
        raise AIServiceUnavailableError(
            f"AI_API_KEY не задан — получите ключ у провайдера ({provider_hint}) и укажите в .env"
        )
    provider = settings.ai_provider.strip().lower()
    if provider == "anthropic":
        return AnthropicAIClient(
            api_key=settings.ai_api_key,
            model=settings.ai_model or "claude-sonnet-5",
        )
    if provider == "openai":
        return OpenAIChatCompletionsClient(
            api_key=settings.ai_api_key,
            model=settings.ai_model or "gpt-6.2-astra",
        )
    raise AIServiceUnavailableError(
        f"Неизвестный AI_PROVIDER={settings.ai_provider!r}; допустимы anthropic и openai"
    )


def _doc_block(doc: TenderDocument, remaining_budget: int) -> str:
    text = (doc.extracted_text or "").strip()
    if len(text) > remaining_budget:
        text = text[:remaining_budget] + "\n[...обрезано по лимиту контекста...]"
    return f'[DOC id="{doc.id}" name="{doc.file_name}"]\n{text}\n[/DOC]'


def _build_documents_context(documents: list[TenderDocument], max_chars: int) -> str:
    blocks: list[str] = []
    budget = max_chars
    for doc in documents:
        if not doc.extracted_text or budget <= 0:
            continue
        block = _doc_block(doc, budget)
        blocks.append(block)
        budget -= len(block)
    return "\n\n".join(blocks)


def _quote_page_number(document_text: str, quote: str) -> int | None:
    normalized_text = " ".join(document_text.split())
    normalized_quote = " ".join(quote.split())
    position = normalized_text.casefold().find(normalized_quote.casefold())
    if position < 0:
        return None
    markers = list(re.finditer(r"\[PAGE:(\d+)\]", normalized_text[:position], re.IGNORECASE))
    return int(markers[-1].group(1)) if markers else None


def _parse_report_json(raw_text: str, known_documents: dict[uuid.UUID, str]) -> dict[str, Any]:
    stripped = raw_text.strip()
    if stripped.startswith("```"):
        # Модели иногда всё равно оборачивают в markdown-код, несмотря на
        # промпт — снимаем обёртку честно, а не падаем на ровном месте.
        stripped = stripped.strip("`")
        if stripped.startswith("json"):
            stripped = stripped[len("json") :]
        stripped = stripped.strip()

    try:
        data = json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise AIAnalysisError(f"Ответ модели не является валидным JSON: {exc}. Ответ: {raw_text[:500]!r}") from exc

    if not isinstance(data, dict):
        raise AIAnalysisError(f"Ожидался JSON-объект, получено: {type(data).__name__}")

    required_keys = {"summary", "procurement_items", "requirements", "risks", "contradictions", "key_dates", "execution_conditions", "security", "financial_conditions", "national_regime", "participant_requirements", "participant_conditions"}
    missing = required_keys - data.keys()
    if missing:
        raise AIAnalysisError(f"В ответе модели отсутствуют обязательные поля: {sorted(missing)}")

    for category in ("procurement_items", "requirements", "risks", "contradictions", "key_dates", "execution_conditions", "security", "financial_conditions", "national_regime", "participant_requirements", "participant_conditions"):
        items = data[category]
        if not isinstance(items, list):
            raise AIAnalysisError(f"Поле '{category}' должно быть списком, получено: {type(items).__name__}")
        for item in items:
            if not isinstance(item, dict):
                raise AIAnalysisError(f"Элемент в '{category}' должен быть JSON-объектом")
            if category == "contradictions":
                if not isinstance(item.get("text"), str) or not item["text"].strip():
                    raise AIAnalysisError("Каждое противоречие должно содержать text")
                document_ids = []
                for side in ("left", "right"):
                    raw_id = item.get(f"{side}_document_id")
                    quote = item.get(f"{side}_quote")
                    try:
                        doc_id = uuid.UUID(str(raw_id))
                    except (ValueError, TypeError) as exc:
                        raise AIAnalysisError(f"{side}_document_id в contradictions должен быть UUID") from exc
                    if doc_id not in known_documents:
                        raise AIAnalysisError(
                            f"Противоречие ссылается на документ {doc_id}, не входящий в переданные модели документы"
                        )
                    if not isinstance(quote, str) or not quote.strip():
                        raise AIAnalysisError(f"{side}_quote в contradictions не содержит цитату")
                    normalize = lambda value: " ".join(value.casefold().split())
                    if normalize(quote) not in normalize(known_documents[doc_id]):
                        raise AIAnalysisError(
                            f"Цитата противоречия не найдена в исходном документе {doc_id}: {quote[:160]!r}"
                        )
                    page_key = f"{side}_page_number"
                    page = item.get(page_key)
                    if page is not None and (
                        isinstance(page, bool) or not isinstance(page, int) or page < 1
                    ):
                        raise AIAnalysisError(f"{page_key} должен быть положительным целым числом или null")
                    expected_page = _quote_page_number(known_documents[doc_id], quote)
                    if page is not None and page != expected_page:
                        raise AIAnalysisError(
                            f"{page_key} не соответствует странице цитаты (ожидалось {expected_page})"
                        )
                    item[page_key] = expected_page
                    document_ids.append(doc_id)
                if document_ids[0] == document_ids[1]:
                    raise AIAnalysisError("Противоречие должно сопоставлять два разных документа")
                continue
            if "source_document_id" not in item:
                raise AIAnalysisError(f"Элемент в '{category}' без source_document_id: {item}")
            try:
                doc_id = uuid.UUID(str(item["source_document_id"]))
            except ValueError as exc:
                raise AIAnalysisError(
                    f"source_document_id не является UUID в '{category}': {item['source_document_id']!r}"
                ) from exc
            if doc_id not in known_documents:
                raise AIAnalysisError(
                    f"Элемент в '{category}' ссылается на документ {doc_id}, не входящий в переданные "
                    "модели документы этой закупки — это либо выдумка модели, либо баг разбора"
                )
            quote = item.get("quote")
            if not isinstance(quote, str) or not quote.strip():
                raise AIAnalysisError(f"Элемент в '{category}' не содержит подтверждающую цитату")
            normalize = lambda value: " ".join(value.casefold().split())
            if normalize(quote) not in normalize(known_documents[doc_id]):
                raise AIAnalysisError(
                    f"Цитата элемента в '{category}' не найдена в исходном документе {doc_id}: {quote[:160]!r}"
                )
            page_number = item.get("page_number")
            if page_number is not None and (
                isinstance(page_number, bool) or not isinstance(page_number, int) or page_number < 1
            ):
                raise AIAnalysisError(f"page_number должен быть положительным целым числом или null: {page_number!r}")
            expected_page = _quote_page_number(known_documents[doc_id], quote)
            if page_number is not None and page_number != expected_page:
                raise AIAnalysisError(
                    f"page_number={page_number} не соответствует странице цитаты (ожидалось {expected_page})"
                )
            item["page_number"] = expected_page

            if category == "procurement_items":
                if not isinstance(item.get("name"), str) or not item["name"].strip():
                    raise AIAnalysisError("Каждая позиция закупки должна содержать name")
                quantity = item.get("quantity")
                if quantity is not None:
                    try:
                        quantity_value = float(quantity)
                    except (TypeError, ValueError) as exc:
                        raise AIAnalysisError("quantity в procurement_items должно быть числом или null") from exc
                    if quantity_value < 0:
                        raise AIAnalysisError("quantity в procurement_items не может быть отрицательным")
                for key in ("characteristics", "unit"):
                    if item.get(key) is not None and not isinstance(item.get(key), str):
                        raise AIAnalysisError(f"{key} в procurement_items должен быть строкой или null")

            if category == "execution_conditions":
                if item.get("type") not in {"delivery", "location", "quality", "warranty", "acceptance", "other"}:
                    raise AIAnalysisError(f"Неизвестный тип execution_conditions: {item.get('type')!r}")
                if not isinstance(item.get("text"), str) or not item["text"].strip():
                    raise AIAnalysisError("Каждое условие исполнения должно содержать text")

            if category == "national_regime":
                if item.get("type") not in {"prohibition", "restriction", "preference", "exception", "none"}:
                    raise AIAnalysisError(f"Неизвестный тип national_regime: {item.get('type')!r}")
                if item.get("legal_basis") is not None and not isinstance(item.get("legal_basis"), str):
                    raise AIAnalysisError("legal_basis должен быть строкой или null")

            if category == "participant_conditions":
                if item.get("type") not in {"sme_only", "sme_involvement_required", "unrestricted"}:
                    raise AIAnalysisError(f"Неизвестный тип participant_conditions: {item.get('type')!r}")


            if category == "financial_conditions":
                allowed_types = {"advance", "bid_security", "contract_security", "warranty_security", "independent_guarantee", "payment_terms"}
                if item.get("type") not in allowed_types:
                    raise AIAnalysisError(f"Неизвестный тип financial_conditions: {item.get('type')!r}")
                if item.get("required") is not None and not isinstance(item.get("required"), bool):
                    raise AIAnalysisError("Поле required в financial_conditions должно быть boolean или null")
                for numeric_key in ("percent", "amount"):
                    value = item.get(numeric_key)
                    if value is not None:
                        try:
                            number = float(value)
                        except (TypeError, ValueError) as exc:
                            raise AIAnalysisError(f"Поле {numeric_key} должно быть числом") from exc
                        if number < 0 or (numeric_key == "percent" and number > 100):
                            raise AIAnalysisError(f"Недопустимое значение {numeric_key}: {value!r}")
                days = item.get("days_after_delivery")
                if days is not None and (
                    isinstance(days, bool) or not isinstance(days, int) or days < 0 or days > 3650
                ):
                    raise AIAnalysisError(f"Недопустимое значение days_after_delivery: {days!r}")

    return data


async def generate_ai_report(
    session: AsyncSession, *, tender_id: uuid.UUID, account_id: uuid.UUID, client: AIClient | None = None
) -> AIReport:
    # session.get(..., options=[selectinload(...)]) не годится здесь: если
    # Tender уже попал в identity map этой же сессии раньше (типичная ситуация
    # в тестах и при повторном использовании сессии в рамках запроса) —
    # session.get() отдаёт закэшированный объект БЕЗ применения options и без
    # обращения к БД, а Tender.documents потом лениво подгружается вне
    # greenlet-контекста -> MissingGreenlet. select(...).options(...) всегда
    # делает честный запрос с eager load, которому можно доверять.
    result = await session.execute(
        select(Tender).where(Tender.id == tender_id).options(selectinload(Tender.documents))
    )
    tender = result.scalar_one_or_none()
    if tender is None:
        raise ValueError(f"Закупка {tender_id} не найдена")

    # Анализируем только актуальные редакции. Исторические версии остаются
    # доступны в истории документов, но не должны смешиваться с действующей
    # документацией и создавать противоречивые выводы.
    documents = [doc for doc in tender.documents if doc.is_current and doc.extracted_text]
    if not documents:
        raise AIAnalysisError(
            "Нет ни одного документа с извлечённым текстом для этой закупки — "
            "дождитесь обработки вложений (Этап 7, process_pending_documents_task) "
            "либо убедитесь, что вложения вообще есть"
        )

    settings = get_settings()
    context = _build_documents_context(documents, settings.ai_max_context_chars)
    known_documents = {doc.id: (doc.extracted_text or "") for doc in documents}

    ai_client = client or get_ai_client()
    user_message = (
        f"Предмет закупки: {tender.subject}\n\nДокументы:\n\n{context}"
    )
    reply = await ai_client.complete(
        system=REPORT_SYSTEM_PROMPT,
        messages=[{"role": "user", "content": user_message}],
    )
    structured_result = _parse_report_json(reply.text, known_documents)

    financial_fields = {}
    for item in structured_result.get("financial_conditions", []):
        condition_type = item.get("type")
        if condition_type == "advance" and item.get("percent") is not None:
            financial_fields["advance_percent"] = float(item["percent"])
        elif condition_type == "bid_security":
            if item.get("required") is not None:
                financial_fields["bid_security_required"] = item["required"]
            if item.get("amount") is not None:
                financial_fields["bid_security_amount"] = float(item["amount"])
            if item.get("percent") is not None:
                financial_fields["bid_security_percent"] = float(item["percent"])
            if item.get("form"):
                financial_fields["bid_security_form"] = item["form"]
        elif condition_type == "contract_security":
            if item.get("required") is not None:
                financial_fields["contract_security_required"] = item["required"]
            if item.get("amount") is not None:
                financial_fields["contract_security_amount"] = float(item["amount"])
            if item.get("percent") is not None:
                financial_fields["contract_security_percent"] = float(item["percent"])
            if item.get("form"):
                financial_fields["contract_security_form"] = item["form"]
        elif condition_type == "independent_guarantee" and item.get("required") is not None:
            financial_fields["independent_guarantee_required"] = item["required"]
        elif condition_type == "payment_terms" and item.get("text"):
            financial_fields["payment_terms"] = item["text"]
            if item.get("days_after_delivery") is not None:
                financial_fields["payment_after_delivery_days"] = int(item["days_after_delivery"])

    national_items = structured_result.get("national_regime", [])
    if national_items:
        regime_types = {item["type"] for item in national_items}
        if "none" in regime_types and len(regime_types) > 1:
            raise AIAnalysisError("Модель одновременно указала отсутствие национальных мер и наличие конкретных мер")
        financial_fields["national_regime"] = [] if "none" in regime_types else sorted(regime_types)
        financial_fields["national_regime_known"] = True
        legal_bases = list(dict.fromkeys(
            item["legal_basis"].strip()
            for item in national_items
            if isinstance(item.get("legal_basis"), str) and item["legal_basis"].strip()
        ))
        if legal_bases:
            financial_fields["national_regime_basis"] = "; ".join(legal_bases)

    participant_requirement_items = structured_result.get("participant_requirements", [])
    flag_by_type = {
        "experience": "experience_required",
        "license": "license_required",
        "additional": "additional_participant_requirements",
    }
    for item in participant_requirement_items:
        financial_fields[flag_by_type[item["type"]]] = True

    participant_items = structured_result.get("participant_conditions", [])
    if participant_items:
        participant_types = {item["type"] for item in participant_items}
        if len(participant_types) > 1:
            raise AIAnalysisError("Модель вернула противоречивые условия участия субъектов МСП")
        participant_type = next(iter(participant_types))
        financial_fields["sme_participation_mode"] = {
            "sme_only": "exclusive",
            "sme_involvement_required": "required_involvement",
            "unrestricted": "unrestricted",
        }[participant_type]
        financial_fields["sme_only"] = participant_type == "sme_only"


    if financial_fields:
        from app.models import ChangeKind, TenderChange
        for field, value in financial_fields.items():
            old_value = getattr(tender, field)
            if old_value != value:
                setattr(tender, field, value)
                session.add(TenderChange(
                    tender_id=tender.id,
                    kind=ChangeKind.FIELD_UPDATED,
                    field_name=field,
                    old_value=str(old_value) if old_value is not None else None,
                    new_value=str(value),
                ))

    report = AIReport(
        tender_id=tender_id,
        account_id=account_id,
        model_provider=getattr(ai_client, "provider_name", "anthropic"),
        model_version=reply.model_version,
        structured_result=structured_result,
    )
    session.add(report)
    await session.flush()
    return report


async def continue_ai_chat(
    session: AsyncSession,
    *,
    report_id: uuid.UUID,
    account_id: uuid.UUID,
    user_id: uuid.UUID | None,
    content: str,
    client: AIClient | None = None,
) -> AIChatMessage:
    result = await session.execute(
        select(AIReport).where(
            AIReport.id == report_id, AIReport.account_id == account_id
        ).options(selectinload(AIReport.messages))
    )
    report = result.scalar_one_or_none()
    if report is None:
        raise ValueError(f"Отчёт {report_id} не найден")

    user_turn = AIChatMessage(report_id=report_id, user_id=user_id, role="user", content=content)
    session.add(user_turn)
    await session.flush()

    history = sorted(report.messages + [user_turn], key=lambda m: m.created_at)
    messages = [{"role": m.role, "content": m.content} for m in history]

    system = f"{CHAT_SYSTEM_PROMPT}\n\nОтчёт:\n{json.dumps(report.structured_result, ensure_ascii=False)}"

    ai_client = client or get_ai_client()
    reply = await ai_client.complete(system=system, messages=messages)

    assistant_turn = AIChatMessage(
        report_id=report_id,
        user_id=None,
        role="assistant",
        content=reply.text,
    )
    session.add(assistant_turn)
    await session.flush()
    return assistant_turn
