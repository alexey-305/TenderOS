"""accounts.enabled_workboard_tabs

Настраиваемые верхние вкладки рабочей доски (п.11 ТЗ) — какие из трёх
(подача заявок/аукцион/подписание контракта) аккаунт хочет видеть.

Revision ID: d2e3f4a5b6c7
Revises: c1a2b3d4e5f6
Create Date: 2026-11-22
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision: str = "d2e3f4a5b6c7"
down_revision: str | None = "c1a2b3d4e5f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "accounts",
        sa.Column(
            "enabled_workboard_tabs",
            sa.JSON(),
            nullable=False,
            server_default='["applications", "auction", "contract"]',
        ),
    )


def downgrade() -> None:
    op.drop_column("accounts", "enabled_workboard_tabs")
