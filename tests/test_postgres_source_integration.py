# AI contribution: 50% or more AI-generated
"""Real SCRAM PostgreSQL: source, HTTP preview, saved execution and failures."""

import os
import socket
from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql

from app.blocks.context import BlockContext
from app.blocks.contracts import PreviewLimits, PreviewObservation, Table
from app.blocks.errors import BlockError
from app.blocks.postgres import PostgresSource
from tests.integration_support import Workbench, linear, node


@pytest.fixture
def pg_source() -> Iterator[dict[str, Any]]:
    host = os.environ.get("LPS_TEST_POSTGRES_HOST")
    if not host:
        if os.environ.get("LPS_REQUIRE_POSTGRES_TESTS") == "1":
            pytest.fail("Backend CI requires the PostgreSQL integration service")
        pytest.skip("Set LPS_TEST_POSTGRES_HOST to run PostgreSQL source integration")
    settings: dict[str, Any] = {
        "host": host,
        "port": int(os.environ.get("LPS_TEST_POSTGRES_PORT", "5432")),
        "database": "lps_synthetic",
        "user": "lps_test",
        "secret_ref": "env:LPS_SECRET_CI_POSTGRES",
        "sslmode": "disable",
    }
    schema = "issue123_" + uuid4().hex
    with psycopg.connect(
        host=host,
        port=settings["port"],
        dbname=settings["database"],
        user=settings["user"],
        password=os.environ["LPS_SECRET_CI_POSTGRES"],
        sslmode="disable",
        autocommit=True,
        connect_timeout=5,
    ) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            admin.execute(
                sql.SQL(
                    "CREATE TABLE {}.readings (id bigint, label text, "
                    "amount numeric(38,12), active boolean, reading integer, "
                    "measured_at timestamptz)"
                ).format(sql.Identifier(schema))
            )
            admin.execute(
                sql.SQL(
                    "INSERT INTO {}.readings VALUES "
                    "(1, 'alpha', 12345678901234567890.123456789012, true, NULL, "
                    "'2026-12-07 12:30:00+00'), (2, 'beta', 0.1, false, 42, NULL)"
                ).format(sql.Identifier(schema))
            )
            yield {
                "connection": settings,
                "schema_name": schema,
                "table_name": "readings",
                "mode": "table",
            }
        finally:
            admin.execute(
                sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema))
            )


def query_config(config: dict[str, Any], query: str, **changes: Any) -> dict[str, Any]:
    return {**config, "mode": "query", "table_name": "", "query": query, **changes}


def relation(config: dict[str, Any]) -> str:
    return sql.Identifier(config["schema_name"], "readings").as_string()


def run(config: dict[str, Any]) -> Table:
    table = PostgresSource().run(config, {}, BlockContext("integration", "pg"))[
        "table"
    ][0]
    assert isinstance(table, Table)
    return table


def test_real_table_read_types_nulls_and_numeric_precision(pg_source: dict[str, Any]):
    table = run(pg_source)
    rows = sorted(table.rows, key=lambda row: int(str(row["id"])))
    assert rows[0] == {
        "id": 1,
        "label": "alpha",
        "amount": "12345678901234567890.123456789012",
        "active": True,
        "reading": None,
        "measured_at": "2026-12-07T12:30:00+00:00",
    }
    assert rows[1]["amount"] == "0.100000000000"
    assert rows[1]["reading"] == 42
    assert rows[1]["measured_at"] is None
    assert [column.dtype for column in table.data_schema.columns] == [
        "integer",
        "string",
        "string",
        "boolean",
        "integer",
        "string",
    ]


def test_real_select_with_nested_comments_and_dollar_quote(pg_source: dict[str, Any]):
    table = run(
        query_config(
            pg_source,
            "WITH x AS (SELECT /* outer /* nested */ comment */ "
            "$$; DELETE FROM readings$$ AS label) SELECT label FROM x; -- end",
        )
    )
    assert table.rows == ({"label": "; DELETE FROM readings"},)


def test_real_empty_result_keeps_types(pg_source: dict[str, Any]):
    table = run(
        query_config(pg_source, f"SELECT * FROM {relation(pg_source)} WHERE false")
    )
    assert table.rows == ()
    assert len(table.data_schema.columns) == 6
    assert table.data_schema.columns[2].dtype == "string"


def test_real_all_null_numeric_column_keeps_type(pg_source: dict[str, Any]):
    table = run(query_config(pg_source, "SELECT NULL::numeric AS amount"))
    assert table.rows == ({"amount": None},)
    assert table.data_schema.columns[0].dtype == "string"


def test_real_preview_enforces_cell_cap_and_reports_sentinel(pg_source: dict[str, Any]):
    observations: list[PreviewObservation] = []
    table = PostgresSource().preview(
        pg_source,
        {},
        BlockContext("integration", "pg", observe_preview=observations.append),
        PreviewLimits(max_rows=20, max_cells=6),
    )["table"][0]
    assert isinstance(table, Table)
    assert len(table.rows) == 1
    assert observations[0].truncated
    assert observations[0].inspected_rows == 2
    assert observations[0].full_row_count is None


def test_real_execution_overflow_is_an_error(pg_source: dict[str, Any]):
    with pytest.raises(BlockError) as caught:
        run({**pg_source, "max_rows": 1})
    assert caught.value.failure.code == "postgres_row_limit"


def test_real_unsupported_empty_column_names_the_column(pg_source: dict[str, Any]):
    prepared_settings = query_config(
        pg_source, "SELECT '{}'::jsonb AS payload WHERE false"
    )
    with pytest.raises(BlockError) as caught:
        run(prepared_settings)
    assert caught.value.failure.code == "postgres_unsupported_type"
    assert caught.value.failure.field == "payload"


def test_real_statement_timeout_is_actionable(pg_source: dict[str, Any]):
    prepared_settings = query_config(
        pg_source, "SELECT 1 AS n FROM pg_sleep(0.2)", statement_timeout_ms=20
    )
    with pytest.raises(BlockError) as caught:
        run(prepared_settings)
    assert caught.value.failure.code == "postgres_timeout"
    assert "timeout" in caught.value.failure.reason


def test_real_wrong_secret_is_private_auth_failure(
    pg_source: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    wrong = "synthetic-invalid-source-secret-123"
    monkeypatch.setenv("LPS_SECRET_CI_POSTGRES", wrong)
    with pytest.raises(BlockError) as caught:
        run(pg_source)
    assert caught.value.failure.code == "postgres_auth_failed"
    assert wrong not in str(caught.value) + caplog.text


def test_real_closed_port_is_actionable_network_failure(pg_source: dict[str, Any]):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        with pytest.raises(BlockError) as caught:
            run(
                {
                    **pg_source,
                    "connection": {
                        **pg_source["connection"],
                        "host": "127.0.0.1",
                        "port": port,
                    },
                }
            )
    assert caught.value.failure.code == "postgres_network_error"


def test_http_preview_select_then_saved_execution_publishes_exact_data(
    bench: Workbench,
    pg_source: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
):
    source = node(
        "pg",
        "source.postgres",
        query_config(pg_source, f"SELECT * FROM {relation(pg_source)} ORDER BY id"),
    )
    selected = node("select", "transform.select", {"columns": ["id", "amount"]})
    definition = linear(source, selected)
    # The budget applies at every node, including the six-column source row.
    preview = bench.preview(definition, "select", max_rows=1, max_cells=6)
    assert preview.status_code == 200, preview.text
    assert preview.json()["rows"] == [
        {"id": 1, "amount": "12345678901234567890.123456789012"}
    ]
    assert preview.json()["truncated"]
    assert preview.json()["full_row_count"] is None
    assert preview.json()["evaluated_node_ids"] == ["pg", "select"]
    detail = bench.run_pipeline(
        linear(
            source,
            selected,
            node("sink", "sink.parquet", {"resource_ref": "postgres.parquet"}),
        )
    )
    assert detail["state"] == "succeeded", detail["error"]
    assert len(detail["outputs"]) == 1
    result = bench.query(detail["outputs"][0]["id"], limit=10)
    assert result.status_code == 200, result.text
    assert "12345678901234567890.123456789012" in result.text
    assert (
        os.environ["LPS_SECRET_CI_POSTGRES"]
        not in preview.text + str(detail) + caplog.text
    )


def test_failed_source_does_not_publish_partial_artifacts(
    bench: Workbench,
    pg_source: dict[str, Any],
):
    detail = bench.run_pipeline(
        linear(
            node("pg", "source.postgres", {**pg_source, "max_rows": 1}),
            node("sink", "sink.csv", {"resource_ref": "incomplete.csv"}),
        )
    )
    assert detail["state"] == "failed"
    assert detail["error"]["code"] == "postgres_row_limit"
    assert detail["outputs"] == []
    assert not (bench.root / "incomplete.csv").exists()


def test_http_preview_preserves_actionable_error(
    bench: Workbench,
    pg_source: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.delenv("LPS_SECRET_CI_POSTGRES")
    response = bench.preview(linear(node("pg", "source.postgres", pg_source)), "pg")
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "postgres_secret_unavailable"


def test_real_read_only_transaction_rejects_writing_function(pg_source: dict[str, Any]):
    settings = pg_source["connection"]
    with psycopg.connect(
        host=settings["host"],
        port=settings["port"],
        dbname=settings["database"],
        user=settings["user"],
        password=os.environ["LPS_SECRET_CI_POSTGRES"],
        sslmode="disable",
        autocommit=True,
    ) as admin:
        function = sql.Identifier(pg_source["schema_name"], "attempt_write")
        admin.execute(
            sql.SQL(
                "CREATE FUNCTION {}() RETURNS bigint LANGUAGE SQL AS "
                "'INSERT INTO {}.readings(id) VALUES (3) RETURNING id'"
            ).format(function, sql.Identifier(pg_source["schema_name"]))
        )
        prepared_relation_sql = function.as_string()
        prepared_settings = query_config(
            pg_source, f"SELECT {prepared_relation_sql}() AS n"
        )
        with pytest.raises(BlockError) as caught:
            run(prepared_settings)
        assert caught.value.failure.code == "postgres_query_error"
        assert admin.execute(
            sql.SQL("SELECT count(*) FROM {}").format(
                sql.Identifier(pg_source["schema_name"], "readings")
            )
        ).fetchone() == (2,)
