# AI contribution: 50% or more AI-generated
"""SELECT admission, real conversions and bounded reads at the driver boundary."""

from datetime import UTC, date, datetime, time
from decimal import Decimal
from threading import BoundedSemaphore
from time import monotonic
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import psycopg
import pytest
from psycopg import sql

from app.blocks.context import BlockContext
from app.blocks.contracts import PreviewLimits, PreviewObservation, Table
from app.blocks.errors import BlockError
from app.blocks.postgres import PostgresSource
from app.connections.deadline import ProbeConnection
from app.metadata.portable import portable_definition
from app.sources import postgres
from app.sources.postgres import PostgresSourceConfig
from app.sources.postgres_query import select_query
from app.sources.postgres_types import result_schema, scalar
from tests.integration_support import Workbench, linear, node

CONNECTION: dict[str, Any] = {
    "host": "127.0.0.1",
    "port": 5432,
    "database": "lps_synthetic",
    "user": "lps_test",
    "secret_ref": "env:LPS_SECRET_CI_POSTGRES",
    "sslmode": "disable",
}


def config(**overrides: Any) -> dict[str, Any]:
    return {
        "connection": CONNECTION,
        "mode": "query",
        "query": "SELECT 1 AS n",
        **overrides,
    }


@pytest.mark.parametrize(
    "query",
    [
        "",
        "-- no statement",
        "INSERT INTO t VALUES (1)",
        "DROP TABLE t",
        "UPDATE t SET x=1",
        "DELETE FROM t",
        "COPY t TO STDOUT",
        "CALL p()",
        "EXPLAIN SELECT 1",
        "VALUES (1)",
        "SELECT 1; SELECT 2",
        "SELECT 1; /* camouflage */ DROP TABLE t",
        "SELECT 1; -- x\nDELETE FROM t",
        "SELECT 1 /* x */; /* outer /* inner */ */ UPDATE t SET x=2",
        "WITH x AS (DELETE FROM t RETURNING *) SELECT * FROM x",
        "WITH x AS (INSERT INTO t VALUES (1) RETURNING *) SELECT * FROM x",
        "WITH x AS (UPDATE t SET x=1 RETURNING *) SELECT * FROM x",
        "SELECT 1 INTO TEMP t",
        "SELECT * FROM t FOR UPDATE",
        "SELECT * FROM t FOR SHARE",
        "SELECT (",
        "SELECT 1\x00; DELETE FROM t",
    ],
)
def test_rejected_sql_never_opens_connection(
    query: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    def unexpected(*args: Any, **kwargs: Any) -> None:
        pytest.fail("Rejected configuration attempted network I/O")

    monkeypatch.setattr(postgres, "_connect", unexpected)
    prepared_block = PostgresSource()
    prepared_settings = config(query=query)
    prepared_context = BlockContext("r", "pg")
    with pytest.raises(BlockError) as caught:
        prepared_block.run(prepared_settings, {}, prepared_context)
    assert caught.value.failure.code == "invalid_config"
    assert caught.value.failure.node_id == "pg"
    assert "DROP TABLE t" not in caplog.text


@pytest.mark.parametrize(
    "query",
    [
        "SELECT 1",
        "SELECT 1; -- end",
        "(SELECT 1)",
        "WITH x AS (SELECT 1 AS n) SELECT n FROM x",
        "SELECT 1 UNION ALL SELECT 2",
        "SELECT 'DELETE; UPDATE' AS x",
        "SELECT $$; DROP TABLE t; -- literal$$ AS x",
        'SELECT "UPDATE" FROM "DELETE"',
        "SELECT /* outer /* nested */ comment */ 1 AS n",
    ],
)
def test_select_regeneration_preserves_safe_syntax(query: str):
    assert select_query(select_query(query)) == select_query(query)
    assert "/*" not in select_query(query)


@pytest.mark.parametrize(
    ("name", "oid", "value", "expected"),
    [
        ("b", 16, True, True),
        ("n", 20, 2**63 - 1, 2**63 - 1),
        ("n", 23, -42, -42),
        ("f", 701, 1.25, 1.25),
        ("text", 25, "α", "α"),
        (
            "n",
            1700,
            Decimal("12345678901234567890.123456789"),
            "12345678901234567890.123456789",
        ),
        ("d", 1082, date(2026, 12, 7), "2026-12-07"),
        ("t", 1083, time(12, 30), "12:30:00"),
        (
            "ts",
            1184,
            datetime(2026, 12, 7, tzinfo=UTC),
            "2026-12-07T00:00:00+00:00",
        ),
        ("id", 2950, UUID(int=1), "00000000-0000-0000-0000-000000000001"),
        ("n", 23, None, None),
    ],
)
def test_lossless_scalar_mapping(name: str, oid: int, value: object, expected: object):
    assert scalar(value, name, oid) == expected


@pytest.mark.parametrize(
    ("oid", "value"),
    [
        (20, 2**63),
        (20, True),
        (701, float("inf")),
        (1700, Decimal("NaN")),
        (1700, 1.25),
        (25, b"not text"),
    ],
)
def test_unrepresentable_value_identifies_column(oid: int, value: object):
    with pytest.raises(BlockError) as caught:
        scalar(value, "reading", oid)
    assert caught.value.failure.field == "reading"
    assert "reading" in caught.value.failure.reason


class Cursor:
    def __init__(self, rows: list[tuple[object, ...]], columns: list[tuple[str, int]]):
        self.rows = rows
        self.description = [SimpleNamespace(name=n, type_code=o) for n, o in columns]
        self.position = 0
        self.query = ""
        self.fetches: list[int] = []

    def execute(self, query: sql.Composed) -> None:
        self.query = query.as_string()

    def fetchmany(self, size: int) -> list[tuple[object, ...]]:
        self.fetches.append(size)
        result = self.rows[self.position : self.position + size]
        self.position += len(result)
        return result


class Connection:
    def __init__(self, cursor: Cursor):
        self.result = cursor
        self.closed = False
        self.query_deadline: float | None = None

    def cursor(self, *, name: str, scrollable: bool, withhold: bool) -> Cursor:
        assert name
        assert not scrollable
        assert not withhold
        return self.result

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def driver(monkeypatch: pytest.MonkeyPatch) -> Connection:
    connection = Connection(Cursor([(1,), (2,), (3,)], [("n", 23)]))
    monkeypatch.setattr(postgres, "_connect", lambda config, timeout: connection)
    return connection


def test_execution_refuses_overflow_and_closes(driver: Connection):
    prepared_block = PostgresSource()
    prepared_settings = config(max_rows=2)
    prepared_context = BlockContext("r", "pg")
    with pytest.raises(BlockError, match="row limit") as caught:
        prepared_block.run(prepared_settings, {}, prepared_context)
    assert caught.value.failure.code == "postgres_row_limit"
    assert driver.result.query.endswith("LIMIT 3")
    assert driver.closed


def test_preview_reads_one_sentinel_and_emits_honest_evidence(driver: Connection):
    observations: list[PreviewObservation] = []
    output = PostgresSource().preview(
        config(),
        {},
        BlockContext("r", "pg", observe_preview=observations.append),
        PreviewLimits(max_rows=2, max_cells=2),
    )["table"][0]
    assert isinstance(output, Table)
    assert output.rows == ({"n": 1}, {"n": 2})
    assert driver.result.position == 3
    assert max(driver.result.fetches) <= 3
    assert observations[0].truncated
    assert observations[0].full_row_count is None
    assert observations[0].inspected_rows == 3
    assert driver.closed
    assert driver.query_deadline is not None
    assert driver.query_deadline > monotonic()


@pytest.mark.parametrize("overrides", [{"max_bytes": 1}, {"max_cells": 1}])
def test_execution_enforces_remaining_budgets(
    driver: Connection, overrides: dict[str, int]
):
    prepared_block = PostgresSource()
    prepared_settings = config(**overrides)
    prepared_context = BlockContext("r", "pg")
    with pytest.raises(BlockError) as caught:
        prepared_block.run(prepared_settings, {}, prepared_context)
    assert caught.value.failure.code == "postgres_read_limit"
    assert driver.closed


def test_empty_result_keeps_metadata(driver: Connection):
    driver.result.rows = []
    output = PostgresSource().run(config(), {}, BlockContext("r", "pg"))["table"][0]
    assert isinstance(output, Table)
    assert output.rows == ()
    assert output.data_schema.columns[0].dtype == "integer"
    assert driver.closed


@pytest.mark.parametrize(
    "columns", [[("n", 23), ("n", 23)], [("", 23)], [("x" * 129, 23)], [("\n", 23)], []]
)
def test_ambiguous_columns_fail_without_reading_values(columns: list[tuple[str, int]]):
    with pytest.raises(BlockError, match="uniquely named"):
        result_schema(columns)


@pytest.mark.parametrize("oid", [17, 114, 3802, 1007, 999999])
def test_unsupported_types_are_rejected_even_without_rows(oid: int):
    with pytest.raises(BlockError) as caught:
        result_schema([("payload", oid)])
    assert caught.value.failure.field == "payload"
    assert "payload" in caught.value.failure.reason


def test_cancellation_releases_driver_and_slot(driver: Connection):
    driver.result.rows = [(n,) for n in range(300)]
    checks = 0

    def cancelled() -> bool:
        nonlocal checks
        checks += 1
        return checks >= 4

    prepared_block = PostgresSource()
    prepared_settings = config()
    prepared_context = BlockContext("r", "pg", is_cancelled=cancelled)
    with pytest.raises(BlockError) as caught:
        prepared_block.run(prepared_settings, {}, prepared_context)
    assert caught.value.failure.code == "cancelled"
    assert driver.closed
    assert driver.result.position < 300


def test_busy_source_does_not_connect(monkeypatch: pytest.MonkeyPatch):
    slots = BoundedSemaphore(1)
    slots.acquire()
    monkeypatch.setattr(postgres, "source_slots", slots)
    prepared_block = PostgresSource()
    prepared_settings = config()
    prepared_context = BlockContext("r", "pg")
    with pytest.raises(BlockError) as caught:
        prepared_block.run(prepared_settings, {}, prepared_context)
    assert caught.value.failure.code == "postgres_busy"


def test_private_driver_diagnostic_never_reaches_events_or_logs(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    secret = "synthetic-private-diagnostic-123"

    def fail(*args: Any, **kwargs: Any) -> None:
        raise psycopg.OperationalError(secret)

    monkeypatch.setattr(postgres, "_connect", fail)
    prepared_block = PostgresSource()
    prepared_settings = config()
    prepared_context = BlockContext("r", "pg")
    with pytest.raises(BlockError) as caught:
        prepared_block.run(prepared_settings, {}, prepared_context)
    assert caught.value.failure.code == "postgres_network_error"
    assert secret not in str(caught.value) + caplog.text


def test_portable_secret_reference_is_exact_and_does_not_resolve(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("LPS_SECRET_CI_POSTGRES", "synthetic-runtime-only-123")
    assert portable_definition(config()) == config()
    for value in ["inline-secret", "env:HOME", "env:LPS_SECRET_X\n", "file:/tmp/x"]:
        with pytest.raises(ValueError):
            portable_definition({"secret_ref": value})


def test_table_identifiers_are_quoted_not_executed_as_sql():
    parsed = PostgresSourceConfig.model_validate(
        {"connection": CONNECTION, "table_name": 'readings"; DROP TABLE t; --'}
    )
    query = postgres._select(parsed, 2).as_string()
    assert '"readings""; DROP TABLE t; --"' in query
    assert query.endswith("LIMIT 3")


def test_preview_exact_end_reports_observed_count(driver: Connection):
    driver.result.rows = [(1,), (2,)]
    observations: list[PreviewObservation] = []
    PostgresSource().preview(
        config(),
        {},
        BlockContext("r", "pg", observe_preview=observations.append),
        PreviewLimits(max_rows=2),
    )
    assert not observations[0].truncated
    assert observations[0].full_row_count == 2
    assert observations[0].full_count_scope == "observed"
    assert driver.closed


@pytest.mark.parametrize("cause", ["column", "cells", "field"])
def test_preview_rejects_unsupported_or_oversized_data_and_closes(
    driver: Connection,
    cause: str,
):
    if cause == "column":
        driver.result.description = [SimpleNamespace(name="payload", type_code=3802)]
    elif cause == "cells":
        driver.result.description = [
            SimpleNamespace(name=f"c{i}", type_code=23) for i in range(3)
        ]
    else:
        driver.result.description = [SimpleNamespace(name="text", type_code=25)]
        driver.result.rows = [("x" * 4097,)]
    prepared_block = PostgresSource()
    prepared_settings = config()
    prepared_context = BlockContext("r", "pg")
    prepared_limits = PreviewLimits(max_cells=2)
    with pytest.raises(BlockError) as caught:
        prepared_block.preview(prepared_settings, {}, prepared_context, prepared_limits)
    assert caught.value.failure.code == (
        "postgres_unsupported_type" if cause == "column" else "postgres_read_limit"
    )
    assert driver.closed


@pytest.mark.parametrize(
    "changes",
    [
        {"schema_name": " "},
        {"schema_name": "public\n"},
        {"mode": "table", "query": ""},
        {"table_name": "readings"},
        {"statement_timeout_ms": 0},
        {"max_rows": 100001},
        {"max_rows": True},
        {"max_cells": 0},
        {"max_bytes": 0},
    ],
)
def test_invalid_public_settings_are_refused(changes: dict[str, Any]):
    prepared_block = PostgresSource()
    prepared_settings = config(**changes)
    with pytest.raises(BlockError) as caught:
        prepared_block.validate(prepared_settings, {})
    assert caught.value.failure.code == "invalid_config"


def test_source_reuses_scram_options_and_resolves_rotated_secret(
    monkeypatch: pytest.MonkeyPatch,
):
    driver = Connection(Cursor([], [("n", 23)]))
    captured: list[dict[str, Any]] = []

    def connect(**kwargs: Any) -> Connection:
        captured.append(kwargs)
        return driver

    monkeypatch.setattr(ProbeConnection, "connect", connect)
    monkeypatch.delenv("PGHOSTADDR", raising=False)
    monkeypatch.delenv("PGSERVICE", raising=False)
    parsed = PostgresSourceConfig.model_validate(config())
    for value in ["synthetic-first-123", "synthetic-rotated-123"]:
        monkeypatch.setenv("LPS_SECRET_CI_POSTGRES", value)
        postgres._connect(parsed, 125)
    assert [item["password"] for item in captured] == [
        "synthetic-first-123",
        "synthetic-rotated-123",
    ]
    assert all(item["require_auth"] == "scram-sha-256" for item in captured)
    assert all(item["autocommit"] is False for item in captured)
    assert "default_transaction_read_only=on" in captured[0]["options"]
    assert "statement_timeout=125" in captured[0]["options"]


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (psycopg.errors.UndefinedColumn("synthetic-private"), "postgres_query_error"),
        (psycopg.errors.QueryCanceled("synthetic-private"), "postgres_timeout"),
        (TimeoutError("synthetic-private"), "postgres_timeout"),
    ],
)
def test_runtime_failures_close_connection_and_hide_diagnostics(
    driver: Connection,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    code: str,
    caplog: pytest.LogCaptureFixture,
):
    def fail(size: int) -> list[tuple[object, ...]]:
        raise error

    monkeypatch.setattr(driver.result, "fetchmany", fail)
    prepared_block = PostgresSource()
    prepared_settings = config()
    prepared_context = BlockContext("r", "pg")
    with pytest.raises(BlockError) as caught:
        prepared_block.run(prepared_settings, {}, prepared_context)
    assert caught.value.failure.code == code
    assert driver.closed
    assert "synthetic-private" not in caplog.text + str(caught.value)


@pytest.mark.parametrize("endpoint", ["preview", "execute", "timer/start", "save"])
def test_hostile_website_cannot_save_or_trigger_database_reads(
    bench: Workbench,
    driver: Connection,
    endpoint: str,
):
    definition = linear(node("pg", "source.postgres", config()))
    pipeline_id = bench.save(definition)
    payload: dict[str, Any] | None = None
    if endpoint == "preview":
        url = f"{bench.pipelines}/preview"
        payload = {
            "pipeline_id": pipeline_id,
            "definition": definition,
            "node_id": "pg",
        }
    elif endpoint == "save":
        url = bench.pipelines
        payload = {"name": "hostile", "definition": definition}
    else:
        url = f"{bench.pipelines}/{pipeline_id}/{endpoint}"
    response = bench.client.post(
        url, json=payload, headers={"Origin": "https://hostile.invalid"}
    )
    assert response.status_code == 403, response.text
    assert response.json()["error"]["code"] == "postgres_origin_denied"
    assert driver.result.query == ""
