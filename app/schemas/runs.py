# AI contribution: 50% or more AI-generated
"""Stable, versioned run status/detail response contracts (#27)."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

RunState = Literal["queued", "running", "succeeded", "failed", "cancelled"]
BlockState = Literal["queued", "running", "completed", "failed", "skipped"]


class _Response(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


class RunFailure(_Response):
    code: str
    reason: str


class RunBlockDetail(_Response):
    position: int
    node_id: str
    block_id: str
    block_version: str
    state: BlockState
    started_at: datetime | None
    ended_at: datetime | None
    duration_ms: int | None
    # None means unknown or not tabular; 0 is a real, measured count.
    rows_in: int | None
    rows_out: int | None
    error: RunFailure | None


class RunEventDetail(_Response):
    sequence: int
    created_at: datetime
    level: Literal["info", "warning", "error"]
    node_id: str | None
    kind: str
    code: str | None
    message: str


class RunOutputLink(_Response):
    id: str
    node_id: str
    name: str
    format: str
    artifact_ref: str
    row_count: int | None
    created_at: datetime


class RunSummary(_Response):
    schema_version: Literal[1] = 1
    id: str
    project_id: str
    pipeline_id: str
    pipeline_revision_id: str
    revision: int
    state: RunState
    created_at: datetime
    started_at: datetime | None
    ended_at: datetime | None
    duration_ms: int | None
    row_count: int | None
    error: RunFailure | None


class RunDetail(RunSummary):
    blocks: list[RunBlockDetail]
    events: list[RunEventDetail]
    outputs: list[RunOutputLink]


class RunQualityRule(_Response):
    node_id: str
    node_position: int = Field(ge=0)
    position: int = Field(ge=0)
    rule_id: str
    kind: str
    column_name: str
    on_failure: Literal["warn", "fail"]
    status: Literal["pass", "warning", "fail"]
    passed_count: int = Field(ge=0)
    failed_count: int = Field(ge=0)
    row_indices: list[Annotated[int, Field(ge=0)]] = Field(max_length=20)


class RunQualityReport(_Response):
    schema_version: Literal[1] = 1
    run_id: str
    project_id: str
    pipeline_id: str
    results: list[RunQualityRule]


class RunPage(_Response):
    items: list[RunSummary]
    total: int
    offset: int
    limit: int
