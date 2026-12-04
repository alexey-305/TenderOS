"""add explicit national regime certainty and legal basis

Revision ID: 5f6a7b8c9d0e
Revises: 4e5f6a7b8c9d
Create Date: 2026-12-03
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "5f6a7b8c9d0e"
down_revision: Union[str, None] = "4e5f6a7b8c9d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("tenders", sa.Column("national_regime_known", sa.Boolean(), nullable=True))
    op.add_column("tenders", sa.Column("national_regime_basis", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("tenders", "national_regime_basis")
    op.drop_column("tenders", "national_regime_known")
