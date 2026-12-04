"""add structured tender fields for search filters

Revision ID: c6d7e8f9a0b1
Revises: fa2ae3a0f58f
Create Date: 2026-12-03
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "c6d7e8f9a0b1"
down_revision: Union[str, None] = "0d59726a6329"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("tenders", sa.Column("bid_security_required", sa.Boolean(), nullable=True))
    op.add_column("tenders", sa.Column("contract_security_required", sa.Boolean(), nullable=True))
    op.add_column("tenders", sa.Column("advance_percent", sa.Numeric(7, 3), nullable=True))
    op.add_column("tenders", sa.Column("sme_only", sa.Boolean(), nullable=True))
    op.add_column("tenders", sa.Column("national_regime", sa.JSON(), nullable=True))
    op.add_column("tenders", sa.Column("delivery_region", sa.String(length=255), nullable=True))
    op.add_column("tenders", sa.Column("payment_terms", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("tenders", "payment_terms")
    op.drop_column("tenders", "delivery_region")
    op.drop_column("tenders", "national_regime")
    op.drop_column("tenders", "sme_only")
    op.drop_column("tenders", "advance_percent")
    op.drop_column("tenders", "contract_security_required")
    op.drop_column("tenders", "bid_security_required")
