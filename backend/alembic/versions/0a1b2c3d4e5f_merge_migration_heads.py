"""merge independent migration branches

Revision ID: 0a1b2c3d4e5f
Revises: fa2ae3a0f58f, f9a0b1c2d3e4
Create Date: 2026-12-03
"""
from typing import Sequence, Union

revision: str = "0a1b2c3d4e5f"
down_revision: Union[str, Sequence[str], None] = ("fa2ae3a0f58f", "f9a0b1c2d3e4")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
