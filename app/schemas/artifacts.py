# AI contribution: 50% or more AI-generated
"""Stable artifact metadata and bounded-query response contracts (#28, #149)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.blocks.contracts import DataSchema, Scalar


class _Response(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ArtifactMetadataResponse(_Response):
    schema_version: Literal[1] = 1
    id: str
    run_id: str
    pipeline_revision_id: str
    pipeline_id: str
    project_id: str
    node_id: str
    name: str
    format: Literal["csv", "parquet"]
    resource_ref: str
    row_count: int | None
    data_schema: DataSchema | None
    created_at: datetime


class _ArtifactQueryPage(_Response):
    schema_version: Literal[1] = 1
    artifact_id: str
    run_id: str
    pipeline_revision_id: str
    rows: list[list[Scalar]]
    offset: int
    limit: int
    has_more: bool


class ArtifactQueryResponse(_ArtifactQueryPage):
    """A page from the original projection-only query."""

    columns: list[str]


class QueryColumnResponse(_Response):
    name: str
    dtype: Literal["string", "integer", "number", "boolean"]


class StructuredQueryResponse(_ArtifactQueryPage):
    """A page with the types established by structured query validation."""

    columns: list[QueryColumnResponse]


class StructuredQueryCheckResponse(_Response):
    """A structured query that passed every schema check (#149)."""

    schema_version: Literal[1] = 1
    artifact_id: str
    valid: Literal[True] = True
    columns: list[QueryColumnResponse]
    grouped: bool
    offset: int
    limit: int
