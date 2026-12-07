# AI contribution: 50% or more AI-generated
"""Ephemeral, read-only PostgreSQL reads with row, work and output budgets."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from threading import BoundedSemaphore
from time import monotonic
from typing import Literal

import psycopg
from psycopg import sql
from pydantic import Field, field_validator, model_validator

from app.blocks.context import BlockContext
from app.blocks.contracts import BlockConfig, DataSchema, PreviewLimits, Scalar, Table
from app.blocks.errors import BlockError
from app.connections.deadline import ProbeConnection
from app.connections.errors import ConnectionTestError, classify_failure
from app.connections.service import resolve_secret, validate_client_environment
from app.schemas.connections import PostgresConnectionSettings
from app.sources.postgres_query import select_query
from app.sources.postgres_types import result_schema, scalar

logger = logging.getLogger(__name__)
source_slots = BoundedSemaphore(4)
SOURCE_ERRORS = {
    "postgres_busy": "Four PostgreSQL reads are running. Try again shortly.",
    "postgres_timeout": "PostgreSQL read timed out. Simplify the SELECT or "
    "check database load and the configured timeout.",
    "postgres_query_error": "PostgreSQL refused the SELECT. Check the table, "
    "columns, syntax and database permissions.",
    "postgres_row_limit": "The SELECT exceeds the row limit. Filter the query "
    "or increase max_rows within the allowed budget.",
    "postgres_read_limit": "The SELECT exceeds its cell or decoded-byte budget. "
    "Select fewer or smaller columns, or filter the query.",
}


class PostgresSourceConfig(BlockConfig):
    """Portable public settings; the referenced password is never stored here."""

    connection: PostgresConnectionSettings
    mode: Literal["table", "query"] = "table"
    schema_name: str = Field(default="public", min_length=1, max_length=63)
    table_name: str = Field(default="", max_length=63)
    query: str = Field(default="", max_length=20000)
    max_rows: int = Field(default=100000, ge=1, le=100000)
    max_cells: int = Field(default=1000000, ge=1, le=1000000)
    max_bytes: int = Field(default=16 * 1024 * 1024, ge=1, le=64 * 1024 * 1024)
    statement_timeout_ms: int = Field(default=2000, ge=1, le=30000)

    @field_validator("schema_name", "table_name")
    @classmethod
    def identifiers(cls, value: str) -> str:
        if any(not character.isprintable() for character in value):
            raise ValueError("Identifiers must be printable")
        return value

    @field_validator("query")
    @classmethod
    def read_query(cls, value: str) -> str:
        if value:
            select_query(value)
        return value

    @model_validator(mode="after")
    def selected_mode(self) -> PostgresSourceConfig:
        if not self.schema_name.strip():
            raise ValueError("Provide a schema name")
        if self.mode == "table":
            if not self.table_name.strip() or self.query:
                raise ValueError("Table mode requires a table and no query")
        elif not self.query.strip() or self.table_name:
            raise ValueError("Query mode requires a SELECT and no table")
        return self


@dataclass(frozen=True)
class PostgresRead:
    table: Table
    inspected_rows: int
    read_bytes: int
    truncated: bool


def _select(config: PostgresSourceConfig, cap: int) -> sql.Composed:
    statement = (
        sql.SQL(select_query(config.query))
        if config.mode == "query"
        else sql.SQL("SELECT * FROM {}.{}").format(
            sql.Identifier(config.schema_name), sql.Identifier(config.table_name)
        )
    )
    return sql.SQL("SELECT * FROM ({}) AS lps_source LIMIT {}").format(
        statement, sql.Literal(cap + 1)
    )


def _connect(config: PostgresSourceConfig, timeout_ms: int) -> ProbeConnection:
    settings = config.connection
    validate_client_environment()
    password = resolve_secret(settings)
    return ProbeConnection.connect(
        host=settings.host,
        port=settings.port,
        dbname=settings.database,
        user=settings.user,
        password=password.get_secret_value(),
        sslmode=settings.sslmode,
        connect_timeout=5,
        application_name="local-pipeline-studio-source",
        options=f"-c default_transaction_read_only=on "
        f"-c statement_timeout={timeout_ms} -c lock_timeout={timeout_ms} "
        "-c timezone=UTC",
        gssencmode="disable",
        require_auth="scram-sha-256",
        passfile=os.devnull,
        autocommit=False,
    )


@dataclass(frozen=True)
class _ReadBudget:
    max_rows: int
    max_bytes: int
    preview: bool
    overflow_code: str

    def check_overflow(self) -> None:
        if not self.preview:
            raise BlockError(self.overflow_code, SOURCE_ERRORS[self.overflow_code])


def _record(
    row: tuple[object, ...], columns: list[tuple[str, int]], preview: bool
) -> dict[str, Scalar]:
    record = {
        name: scalar(value, name, oid)
        for (name, oid), value in zip(columns, row, strict=True)
    }
    if preview and any(
        isinstance(value, str) and len(value) > 4096 for value in record.values()
    ):
        raise BlockError("postgres_read_limit", SOURCE_ERRORS["postgres_read_limit"])
    return record


def _collect(
    cursor: psycopg.ServerCursor[tuple[object, ...]],
    columns: list[tuple[str, int]],
    schema: DataSchema,
    budget: _ReadBudget,
    context: BlockContext,
) -> PostgresRead:
    rows: list[dict[str, Scalar]] = []
    inspected, read_bytes = 0, 0
    truncated = False
    while not truncated:
        context.check_cancelled()
        batch = cursor.fetchmany(min(128, budget.max_rows + 1 - len(rows)))
        if not batch:
            break
        for row in batch:
            inspected += 1
            read_bytes += sum(len(str(value).encode("utf-8")) for value in row)
            if read_bytes > budget.max_bytes:
                raise BlockError(
                    "postgres_read_limit", SOURCE_ERRORS["postgres_read_limit"]
                )
            if len(rows) == budget.max_rows:
                budget.check_overflow()
                truncated = True
                break
            rows.append(_record(row, columns, budget.preview))
    return PostgresRead(
        Table(data_schema=schema, rows=tuple(rows)), inspected, read_bytes, truncated
    )


def _read(
    connection: ProbeConnection,
    config: PostgresSourceConfig,
    context: BlockContext,
    limits: PreviewLimits | None,
) -> PostgresRead:
    cap = min(config.max_rows, limits.max_rows if limits else config.max_rows)
    cursor = connection.cursor(name="lps_source", scrollable=False, withhold=False)
    cursor.execute(_select(config, cap))
    columns = [(column.name, column.type_code) for column in cursor.description or ()]
    schema = result_schema(columns)
    cells = min(config.max_cells, limits.max_cells if limits else config.max_cells)
    cap = min(cap, cells // len(columns))
    if cap < 1:
        raise BlockError("postgres_read_limit", SOURCE_ERRORS["postgres_read_limit"])
    budget = _ReadBudget(
        max_rows=cap,
        max_bytes=min(config.max_bytes, 512 * 1024) if limits else config.max_bytes,
        preview=limits is not None,
        overflow_code=(
            "postgres_row_limit" if cap == config.max_rows else "postgres_read_limit"
        ),
    )
    return _collect(cursor, columns, schema, budget, context)


def read_postgres(
    config: PostgresSourceConfig,
    context: BlockContext,
    limits: PreviewLimits | None = None,
) -> PostgresRead:
    """Read one bounded result and always close the uncommitted transaction."""
    context.check_cancelled()
    if not source_slots.acquire(blocking=False):
        raise BlockError("postgres_busy", SOURCE_ERRORS["postgres_busy"])
    connection = None
    started = monotonic()
    try:
        timeout_ms = (
            min(config.statement_timeout_ms, 2000)
            if limits
            else (config.statement_timeout_ms)
        )
        connection = _connect(config, timeout_ms)
        # A SELECT calling set_config cannot disable this post-login deadline.
        connection.query_deadline = monotonic() + timeout_ms / 1000 + 1
        context.check_cancelled()
        result = _read(connection, config, context, limits)
        context.check_cancelled()
        logger.info(
            "PostgreSQL source read %d rows in %d ms [run=%s node=%s]",
            len(result.table.rows),
            int((monotonic() - started) * 1000),
            context.run_id,
            context.node_id,
        )
        return result
    except ConnectionTestError as exc:
        raise BlockError(exc.code, exc.message, field="connection") from None
    except (psycopg.Error, OSError) as exc:
        context.check_cancelled()
        outcome = classify_failure(exc)
        state = exc.sqlstate if isinstance(exc, psycopg.Error) else None
        code = (
            "postgres_query_error"
            if state and state[:2] in {"22", "25", "42", "0A"}
            else outcome.code
        )
        logger.warning(
            "PostgreSQL source failed: %s [run=%s node=%s]",
            code,
            context.run_id,
            context.node_id,
        )
        raise BlockError(code, SOURCE_ERRORS.get(code, outcome.message)) from None
    finally:
        if connection is not None:
            connection.close()
        source_slots.release()
