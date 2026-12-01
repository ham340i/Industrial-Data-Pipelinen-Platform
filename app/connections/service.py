# AI contribution: 50% or more AI-generated
"""Resolve a dedicated environment secret for one short-lived probe (#135)."""

import logging
import os
import re
from threading import BoundedSemaphore

import psycopg
from pydantic import SecretStr

from app.connections.deadline import probe_deadline
from app.connections.errors import ConnectionTestError, classify_failure
from app.schemas.connections import PostgresConnectionSettings

CONNECT_TIMEOUT_SECONDS = 5
QUERY_TIMEOUT_SECONDS = 3.0
MAX_CONCURRENT_TESTS = 4
probe_slots = BoundedSemaphore(MAX_CONCURRENT_TESTS)
logger = logging.getLogger(__name__)


def validate_client_environment() -> None:
    if any(os.environ.get(name) for name in ("PGHOSTADDR", "PGSERVICE")):
        raise ConnectionTestError(
            "postgres_environment_conflict",
            "Unset PGHOSTADDR and PGSERVICE in the API environment so the "
            "test uses the requested host and connection settings.",
            422,
        )


def resolve_secret(settings: PostgresConnectionSettings) -> SecretStr:
    # Validated references can select only the dedicated LPS_SECRET_ namespace.
    value = os.environ.get(settings.secret_ref.removeprefix("env:"))
    if not value or len(value) > 4096:
        raise ConnectionTestError(
            "postgres_secret_unavailable",
            "Set the referenced LPS_SECRET_ variable in the API process environment.",
            422,
        )
    return SecretStr(value)


def _probe(settings: PostgresConnectionSettings, password: SecretStr) -> None:
    with psycopg.connect(
        host=settings.host,
        port=settings.port,
        dbname=settings.database,
        user=settings.user,
        password=password.get_secret_value(),
        sslmode=settings.sslmode,
        connect_timeout=CONNECT_TIMEOUT_SECONDS,
        application_name="local-pipeline-studio-connection-test",
        options="-c default_transaction_read_only=on -c statement_timeout=2000",
        gssencmode="disable",
        require_auth="scram-sha-256",
        passfile=os.devnull,
        autocommit=True,
    ) as connection:
        with probe_deadline(connection.fileno(), QUERY_TIMEOUT_SECONDS):
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                if cursor.fetchone() != (1,):
                    raise ConnectionTestError(
                        "postgres_connection_error",
                        "PostgreSQL did not return the expected "
                        "connection-test result.",
                        502,
                    )


def probe_connection(
    settings: PostgresConnectionSettings, *, correlation_id: str = "unknown"
) -> None:
    if not probe_slots.acquire(blocking=False):
        raise ConnectionTestError(
            "postgres_busy",
            "Four connection tests are running. Try again shortly.",
            429,
        )
    try:
        validate_client_environment()
        password = resolve_secret(settings)
        try:
            _probe(settings, password)
        except ConnectionTestError:
            raise
        except Exception as exc:
            # No raw exception escapes into the application's traceback logger.
            outcome = classify_failure(exc)
            state = exc.sqlstate if isinstance(exc, psycopg.Error) else None
            state = state if state and re.fullmatch(r"[0-9A-Z]{5}", state) else "none"
            logger.warning(
                "PostgreSQL probe refused with %s (type=%s, sqlstate=%s) [%s]",
                outcome.code,
                type(exc).__name__,
                state,
                correlation_id,
            )
            raise outcome from None
    finally:
        probe_slots.release()
