# AI contribution: 50% or more AI-generated
"""GET /api/v1/runs/compare over runs recorded by the real executor (#127)."""

from typing import Any, cast
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.metadata.database import Database
from app.metadata.models import PipelineRevision, Project
from app.runs import execute_revision
from tests.run_support import chain, executor, seed_revision

URL = "/api/v1/runs/compare"


def db_of(client: TestClient) -> Database:
    return cast(Database, client.app.state.database)  # type: ignore[attr-defined]


def add_revision(db: Database, revision_id: str, definition: dict[str, Any]) -> str:
    """Save the next revision of the pipeline that ``revision_id`` belongs to."""
    with db.transaction(write=True) as session:
        first = session.get(PipelineRevision, revision_id)
        assert first is not None
        revision = PipelineRevision(
            pipeline_id=first.pipeline_id, revision=2, definition=definition
        )
        session.add(revision)
        session.flush()
        return revision.id


def run_of(db: Database, revision_id: str) -> str:
    return execute_revision(db, executor(), revision_id).run_id


def compare(client: TestClient, a: str, b: str) -> dict[str, Any]:
    response = client.get(URL, params={"a": a, "b": b})
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json())


def test_two_runs_of_one_revision_compare_every_block(client: TestClient):
    db = db_of(client)
    revision = seed_revision(db, chain("test.source", "test.double", "test.sink"))
    first, second = run_of(db, revision), run_of(db, revision)

    body = compare(client, first, second)

    assert body["schema_version"] == 1
    assert (body["a"]["id"], body["b"]["id"]) == (first, second)
    assert body["pipeline_id"] == body["a"]["pipeline_id"]
    assert [(r["node_id"], r["presence"]) for r in body["blocks"]] == [
        ("n0", "both"),
        ("n1", "both"),
        ("n2", "both"),
    ]
    double = body["blocks"][1]
    assert (double["a"]["rows_in"], double["a"]["rows_out"]) == (2, 2)
    assert (double["rows_in_change"], double["rows_out_change"]) == (0, 0)
    assert isinstance(double["duration_change_ms"], int)
    assert double["state_changed"] is False
    assert body["row_count_change"] == 0


def test_blocks_added_between_revisions_are_reported_not_errors(client: TestClient):
    db = db_of(client)
    before = seed_revision(db, chain("test.source", "test.sink"))
    after = add_revision(db, before, chain("test.source", "test.double", "test.sink"))
    old_run, new_run = run_of(db, before), run_of(db, after)

    body = compare(client, old_run, new_run)

    # chain() numbers nodes by position, so n1 changed from a sink to a
    # Double: that is a different step, reported as added plus removed.
    assert [(r["node_id"], r["presence"]) for r in body["blocks"]] == [
        ("n0", "both"),
        ("n1", "added"),
        ("n2", "added"),
        ("n1", "removed"),
    ]
    assert (body["a"]["revision"], body["b"]["revision"]) == (1, 2)

    reverse = compare(client, new_run, old_run)
    assert [r["presence"] for r in reverse["blocks"]] == [
        "both",
        "added",
        "removed",
        "removed",
    ]


def test_failed_and_skipped_blocks_show_state_changes(client: TestClient):
    db = db_of(client)
    broken = seed_revision(db, chain("test.source", "test.fail", "test.sink"))
    fixed = add_revision(db, broken, chain("test.source", "test.double", "test.sink"))
    failed_run, good_run = run_of(db, broken), run_of(db, fixed)

    body = compare(client, failed_run, good_run)

    assert (body["a"]["state"], body["b"]["state"]) == ("failed", "succeeded")
    sink = next(r for r in body["blocks"] if r["node_id"] == "n2")
    assert sink["presence"] == "both"
    assert sink["state_changed"] is True
    assert sink["a"]["state"] != "completed"
    assert sink["b"]["state"] == "completed"
    # The sink never ran in the failed run, so no change can be measured.
    assert sink["rows_in_change"] is None
    # Comparisons carry no error text, so nothing private can leak here.
    assert "hunter2" not in str(body) and "/home/alice" not in str(body)


def test_same_run_twice_shows_no_change(client: TestClient):
    db = db_of(client)
    run = run_of(db, seed_revision(db, chain("test.source", "test.double")))

    body = compare(client, run, run)

    assert (body["duration_change_ms"], body["row_count_change"]) == (0, 0)
    assert all(r["duration_change_ms"] == 0 for r in body["blocks"])
    assert not any(r["state_changed"] for r in body["blocks"])


def test_runs_of_different_pipelines_are_refused(client: TestClient):
    db = db_of(client)
    one = run_of(db, seed_revision(db, chain("test.source")))
    other = run_of(db, seed_revision(db, chain("test.source")))

    response = client.get(URL, params={"a": one, "b": other})

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "runs_not_comparable"
    assert "same pipeline" in error["message"]
    assert one not in response.text and other not in response.text


@pytest.mark.parametrize("missing", ["a", "b"])
def test_unknown_run_is_not_found(client: TestClient, missing: str):
    db = db_of(client)
    run = run_of(db, seed_revision(db, chain("test.source")))
    params = {"a": run, "b": run} | {missing: str(uuid4())}

    response = client.get(URL, params=params)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "run_not_found"


def test_run_in_another_workspace_is_not_found(client: TestClient):
    db = db_of(client)
    run = run_of(db, seed_revision(db, chain("test.source")))
    with db.transaction(write=True) as session:
        for project in session.query(Project):
            project.workspace_root = "another-workspace"

    response = client.get(URL, params={"a": run, "b": run})

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "run_not_found"


@pytest.mark.parametrize(
    "params",
    [{}, {"a": str(uuid4())}, {"b": str(uuid4())}, {"a": "nope", "b": str(uuid4())}],
)
def test_malformed_requests_get_guidance(client: TestClient, params: dict[str, str]):
    response = client.get(URL, params=params)

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert "a and b" in error["message"]
    assert "Traceback" not in response.text


def test_compare_route_is_listed_in_the_api_schema():
    assert URL in app.openapi()["paths"]
