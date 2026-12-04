from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool

from app.config import get_settings

settings = get_settings()

engine = create_async_engine(settings.database_url, echo=False, future=True)
async_session_maker = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_maker() as session:
        yield session


@asynccontextmanager
async def fresh_session() -> AsyncGenerator[AsyncSession, None]:
    """
    Отдельный engine (NullPool) на один вызов, уничтожается по выходу.

    Нужен для Celery: воркер — долгоживущий процесс, и каждая задача (п.8 ТЗ)
    оборачивает async-код в свой собственный asyncio.run(), то есть создаёт
    новый event loop на каждый вызов. Общий `engine`/`async_session_maker`
    выше создаётся один раз при импорте модуля и привязывает пул соединений
    asyncpg к loop'у первого использования — второй вызов задачи в том же
    процессе падает с "Future <...> attached to a different loop" (проверено
    эмпирически на реальном Celery-воркере: первая задача отрабатывает,
    вторая — нет). Обычный HTTP-путь (uvicorn, один долгоживущий event loop
    на весь процесс) продолжает использовать async_session_maker как раньше —
    там этой проблемы нет и создавать engine на каждый запрос не нужно.
    """
    fresh_engine = create_async_engine(settings.database_url, echo=False, future=True, poolclass=NullPool)
    session_maker = async_sessionmaker(fresh_engine, expire_on_commit=False, class_=AsyncSession)
    try:
        async with session_maker() as session:
            yield session
    finally:
        await fresh_engine.dispose()
