"""merge document-processing and procurement migration heads

Revision ID: 5a6b7c8d9e0f
Revises: 2b3c4d5e6f7a, 4f5a6b7c8d9e
Create Date: 2026-12-04
"""
from typing import Sequence, Union

revision: str = "5a6b7c8d9e0f"
down_revision: Union[str, Sequence[str], None] = ("2b3c4d5e6f7a", "4f5a6b7c8d9e")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
