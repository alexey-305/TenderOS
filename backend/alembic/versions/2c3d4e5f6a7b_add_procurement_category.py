"""add procurement category to tenders and lots

Revision ID: 2c3d4e5f6a7b
Revises: 1b2c3d4e5f6a
Create Date: 2026-12-03
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "2c3d4e5f6a7b"
down_revision: Union[str, None] = "1b2c3d4e5f6a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("tenders", sa.Column("procurement_category", sa.String(length=16), nullable=True))
    op.add_column("tender_lots", sa.Column("procurement_category", sa.String(length=16), nullable=True))


def downgrade() -> None:
    op.drop_column("tender_lots", "procurement_category")
    op.drop_column("tenders", "procurement_category")
