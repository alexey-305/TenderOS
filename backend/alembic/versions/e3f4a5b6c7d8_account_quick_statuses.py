"""accounts.enabled_quick_statuses, accounts.status_colors

Быстрый выпадающий список статуса в карточке закупки (правая колонка
рабочего пространства) — какие статусы в нём показывать и какого цвета
каждый (подсвечивает строку тендера в среднем столбце).

Revision ID: e3f4a5b6c7d8
Revises: d2e3f4a5b6c7
Create Date: 2026-11-23
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision: str = "e3f4a5b6c7d8"
down_revision: str | None = "d2e3f4a5b6c7"
branch_labels = None
depends_on = None

_DEFAULT_STATUSES = (
    '["new", "review", "analysis", "approval", "preparing_bid", "submitted", "won", "lost", "declined"]'
)
_DEFAULT_COLORS = (
    '{"new": "#94a3b8", "review": "#3b82f6", "analysis": "#8b5cf6", "approval": "#f59e0b", '
    '"preparing_bid": "#f97316", "submitted": "#06b6d4", "won": "#22c55e", "lost": "#ef4444", '
    '"declined": "#64748b"}'
)


def upgrade() -> None:
    op.add_column(
        "accounts",
        sa.Column("enabled_quick_statuses", sa.JSON(), nullable=False, server_default=_DEFAULT_STATUSES),
    )
    op.add_column(
        "accounts",
        sa.Column("status_colors", sa.JSON(), nullable=False, server_default=_DEFAULT_COLORS),
    )


def downgrade() -> None:
    op.drop_column("accounts", "status_colors")
    op.drop_column("accounts", "enabled_quick_statuses")
