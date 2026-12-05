"""Store EIS protocols before their tender is available.

Revision ID: 1b2c3d4e5f70
Revises: 0a1b2c3d4e5f
Create Date: 2026-12-05
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "1b2c3d4e5f70"
down_revision: Union[str, Sequence[str], None] = "0a1b2c3d4e5f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "unmatched_protocols",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("source_code", sa.String(32), nullable=False),
        sa.Column("purchase_number", sa.String(128), nullable=True),
        sa.Column("source_document_guid", sa.String(64), nullable=True),
        sa.Column("source_type_code", sa.String(32), nullable=True),
        sa.Column("protocol_number", sa.String(64), nullable=True),
        sa.Column("protocol_type", sa.String(128), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("identity_hash", sa.String(64), nullable=False),
        sa.Column("raw_data", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.UniqueConstraint("source_code", "identity_hash", name="uq_unmatched_protocol_source_hash"),
    )
    op.create_index("ix_unmatched_protocols_source_code", "unmatched_protocols", ["source_code"])
    op.create_index("ix_unmatched_protocols_purchase_number", "unmatched_protocols", ["purchase_number"])
    op.create_index("ix_unmatched_protocols_source_document_guid", "unmatched_protocols", ["source_document_guid"])


def downgrade() -> None:
    op.drop_index("ix_unmatched_protocols_source_document_guid", table_name="unmatched_protocols")
    op.drop_index("ix_unmatched_protocols_purchase_number", table_name="unmatched_protocols")
    op.drop_index("ix_unmatched_protocols_source_code", table_name="unmatched_protocols")
    op.drop_table("unmatched_protocols")
