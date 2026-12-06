# AI contribution: below 50% AI-generated
"""Execute HTTP API (#29), and app shutdown stopping scheduled runs (#129)."""

import threading
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.metadata.database import Database
from app.pipelines import api as pipelines_api
from app.schedules.runner import ScheduleShutdownTimedOut


def manual_graph() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "nodes": [{"id": "n0", "block_id": "trigger.manual", "block_version": "1.0.0"}],
        "edges": [],
    }


def invalid_graph() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "nodes": [{"id": "n0", "block_id": "no.such.block", "block_version": "1"}],
        "edges": [],
    }


def pipelines_path(client: TestClient) -> str:
    project = client.post("/api/v1/projects", json={"name": "Execute"}).json()
    return f"/api/v1/projects/{project['id']}/pipelines"


def create(client: TestClient, path: str, definition: dict[str, Any]) -> str:
    response = client.post(path, json={"name": "P", "definition": definition})
    assert response.status_code == 201, response.text
    return response.json()["id"]  # type: ignore[no-any-return]


def test_execute_runs_the_latest_revision_and_returns_its_run_id(client: TestClient):
    path = pipelines_path(client)
    pipeline_id = create(client, path, manual_graph())

    response = client.post(f"{path}/{pipeline_id}/execute")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["state"] == "succeeded"

    detail = client.get(f"/api/v1/runs/{body['run_id']}")
    assert detail.status_code == 200
    assert detail.json()["state"] == "succeeded"


def test_execute_unknown_pipeline_is_structured_404(client: TestClient):
    path = pipelines_path(client)
    response = client.post(f"{path}/00000000-0000-0000-0000-000000000000/execute")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "pipeline_not_found"


def test_execute_revision_conflict_creates_no_run(client: TestClient):
    path = pipelines_path(client)
    pipeline_id = create(client, path, manual_graph())
    saved = client.patch(
        f"{path}/{pipeline_id}", json={"name": "Updated", "expected_revision": 1}
    )
    assert saved.status_code == 200
    assert saved.json()["revision"] == 2

    response = client.post(
        f"{path}/{pipeline_id}/execute", json={"expected_revision": 1}
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "revision_conflict"
    assert client.get("/api/v1/runs").json()["total"] == 0


def test_execute_exact_revision(client: TestClient):
    path = pipelines_path(client)
    pipeline_id = create(client, path, manual_graph())
    response = client.post(
        f"{path}/{pipeline_id}/execute", json={"expected_revision": 1}
    )
    assert response.status_code == 201, response.text
    assert set(response.json()) == {"run_id", "state"}
    detail = client.get(f"/api/v1/runs/{response.json()['run_id']}").json()
    assert detail["revision"] == 1
    assert detail["state"] == "succeeded"


@pytest.mark.parametrize("value", [0, -1, True, False, "1", 1.0, 1.5, [], {}])
def test_execute_rejects_invalid_expected_revision(client: TestClient, value: Any):
    path = pipelines_path(client)
    pipeline_id = create(client, path, manual_graph())
    response = client.post(
        f"{path}/{pipeline_id}/execute", json={"expected_revision": value}
    )
    assert response.status_code == 422
    assert client.get("/api/v1/runs").json()["total"] == 0


@pytest.mark.parametrize("payload", [None, {}, {"expected_revision": None}])
def test_execute_without_guard_runs_latest(client: TestClient, payload: Any):
    path = pipelines_path(client)
    pipeline_id = create(client, path, invalid_graph())
    saved = client.put(
        f"{path}/{pipeline_id}",
        json={"name": "P", "expected_revision": 1, "definition": manual_graph()},
    )
    assert saved.status_code == 200
    response = client.post(f"{path}/{pipeline_id}/execute", json=payload)
    assert response.status_code == 201, response.text
    detail = client.get(f"/api/v1/runs/{response.json()['run_id']}").json()
    assert detail["revision"] == 2
    assert detail["state"] == "succeeded"


def test_execute_uses_captured_revision_if_latest_changes(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    path = pipelines_path(client)
    pipeline_id = create(client, path, manual_graph())

    original_folder = pipelines_api.execution_folder

    def save_after_capture(db: Database, selected_pipeline: str) -> Path | None:
        # This boundary is after the guarded read and before execute_revision.
        saved = client.put(
            f"{path}/{pipeline_id}",
            json={"name": "P", "expected_revision": 1, "definition": invalid_graph()},
        )
        assert saved.status_code == 200
        assert saved.json()["revision"] == 2
        return original_folder(db, selected_pipeline)

    monkeypatch.setattr(pipelines_api, "execution_folder", save_after_capture)
    response = client.post(
        f"{path}/{pipeline_id}/execute", json={"expected_revision": 1}
    )
    assert response.status_code == 201, response.text
    detail = client.get(f"/api/v1/runs/{response.json()['run_id']}").json()
    assert detail["revision"] == 1
    assert detail["state"] == "succeeded"
    assert client.get(f"{path}/{pipeline_id}").json()["revision"] == 2


def test_execute_invalid_pipeline_is_structured_422_and_creates_no_run(
    client: TestClient,
):
    path = pipelines_path(client)
    pipeline_id = create(client, path, invalid_graph())

    response = client.post(f"{path}/{pipeline_id}/execute")
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "block_unavailable"
    assert error["node_context"] == "n0"

    runs = client.get("/api/v1/runs").json()
    assert runs["total"] == 0


def test_shutdown_stops_the_schedule_runner_thread(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """No background thread survives the app lifespan ending (#29, #129)."""
    monkeypatch.setattr(settings, "metadata_path", tmp_path / "shutdown.sqlite3")
    with TestClient(app):
        assert any(t.name == "schedule-runner" for t in threading.enumerate())
    assert not any(t.name == "schedule-runner" for t in threading.enumerate())


def test_shutdown_timeout_preserves_database_ownership(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    monkeypatch.setattr(settings, "metadata_path", tmp_path / "timeout.sqlite3")
    closed = []

    def timed_out(*, join_timeout: float = 30.0) -> None:
        raise ScheduleShutdownTimedOut(("blocked-pipeline",))

    with pytest.raises(ScheduleShutdownTimedOut):
        with TestClient(app):
            database = app.state.database
            runner = app.state.schedule_runner
            original_close = database.close
            original_stop = runner.stop
            monkeypatch.setattr(database, "close", lambda: closed.append(True))
            monkeypatch.setattr(runner, "stop", timed_out)
    try:
        assert not closed
        assert app.state.database is database
        assert app.state.schedule_runner is runner
        assert "database disposal deferred" in caplog.text
        # The handle remains usable; a failed shutdown did not dispose it.
        with database.transaction():
            pass
    finally:
        original_stop(join_timeout=5)
        original_close()
        app.state.database = app.state.schedule_runner = None


def test_removed_release_1_timer_endpoints_are_gone(client: TestClient):
    path = pipelines_path(client)
    pipeline_id = create(client, path, manual_graph())

    for suffix in ("timer", "timer/start", "timer/stop"):
        response = client.post(f"{path}/{pipeline_id}/{suffix}")
        assert response.status_code in (404, 405), suffix
