"""Identify retries independently of the homework contents."""

from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("homeworks", sa.Column("request_key", sa.Text(), nullable=True))
    op.add_column("homeworks", sa.Column("request_hash", sa.Text(), nullable=True))
    op.create_unique_constraint("uq_homeworks_request_key", "homeworks", ["request_key"])


def downgrade():
    op.drop_constraint("uq_homeworks_request_key", "homeworks", type_="unique")
    op.drop_column("homeworks", "request_hash")
    op.drop_column("homeworks", "request_key")
