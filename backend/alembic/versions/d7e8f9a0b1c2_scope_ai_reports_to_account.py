"""scope AI reports to SaaS accounts

Revision ID: d7e8f9a0b1c2
Revises: c6d7e8f9a0b1
Create Date: 2026-12-03
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "d7e8f9a0b1c2"
down_revision: Union[str, None] = "c6d7e8f9a0b1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Legacy reports have no reliable owner; leave account_id NULL and hide
    # them from account-scoped API queries rather than assigning them wrongly.
    op.add_column("ai_reports", sa.Column("account_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_ai_reports_account_id_accounts",
        "ai_reports",
        "accounts",
        ["account_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index("ix_ai_reports_account_id", "ai_reports", ["account_id"])


def downgrade() -> None:
    op.drop_index("ix_ai_reports_account_id", table_name="ai_reports")
    op.drop_constraint("fk_ai_reports_account_id_accounts", "ai_reports", type_="foreignkey")
    op.drop_column("ai_reports", "account_id")
