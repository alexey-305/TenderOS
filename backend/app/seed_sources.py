"""
Заполняет реестр источников (TenderSource) честным стартовым состоянием —
без единого источника, который притворяется подключённым, пока он не подключён.

Запуск: python -m app.seed_sources
"""

import asyncio

from sqlalchemy import select

from app.database import async_session_maker
from app.models import SourceStatus, SourceType, TenderSource

SOURCES = [
    dict(
        code="eis",
        name="ЕИС (zakupki.gov.ru) — интеграционный интерфейс",
        source_type=SourceType.EIS,
        status=SourceStatus.NOT_CONNECTED,
        fetch_method="Официальный интеграционный SOAP-интерфейс ЕИС поверх GOST-TLS, по токену с pmd.zakupki.gov.ru",
        unavailability_reason=(
            "Подключение ещё не проверено. После настройки EIS_TOKEN, EIS_ORG_REGION "
            "и GOST-TLS транспорта запустите синхронизацию или scripts/check_eis_connection.py."
        ),
    ),
    dict(
        code="eis223",
        name="ЕИС 223-ФЗ (zakupki.gov.ru) — интеграционный интерфейс",
        source_type=SourceType.EIS,
        status=SourceStatus.NOT_CONNECTED,
        fetch_method=(
            "Тот же SOAP-интерфейс getDocsIP/getDocsByOrgRegion, что и для 44-ФЗ, "
            "subsystemType=RI223 — тот же токен, новый не требуется"
        ),
        unavailability_reason=(
            "Подключение ещё не проверено. Используются те же EIS_TOKEN, EIS_ORG_REGION "
            "и GOST-TLS транспорт, что и для 44-ФЗ."
        ),
    ),
    dict(
        code="eis615",
        name="ЕИС — закупки по ПП РФ № 615",
        source_type=SourceType.EIS,
        status=SourceStatus.NOT_CONNECTED,
        fetch_method=(
            "Официальный SOAP-интерфейс ЕИС, subsystemType=PPRF615, "
            "documentType44=pprf615NotificationEF/pprf615NotificationPO; "
            "тот же GOST-TLS туннель и EIS_TOKEN"
        ),
        unavailability_reason="Требуются EIS_TOKEN и EIS_ORG_REGION из backend/.env",
    ),
    dict(
        code="eis_plans",
        name="ЕИС — планы-графики",
        source_type=SourceType.EIS,
        status=SourceStatus.NOT_CONNECTED,
        fetch_method="ЕИС SOAP: документы purchasePlan подсистем PRIZ/RPZ223",
        unavailability_reason="Для планов-графиков требуется отдельный XML-парсер и синхронизация; извещения не подменяют плановые позиции",
    ),
    dict(
        code="torgiopen",
        name="Торги по продаже — агрегатор Торги.Открыто",
        source_type=SourceType.OPEN_DATA,
        status=SourceStatus.NOT_CONNECTED,
        fetch_method="Публичный JSON API https://torgiopen.ru/api/lots, без ключа",
        unavailability_reason="Коннектор не реализован; результаты не подменяются фиктивными записями",
    ),
    dict(
        code="open_data_gov",
        name="Открытые данные (data.gov.ru и аналоги)",
        source_type=SourceType.OPEN_DATA,
        status=SourceStatus.NOT_CONNECTED,
        fetch_method="Выгрузка открытых наборов данных по госзакупкам в формате CSV/XML",
        unavailability_reason="Коннектор не реализован — требуется разбор конкретных наборов данных",
    ),
    dict(
        code="tenderplan",
        name="Тендерплан",
        source_type=SourceType.COMMERCIAL_PLATFORM,
        status=SourceStatus.NOT_CONNECTED,
        fetch_method=None,
        unavailability_reason="Нет публичного API для выгрузки чужих закупок — коммерческий продукт конкурента",
    ),
    dict(
        code="kontur_zakupki",
        name="Контур.Закупки",
        source_type=SourceType.COMMERCIAL_PLATFORM,
        status=SourceStatus.NOT_CONNECTED,
        fetch_method=None,
        unavailability_reason="Нет публичного API для выгрузки чужих закупок — коммерческий продукт конкурента",
    ),
    dict(
        code="seldon",
        name="Seldon",
        source_type=SourceType.COMMERCIAL_PLATFORM,
        status=SourceStatus.NOT_CONNECTED,
        fetch_method=None,
        unavailability_reason="Нет публичного API для выгрузки чужих закупок — коммерческий продукт конкурента",
    ),
]


async def seed() -> None:
    async with async_session_maker() as session:
        for data in SOURCES:
            existing = await session.execute(select(TenderSource).where(TenderSource.code == data["code"]))
            if existing.scalar_one_or_none() is not None:
                continue
            session.add(TenderSource(**data))
        await session.commit()


if __name__ == "__main__":
    asyncio.run(seed())
    print("Источники засеяны.")
