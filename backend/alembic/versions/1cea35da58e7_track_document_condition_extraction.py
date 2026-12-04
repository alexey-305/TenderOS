"""Track extraction of structured conditions from tender documents."""
from alembic import op
import sqlalchemy as sa


revision = "1cea35da58e7"
down_revision = "7c8d9e0f1a2b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tender_documents",
        sa.Column(
            "conditions_extracted",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("tender_documents", "conditions_extracted")
