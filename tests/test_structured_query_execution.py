# AI contribution: 50% or more AI-generated
"""Verify SQL construction, cancellation and the real Parquet API path (#128)."""

from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient

from app.artifacts import execution
from app.artifacts.structured import check_query, parse_query
from app.blocks.contracts import Column, DataSchema
from app.metadata.models import OutputEndpoint
from tests.test_artifact_api import artifact_folder, db_of, registered


def query_url(artifact_id: str) -> str:
    return f"/api/v1/artifacts/{artifact_id}/structured-query"


def write_fixture(client: TestClient, table: pa.Table, schema: DataSchema) -> str:
    artifact_id = registered(client)
    pq.write_table(
        table, artifact_folder(client, artifact_id) / "outputs/result.parquet"
    )
    with db_of(client).transaction(write=True) as session:
        output = session.get(OutputEndpoint, artifact_id)
        assert output is not None
        output.schema_json = schema.model_dump(mode="json")
        output.row_count = table.num_rows
    return artifact_id


def test_sql_quotes_identifiers_and_binds_literals() -> None:
    name = 'sensor "A"'
    value = "operator's reading"
    schema = DataSchema(columns=(Column(name=name, dtype="string", nullable=True),))
    checked = check_query(
        schema,
        parse_query(
            {
                "filters": [
                    {"column": name, "value": value},
                    {"column": name, "operator": "is_not_null"},
                ],
                "limit": 2,
                "offset": 1,
            }
        ),
    )
    statement, parameters = execution.build_page_query(
        checked, schema, Path("x.parquet")
    )
    assert 'src."sensor ""A""" = ? AND src."sensor ""A""" IS NOT NULL' in statement
    assert value not in statement
    assert statement.endswith("ORDER BY src.file_row_number ASC LIMIT ? OFFSET ?")
    assert parameters == ["x.parquet", value, 3, 1]


def test_grouped_api_applies_all_aggregates_and_pages_ties(client: TestClient) -> None:
    schema = DataSchema(
        columns=(
            Column(name="machine", dtype="string", nullable=False),
            Column(name="reading", dtype="integer", nullable=True),
        )
    )
    artifact_id = write_fixture(
        client,
        pa.table(
            {
                "machine": ["z", "b", "a", "a", "b", "a", "ignored"],
                "reading": [8, 4, 3, 5, 4, None, -1],
            }
        ),
        schema,
    )
    payload = {
        "filters": [{"column": "reading", "operator": "ge", "value": 0}],
        "group_by": ["machine"],
        "aggregates": [
            {"column": "reading", "function": fn, "output_name": fn}
            for fn in ("count", "sum", "mean", "min", "max")
        ],
        "sort": [{"column": "sum", "direction": "desc"}],
        "limit": 2,
    }
    response = client.post(query_url(artifact_id), json=payload)
    assert response.status_code == 200, response.text
    page = response.json()
    assert page["artifact_id"] == artifact_id
    assert page["columns"][3] == {"name": "mean", "dtype": "number"}
    assert page["rows"] == [["a", 2, 8, 4.0, 3, 5], ["b", 2, 8, 4.0, 4, 4]]
    assert page["limit"] == 2 and page["has_more"] is True
    second = client.post(query_url(artifact_id), json={**payload, "offset": 2}).json()
    assert second["rows"] == [["z", 1, 8, 8.0, 8, 8]]
    assert second["offset"] == 2 and second["has_more"] is False
    default_sort = client.post(query_url(artifact_id), json={"group_by": ["machine"]})
    assert default_sort.json()["rows"] == [["a"], ["b"], ["ignored"], ["z"]]


def test_plain_api_pages_stably_with_reserved_names_and_tied_nulls(
    client: TestClient,
) -> None:
    schema = DataSchema(
        columns=tuple(
            Column(name=name, dtype="integer", nullable=True)
            for name in ("file_row_number", "ordinality", "score")
        )
    )
    artifact_id = write_fixture(
        client,
        pa.table(
            {
                "file_row_number": [9, 7, 3],
                "ordinality": [13, 12, 14],
                "score": [None, 5, 5],
            }
        ),
        schema,
    )
    path = query_url(artifact_id)
    payload = {"columns": ["file_row_number"], "limit": 2}
    assert client.post(path, json=payload).json()["rows"] == [[9], [7]]
    payload["sort"] = [{"column": "score", "direction": "desc"}]
    assert client.post(path, json=payload).json()["rows"] == [[7], [3]]
    second = client.post(path, json={**payload, "offset": 2}).json()
    assert second["rows"] == [[9]] and second["has_more"] is False


def test_api_treats_quoted_literals_as_data_and_empty_filters_as_empty(
    client: TestClient,
) -> None:
    name = 'sensor "A"'
    value = "operator's reading"
    schema = DataSchema(columns=(Column(name=name, dtype="string", nullable=True),))
    artifact_id = write_fixture(client, pa.table({name: [value, None]}), schema)
    path = query_url(artifact_id)
    assert client.post(
        path, json={"filters": [{"column": name, "value": value}]}
    ).json()["rows"] == [[value]]
    empty = client.post(path, json={"filters": [{"column": name, "value": "other"}]})
    assert empty.json()["rows"] == []
    assert empty.json()["has_more"] is False
    invalid = client.post(path, json={"columns": ['unregistered "name"']})
    assert invalid.status_code == 422
    assert invalid.json()["error"]["field"] == "columns[0]"


def test_case_distinct_columns_retain_their_values(client: TestClient) -> None:
    schema = DataSchema(
        columns=tuple(
            Column(name=name, dtype="integer", nullable=False)
            for name in ("Reading", "reading")
        )
    )
    artifact_id = write_fixture(
        client, pa.table({"Reading": [1, 2], "reading": [70, 80]}), schema
    )
    path = query_url(artifact_id)
    assert client.post(path, json={}).json()["rows"] == [[1, 70], [2, 80]]
    grouped = client.post(path, json={"group_by": ["Reading", "reading"]})
    assert grouped.json()["rows"] == [[1, 70], [2, 80]]


def test_missing_physical_column_cannot_reveal_duckdb_filename(
    client: TestClient,
) -> None:
    schema = DataSchema(
        columns=(Column(name="filename", dtype="string", nullable=False),)
    )
    artifact_id = write_fixture(client, pa.table({"other": ["value"]}), schema)
    response = client.post(query_url(artifact_id), json={})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "artifact_unavailable"
    assert "result.parquet" not in response.text


def test_timeout_returns_structured_error_and_next_query_succeeds(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = query_url(registered(client))
    with monkeypatch.context() as local:
        local.setattr(execution, "QUERY_TIMEOUT_SECONDS", 0.0)
        response = client.post(path, json={})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "query_timeout"
    assert client.post(path, json={}).status_code == 200


def test_deadline_interrupts_native_duckdb(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(execution, "QUERY_TIMEOUT_SECONDS", 0.02)
    with duckdb.connect() as connection:
        connection.execute("SET threads = 1")
        with pytest.raises(execution.ArtifactQueryTimeout) as failure:
            execution._fetch_page(
                connection,
                "SELECT sum(i * j) FROM range(15000) a(i), range(15000) b(j)",
                [],
            )
        assert isinstance(failure.value.__cause__, duckdb.InterruptException)
        assert connection.execute("SELECT 1").fetchone() == (1,)
