"""
Обработка вложений закупки (п.7 ТЗ): скачать файл -> извлечь текст/OCR ->
сохранить в TenderDocument.extracted_text -> пометить is_indexed.

Намеренно НЕ бросает исключение наверх при честной сетевой/форматной
ошибке одного документа — такая ошибка не должна валить всю пачку
(process_pending_documents): логируется, is_indexed остаётся False, документ
останется в очереди на следующий прогон. Это соответствует архитектурному
правилу проекта "не прятать недоступность за тихим пропуском" — поэтому
ошибка пишется в лог с полным текстом, а не глушится.
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Tender, TenderDocument
from app.services.document_conditions import extract_document_conditions
from app.services.document_fetch import DocumentFetchError, fetch_document_bytes
from app.services.document_text import DocumentTextError, extract_text
from app.services.search_index import (
    IndexUnavailableError,
    build_documents_text,
    is_available as opensearch_is_available,
    reindex_tender_documents_text,
)

logger = logging.getLogger("document_processing")

MAX_PENDING_PER_RUN = 50
MAX_DOCUMENT_ATTEMPTS = 3


def _record_document_failure(document: TenderDocument, message: str) -> None:
    document.processing_attempts = (document.processing_attempts or 0) + 1
    exhausted = document.processing_attempts >= MAX_DOCUMENT_ATTEMPTS
    document.needs_reprocessing = not exhausted
    if exhausted:
        document.processing_error = message[:2000]
    logger.warning(
        "[doc %s] попытка %d/%d: %s",
        document.id, document.processing_attempts, MAX_DOCUMENT_ATTEMPTS, message,
    )

MAX_CONDITION_BACKFILL_PER_RUN = 200


async def _apply_document_conditions(
    session: AsyncSession,
    tender_id,
    text: str,
    document: TenderDocument | None = None,
) -> None:
    conditions = extract_document_conditions(text)
    if document is not None:
        document.conditions_evidence = conditions.get("extraction_evidence") or {}
    if not conditions:
        return
    tender = await session.get(Tender, tender_id)
    if tender is None:
        return
    for field in (
        "advance_percent",
        "payment_after_delivery_days",
        "payment_days_type",
        "experience_required",
        "license_required",
        "additional_participant_requirements",
        "participant_requirements",
        "sme_only",
        "sme_participation_mode",
        "payment_terms",
    ):
        value = conditions.get(field)
        if value is not None and getattr(tender, field, None) is None:
            if field == "payment_terms" and conditions.get("payment_days_type"):
                day_type = "рабочих" if conditions["payment_days_type"] == "working" else "календарных"
                value = f"{value} (срок указан в {day_type} днях)"
            setattr(tender, field, value)


async def process_document(session: AsyncSession, document: TenderDocument) -> bool:
    """Возвращает True, если документ успешно обработан (is_indexed стал True)."""
    try:
        content = await fetch_document_bytes(document.file_url)
    except DocumentFetchError as exc:
        _record_document_failure(document, f"Ошибка скачивания: {exc}")
        return False

    try:
        text = extract_text(content, document.file_name)
    except DocumentTextError as exc:
        _record_document_failure(document, f"Ошибка извлечения текста: {exc}")
        return False

    if text is None:
        suffix = Path(document.file_name).suffix.lower()
        supported = {
            ".pdf", ".doc", ".docx", ".xls", ".xlsx",
            ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp",
        }
        if suffix not in supported:
            document.processing_error = f"Неподдерживаемый формат файла: {suffix or 'без расширения'}"
        else:
            document.processing_error = "Текст не обнаружен: пустой документ или OCR не распознал содержимое"
        document.needs_reprocessing = False
        document.processing_attempts = MAX_DOCUMENT_ATTEMPTS
        logger.warning("[doc %s] %s (%s)", document.id, document.processing_error, document.file_name)
        return False

    # Заполняем отдельные поля условий из документации; структурированные
    # данные ЕИС имеют приоритет. Отметка позволяет не запускать OCR повторно.
    await _apply_document_conditions(session, document.tender_id, text, document=document)
    document.conditions_extracted = True

    content_hash = hashlib.sha256(content).hexdigest()
    if document.content_sha256 and document.content_sha256 != content_hash:
        # Тот же URL может отдавать обновлённый файл. Старую редакцию сохраняем,
        # но исключаем из актуального поискового текста; новая редакция получает
        # собственную запись и ссылку на предыдущую версию.
        document.is_current = False
        latest_version = (
            await session.execute(
                select(TenderDocument.version_number)
                .where(
                    TenderDocument.tender_id == document.tender_id,
                    TenderDocument.file_name == document.file_name,
                )
                .order_by(TenderDocument.version_number.desc())
                .limit(1)
            )
        ).scalar_one_or_none() or document.version_number
        replacement = TenderDocument(
            tender_id=document.tender_id,
            file_name=document.file_name,
            file_url=document.file_url,
            document_type=document.document_type,
            version_number=latest_version + 1,
            previous_version_id=document.id,
            is_current=True,
            content_sha256=content_hash,
            source_file_size=document.source_file_size,
            source_document_date=document.source_document_date,
            source_description=document.source_description,
            extracted_text=text,
            is_indexed=True,
            conditions_extracted=True,
            conditions_evidence=document.conditions_evidence,
        )
        session.add(replacement)
        from app.models import ChangeKind, TenderChange
        session.add(TenderChange(
            tender_id=document.tender_id,
            kind=ChangeKind.DOCUMENT_ADDED,
            field_name="document_version",
            old_value=f"v{document.version_number}",
            new_value=f"v{latest_version + 1}: {document.file_name}",
        ))
    else:
        was_indexed = document.is_indexed
        old_text_available = bool(document.extracted_text)
        document.content_sha256 = content_hash
        document.extracted_text = text
        document.processing_attempts = 0
        document.is_indexed = True
        document.needs_reprocessing = False
        document.processing_error = None
        # Первичная индексация может сделать ранее загруженную закупку
        # совпадающей с поисковым профилем только по содержимому вложения.
        # Фиксируем событие, чтобы следующий цикл мониторинга повторно
        # проверил активные профили и отправил уведомление о новом совпадении.
        from app.models import ChangeKind, TenderChange
        session.add(TenderChange(
            tender_id=document.tender_id,
            kind=ChangeKind.FIELD_UPDATED,
            field_name="document_reprocessed" if was_indexed and old_text_available else "document_indexed",
            old_value="предыдущий текст" if was_indexed and old_text_available else "текст не обработан",
            new_value=f"текст извлечён и индексирован: {document.file_name}",
        ))
    return True


async def process_pending_documents(session: AsyncSession) -> int:
    pending = (
        (
            await session.execute(
                select(TenderDocument)
                .where(
                    TenderDocument.is_current.is_(True),
                    TenderDocument.processing_error.is_(None),
                    or_(
                        TenderDocument.is_indexed.is_(False),
                        TenderDocument.needs_reprocessing.is_(True),
                    ),
                )
                .limit(MAX_PENDING_PER_RUN)
            )
        )
        .scalars()
        .all()
    )
    processed = 0
    affected_tender_ids: set = set()
    for document in pending:
        if await process_document(session, document):
            processed += 1
            affected_tender_ids.add(document.tender_id)

    # Однократный бэкфилл уже извлечённого текста: существующие индексированные
    # документы анализируются без повторного скачивания и OCR. Пачка ограничена,
    # отметка conditions_extracted исключает повторную обработку тех же файлов.
    condition_backfill = (
        (
            await session.execute(
                select(TenderDocument)
                .where(
                    TenderDocument.is_current.is_(True),
                    TenderDocument.extracted_text.is_not(None),
                    TenderDocument.conditions_extracted.is_(False),
                )
                .order_by(TenderDocument.uploaded_at.asc())
                .limit(MAX_CONDITION_BACKFILL_PER_RUN)
            )
        )
        .scalars()
        .all()
    )
    for document in condition_backfill:
        await _apply_document_conditions(
            session, document.tender_id, document.extracted_text or "", document=document
        )
        document.conditions_extracted = True

    await session.commit()

    # Переиндексация текста документов в OpenSearch (полнотекстовый поиск ПО
    # ВЛОЖЕНИЯМ, не только по названию/предмету закупки) — отдельный, явно
    # отмеченный пользователем как критически важный пункт спецификации.
    # Проверяем доступность OpenSearch ОДИН раз на весь прогон (та же причина,
    # что и в app/sync.py: много одинаковых медленных попыток при недоступном
    # кластере на бэкфилле) — если недоступен, честно пропускаем переиндексацию
    # целиком для этого прогона; текст уже сохранён в Postgres и переиндекс
    # случится на следующий прогон задачи или при полной переиндексации.
    if affected_tender_ids and await opensearch_is_available():
        for tender_id in affected_tender_ids:
            documents_text = await build_documents_text(session, tender_id)
            try:
                await reindex_tender_documents_text(str(tender_id), documents_text)
            except IndexUnavailableError as exc:
                logger.warning(
                    "[tender %s] не удалось переиндексировать текст документов: %s", tender_id, exc
                )
    elif affected_tender_ids:
        logger.warning(
            "OpenSearch недоступен — переиндексация текста документов пропущена для %d закупок "
            "(текст уже сохранён в Postgres, переиндекс случится позже)",
            len(affected_tender_ids),
        )

    return processed



async def mark_documents_for_reprocessing(
    session: AsyncSession, *, tender_id=None
) -> int:
    """Queue current document versions for a safe OCR/text extraction retry.

    Existing extracted text stays indexed until a successful reprocessing
    replaces it. Failed downloads/extractions leave needs_reprocessing=True,
    so the normal Celery worker retries them later.
    """
    stmt = (
        update(TenderDocument)
        .where(
            TenderDocument.is_current.is_(True),
            TenderDocument.needs_reprocessing.is_(False),
        )
        .values(needs_reprocessing=True, processing_error=None, processing_attempts=0)
    )
    if tender_id is not None:
        stmt = stmt.where(TenderDocument.tender_id == tender_id)
    result = await session.execute(stmt)
    await session.commit()
    return int(result.rowcount or 0)
