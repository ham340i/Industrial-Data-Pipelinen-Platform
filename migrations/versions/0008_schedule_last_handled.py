# AI contribution: 50% or more AI-generated
"""Record when the background runner last handled each schedule (#129).

Revision ID: 0008
Revises: 0007
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Nullable, so existing rows need no backfill: a schedule the runner has
    # never handled counts from its own updated_at instead.
    with op.batch_alter_table("schedules") as batch:
        batch.add_column(sa.Column("last_handled_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("schedules") as batch:
        batch.drop_column("last_handled_at")
