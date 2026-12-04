"""Поля итогов и контактного лица закупки

Добавляет tenders.results_date (дата подведения итогов — отдельно от уже
существующей procedure_date, дата самой процедуры/торгов) и
tenders.contact_person/contact_phone/contact_email (контактное лицо
извещения). Подтверждено реальной страницей извещения ЕИС, присланной
пользователем 24.11.2026 (и для 44-ФЗ, и для 223-ФЗ) — секции "Информация о
процедуре закупки" и "Контактная информация". Коннектор ЕИС эти поля пока не
заполняет (нужен реальный XML для проверки точных имён тегов) — колонки
заводятся заранее, чтобы карточка была готова их отобразить.

Revision ID: a7b8c9d0e1f2
Revises: f4a5b6c7d8e9
Create Date: 2026-11-24
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "a7b8c9d0e1f2"
down_revision: str | None = "f4a5b6c7d8e9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tenders", sa.Column("results_date", sa.DateTime(timezone=True), nullable=True))
    op.add_column("tenders", sa.Column("contact_person", sa.String(length=255), nullable=True))
    op.add_column("tenders", sa.Column("contact_phone", sa.String(length=64), nullable=True))
    op.add_column("tenders", sa.Column("contact_email", sa.String(length=255), nullable=True))


def downgrade() -> None:
    op.drop_column("tenders", "contact_email")
    op.drop_column("tenders", "contact_phone")
    op.drop_column("tenders", "contact_person")
    op.drop_column("tenders", "results_date")
