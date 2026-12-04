"""tender_sources.last_polled_at/last_success_at -> timestamptz

Исправление реального бага: эти две колонки были объявлены без
DateTime(timezone=True) и SQLAlchemy вывела из них обычный
TIMESTAMP WITHOUT TIME ZONE, в отличие от всех остальных временных колонок
в проекте. Раньше это было незаметно, потому что app/sync.py тоже писал
сюда naive datetime.utcnow(). После перехода всего проекта на
timezone-aware datetime.now(timezone.utc) (app/models/mixins.py:utcnow —
понадобилось для корректного сравнения Tender.created_at в мониторинге
поисковых шаблонов) запись в эти две naive-колонки стала падать с
asyncpg.exceptions.DataError. Обнаружено вживую через реальный
Celery sync_all_task.

Revision ID: c1a2b3d4e5f6
Revises: b842f6abb3f9
Create Date: 2026-11-19
"""

from __future__ import annotations

from alembic import op

revision: str = "c1a2b3d4e5f6"
down_revision: str | None = "b842f6abb3f9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # USING ... AT TIME ZONE 'UTC' — существующие значения трактуются как
    # уже-UTC (так их и писал prежний код), а не как локальное время сервера.
    op.execute(
        "ALTER TABLE tender_sources "
        "ALTER COLUMN last_polled_at TYPE TIMESTAMP WITH TIME ZONE "
        "USING last_polled_at AT TIME ZONE 'UTC'"
    )
    op.execute(
        "ALTER TABLE tender_sources "
        "ALTER COLUMN last_success_at TYPE TIMESTAMP WITH TIME ZONE "
        "USING last_success_at AT TIME ZONE 'UTC'"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE tender_sources "
        "ALTER COLUMN last_polled_at TYPE TIMESTAMP WITHOUT TIME ZONE "
        "USING last_polled_at AT TIME ZONE 'UTC'"
    )
    op.execute(
        "ALTER TABLE tender_sources "
        "ALTER COLUMN last_success_at TYPE TIMESTAMP WITHOUT TIME ZONE "
        "USING last_success_at AT TIME ZONE 'UTC'"
    )
