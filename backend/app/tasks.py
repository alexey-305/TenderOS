"""
Celery-задачи (п.8 ТЗ): периодическая синхронизация источников и мониторинг
сохранённых поисковых шаблонов. Сама логика уже существовала и была
проверена до появления Celery (`app/sync.py` запускался вручную,
`app/services/search_monitoring.py` — новый код для этого этапа) — здесь
только тонкая обёртка `asyncio.run(...)`, запускаемая воркером по расписанию
из `app/celery_app.py`.

Celery-воркер — синхронный процесс, поэтому каждая задача открывает
собственный asyncio event loop через asyncio.run(); отдельная сессия БД
на каждый вызов берётся так же, как и при ручном запуске (async_session_maker
внутри sync_source/sync_all, и явно здесь для мониторинга).
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.celery_app import celery_app
from app.config import get_settings
from app.database import fresh_session
from app.services.document_processing import process_pending_documents
from app.services.notifications import run_notification_digests
from app.services.search_monitoring import run_all_active_templates
from app.services.watch_notifications import run_watched_tender_change_notifications
from app.sync import sync_all, sync_source, sync_protocols

logger = logging.getLogger("tasks")


@celery_app.task(name="app.tasks.sync_source_task")
def sync_source_task(code: str) -> None:
    asyncio.run(sync_source(code))


@celery_app.task(name="app.tasks.sync_all_task")
def sync_all_task() -> None:
    asyncio.run(sync_all())


async def _run_search_template_monitoring() -> int:
    async with fresh_session() as session:
        results = await run_all_active_templates(session)
        total_notifications = sum(r.notifications_created for r in results)
        logger.info(
            "Мониторинг шаблонов: обработано %d, создано уведомлений %d",
            len(results),
            total_notifications,
        )
        return total_notifications


@celery_app.task(name="app.tasks.run_search_template_monitoring_task")
def run_search_template_monitoring_task() -> int:
    return asyncio.run(_run_search_template_monitoring())


async def _process_pending_documents() -> int:
    async with fresh_session() as session:
        processed = await process_pending_documents(session)
        logger.info("Обработка вложений: распознано %d документов", processed)
        return processed


@celery_app.task(name="app.tasks.process_pending_documents_task")
def process_pending_documents_task() -> int:
    return asyncio.run(_process_pending_documents())


async def _run_notification_digests() -> int:
    async with fresh_session() as session:
        sent = await run_notification_digests(session)
        if sent:
            logger.info("Email-дайджест: разослано %d уведомлений", sent)
        return sent


@celery_app.task(name="app.tasks.run_notification_digests_task")
def run_notification_digests_task() -> int:
    return asyncio.run(_run_notification_digests())


async def _run_watched_tender_change_notifications() -> int:
    async with fresh_session() as session:
        created = await run_watched_tender_change_notifications(session)
        await session.commit()
        if created:
            logger.info("Отслеживаемые закупки: создано уведомлений об изменениях %d", created)
        return created


@celery_app.task(name="app.tasks.run_watched_tender_change_notifications_task")
def run_watched_tender_change_notifications_task() -> int:
    return asyncio.run(_run_watched_tender_change_notifications())


def _sync_recent_protocols(source_code: str) -> None:
    """Повторно проверяет скользящее окно, чтобы переживать простои планировщика."""
    # exactDate у ЕИС формируется с московским смещением +03:00.
    today = datetime.now(ZoneInfo("Europe/Moscow")).date()
    lookback_days = max(1, get_settings().eis_protocol_lookback_days)
    since = today - timedelta(days=lookback_days - 1)
    logger.info(
        "[%s] ежедневная синхронизация протоколов: %s — %s",
        source_code, since.isoformat(), today.isoformat(),
    )
    asyncio.run(sync_protocols(source_code, since_date=since, until_date=today))


@celery_app.task(name="app.tasks.sync_44_protocols_task")
def sync_44_protocols_task() -> None:
    """Ежедневно загружает поддерживаемые протоколы 44-ФЗ из ЕИС."""
    _sync_recent_protocols("eis")


@celery_app.task(name="app.tasks.sync_223_protocols_task")
def sync_223_protocols_task() -> None:
    """Ежедневно загружает публичные протоколы 223-ФЗ из ЕИС."""
    _sync_recent_protocols("eis223")
