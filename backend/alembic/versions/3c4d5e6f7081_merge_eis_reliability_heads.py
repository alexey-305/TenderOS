"""Merge EIS reliability migrations with the current schema head.

Revision ID: 3c4d5e6f7081
Revises: 7c8d9e0f1a2b, 2c3d4e5f6071
Create Date: 2026-12-05
"""
from typing import Sequence, Union

revision: str = "3c4d5e6f7081"
down_revision: Union[str, Sequence[str], None] = ("7c8d9e0f1a2b", "2c3d4e5f6071", "1a2b3c4d5e6f")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
