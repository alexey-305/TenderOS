"""Сохраняет структуру протоколов ЕИС 223-ФЗ и ключ документа-источника.

Revision ID: f1e2d3c4b5a6
Revises: e1f2a3b4c5d6
Create Date: 2026-12-04
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "f1e2d3c4b5a6"
down_revision = "e1f2a3b4c5d6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tender_protocols", sa.Column("source_document_type", sa.String(length=128), nullable=True))
    op.add_column("tender_protocols", sa.Column("source_document_guid", sa.String(length=64), nullable=True))
    op.add_column("tender_protocols", sa.Column("source_type_code", sa.String(length=32), nullable=True))
    op.add_column("tender_protocols", sa.Column("source_type_name", sa.String(length=512), nullable=True))
    op.add_column("tender_protocols", sa.Column("cancellation_reason", sa.Text(), nullable=True))
    op.add_column("tender_protocols", sa.Column("cancellation_date", sa.DateTime(timezone=True), nullable=True))
    op.add_column("tender_protocols", sa.Column("attachments", sa.JSON(), nullable=True))
    op.add_column("tender_protocols", sa.Column("lots", sa.JSON(), nullable=True))
    op.add_column("tender_protocols", sa.Column("raw_data", sa.JSON(), nullable=True))
    op.create_unique_constraint(
        "uq_tender_protocol_source_guid",
        "tender_protocols",
        ["tender_id", "source_document_guid"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_tender_protocol_source_guid", "tender_protocols", type_="unique")
    for column in (
        "raw_data", "lots", "attachments", "cancellation_reason",
        "cancellation_date", "source_type_name", "source_type_code", "source_document_guid",
        "source_document_type",
    ):
        op.drop_column("tender_protocols", column)
