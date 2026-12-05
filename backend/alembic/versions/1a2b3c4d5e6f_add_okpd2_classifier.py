"""Add the full hierarchical OKPD2 classifier.

Revision ID: 1a2b3c4d5e6f
Revises: 3ef4a5b6c7d9
Create Date: 2026-12-05
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "1a2b3c4d5e6f"
down_revision: Union[str, Sequence[str], None] = "3ef4a5b6c7d9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "okpd2_codes",
        sa.Column("code", sa.String(length=32), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("parent_code", sa.String(length=32), nullable=True),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("is_group", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("source_version", sa.String(length=128), nullable=True),
    )
    op.create_index("ix_okpd2_codes_name_search", "okpd2_codes", ["name"])
    op.create_index("ix_okpd2_codes_parent", "okpd2_codes", ["parent_code"])


def downgrade() -> None:
    op.drop_index("ix_okpd2_codes_parent", table_name="okpd2_codes")
    op.drop_index("ix_okpd2_codes_name_search", table_name="okpd2_codes")
    op.drop_table("okpd2_codes")
