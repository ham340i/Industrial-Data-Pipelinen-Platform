# AI contribution: 50% or more AI-generated
"""Execute validated structured queries over one registered Parquet artifact."""

from __future__ import annotations

import logging
from pathlib import Path
from threading import Event, Thread
from time import monotonic
from typing import TYPE_CHECKING

from app.artifacts.query import (
    ArtifactQueryResult,
    ArtifactUnavailable,
    RegisteredArtifact,
    artifact_path,
    locked_connection,
    quote_identifier,
    result_scalar,
)
from app.artifacts.structured import CheckedQuery, QueryAggregate, QuerySort
from app.blocks.contracts import DataSchema, Scalar

if TYPE_CHECKING:
    from duckdb import DuckDBPyConnection

logger = logging.getLogger(__name__)
QUERY_TIMEOUT_SECONDS = 5.0
_COMPARISONS = {"eq": "=", "ne": "<>", "lt": "<", "le": "<=", "gt": ">", "ge": ">="}
_NULL_CHECKS = {"is_null": "IS NULL", "is_not_null": "IS NOT NULL"}
_AGGREGATES = {
    "count": "COUNT",
    "sum": "SUM",
    "mean": "AVG",
    "min": "MIN",
    "max": "MAX",
}


class ArtifactQueryTimeout(RuntimeError):
    """The structured query exceeded its DuckDB execution deadline."""


def _source_column(name: str) -> str:
    return "src." + quote_identifier(name)


def _aggregate(item: QueryAggregate, dtype: str, column: str) -> str:
    expression = f"{_AGGREGATES[item.function]}({column})"
    # DuckDB widens integer sums to HUGEINT. Keep the advertised int64 contract.
    if item.function == "sum" and dtype == "integer":
        return f"CAST({expression} AS BIGINT)"
    return expression


def _parquet_source(
    schema: DataSchema, *, row_order: bool
) -> tuple[str, dict[str, str], str]:
    names = [column.name for column in schema.columns]
    folded = {name.casefold() for name in names}
    scan, position = "read_parquet(?)", ""
    if row_order:
        if "file_row_number" in folded:
            # DuckDB refuses its virtual file_row_number when a physical
            # field uses that name. Ordinality also numbers before filtering.
            scan += " WITH ORDINALITY"
            position = "ordinality"
        else:
            scan, position = (
                "read_parquet(?, file_row_number = true)",
                "file_row_number",
            )

    # DuckDB binds identifiers case-insensitively. In the collision cases,
    # bind physical fields by their position in the registered schema.
    aliases: dict[str, str] = {}
    alias_sql = ""
    if len(folded) != len(names) or position in folded:
        aliases = {name: f"_column_{index}" for index, name in enumerate(names)}
        if position:
            position = "_row_position"
        fields = [*aliases.values(), *([position] if position else [])]
        alias_sql = "(" + ", ".join(map(quote_identifier, fields)) + ")"
    # The scan also exposes an implicit filename. Projecting its visible
    # columns keeps that virtual value outside the scope of user selections.
    return f"(SELECT * FROM {scan}) AS src{alias_sql}", aliases, position


def _order_key(expression: str, sort: QuerySort) -> str:
    direction = {"asc": "ASC", "desc": "DESC"}[sort.direction]
    return f"{expression} {direction} NULLS LAST"


def _grouped_order(checked: CheckedQuery) -> list[str]:
    # Positional references avoid ambiguity between aggregate aliases and
    # input column names, including names that differ only in case.
    positions = {column.name: index for index, column in enumerate(checked.output, 1)}
    order = [
        _order_key(str(positions[sort.column]), sort) for sort in checked.query.sort
    ]
    sorted_names = {sort.column for sort in checked.query.sort}
    order.extend(
        f"{positions[name]} ASC NULLS LAST"
        for name in checked.query.group_by
        if name not in sorted_names
    )
    return order


def build_page_query(
    checked: CheckedQuery, schema: DataSchema, path: Path
) -> tuple[str, list[Scalar]]:
    """Build a parameterized statement from a schema-checked query."""
    query = checked.query
    source, aliases, position = _parquet_source(schema, row_order=not checked.grouped)

    def column_sql(name: str) -> str:
        return _source_column(aliases.get(name, name))

    if checked.grouped:
        group_count = len(query.group_by)
        selection = [
            *map(column_sql, query.group_by),
            *(
                _aggregate(item, column.dtype, column_sql(item.column))
                for item, column in zip(
                    query.aggregates, checked.output[group_count:], strict=True
                )
            ),
        ]
        order = _grouped_order(checked)
    else:
        selection = [column_sql(column.name) for column in checked.output]
        order = [_order_key(column_sql(sort.column), sort) for sort in query.sort]
        order.append(f"src.{position} ASC")

    clauses = [f"SELECT {', '.join(selection)} FROM {source}"]
    parameters: list[Scalar] = [str(path)]
    where: list[str] = []
    for item in checked.filters:
        column = column_sql(item.column)
        if item.operator in _NULL_CHECKS:
            where.append(f"{column} {_NULL_CHECKS[item.operator]}")
        else:
            where.append(f"{column} {_COMPARISONS[item.operator]} ?")
            parameters.append(item.value)
    if where:
        clauses.append("WHERE " + " AND ".join(where))
    if query.group_by:
        clauses.append("GROUP BY " + ", ".join(map(column_sql, query.group_by)))
    if order:
        clauses.append("ORDER BY " + ", ".join(order))
    clauses.append("LIMIT ? OFFSET ?")
    return " ".join(clauses), [*parameters, query.limit + 1, query.offset]


def _fetch_page(
    connection: DuckDBPyConnection, statement: str, parameters: list[Scalar]
) -> list[tuple[object, ...]]:
    finished = Event()
    expired = Event()
    deadline = monotonic() + QUERY_TIMEOUT_SECONDS

    def interrupt_until_finished() -> None:
        while (remaining := deadline - monotonic()) > 0:
            if finished.wait(remaining):
                return
        # Retry if the deadline fires just before DuckDB starts executing.
        expired.set()
        while not finished.is_set():
            connection.interrupt()
            finished.wait(0.05)

    watchdog = Thread(target=interrupt_until_finished)
    watchdog.start()
    try:
        rows = connection.execute(statement, parameters).fetchall()
        completed = monotonic()
    except Exception as exc:
        if expired.is_set() or monotonic() >= deadline:
            raise ArtifactQueryTimeout() from exc
        raise
    finally:
        finished.set()
        watchdog.join()
    if completed >= deadline:
        raise ArtifactQueryTimeout()
    return rows


def execute_structured_query(
    artifact: RegisteredArtifact,
    schema: DataSchema,
    folder: Path,
    checked: CheckedQuery,
) -> ArtifactQueryResult:
    """Read one bounded page, retaining artifact provenance and paging metadata."""
    import duckdb

    path = artifact_path(artifact.run_id, artifact.artifact_ref, folder)
    statement, parameters = build_page_query(checked, schema, path)
    started = monotonic()
    try:
        connection = locked_connection(path)
        try:
            fetched = _fetch_page(connection, statement, parameters)
        finally:
            connection.close()
    except ArtifactQueryTimeout:
        logger.warning("Structured query timed out for artifact %s", artifact.id)
        raise
    except duckdb.Error:
        logger.warning("Structured query failed for artifact %s", artifact.id)
        raise ArtifactUnavailable("Registered artifact could not be queried") from None

    query = checked.query
    rows = tuple(tuple(map(result_scalar, row)) for row in fetched[: query.limit])
    logger.info(
        "Structured query completed for artifact %s in %.3fs (%d rows)",
        artifact.id,
        monotonic() - started,
        len(rows),
    )
    return ArtifactQueryResult(
        artifact_id=artifact.id,
        run_id=artifact.run_id,
        pipeline_revision_id=artifact.pipeline_revision_id,
        columns=tuple(column.name for column in checked.output),
        rows=rows,
        offset=query.offset,
        limit=query.limit,
        has_more=len(fetched) > query.limit,
    )
