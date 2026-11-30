# AI contribution: 50% or more AI-generated
"""Resolve a dedicated environment secret for one short-lived probe (#135)."""

import os
from threading import BoundedSemaphore

import psycopg
from pydantic import SecretStr

from app.connections.errors import ConnectionTestError, classify_failure
from app.schemas.connections import PostgresConnectionSettings

CONNECT_TIMEOUT_SECONDS = 5
MAX_CONCURRENT_TESTS = 4
probe_slots = BoundedSemaphore(MAX_CONCURRENT_TESTS)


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
        passfile=os.devnull,
        autocommit=True,
    ) as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            if cursor.fetchone() != (1,):
                raise ConnectionTestError(
                    "postgres_connection_error",
                    "PostgreSQL did not return the expected connection-test result.",
                    502,
                )


def probe_connection(settings: PostgresConnectionSettings) -> None:
    if not probe_slots.acquire(blocking=False):
        raise ConnectionTestError(
            "postgres_busy",
            "Four connection tests are running. Try again shortly.",
            429,
        )
    try:
        password = resolve_secret(settings)
        try:
            _probe(settings, password)
        except ConnectionTestError:
            raise
        except Exception as exc:
            # No raw exception escapes into the application's traceback logger.
            raise classify_failure(exc) from None
    finally:
        probe_slots.release()
