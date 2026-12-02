# AI contribution: 50% or more AI-generated
"""Structured query validation endpoint (#149)."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.metadata.models import OutputEndpoint
from tests.test_artifact_api import db_of, registered


def url(artifact_id: str) -> str:
    return f"/api/v1/artifacts/{artifact_id}/structured-query/validate"


def test_valid_grouped_query_returns_output_columns(client: TestClient):
    artifact_id = registered(client)
    response = client.post(
        url(artifact_id),
        json={
            "group_by": ["name"],
            "aggregates": [
                {"column": "value", "function": "sum", "output_name": "total"}
            ],
            "sort": [{"column": "total", "direction": "desc"}],
            "limit": 20,
        },
    )
    assert response.status_code == 200
    assert response.json() == {
        "schema_version": 1,
        "artifact_id": artifact_id,
        "valid": True,
        "columns": [
            {"name": "name", "dtype": "string"},
            {"name": "total", "dtype": "integer"},
        ],
        "grouped": True,
        "offset": 0,
        "limit": 20,
    }


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"columns": ["missing"]}, "columns[0]"),
        ({"filters": [{"column": "value", "value": "1"}]}, "filters[0].value"),
        ({"limit": 0}, "limit"),
        ({"sql": "SELECT 1"}, "query"),
    ],
)
def test_invalid_query_names_the_field(
    client: TestClient, payload: dict[str, object], field: str
):
    response = client.post(url(registered(client)), json=payload)
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "invalid_query"
    assert error["field"] == field
    assert error["message"]
    assert response.headers["X-Correlation-ID"] == error["correlation_id"]


def test_submitted_values_are_not_echoed_or_logged(
    client: TestClient, caplog: pytest.LogCaptureFixture
):
    secret = "private-value-149"
    response = client.post(
        url(registered(client)),
        json={"filters": [{"column": "value", "value": secret}], secret: 1},
    )
    assert response.status_code == 422
    assert secret not in response.text
    assert secret not in caplog.text


def test_missing_artifact_is_404(client: TestClient):
    response = client.post(url(str(uuid4())), json={})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "artifact_not_found"
    assert "field" not in response.json()["error"]


def test_csv_artifact_is_not_queryable(client: TestClient):
    response = client.post(url(registered(client, format_="csv")), json={})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "artifact_not_queryable"


def test_artifact_without_schema_is_not_queryable(client: TestClient):
    artifact_id = registered(client)
    with db_of(client).transaction(write=True) as session:
        output = session.get(OutputEndpoint, artifact_id)
        assert output is not None
        output.schema_json = {}  # the column is NOT NULL; empty means unknown
    response = client.post(url(artifact_id), json={})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "artifact_not_queryable"


def test_validation_does_not_read_the_parquet_file(client: TestClient):
    # Checking a query is metadata-only; a missing file matters only to #128.
    artifact_id = registered(client)
    with db_of(client).transaction(write=True) as session:
        output = session.get(OutputEndpoint, artifact_id)
        assert output is not None
        output.artifact_ref = "outputs/elsewhere.parquet"
    assert client.post(url(artifact_id), json={}).status_code == 200


def test_body_that_is_not_json_is_refused(client: TestClient):
    response = client.post(
        url(registered(client)),
        content=b"not json",
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422
