import enum
import uuid
from datetime import datetime, timezone
from typing import TypeVar

from sqlalchemy import DateTime
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


E = TypeVar("E", bound=enum.Enum)


def pg_enum(enum_cls: type[E], name: str) -> SAEnum:
    """
    Postgres ENUM, хранящий человекочитаемые .value ("44-ФЗ"), а не имена
    членов Python-enum ("FZ_44") — так тип остаётся понятным при прямом
    просмотре базы, не только через ORM.
    """
    return SAEnum(enum_cls, name=name, values_callable=lambda cls: [e.value for e in cls])


class UUIDPrimaryKeyMixin:
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)


def utcnow() -> datetime:
    """
    Timezone-aware UTC "сейчас" — использовать ВЕЗДЕ вместо datetime.utcnow()
    как default/onupdate для колонок timestamptz и как значение, присваиваемое
    им вручную (origin.fetched_at, source.last_polled_at и т.п.).

    datetime.utcnow() возвращает naive datetime, который asyncpg при записи
    в timestamptz трактует как локальное время ПРОЦЕССА и конвертирует в UTC
    заново, сдвигая значение на локальный UTC-offset сервера (проверено
    эмпирически: при TZ=UTC+4 naive datetime.utcnow() улетал в базу со
    сдвигом -4 часа от истинного момента записи). Обнаружено при сравнении
    Tender.created_at с timezone-aware cutoff в мониторинге поисковых
    шаблонов (app/services/search_monitoring.py) — до этого сравнения
    "позже X" никто не делал, и сдвиг был незаметен ни в одном из прежних
    тестов/прогонов.
    """
    return datetime.now(timezone.utc)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
