"""create account-scoped tender favorites

Revision ID: e8f9a0b1c2d3
Revises: d7e8f9a0b1c2
Create Date: 2026-12-03
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "e8f9a0b1c2d3"
down_revision: Union[str, None] = "d7e8f9a0b1c2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "tender_favorites",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("tender_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tender_id"], ["tenders.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("account_id", "tender_id", name="uq_tender_favorite_account_tender"),
    )
    op.create_index("ix_tender_favorites_account_id", "tender_favorites", ["account_id"])
    op.create_index("ix_tender_favorites_tender_id", "tender_favorites", ["tender_id"])


def downgrade() -> None:
    op.drop_index("ix_tender_favorites_tender_id", table_name="tender_favorites")
    op.drop_index("ix_tender_favorites_account_id", table_name="tender_favorites")
    op.drop_table("tender_favorites")
