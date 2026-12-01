# AI contribution: 50% or more AI-generated
"""Persist column-rule outcomes alongside run telemetry.

Revision ID: 0006
Revises: 0005
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "run_quality_results",
        sa.Column("run_id", sa.String(36), nullable=False),
        sa.Column("node_id", sa.String(128), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("rule_id", sa.String(128), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("column_name", sa.String(), nullable=False),
        sa.Column("on_failure", sa.String(4), nullable=False),
        sa.Column("status", sa.String(8), nullable=False),
        sa.Column("passed_count", sa.Integer(), nullable=False),
        sa.Column("failed_count", sa.Integer(), nullable=False),
        sa.Column("row_indices", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("run_id", "node_id", "position"),
        sa.ForeignKeyConstraint(
            ("run_id", "node_id"),
            ("run_blocks.run_id", "run_blocks.node_id"),
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("run_id", "node_id", "rule_id"),
        sa.CheckConstraint("position >= 0", name="position"),
        sa.CheckConstraint("passed_count >= 0 AND failed_count >= 0", name="counts"),
        sa.CheckConstraint("on_failure IN ('warn','fail')", name="on_failure"),
        sa.CheckConstraint("status IN ('pass','warning','fail')", name="status"),
    )


def downgrade() -> None:
    op.drop_table("run_quality_results")
