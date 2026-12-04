"""
SaaS-аккаунт пользователя системы (не путать с Organization — той, что является
заказчиком/поставщиком в закупках). Назван Account, а не Organization, как в
ТЗ (там это OrganizationAccount), чтобы не путать "организацию в закупке" и
"организацию-клиента сервиса" — это разные сущности с разным жизненным циклом.
"""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.enums import AccountRole
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin, pg_enum

# Три верхние вкладки рабочей доски (п.11 ТЗ, по образцу Тендервин): пользователь
# сам решает в настройках, какие вкладки показывать — это предпочтение аккаунта,
# а не что-то системно обязательное, поэтому хранится как обычный список кодов,
# а не отдельная таблица/enum в БД (расширять набор вкладок — не миграция).
DEFAULT_WORKBOARD_TABS = ["applications", "auction", "contract"]

# Статусы, которые пользователь может быстро проставить тендеру прямо из
# карточки в правой колонке рабочего пространства (выпадающий список вместо
# звёздочки избранного). "new"/"review" сознательно исключены из этого
# списка по просьбе пользователя (статусы "Новая"/"Рассматривается" больше
# не нужны ни в настройках, ни в статичном канбане) — сами значения остаются
# в enum WorkboardStatus (см. app/models/enums.py) для безопасной обратной
# совместимости со старыми строками, но приложение их больше нигде не
# показывает и не присваивает (см. миграцию f4a5b6c7d8e9, переносящую
# существующие записи с этими статусами на "analysis").
# Какие статусы показывать и какого они цвета — предпочтение аккаунта,
# настраивается на странице "Настройки", без миграции при изменении набора.
DEFAULT_QUICK_STATUSES = [
    "analysis", "approval", "preparing_bid", "submitted", "won", "lost", "declined",
]

# Цвет на каждый статус — подсвечивает строку тендера в среднем столбце
# после смены статуса. Палитра по умолчанию подобрана так, чтобы каждый
# статус был визуально различим.
DEFAULT_STATUS_COLORS = {
    "analysis": "#8b5cf6",
    "approval": "#f59e0b",
    "preparing_bid": "#f97316",
    "submitted": "#06b6d4",
    "won": "#22c55e",
    "lost": "#ef4444",
    "declined": "#64748b",
}


class Account(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "accounts"

    name: Mapped[str] = mapped_column(String(255))
    plan: Mapped[str] = mapped_column(String(64), default="trial")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    enabled_workboard_tabs: Mapped[list[str]] = mapped_column(
        JSON, default=lambda: list(DEFAULT_WORKBOARD_TABS)
    )
    enabled_quick_statuses: Mapped[list[str]] = mapped_column(
        JSON, default=lambda: list(DEFAULT_QUICK_STATUSES)
    )
    status_colors: Mapped[dict[str, str]] = mapped_column(
        JSON, default=lambda: dict(DEFAULT_STATUS_COLORS)
    )

    # Email-уведомления (правки пользователя, раздел 3): "включение/отключение,
    # время отправки, периодичность отправки" — по образцу Контур.Экстерн.
    # notification_time — "HH:MM" по часовому поясу Europe/Moscow (тому же,
    # что уже используется в celery_app.py для всего планировщика проекта —
    # никакого отдельного пояса на аккаунт не заводим, пока не попросили).
    # notification_frequency_days — раз в сколько дней слать дайджест (1 —
    # ежедневно, как явно указано в п.3.1/3.2 ТЗ по умолчанию).
    notifications_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    notification_time: Mapped[str] = mapped_column(String(5), default="09:00")
    notification_frequency_days: Mapped[int] = mapped_column(Integer, default=1)
    # Когда реально ушёл последний дайджест — защита от повторной отправки
    # одинаковых уведомлений (п.9 ТЗ): без этого поля параллельный/повторный
    # прогон Celery-задачи в то же окно времени отправил бы дубликат.
    last_digest_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    members: Mapped[list["AccountMember"]] = relationship(
        back_populates="account", cascade="all, delete-orphan"
    )


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    hashed_password: Mapped[str] = mapped_column(String(255))
    full_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    memberships: Mapped[list["AccountMember"]] = relationship(back_populates="user")


class AccountMember(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Связь пользователь-аккаунт с ролью — основа изоляции данных между организациями (п.17)."""

    __tablename__ = "account_members"
    __table_args__ = (UniqueConstraint("account_id", "user_id", name="uq_account_member"),)

    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"))
    account: Mapped[Account] = relationship(back_populates="members")

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    user: Mapped[User] = relationship(back_populates="memberships")

    role: Mapped[AccountRole] = mapped_column(pg_enum(AccountRole, "account_role"), default=AccountRole.MEMBER)
