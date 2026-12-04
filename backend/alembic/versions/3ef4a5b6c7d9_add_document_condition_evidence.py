"""Persist evidence excerpts for structured document conditions."""
from alembic import op
import sqlalchemy as sa


revision = "3ef4a5b6c7d9"
down_revision = "2dea46fb8c31"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tender_documents",
        sa.Column("conditions_evidence", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("tender_documents", "conditions_evidence")
