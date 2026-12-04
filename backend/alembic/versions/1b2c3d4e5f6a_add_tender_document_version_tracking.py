"""add tender document version tracking

Revision ID: 1b2c3d4e5f6a
Revises: 0a1b2c3d4e5f
Create Date: 2026-12-03
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "1b2c3d4e5f6a"
down_revision: Union[str, None] = "0a1b2c3d4e5f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("tender_documents", sa.Column("version_number", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("tender_documents", sa.Column("previous_version_id", sa.Uuid(), nullable=True))
    op.add_column("tender_documents", sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column("tender_documents", sa.Column("content_sha256", sa.String(length=64), nullable=True))
    op.add_column("tender_documents", sa.Column("source_file_size", sa.Integer(), nullable=True))
    op.add_column("tender_documents", sa.Column("source_document_date", sa.String(length=128), nullable=True))
    op.add_column("tender_documents", sa.Column("source_description", sa.Text(), nullable=True))
    op.create_foreign_key(
        "fk_tender_documents_previous_version_id",
        "tender_documents",
        "tender_documents",
        ["previous_version_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_tender_documents_tender_current",
        "tender_documents",
        ["tender_id", "is_current"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_tender_documents_tender_current", table_name="tender_documents")
    op.drop_constraint("fk_tender_documents_previous_version_id", "tender_documents", type_="foreignkey")
    op.drop_column("tender_documents", "source_description")
    op.drop_column("tender_documents", "source_document_date")
    op.drop_column("tender_documents", "source_file_size")
    op.drop_column("tender_documents", "content_sha256")
    op.drop_column("tender_documents", "is_current")
    op.drop_column("tender_documents", "previous_version_id")
    op.drop_column("tender_documents", "version_number")
