"""Протоколы: состав комиссии и построчные заявки

Добавляет tender_protocols.commission_members и tender_protocols.applications
(JSON) — подтверждено реальным протоколом epProtocolEF2020Final (44-ФЗ,
электронный аукцион), скачанным через getDocsByOrgRegion с
documentType44=epProtocolEF2020Final (код подтверждён официальным
справочником nsiDocumentTypes, isDistributedPublicly=true), 2026-11-25.
Участники в этом документе анонимны (appNumber, без названия/ИНН
организации) — поэтому не кладём их в tender_participants (там
organization_id обязателен), а храним как JSON, без домысливания
отсутствующих полей.

Revision ID: b1c2d3e4f5a6
Revises: a7b8c9d0e1f2
Create Date: 2026-11-25
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b1c2d3e4f5a6"
down_revision = "a7b8c9d0e1f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tender_protocols", sa.Column("commission_members", sa.JSON(), nullable=True))
    op.add_column("tender_protocols", sa.Column("applications", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("tender_protocols", "applications")
    op.drop_column("tender_protocols", "commission_members")
