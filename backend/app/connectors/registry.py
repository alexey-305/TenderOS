"""
Реестр коннекторов: код источника (TenderSource.code) -> класс адаптера.

Добавление нового источника = один новый файл в app/connectors + одна строка
здесь + одна запись в app/seed_sources.py. Остальная система (sync.py,
роутеры, админ-панель) ничего не знает о конкретных источниках.
"""

from __future__ import annotations

from app.connectors.base import BaseConnector
from app.connectors.eis import EisConnector
from app.connectors.eis223 import Eis223Connector
from app.connectors.eis615 import Eis615Connector

CONNECTORS: dict[str, type[BaseConnector]] = {
    "eis": EisConnector,
    "eis223": Eis223Connector,
    "eis615": Eis615Connector,
}


def get_connector(code: str) -> BaseConnector:
    connector_cls = CONNECTORS.get(code)
    if connector_cls is None:
        raise KeyError(
            f"Нет зарегистрированного коннектора для источника '{code}' — "
            f"доступны: {', '.join(CONNECTORS) or '(нет)'}"
        )
    return connector_cls()
