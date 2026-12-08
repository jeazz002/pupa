"""Add a status to lessons."""

from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "lessons",
        sa.Column("status", sa.Text(), server_default="scheduled", nullable=False),
    )
    op.create_check_constraint(
        "ck_lessons_status", "lessons", "status IN ('scheduled', 'cancelled')"
    )


def downgrade() -> None:
    op.drop_constraint("ck_lessons_status", "lessons", type_="check")
    op.drop_column("lessons", "status")
