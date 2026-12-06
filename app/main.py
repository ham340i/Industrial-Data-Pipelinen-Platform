# AI contribution: 50% or more AI-generated
from __future__ import annotations

import logging
import re
from time import monotonic
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.artifacts import ArtifactNotFound, ArtifactNotQueryable, ArtifactUnavailable
from app.artifacts.api import router as artifacts_router
from app.artifacts.structured import QueryFieldError
from app.blocks.catalog import executor, router as blocks_router
from app.config import settings
from app.connections.api import router as connections_router
from app.connections.errors import ConnectionTestError
from app.execution import InvalidPipeline
from app.logging_config import configure_logging
from app.metadata.database import Database
from app.metadata.migrate import upgrade
from app.pipelines.api import (
    PipelineError,
    router as pipelines_router,
    validation_router,
)
from app.projects import ProjectNotFound, router as projects_router
from app.preview.api import PreviewBoundaryMiddleware, router as preview_router
from app.runs import recover_interrupted
from app.runs.api import RunNotFound, router as runs_router
from app.runs.compare import RunsNotComparable
from app.runs.scheduler import TimerScheduler, TimerShutdownTimedOut
from app.schedules.api import router as schedules_router
from app.schemas.errors import ApiError, ErrorEnvelope
from app.schemas.health import HealthResponse
from app.schemas.requests import ExampleRequest, ExampleResponse
from app.workspace import WorkspaceError, router as workspace_router
from app.workspace_storage import initialize_workspace_storage


configure_logging(settings.log_level)
logger = logging.getLogger(__name__)

_CORRELATION_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,100}$")
logger = logging.getLogger(__name__)


def get_correlation_id(request: Request) -> str:
    supplied_id = request.headers.get("X-Correlation-ID")

    if supplied_id and _CORRELATION_ID_PATTERN.fullmatch(supplied_id):
        return supplied_id

    return str(uuid4())


class CorrelationIdMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope, receive)
        correlation_id = get_correlation_id(request)

        async def send_with_correlation_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() != b"x-correlation-id"
                ]
                headers.append(
                    (
                        b"x-correlation-id",
                        correlation_id.encode("ascii"),
                    )
                )
                message["headers"] = headers
                # Method, route, status and timing only: never bodies or queries.
                logger.info(
                    "%s %s -> %s in %d ms [%s]",
                    scope["method"],
                    scope["path"],
                    message["status"],
                    int((monotonic() - started) * 1000),
                    correlation_id,
                )

            await send(message)

        started = monotonic()
        scope["correlation_id"] = correlation_id
        await self.app(scope, receive, send_with_correlation_id)


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    application.state.database = None
    application.state.scheduler = None
    database = Database(settings.metadata_path)
    try:
        if settings.workspace_root is not None:
            settings.workspace_root.mkdir(parents=True, exist_ok=True)
        upgrade(database)
        try:
            initialize_workspace_storage(database)
        except WorkspaceError:
            logger.info("Workspace folders need attention; repair them in Settings")
        # Runs a previous process left queued/running can never finish (#27).
        recover_interrupted(database)
        application.state.database = database
        application.state.scheduler = TimerScheduler(database, executor)
        logger.info("API %s started; metadata migrated", settings.api_version)
        yield
    finally:
        # Stop every timer thread before closing the database it uses.
        scheduler = application.state.scheduler
        if scheduler is not None:
            try:
                scheduler.stop_all()
            except TimerShutdownTimedOut as exc:
                # Keep ownership and the database available to active workers.
                # A caller may retry draining; process exit reclaims resources
                # if a block never cooperates. Startup recovers interrupted runs.
                logger.error(
                    "Shutdown incomplete: %d timer worker(s) remain; "
                    "database disposal deferred",
                    len(exc.pipeline_ids),
                )
                raise
        application.state.scheduler = None
        database.close()
        application.state.database = None
        logger.info("API stopped; timers cancelled and metadata closed")


app = FastAPI(
    title=settings.app_name,
    version=settings.api_version,
    description="Local-first API contracts for the Industrial Data Pipeline Platform.",
    lifespan=lifespan,
)

app.add_middleware(PreviewBoundaryMiddleware)
app.add_middleware(CorrelationIdMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "OPTIONS"],
    allow_headers=["Content-Type", "X-Correlation-ID"],
)

app.include_router(projects_router)
app.include_router(blocks_router)
app.include_router(preview_router)
app.include_router(pipelines_router)
app.include_router(validation_router)
app.include_router(schedules_router)
app.include_router(runs_router)
app.include_router(artifacts_router)
app.include_router(workspace_router)
app.include_router(connections_router)


def error_response(
    *,
    request: Request,
    code: str,
    message: str,
    status_code: int,
    node_context: str | None = None,
    field: str | None = None,
) -> JSONResponse:
    correlation_id = request.scope.get("correlation_id", str(uuid4()))

    log = logger.error if status_code >= 500 else logger.info
    log("Request refused with %s (%d) [%s]", code, status_code, correlation_id)
    payload = ErrorEnvelope(
        error=ApiError(
            code=code,
            message=message,
            correlation_id=correlation_id,
            node_context=node_context,
            field=field,
        )
    )

    headers = {"X-Correlation-ID": correlation_id}
    # Unhandled dependency errors can bypass the preview send wrapper.
    if (
        request.url.path.endswith("/pipelines/preview")
        or request.url.path.startswith("/api/v1/settings/")
        or request.url.path.startswith("/api/v1/connections/")
    ):
        headers["Cache-Control"] = "no-store"
    return JSONResponse(
        status_code=status_code,
        # ``field`` appears only when set, so existing envelopes keep their shape.
        content=payload.model_dump(
            mode="json", exclude=None if field else {"error": {"field"}}
        ),
        headers=headers,
    )


@app.exception_handler(ConnectionTestError)
async def connection_exception_handler(
    request: Request, exc: ConnectionTestError
) -> JSONResponse:
    return error_response(
        request=request, code=exc.code, message=exc.message, status_code=exc.status
    )


@app.exception_handler(WorkspaceError)
async def workspace_exception_handler(
    request: Request, exc: WorkspaceError
) -> JSONResponse:
    return error_response(
        request=request, code=exc.code, message=exc.message, status_code=exc.status
    )


def invalid_request_message(path: str) -> str:
    """Fixed guidance per route; never echoes the rejected payload."""
    if path.endswith("/pipelines/preview"):
        return (
            "Invalid preview request. Select a node and tabular output "
            "in a semantic graph "
            "of at most 100 nodes and 200 connections. Row limits are 1-1000 and cell "
            "limits are 1-10000. Remove layout, credentials and machine paths."
        )
    if path.endswith("/pipelines/validate"):
        return (
            "Invalid validation request. Send a definition object with "
            "schema_version 1 and well-formed nodes and edges. Remove "
            "credentials and machine paths from configuration."
        )
    if path.endswith("/runs/compare"):
        return "Invalid comparison request. Send two run IDs as the a and b parameters."
    if "/schedules" in path:
        return (
            "Invalid schedule request. Send cron_expression, time_zone, "
            "enabled and missed_run_policy (skip or run_once). Updates need at "
            "least one of them; null is not accepted."
        )
    if "/pipelines" in path:
        return (
            "Invalid pipeline request. Use schema_version 1, "
            "a name of 1–128 characters, "
            "unique node/edge IDs, an acyclic graph and finite layout positions. "
            "Remove credentials and machine paths from configuration; "
            "updates require an integer expected_revision."
        )
    return "The request body or parameters are invalid."


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    return error_response(
        request=request,
        code="validation_error",
        message=invalid_request_message(request.url.path),
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
    )


@app.exception_handler(PipelineError)
async def pipeline_error_handler(request: Request, exc: PipelineError) -> JSONResponse:
    return error_response(
        request=request, code=exc.code, message=exc.message, status_code=exc.status
    )


@app.exception_handler(ProjectNotFound)
async def project_not_found_handler(
    request: Request, exc: ProjectNotFound
) -> JSONResponse:
    return error_response(
        request=request,
        code="project_not_found",
        message="Project was not found.",
        status_code=404,
    )


@app.exception_handler(RunNotFound)
async def run_not_found_handler(request: Request, exc: RunNotFound) -> JSONResponse:
    return error_response(
        request=request,
        code="run_not_found",
        message="Run was not found.",
        status_code=404,
    )


@app.exception_handler(RunsNotComparable)
async def runs_not_comparable_handler(
    request: Request, exc: RunsNotComparable
) -> JSONResponse:
    return error_response(
        request=request,
        code="runs_not_comparable",
        message="These runs belong to different pipelines. "
        "Choose two runs of the same pipeline.",
        status_code=422,
    )


@app.exception_handler(ArtifactNotFound)
async def artifact_not_found_handler(
    request: Request, exc: ArtifactNotFound
) -> JSONResponse:
    return error_response(
        request=request,
        code="artifact_not_found",
        message="Artifact was not found.",
        status_code=404,
    )


@app.exception_handler(ArtifactNotQueryable)
async def artifact_not_queryable_handler(
    request: Request, exc: ArtifactNotQueryable
) -> JSONResponse:
    return error_response(
        request=request,
        code="artifact_not_queryable",
        message=str(exc),
        status_code=422,
    )


@app.exception_handler(QueryFieldError)
async def query_field_error_handler(
    request: Request, exc: QueryFieldError
) -> JSONResponse:
    return error_response(
        request=request,
        code="invalid_query",
        message=exc.message,
        status_code=422,
        field=exc.field,
    )


@app.exception_handler(ArtifactUnavailable)
async def artifact_unavailable_handler(
    request: Request, exc: ArtifactUnavailable
) -> JSONResponse:
    return error_response(
        request=request,
        code="artifact_unavailable",
        message="Registered artifact is unavailable.",
        status_code=409,
    )


@app.exception_handler(InvalidPipeline)
async def invalid_pipeline_handler(
    request: Request, exc: InvalidPipeline
) -> JSONResponse:
    """Surface the first diagnostic (#21) the same way ``validate_registry`` does."""
    first = exc.diagnostics[0]
    return error_response(
        request=request,
        code=first.code,
        message=first.message,
        status_code=422,
        node_context=first.node_id,
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(
    request: Request,
    exc: Exception,
) -> JSONResponse:
    # The stack trace stays in the server log; the client gets a fixed message.
    logger.error(
        "Unhandled error on %s %s [%s]",
        request.method,
        request.url.path,
        request.scope.get("correlation_id", "unknown"),
        exc_info=exc,
    )
    return error_response(
        request=request,
        code="internal_error",
        message="An unexpected error occurred.",
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
    )


@app.get(
    "/api/v1/health",
    response_model=HealthResponse,
    tags=["health"],
)
async def health() -> HealthResponse:
    return HealthResponse(
        status="ok",
        service="local-pipeline-studio",
        version=settings.api_version,
    )


@app.post(
    "/api/v1/example",
    response_model=ExampleResponse,
    tags=["example"],
)
async def example(payload: ExampleRequest) -> ExampleResponse:
    return ExampleResponse(
        name=payload.name,
        count=payload.count,
    )
