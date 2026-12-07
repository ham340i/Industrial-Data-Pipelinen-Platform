# AI contribution: 50% or more AI-generated
"""Versioned connection test API, restricted to trusted local clients (#135)."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from app.config import settings
from app.connections.errors import ConnectionTestError
from app.connections.service import probe_connection
from app.schemas.connections import ConnectionTestResult, PostgresConnectionSettings

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/connections", tags=["connections"])


def trusted_connection_request(request: Request) -> None:
    origin = request.headers.get("origin")
    trusted = set(settings.allowed_origins)
    # A hostile DNS name can rebind to loopback: matching Host alone is not trust.
    if request.url.hostname in {"localhost", "127.0.0.1", "::1"}:
        trusted.add(str(request.base_url).rstrip("/"))
    if (origin is not None and origin not in trusted) or (
        origin is None and request.headers.get("sec-fetch-site") == "cross-site"
    ):
        raise ConnectionTestError(
            "postgres_origin_denied",
            "Use the local workbench or a trusted local client for database access.",
            403,
        )


@router.post("/test", response_model=ConnectionTestResult)
def test_postgres_connection(
    payload: PostgresConnectionSettings,
    request: Request,
    response: Response,
    _trusted: Annotated[None, Depends(trusted_connection_request)],
) -> ConnectionTestResult:
    response.headers["Cache-Control"] = "no-store"
    probe_connection(
        payload, correlation_id=request.scope.get("correlation_id", "unknown")
    )
    logger.info(
        "PostgreSQL connection test succeeded [%s]",
        request.scope.get("correlation_id", "unknown"),
    )
    return ConnectionTestResult()
