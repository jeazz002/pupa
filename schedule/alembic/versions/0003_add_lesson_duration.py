"""Add a duration in minutes to lessons."""

from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "lessons",
        sa.Column("duration_minutes", sa.Integer(), server_default="60", nullable=False),
    )
    op.create_check_constraint(
        "ck_lessons_duration_minutes", "lessons", "duration_minutes BETWEEN 15 AND 240"
    )


def downgrade() -> None:
    op.drop_constraint("ck_lessons_duration_minutes", "lessons", type_="check")
    op.drop_column("lessons", "duration_minutes")
