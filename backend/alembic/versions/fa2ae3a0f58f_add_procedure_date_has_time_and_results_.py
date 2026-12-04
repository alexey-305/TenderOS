"""add procedure_date_has_time and results_date_has_time to tenders

Revision ID: fa2ae3a0f58f
Revises: b1c2d3e4f5a6
Create Date: 2026-11-28 09:57:11.025798

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'fa2ae3a0f58f'
down_revision: Union[str, None] = 'b1c2d3e4f5a6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Ручная правка автогенерированного кода: таблица tenders уже содержит
    # реальные строки (900+ записей на машине пользователя), поэтому
    # NOT NULL колонку нельзя добавлять без server_default — иначе ALTER
    # TABLE упадёт на существующих строках. server_default=true полностью
    # соответствует Python-default=True в модели (см. app/models/tender.py):
    # для уже существующих записей (созданных до появления различия
    # "дата+время" vs "только дата") считаем, что раньше хранимое значение
    # трактовалось как настоящее время — это не меняет их поведение задним
    # числом, как и задумано в комментарии к модели.
    op.add_column(
        'tenders',
        sa.Column('procedure_date_has_time', sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column(
        'tenders',
        sa.Column('results_date_has_time', sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    # server_default убираем после заполнения существующих строк — модель
    # и так проставляет default=True на уровне Python при вставке новых
    # записей через ORM; серверный default больше не нужен и может
    # маскировать будущие баги (забытое поле в INSERT молча получит True).
    op.alter_column('tenders', 'procedure_date_has_time', server_default=None)
    op.alter_column('tenders', 'results_date_has_time', server_default=None)


def downgrade() -> None:
    op.drop_column('tenders', 'results_date_has_time')
    op.drop_column('tenders', 'procedure_date_has_time')
