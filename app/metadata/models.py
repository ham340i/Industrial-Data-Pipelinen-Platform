# AI contribution: 50% or more AI-generated
"""SQLAlchemy 2 metadata entities with retained, versioned pipeline history."""

from __future__ import annotations

import copy
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    JSON,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    MetaData,
    String,
    UniqueConstraint,
    event,
    inspect,
)
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    mapped_column,
    relationship,
    validates,
)

from app.metadata.portable import PortableJSON, portable_definition


def new_id() -> str:
    return str(uuid4())


def utc_now() -> datetime:
    """SQLite stores naive timestamps; all values in this schema are UTC."""
    return datetime.now(UTC).replace(tzinfo=None)


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_name)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (
        CheckConstraint("length(trim(name)) BETWEEN 1 AND 128", name="name"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(128))
    workspace_root: Mapped[str | None] = mapped_column(String(4096), index=True)
    directory_name: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    pipelines: Mapped[list[Pipeline]] = relationship(back_populates="project")
    bindings: Mapped[list[WorkspaceBinding]] = relationship(back_populates="project")


class Pipeline(Base):
    __tablename__ = "pipelines"
    __table_args__ = (
        UniqueConstraint("project_id", "name"),
        CheckConstraint("length(trim(name)) BETWEEN 1 AND 128", name="name"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="RESTRICT"), index=True
    )
    name: Mapped[str] = mapped_column(String(128))
    directory_name: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    project: Mapped[Project] = relationship(back_populates="pipelines")
    revisions: Mapped[list[PipelineRevision]] = relationship(back_populates="pipeline")


class PipelineRevision(Base):
    __tablename__ = "pipeline_revisions"
    __table_args__ = (
        UniqueConstraint("pipeline_id", "revision"),
        CheckConstraint("revision > 0", name="revision"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    pipeline_id: Mapped[str] = mapped_column(
        ForeignKey("pipelines.id", ondelete="RESTRICT"), index=True
    )
    revision: Mapped[int]
    _definition: Mapped[dict[str, Any]] = mapped_column("definition", PortableJSON())
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    pipeline: Mapped[Pipeline] = relationship(back_populates="revisions")
    runs: Mapped[list[Run]] = relationship(back_populates="pipeline_revision")

    @property
    def definition(self) -> dict[str, Any]:
        """Export only the authoritative portable JSON, as a detached copy."""
        return copy.deepcopy(self._definition)

    @definition.setter
    def definition(self, value: dict[str, Any]) -> None:
        if inspect(self).persistent:
            raise ValueError("Persisted revisions are immutable; create a new revision")
        self._definition = portable_definition(value)


@event.listens_for(PipelineRevision, "before_update")
def reject_revision_update(
    mapper: object, connection: object, target: PipelineRevision
) -> None:
    state = inspect(target)
    if any(
        state.attrs[column.key].history.has_changes()
        for column in state.mapper.column_attrs
    ):
        raise ValueError("Persisted revisions are immutable; create a new revision")


class Schedule(Base):
    """When a pipeline should run. Times are wall-clock in ``time_zone`` (#152)."""

    __tablename__ = "schedules"
    __table_args__ = (
        # Two identical schedules would run the same pipeline twice at once.
        UniqueConstraint("pipeline_id", "cron_expression", "time_zone"),
        CheckConstraint(
            "missed_run_policy IN ('skip','run_once')", name="missed_run_policy"
        ),
        CheckConstraint("enabled IN (0, 1)", name="enabled"),
        CheckConstraint("length(trim(cron_expression)) > 0", name="cron_expression"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    pipeline_id: Mapped[str] = mapped_column(
        ForeignKey("pipelines.id", ondelete="RESTRICT"), index=True
    )
    cron_expression: Mapped[str] = mapped_column(String(255))
    time_zone: Mapped[str] = mapped_column(String(64))
    enabled: Mapped[bool]
    missed_run_policy: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(default=utc_now)
    # When the background runner last ran or skipped this schedule (#129).
    last_handled_at: Mapped[datetime | None]


class WorkspaceBinding(Base):
    """Private runtime resolution data; never included in a portable definition."""

    __tablename__ = "workspace_bindings"
    __table_args__ = (
        UniqueConstraint("project_id", "resource_id"),
        CheckConstraint("length(trim(resource_id)) > 0", name="resource_id"),
        CheckConstraint(
            "local_path IS NOT NULL OR secret_reference IS NOT NULL", name="target"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="RESTRICT"), index=True
    )
    resource_id: Mapped[str] = mapped_column(String(128))
    local_path: Mapped[str | None]
    secret_reference: Mapped[str | None]
    project: Mapped[Project] = relationship(back_populates="bindings")


class Run(Base):
    __tablename__ = "runs"
    __table_args__ = (
        CheckConstraint(
            "state IN ('queued','running','succeeded','failed','cancelled')",
            name="state",
        ),
        CheckConstraint("row_count IS NULL OR row_count >= 0", name="row_count"),
        CheckConstraint(
            "ended_at IS NULL OR (started_at IS NOT NULL AND ended_at >= started_at)",
            name="times",
        ),
        # No DB-level CHECK for duration_ms (see validates() below): adding one
        # requires Alembic to recreate this table on SQLite, which breaks on
        # populated workspaces (#27 migration review). Enforced in the ORM
        # instead.
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    pipeline_revision_id: Mapped[str] = mapped_column(
        ForeignKey("pipeline_revisions.id", ondelete="RESTRICT"), index=True
    )
    state: Mapped[str] = mapped_column(String(16), default="queued")
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    started_at: Mapped[datetime | None]
    ended_at: Mapped[datetime | None]
    row_count: Mapped[int | None]
    # Monotonic measurement; wall-clock timestamps can move backwards.
    duration_ms: Mapped[int | None]
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_reason: Mapped[str | None] = mapped_column(String(512))
    pipeline_revision: Mapped[PipelineRevision] = relationship(back_populates="runs")
    outputs: Mapped[list[OutputEndpoint]] = relationship(back_populates="run")
    blocks: Mapped[list[RunBlock]] = relationship(
        back_populates="run", order_by="RunBlock.position"
    )
    events: Mapped[list[RunEvent]] = relationship(
        back_populates="run", order_by="RunEvent.sequence"
    )

    @validates("duration_ms")
    def _validate_duration_ms(self, key: str, value: int | None) -> int | None:
        if value is not None and value < 0:
            raise ValueError("duration_ms must be non-negative")
        return value


class RunBlock(Base):
    """Per-node evidence. NULL row counts mean unknown, never zero (#27)."""

    __tablename__ = "run_blocks"
    __table_args__ = (
        UniqueConstraint("run_id", "node_id"),
        CheckConstraint(
            "state IN ('queued','running','completed','failed','skipped')",
            name="state",
        ),
        CheckConstraint("position >= 0", name="position"),
        CheckConstraint("rows_in IS NULL OR rows_in >= 0", name="rows_in"),
        CheckConstraint("rows_out IS NULL OR rows_out >= 0", name="rows_out"),
        CheckConstraint("duration_ms IS NULL OR duration_ms >= 0", name="duration"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="RESTRICT"), index=True
    )
    position: Mapped[int]
    node_id: Mapped[str] = mapped_column(String(128))
    block_id: Mapped[str] = mapped_column(String(128))
    block_version: Mapped[str] = mapped_column(String(32))
    state: Mapped[str] = mapped_column(String(16), default="queued")
    started_at: Mapped[datetime | None]
    ended_at: Mapped[datetime | None]
    duration_ms: Mapped[int | None]
    rows_in: Mapped[int | None]
    rows_out: Mapped[int | None]
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_reason: Mapped[str | None] = mapped_column(String(512))
    run: Mapped[Run] = relationship(back_populates="blocks")


class RunEvent(Base):
    """Append-only, redacted run log; never stores table values or config."""

    __tablename__ = "run_events"
    __table_args__ = (
        UniqueConstraint("run_id", "sequence"),
        CheckConstraint("sequence >= 0", name="sequence"),
        CheckConstraint("level IN ('info','warning','error')", name="level"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="RESTRICT"), index=True
    )
    sequence: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    level: Mapped[str] = mapped_column(String(16))
    node_id: Mapped[str | None] = mapped_column(String(128))
    kind: Mapped[str] = mapped_column(String(32))
    code: Mapped[str | None] = mapped_column(String(64))
    message: Mapped[str] = mapped_column(String(512))
    run: Mapped[Run] = relationship(back_populates="events")


class RunQualityResult(Base):
    """Per-rule outcomes with sample positions and no cell values."""

    __tablename__ = "run_quality_results"
    __table_args__ = (
        ForeignKeyConstraint(
            ("run_id", "node_id"),
            ("run_blocks.run_id", "run_blocks.node_id"),
            ondelete="RESTRICT",
        ),
        UniqueConstraint("run_id", "node_id", "rule_id"),
        CheckConstraint("position >= 0", name="position"),
        CheckConstraint("passed_count >= 0 AND failed_count >= 0", name="counts"),
        CheckConstraint("on_failure IN ('warn','fail')", name="on_failure"),
        CheckConstraint("status IN ('pass','warning','fail')", name="status"),
    )

    run_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    node_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    rule_id: Mapped[str] = mapped_column(String(128))
    kind: Mapped[str] = mapped_column(String(32))
    column_name: Mapped[str] = mapped_column(String)
    on_failure: Mapped[str] = mapped_column(String(4))
    status: Mapped[str] = mapped_column(String(8))
    passed_count: Mapped[int]
    failed_count: Mapped[int]
    row_indices: Mapped[list[int]] = mapped_column(JSON)


class BlockRegistryEntry(Base):
    __tablename__ = "block_registry"
    __table_args__ = (
        CheckConstraint(
            "length(trim(block_id)) > 0 AND length(trim(version)) > 0", name="identity"
        ),
    )

    block_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    version: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    category: Mapped[str] = mapped_column(String(64), index=True)
    public_metadata: Mapped[dict[str, Any]] = mapped_column(JSON)


class OutputEndpoint(Base):
    __tablename__ = "output_endpoints"
    __table_args__ = (
        UniqueConstraint("run_id", "node_id", "name"),
        CheckConstraint("format IN ('csv','parquet')", name="format"),
        CheckConstraint("row_count IS NULL OR row_count >= 0", name="row_count"),
        CheckConstraint("length(trim(artifact_ref)) > 0", name="artifact_ref"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("runs.id", ondelete="RESTRICT"), index=True
    )
    node_id: Mapped[str] = mapped_column(String(128))
    name: Mapped[str] = mapped_column(String(128))
    format: Mapped[str] = mapped_column(String(16))
    artifact_ref: Mapped[str] = mapped_column(String(256))
    row_count: Mapped[int | None]
    schema_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    run: Mapped[Run] = relationship(back_populates="outputs")
