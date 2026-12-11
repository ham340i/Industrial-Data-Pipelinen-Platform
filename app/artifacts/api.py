# AI contribution: below 50% AI-generated
"""Read-only metadata and bounded local Parquet query endpoints (#28)."""

from pathlib import Path
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Body, Depends

from app.artifacts.execution import execute_structured_query
from app.artifacts.query import (
    ArtifactQuery,
    RegisteredArtifact,
    get_artifact,
    query_artifact,
)
from app.artifacts import ArtifactNotQueryable, ArtifactUnavailable
from app.artifacts.structured import check_query, parse_query
from app.blocks.contracts import DataSchema
from app.workspace import effective_workspace_root
from app.workspace_storage import pipeline_data_folder, visible_project
from app.metadata.models import Project
from app.artifacts.query import ArtifactNotFound
from app.metadata.database import Database
from app.projects import database
from app.schemas.artifacts import (
    ArtifactMetadataResponse,
    ArtifactQueryResponse,
    QueryColumnResponse,
    StructuredQueryCheckResponse,
    StructuredQueryResponse,
)

router = APIRouter(prefix="/api/v1/artifacts", tags=["artifacts"])


def workspace_root(db: Annotated[Database, Depends(database)]) -> Path:
    root = effective_workspace_root(db)
    if root is None:
        raise ArtifactUnavailable("Workspace is not configured.")
    return root


def metadata(artifact: RegisteredArtifact) -> ArtifactMetadataResponse:
    return ArtifactMetadataResponse(
        id=artifact.id,
        run_id=artifact.run_id,
        pipeline_revision_id=artifact.pipeline_revision_id,
        pipeline_id=artifact.pipeline_id,
        project_id=artifact.project_id,
        node_id=artifact.node_id,
        name=artifact.name,
        format=artifact.format,  # type: ignore[arg-type]  # database CHECK constraint
        resource_ref=artifact.artifact_ref,
        row_count=artifact.row_count,
        data_schema=artifact.schema,
        created_at=artifact.created_at,
    )


@router.get("/{artifact_id}", response_model=ArtifactMetadataResponse)
def artifact_metadata(
    artifact_id: UUID,
    db: Annotated[Database, Depends(database)],
) -> ArtifactMetadataResponse:
    artifact = get_artifact(db, str(artifact_id))
    require_visible_artifact(db, artifact)
    return metadata(artifact)


def require_visible_artifact(db: Database, artifact: RegisteredArtifact) -> None:
    with db.transaction() as session:
        project = session.get(Project, artifact.project_id)
        if project is None or not visible_project(project, db):
            raise ArtifactNotFound("Registered artifact is unavailable.")


@router.post("/{artifact_id}/query", response_model=ArtifactQueryResponse)
def artifact_query(
    artifact_id: UUID,
    payload: ArtifactQuery,
    db: Annotated[Database, Depends(database)],
) -> ArtifactQueryResponse:
    artifact = get_artifact(db, str(artifact_id))
    require_visible_artifact(db, artifact)
    result = query_artifact(db, artifact.id, _query_folder(db, artifact), payload)
    return ArtifactQueryResponse(
        artifact_id=result.artifact_id,
        run_id=result.run_id,
        pipeline_revision_id=result.pipeline_revision_id,
        columns=list(result.columns),
        rows=[list(row) for row in result.rows],
        offset=result.offset,
        limit=result.limit,
        has_more=result.has_more,
    )


def _query_folder(db: Database, artifact: RegisteredArtifact) -> Path:
    # Sinks publish under <workspace>/<project>/<resource_ref> (execute, #29),
    # so the query must resolve the artifact inside the same project folder
    # instead of the bare workspace root (#37 integration matrix). The folder
    # is checked for links/aliases first: resource_path trusts its root. The
    # root is read from saved settings here, as the execute API does, rather
    # than injected as a handler parameter.
    try:
        return pipeline_data_folder(db, artifact.pipeline_id)
    except ValueError:
        raise ArtifactUnavailable("Registered artifact is unavailable.") from None


def _structured_schema(artifact: RegisteredArtifact) -> DataSchema:
    if artifact.format != "parquet":
        raise ArtifactNotQueryable("Only registered Parquet artifacts are queryable")
    if artifact.schema is None:
        raise ArtifactNotQueryable("Artifact schema is not available")
    return artifact.schema


@router.post("/{artifact_id}/structured-query", response_model=StructuredQueryResponse)
def run_structured_query(
    artifact_id: UUID,
    payload: Annotated[Any, Body()],
    db: Annotated[Database, Depends(database)],
) -> StructuredQueryResponse:
    """Execute a structured query and return one page with typed columns."""
    artifact = get_artifact(db, str(artifact_id))
    require_visible_artifact(db, artifact)
    schema = _structured_schema(artifact)
    checked = check_query(schema, parse_query(payload))
    result = execute_structured_query(
        artifact, schema, _query_folder(db, artifact), checked
    )
    return StructuredQueryResponse(
        artifact_id=result.artifact_id,
        run_id=result.run_id,
        pipeline_revision_id=result.pipeline_revision_id,
        columns=[
            QueryColumnResponse(name=c.name, dtype=c.dtype) for c in checked.output
        ],
        rows=[list(row) for row in result.rows],
        offset=result.offset,
        limit=result.limit,
        has_more=result.has_more,
    )


@router.post(
    "/{artifact_id}/structured-query/validate",
    response_model=StructuredQueryCheckResponse,
)
def validate_structured_query(
    artifact_id: UUID,
    payload: Annotated[Any, Body()],
    db: Annotated[Database, Depends(database)],
) -> StructuredQueryCheckResponse:
    """Check a structured query against the artifact schema without reading data.

    The body is parsed here rather than by FastAPI so a refusal can name the
    field (#149). Execution of the checked query is #128.
    """
    artifact = get_artifact(db, str(artifact_id))
    require_visible_artifact(db, artifact)
    checked = check_query(_structured_schema(artifact), parse_query(payload))
    return StructuredQueryCheckResponse(
        artifact_id=artifact.id,
        columns=[
            QueryColumnResponse(name=c.name, dtype=c.dtype) for c in checked.output
        ],
        grouped=checked.grouped,
        offset=checked.query.offset,
        limit=checked.query.limit,
    )
