"""add independent guarantee and security percentage fields

Revision ID: f9a0b1c2d3e4
Revises: e8f9a0b1c2d3
Create Date: 2026-12-03
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "f9a0b1c2d3e4"
down_revision: Union[str, None] = "e8f9a0b1c2d3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("tenders", sa.Column("submission_start_date_has_time", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column("tenders", sa.Column("submission_end_date_has_time", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column("tenders", sa.Column("experience_required", sa.Boolean(), nullable=True))
    op.add_column("tenders", sa.Column("license_required", sa.Boolean(), nullable=True))
    op.add_column("tenders", sa.Column("additional_participant_requirements", sa.Boolean(), nullable=True))
    op.add_column("tenders", sa.Column("bid_security_percent", sa.Numeric(7, 3), nullable=True))
    op.add_column("tenders", sa.Column("contract_security_percent", sa.Numeric(7, 3), nullable=True))
    op.add_column("tenders", sa.Column("independent_guarantee_required", sa.Boolean(), nullable=True))
    op.add_column("tenders", sa.Column("bid_security_form", sa.Text(), nullable=True))
    op.add_column("tenders", sa.Column("contract_security_form", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("tenders", "submission_end_date_has_time")
    op.drop_column("tenders", "submission_start_date_has_time")
    op.drop_column("tenders", "additional_participant_requirements")
    op.drop_column("tenders", "license_required")
    op.drop_column("tenders", "experience_required")
    op.drop_column("tenders", "contract_security_form")
    op.drop_column("tenders", "bid_security_form")
    op.drop_column("tenders", "independent_guarantee_required")
    op.drop_column("tenders", "contract_security_percent")
    op.drop_column("tenders", "bid_security_percent")
