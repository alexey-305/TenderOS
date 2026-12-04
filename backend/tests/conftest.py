"""
Тесты идут против настоящего PostgreSQL (см. docker-compose.yml /
backend/.env.example), не против SQLite-заглушки — модели используют
PostgreSQL-специфичные типы (UUID, ENUM), так что только реальный Postgres
показывает реальное поведение.

Каждый тест получает свой движок с NullPool (без переиспользования
соединений между тестами/event loop'ами pytest-asyncio) и собственную
транзакцию, которая откатывается по завершении — тестовые данные никогда
не остаются в базе.
"""

import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import get_settings
from app.models import TenderSource
from app.seed_sources import SOURCES


@pytest_asyncio.fixture
async def db_session():
    settings = get_settings()
    engine = create_async_engine(settings.database_url, poolclass=NullPool)

    connection = await engine.connect()
    transaction = await connection.begin()
    session = AsyncSession(bind=connection, expire_on_commit=False)

    # Реестр источников — часть стартовых данных приложения. Тесты дедупликации
    # работают с тем же контрактом, что и production sync, поэтому создаём
    # строки реестра внутри транзакции каждого теста.
    for source_data in SOURCES:
        existing = await session.execute(select(TenderSource.id).where(TenderSource.code == source_data["code"]))
        if existing.scalar_one_or_none() is None:
            session.add(TenderSource(**source_data))
    await session.flush()

    try:
        yield session
    finally:
        await session.close()
        await transaction.rollback()
        await connection.close()
        await engine.dispose()
