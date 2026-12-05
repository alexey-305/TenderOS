"""
Celery-приложение (п.8 ТЗ: планировщик/мониторинг).

Брокер и backend результатов — Redis, адрес берётся из того же REDIS_URL,
что уже используется в .env (ранее был объявлен, но не подключён ни к чему).

Периодика (beat_schedule) намеренно НЕ включает мониторинг источников,
статус которых not_connected (Тендерплан/Контур/Seldon/открытые данные) —
запускать задачу для коннектора, который гарантированно поднимет
ConnectorUnavailableError, бессмысленно и будет только шуметь в логе error_count.
Как только появится следующий реально реализованный источник, его достаточно
добавить в CONNECTORS (app/connectors/registry.py) — sync_all_task сам
подхватит его без изменений здесь.
"""

from __future__ import annotations

from celery import Celery
from celery.schedules import crontab

from app.config import get_settings

settings = get_settings()

celery_app = Celery(
    "tender_aggregator",
    broker=settings.redis_url,
    backend=settings.redis_url,
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="Europe/Moscow",
    enable_utc=True,
    beat_schedule={
        "sync-all-sources-every-15-minutes": {
            "task": "app.tasks.sync_all_task",
            "schedule": crontab(minute="*/15"),
        },
        # Протоколы загружаются отдельно от извещений. Оба потока используют
        # скользящее окно EIS_PROTOCOL_LOOKBACK_DAYS: кратковременный простой
        # Beat/Worker не приводит к потере документов за пропущенные дни.
        "sync-44-protocols-daily": {
            "task": "app.tasks.sync_44_protocols_task",
            "schedule": crontab(hour=6, minute=20),
        },
        "sync-223-protocols-daily": {
            "task": "app.tasks.sync_223_protocols_task",
            "schedule": crontab(hour=6, minute=27),
        },
        "run-search-template-monitoring-every-15-minutes": {
            "task": "app.tasks.run_search_template_monitoring_task",
            "schedule": crontab(minute="*/15"),
        },
        # Через 5 минут после мониторинга поисковых профилей: обе задачи
        # дедуплицируют уведомления, а сдвиг окна дополнительно снижает риск
        # параллельной отправки двух уведомлений об одном изменении.
        "watch-favorites-and-workboard-changes-every-15-minutes": {
            "task": "app.tasks.run_watched_tender_change_notifications_task",
            "schedule": crontab(minute="5,20,35,50"),
        },
        "process-pending-documents-every-10-minutes": {
            "task": "app.tasks.process_pending_documents_task",
            "schedule": crontab(minute="*/10"),
        },
        # Шаг — 10 минут, совпадает с CHECK_INTERVAL_MINUTES в
        # app/services/notifications.py (should_send_digest_now сверяет
        # 10-минутное окно настроенного account.notification_time с текущим
        # временем Europe/Moscow) — поменяете интервал здесь, обязательно
        # поменяйте и там.
        "check-notification-digests-every-10-minutes": {
            "task": "app.tasks.run_notification_digests_task",
            "schedule": crontab(minute="*/10"),
        },
    },
)

celery_app.autodiscover_tasks(["app"])
