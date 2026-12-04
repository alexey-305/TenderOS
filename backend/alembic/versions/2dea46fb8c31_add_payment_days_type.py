"""Store whether extracted payment deadlines use working or calendar days."""
from alembic import op
import sqlalchemy as sa


revision = "2dea46fb8c31"
down_revision = "1cea35da58e7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tenders",
        sa.Column("payment_days_type", sa.String(length=16), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("tenders", "payment_days_type")
