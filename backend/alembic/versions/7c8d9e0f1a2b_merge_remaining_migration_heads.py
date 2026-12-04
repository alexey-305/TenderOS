"""Merge the remaining TenderOS migration heads.

Revision ID: 7c8d9e0f1a2b
Revises: 5a6b7c8d9e0f, d1e2f3a4b5c6
Create Date: 2026-12-04
"""
from typing import Sequence, Union

revision: str = "7c8d9e0f1a2b"
down_revision: Union[str, Sequence[str], None] = ("5a6b7c8d9e0f", "d1e2f3a4b5c6")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
