"""
Схема для ИИ-анализа документации (раздел 14 ТЗ). Сама логика анализа — отдельный
AI Service, появится на Этапе 12; здесь только хранение результатов, чтобы не
терять историю и версию модели, которой получен каждый отчёт.
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, JSON, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.mixins import UUIDPrimaryKeyMixin, utcnow


class AIReport(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "ai_reports"

    tender_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenders.id"))
    # New reports are always scoped to the SaaS account. Nullable only for
    # legacy rows created before account isolation was introduced; API queries
    # never return those unscoped legacy reports.
    account_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("accounts.id"), nullable=True)

    model_provider: Mapped[str] = mapped_column(String(64))
    model_version: Mapped[str] = mapped_column(String(128))

    # Структурированный результат; каждое поле обязано нести ссылку на документ/
    # фрагмент-источник (п.14 "критически важно") — формат фиксируется на Этапе 12
    # в Pydantic-схеме AI Service, здесь хранится как есть.
    structured_result: Mapped[dict] = mapped_column(JSON)

    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    messages: Mapped[list["AIChatMessage"]] = relationship(
        back_populates="report", cascade="all, delete-orphan"
    )


class AIChatMessage(UUIDPrimaryKeyMixin, Base):
    """Чат с ИИ по конкретной закупке — привязан к отчёту, на основе которого ведётся диалог."""

    __tablename__ = "ai_chat_messages"

    report_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ai_reports.id"))
    report: Mapped[AIReport] = relationship(back_populates="messages")

    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    role: Mapped[str] = mapped_column(String(16))  # "user" | "assistant"
    content: Mapped[str] = mapped_column(Text)
    citations: Mapped[list[dict] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
