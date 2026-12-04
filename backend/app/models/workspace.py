import uuid
from datetime import date, datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.enums import NotificationChannel, WorkboardStatus
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin, pg_enum, utcnow


class SearchTemplate(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Сохранённый поисковый шаблон с мониторингом новых закупок (раздел 10 ТЗ)."""

    __tablename__ = "search_templates"

    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"))
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)

    name: Mapped[str] = mapped_column(String(255))
    filters: Mapped[dict] = mapped_column(JSON, default=dict)
    is_monitoring_active: Mapped[bool] = mapped_column(Boolean, default=True)

    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_found_count: Mapped[int] = mapped_column(Integer, default=0)




class TenderFavorite(UUIDPrimaryKeyMixin, Base):
    """Персональное избранное закупок внутри SaaS-аккаунта."""

    __tablename__ = "tender_favorites"
    __table_args__ = (
        UniqueConstraint("account_id", "tender_id", name="uq_tender_favorite_account_tender"),
    )

    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    tender_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenders.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SavedTender(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Рабочая карточка закупки на канбан-доске аккаунта (раздел 11 ТЗ)."""

    __tablename__ = "saved_tenders"

    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"))
    tender_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenders.id"))
    tender: Mapped["Tender"] = relationship()  # noqa: F821 — без back_populates: Tender не хранит список по всем аккаунтам

    # "Новая"/"Рассматривается" больше не используются (см. миграцию
    # f4a5b6c7d8e9) — новая карточка сразу попадает в первый оставшийся
    # статус стадии "Подача заявок".
    status: Mapped[WorkboardStatus] = mapped_column(
        pg_enum(WorkboardStatus, "workboard_status"), default=WorkboardStatus.ANALYSIS
    )
    assigned_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    labels: Mapped[list[str]] = mapped_column(JSON, default=list)
    is_hidden: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)

    comments: Mapped[list["Comment"]] = relationship(back_populates="saved_tender", cascade="all, delete-orphan")
    tasks: Mapped[list["Task"]] = relationship(back_populates="saved_tender", cascade="all, delete-orphan")


class Comment(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "comments"

    saved_tender_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("saved_tenders.id"))
    saved_tender: Mapped[SavedTender] = relationship(back_populates="comments")

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Task(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "tasks"

    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"))
    saved_tender_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("saved_tenders.id"), nullable=True)
    saved_tender: Mapped[SavedTender | None] = relationship(back_populates="tasks")

    title: Mapped[str] = mapped_column(String(512))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    assigned_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    due_date: Mapped[date | None] = mapped_column(nullable=True)
    is_done: Mapped[bool] = mapped_column(Boolean, default=False)


class Notification(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "notifications"

    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    channel: Mapped[NotificationChannel] = mapped_column(
        pg_enum(NotificationChannel, "notification_channel"), default=NotificationChannel.INTERNAL
    )

    title: Mapped[str] = mapped_column(String(512))
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    related_tender_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("tenders.id"), nullable=True)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
