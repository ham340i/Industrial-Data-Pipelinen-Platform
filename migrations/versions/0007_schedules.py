# AI contribution: 50% or more AI-generated
"""Store cron schedules per pipeline.

Revision ID: 0007
Revises: 0006
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "schedules",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("pipeline_id", sa.String(36), nullable=False),
        sa.Column("cron_expression", sa.String(255), nullable=False),
        sa.Column("time_zone", sa.String(64), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("missed_run_policy", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "missed_run_policy IN ('skip','run_once')",
            name=op.f("ck_schedules_missed_run_policy"),
        ),
        sa.CheckConstraint("enabled IN (0, 1)", name=op.f("ck_schedules_enabled")),
        sa.CheckConstraint(
            "length(trim(cron_expression)) > 0",
            name=op.f("ck_schedules_cron_expression"),
        ),
        sa.ForeignKeyConstraint(
            ["pipeline_id"],
            ["pipelines.id"],
            name=op.f("fk_schedules_pipeline_id_pipelines"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_schedules")),
        sa.UniqueConstraint(
            "pipeline_id",
            "cron_expression",
            "time_zone",
            name=op.f("uq_schedules_pipeline_id"),
        ),
    )
    op.create_index(op.f("ix_schedules_pipeline_id"), "schedules", ["pipeline_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_schedules_pipeline_id"), table_name="schedules")
    op.drop_table("schedules")
