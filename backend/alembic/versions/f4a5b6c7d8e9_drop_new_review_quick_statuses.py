"""Статусы "Новая"/"Рассматривается" больше не используются

Пользователь попросил убрать статусы "Новая" и "Рассматривается" из всех
мест — настроек, статичного канбана и выпадающего списка в карточке. Сами
значения остаются допустимыми в enum workboard_status в БД (убирать их оттуда
значит пересоздавать весь enum-тип ради косметической правки — риск, которого
можно избежать), но:

1. Любая существующая запись saved_tenders с этими статусами переносится на
   "analysis" (первый оставшийся статус стадии "Подача заявок") — честно,
   без искусственного "скрытия" данных в недостижимом статусе.
2. Из accounts.enabled_quick_statuses и accounts.status_colors (JSON-колонки
   без схемы на уровне БД) эти два кода вычищаются построчно в Python —
   `json`-тип Postgres не поддерживает jsonb-операторы удаления ключей.

Revision ID: f4a5b6c7d8e9
Revises: e3f4a5b6c7d8
Create Date: 2026-11-23
"""

from __future__ import annotations

import json

from alembic import op
import sqlalchemy as sa

revision: str = "f4a5b6c7d8e9"
down_revision: str | None = "e3f4a5b6c7d8"
branch_labels = None
depends_on = None

_REMOVED = ("new", "review")


def upgrade() -> None:
    bind = op.get_bind()

    bind.execute(
        sa.text("UPDATE saved_tenders SET status = 'analysis' WHERE status IN ('new', 'review')")
    )

    rows = bind.execute(sa.text("SELECT id, enabled_quick_statuses, status_colors FROM accounts")).fetchall()
    for row in rows:
        statuses = row.enabled_quick_statuses or []
        colors = row.status_colors or {}
        new_statuses = [s for s in statuses if s not in _REMOVED]
        new_colors = {k: v for k, v in colors.items() if k not in _REMOVED}
        if new_statuses == statuses and new_colors == colors:
            continue
        # Если после чистки список статусов опустел (например, был настроен
        # только на "new"/"review") — возвращаем честный дефолт, а не пустой
        # список, который на фронте означал бы "ничего нельзя выбрать".
        if not new_statuses:
            new_statuses = ["analysis", "approval", "preparing_bid", "submitted", "won", "lost", "declined"]
        bind.execute(
            sa.text("UPDATE accounts SET enabled_quick_statuses = :statuses, status_colors = :colors WHERE id = :id"),
            {"statuses": json.dumps(new_statuses), "colors": json.dumps(new_colors), "id": row.id},
        )


def downgrade() -> None:
    # Откат невозможен содержательно — какие именно записи раньше были
    # "new"/"review" уже не восстановить. Оставляем как есть (no-op), это
    # честнее, чем притворяться, что откат что-то возвращает.
    pass
