"""Track bounded document download and extraction retries.

Revision ID: 2c3d4e5f6071
Revises: 1b2c3d4e5f70
Create Date: 2026-12-05
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "2c3d4e5f6071"
down_revision: Union[str, Sequence[str], None] = "1b2c3d4e5f70"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "tender_documents",
        sa.Column("processing_attempts", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("tender_documents", "processing_attempts")
