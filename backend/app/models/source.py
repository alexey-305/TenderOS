"""
Реестр источников данных — отображается в административной панели (п.3, п.16).

Это не коннектор сам по себе (логика получения данных — в app/connectors),
а строка состояния: что это за источник, подключён ли он на самом деле,
когда последний раз успешно забирали данные и сколько было ошибок.
"""

from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.enums import SourceStatus, SourceType
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin, pg_enum


class TenderSource(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "tender_sources"

    code: Mapped[str] = mapped_column(String(64), unique=True)  # напр. "eis", "rts-tender"
    name: Mapped[str] = mapped_column(String(255))
    source_type: Mapped[SourceType] = mapped_column(pg_enum(SourceType, "source_type"))
    status: Mapped[SourceStatus] = mapped_column(
        pg_enum(SourceStatus, "source_status"), default=SourceStatus.NOT_CONNECTED
    )

    fetch_method: Mapped[str | None] = mapped_column(
        Text, nullable=True, comment="Способ получения: официальный API, открытые данные и т.д."
    )
    unavailability_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    # DateTime(timezone=True) явно — без этого SQLAlchemy выводит из типа
    # Python `datetime` обычный TIMESTAMP WITHOUT TIME ZONE, что раньше было
    # незаметно (sync.py писал сюда тоже naive datetime.utcnow()), но стало
    # ломать запись после перехода на timezone-aware datetime.now(timezone.utc)
    # по всему проекту (см. app/models/mixins.py:utcnow) — обнаружено вживую
    # через реальный Celery sync_all_task.
    last_polled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    records_fetched_total: Mapped[int] = mapped_column(Integer, default=0)
    error_count: Mapped[int] = mapped_column(Integer, default=0)
