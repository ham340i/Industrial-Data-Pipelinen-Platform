# AI contribution: 50% or more AI-generated
"""Start one scheduled run of a pipeline's latest revision (#129).

Schedules point to a pipeline, not a revision (ADR-0007), so the revision is
chosen when the run starts: the latest one saved.

A scheduled run never waits for the pipeline. Manual runs, folder renames and
other scheduled runs hold the same per-pipeline storage lock, so a pipeline
that is busy raises ``PipelineBusy`` at once and the runner skips that time.
Waiting instead would queue runs behind a slow one and start them late.
"""

import logging
from contextlib import ExitStack
from pathlib import Path

from sqlalchemy import select

from app.execution import Cancellation, Executor
from app.metadata.database import Database
from app.metadata.models import Pipeline, PipelineRevision, Project
from app.runs.service import RunOutcome, execute_revision
from app.workspace import WorkspaceError, effective_workspace_root
from app.workspace_storage import pipeline_data_folder, pipeline_storage

logger = logging.getLogger(__name__)


class PipelineBusy(Exception):
    """Another run or a folder change holds this pipeline right now."""

    def __init__(self, pipeline_id: str) -> None:
        self.pipeline_id = pipeline_id
        super().__init__(f"Pipeline {pipeline_id} is busy.")


class PipelineHasNoRevision(LookupError):
    """The pipeline has no saved revision to run."""


def latest_revision_and_root(db: Database, pipeline_id: str) -> tuple[str, str | None]:
    """The latest revision's ID and the project's stored workspace root."""
    with db.transaction() as session:
        row = session.execute(
            select(PipelineRevision.id, Project.workspace_root)
            .join(Pipeline, PipelineRevision.pipeline_id == Pipeline.id)
            .join(Project, Pipeline.project_id == Project.id)
            .where(Pipeline.id == pipeline_id)
            .order_by(PipelineRevision.revision.desc())
            .limit(1)
        ).first()
    if row is None:
        raise PipelineHasNoRevision(pipeline_id)
    return row[0], row[1]


def run_folder(
    db: Database,
    pipeline_id: str,
    project_root: str | None,
    workspace_root: Path | None,
) -> Path | None:
    """The pipeline's data folder, or None to run without a workspace.

    A missing or aliased folder runs without a workspace, so the run is still
    recorded, as a failed ``workspace_required`` run, instead of writing
    through an aliased folder (#37 review, kept from the Release 1 timer).
    """
    root = workspace_root or (
        Path(project_root) if project_root else effective_workspace_root(db)
    )
    if root is None:
        return None
    try:
        return pipeline_data_folder(db, pipeline_id, root=root)
    except ValueError:
        logger.warning(
            "Scheduled run for pipeline %s: data folder is missing or aliased; "
            "running without a workspace",
            pipeline_id,
        )
        return None


def run_latest(
    db: Database,
    executor: Executor,
    pipeline_id: str,
    *,
    run_id: str,
    cancellation: Cancellation,
    workspace_root: Path | None = None,
) -> RunOutcome:
    """Run the latest revision now, recorded under ``run_id``.

    Raises:
        PipelineBusy: the pipeline's storage lock is held elsewhere.
        PipelineHasNoRevision: nothing has been saved for this pipeline.
        InvalidPipeline: the saved revision cannot run; no run is recorded.
    """
    with ExitStack() as held:
        try:
            held.enter_context(pipeline_storage(pipeline_id, wait=False))
        except WorkspaceError:
            raise PipelineBusy(pipeline_id) from None
        revision_id, project_root = latest_revision_and_root(db, pipeline_id)
        folder = run_folder(db, pipeline_id, project_root, workspace_root)
        outcome = execute_revision(
            db,
            executor,
            revision_id,
            cancellation=cancellation,
            workspace_root=folder,
            run_id=run_id,
        )
    return outcome
