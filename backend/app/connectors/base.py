"""
Единый интерфейс адаптера источника закупок (п.3 ТЗ).

Любой новый источник (ЕИС, открытые данные, ЭТП с публичным API) реализует
этот интерфейс и регистрируется в registry.py — ядро системы (роутеры,
синхронизация, админ-панель) с конкретными источниками не знакомо.

Намеренное ограничение, зафиксированное в ТЗ: адаптер не имитирует данные.
Если интеграция не реализована или недоступна (нет публичного API, не
получен токен и т.п.), метод обязан поднять ConnectorUnavailableError —
а не вернуть пустой/тестовый список, выдав его за реальный результат.
"""

from __future__ import annotations

import abc
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


class ConnectorError(RuntimeError):
    """Базовая ошибка коннектора — попадает в TenderSource.error_count и лог."""


class ConnectorUnavailableError(ConnectorError):
    """
    Источник архитектурно описан, но реально недоступен прямо сейчас:
    нет токена/ключа, нет публичного API, сервер не отвечает и т.п.
    Это ожидаемый, не аварийный исход — он отображается в админ-панели
    как причина недоступности, а не как сбой кода.
    """


@dataclass
class RawTenderRef:
    """Минимальные сведения о закупке из списка — до получения полной карточки."""

    external_id: str
    registry_number: str | None
    title: str
    source_url: str | None = None
    raw_payload: dict[str, Any] = field(default_factory=dict)


@dataclass
class RawTenderCard:
    """Полная карточка закупки в "сыром" виде источника, до нормализации."""

    external_id: str
    registry_number: str | None
    data: dict[str, Any]
    fetched_at: datetime
    documents: list[dict[str, Any]] = field(default_factory=list)
    lots: list[dict[str, Any]] = field(default_factory=list)
    customer: dict[str, Any] | None = None
    participants: list[dict[str, Any]] = field(default_factory=list)
    protocols: list[dict[str, Any]] = field(default_factory=list)
    result: dict[str, Any] | None = None
    contract: dict[str, Any] | None = None


class BaseConnector(abc.ABC):
    """
    Контракт адаптера источника. Код совпадает с TenderSource.code в БД —
    так реестр источников (app/models/source.py) и реализация коннектора
    всегда синхронизированы по одному идентификатору.
    """

    code: str
    name: str

    @abc.abstractmethod
    async def list_tenders(self, *, since: datetime | None = None) -> list[RawTenderRef]:
        """Список закупок (новых или изменённых с момента since)."""

    @abc.abstractmethod
    async def get_tender_card(self, external_id: str) -> RawTenderCard:
        """Полная карточка одной закупки: документы, заказчик, лоты и т.д."""

    async def get_documents(self, external_id: str) -> list[dict[str, Any]]:
        card = await self.get_tender_card(external_id)
        return card.documents

    async def get_customer(self, external_id: str) -> dict[str, Any] | None:
        card = await self.get_tender_card(external_id)
        return card.customer

    async def get_participants(self, external_id: str) -> list[dict[str, Any]]:
        card = await self.get_tender_card(external_id)
        return card.participants

    async def get_protocols(self, external_id: str) -> list[dict[str, Any]]:
        card = await self.get_tender_card(external_id)
        return card.protocols

    async def get_result(self, external_id: str) -> dict[str, Any] | None:
        card = await self.get_tender_card(external_id)
        return card.result

    async def check_health(self) -> None:
        """
        Лёгкая проверка доступности источника (без полного list_tenders).
        По умолчанию не реализована — вызывающий код (sync.py) в этом случае
        просто идёт сразу на list_tenders и фиксирует результат по нему же.
        """
        raise NotImplementedError

    def extract_tender_defaults(self, card: RawTenderCard) -> dict:
        """
        Приводит "сырую" карточку источника к обязательным полям модели
        Tender (title, subject, law, ...) — единая точка нормализации формата
        конкретного источника перед записью в БД (п.4 ТЗ).

        Не реализовано по умолчанию: пока нет источника, чья карточка
        реально разобрана до конца, нормализовывать нечего — переопределяется
        в конкретном коннекторе, когда get_tender_card начинает отдавать
        настоящие данные.
        """
        raise NotImplementedError(
            f"{type(self).__name__} ещё не реализует extract_tender_defaults — "
            "normalize формат карточки этого источника, прежде чем писать в БД"
        )
