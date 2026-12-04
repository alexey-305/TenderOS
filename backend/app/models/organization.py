"""
Organization объединяет сущности Customer и Supplier из ТЗ в одну таблицу.

Причина: одна и та же компания (один ИНН) часто выступает заказчиком в одних
закупках и поставщиком в других — раздельные таблицы Customer/Supplier
потребовали бы дублирования реквизитов и синхронизации при каждом обновлении
(прямое нарушение п.19 «отсутствие дублирования бизнес-логики»). Роль
организации в конкретной закупке фиксируется связью (Tender.customer,
Contract.supplier, TenderParticipant), а не типом записи.
"""

import uuid

from sqlalchemy import Boolean, Numeric, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.enums import OrganizationRole
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin, pg_enum


class Organization(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "organizations"

    inn: Mapped[str] = mapped_column(String(12), index=True)
    kpp: Mapped[str | None] = mapped_column(String(9), nullable=True)
    ogrn: Mapped[str | None] = mapped_column(String(15), nullable=True)
    name: Mapped[str] = mapped_column(String(512))
    full_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    role: Mapped[OrganizationRole] = mapped_column(
        pg_enum(OrganizationRole, "organization_role"), default=OrganizationRole.CUSTOMER
    )

    region: Mapped[str | None] = mapped_column(String(255), nullable=True)
    legal_address: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Производные показатели — заполняются аналитическим модулем (Этап 10-11),
    # пока отсутствуют источники для их честного расчёта.
    reliability_rating: Mapped[float | None] = mapped_column(Numeric(3, 2), nullable=True)
    is_tracked: Mapped[bool] = mapped_column(Boolean, default=False)

    tenders_as_customer: Mapped[list["Tender"]] = relationship(  # noqa: F821
        back_populates="customer", foreign_keys="Tender.customer_id"
    )


class ElectronicPlatform(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "electronic_platforms"

    name: Mapped[str] = mapped_column(String(255), unique=True)
    url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    has_public_api: Mapped[bool] = mapped_column(Boolean, default=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
