"""Keep every submission and allow a teacher to request corrections."""

from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def set_status_constraint(values):
    op.drop_constraint("ck_submissions_status", "submissions", type_="check")
    op.create_check_constraint("ck_submissions_status", "submissions", f"status IN ({values})")


def upgrade():
    op.drop_constraint("uq_submissions_homework_id", "submissions", type_="unique")
    op.create_index("ix_submissions_homework_id", "submissions", ["homework_id"])
    set_status_constraint("'submitted', 'reviewed', 'returned'")


def downgrade():
    blocked = op.get_bind().scalar(sa.text("""
        SELECT EXISTS (SELECT 1 FROM submissions WHERE status = 'returned')
            OR EXISTS (SELECT 1 FROM submissions GROUP BY homework_id HAVING count(*) > 1)
    """))
    if blocked:
        raise RuntimeError("Откат невозможен без потери истории решений.")
    set_status_constraint("'submitted', 'reviewed'")
    op.create_unique_constraint("uq_submissions_homework_id", "submissions", ["homework_id"])
    op.drop_index("ix_submissions_homework_id", table_name="submissions")
