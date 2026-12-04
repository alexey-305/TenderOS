"""add explicit unknown tender status

Revision ID: d0e1f2a3b4c5
Revises: 0a1b2c3d4e5f
Create Date: 2026-12-03
"""
from typing import Sequence, Union

from alembic import op

revision: str = "d0e1f2a3b4c5"
down_revision: Union[str, None] = "0a1b2c3d4e5f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TYPE tender_status ADD VALUE IF NOT EXISTS 'unknown'")


def downgrade() -> None:
    # PostgreSQL does not support removing a value from a native ENUM safely.
    # Keep the value in the database; application rollback stops emitting it.
    pass
