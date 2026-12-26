"""Add homework and text submissions."""

from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "homeworks",
        sa.Column("id", sa.Integer(), sa.Identity(), primary_key=True),
        sa.Column("lesson_id", sa.Integer(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("deadline", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["lesson_id"], ["lessons.id"], name="fk_homeworks_lesson_id", ondelete="RESTRICT"
        ),
    )
    op.create_index("ix_homeworks_lesson_id", "homeworks", ["lesson_id"])
    op.create_table(
        "submissions",
        sa.Column("id", sa.Integer(), sa.Identity(), primary_key=True),
        sa.Column("homework_id", sa.Integer(), nullable=False),
        sa.Column("answer_text", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="submitted", nullable=False),
        sa.Column("teacher_comment", sa.Text(), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["homework_id"], ["homeworks.id"], name="fk_submissions_homework_id", ondelete="RESTRICT"
        ),
        sa.UniqueConstraint("homework_id", name="uq_submissions_homework_id"),
        sa.CheckConstraint("status IN ('submitted', 'reviewed')", name="ck_submissions_status"),
    )


def downgrade() -> None:
    op.drop_table("submissions")
    op.drop_table("homeworks")
