# AI contribution: 50% or more AI-generated
"""Schedules survive an API restart and apply their missed-run policy (#129).

Integration across the schedule API, the database, the app lifespan, the
runner and the runs API. Downtime is simulated by moving the schedule's
``updated_at`` back three hours while the API is stopped.
"""

import time
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.metadata.database import Database
from app.metadata.models import Schedule, utc_now

MANUAL = {
    "schema_version": 1,
    "nodes": [{"id": "n0", "block_id": "trigger.manual", "block_version": "1.0.0"}],
    "edges": [],
}


@pytest.fixture
def metadata(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    path = tmp_path / "restart.sqlite3"
    monkeypatch.setattr(settings, "metadata_path", path)
    monkeypatch.setattr(settings, "workspace_root", tmp_path / "workspace")
    yield path


def scheduled_pipeline(policy: str) -> tuple[str, str, str]:
    """Create a pipeline with an hourly schedule, then stop the API.

    Returns the schedule's API path, the pipeline ID and the schedule ID.
    """
    with TestClient(app) as client:
        project = client.post("/api/v1/projects", json={"name": "Restart"}).json()
        pipelines = f"/api/v1/projects/{project['id']}/pipelines"
        saved = client.post(pipelines, json={"name": "Report", "definition": MANUAL})
        assert saved.status_code == 201, saved.text
        pipeline_id: str = saved.json()["id"]
        created = client.post(
            f"{pipelines}/{pipeline_id}/schedules",
            json={
                "cron_expression": "0 * * * *",
                "time_zone": "UTC",
                "missed_run_policy": policy,
            },
        )
        assert created.status_code == 201, created.text
        schedule_id: str = created.json()["id"]
        return (
            f"{pipelines}/{pipeline_id}/schedules/{schedule_id}",
            pipeline_id,
            schedule_id,
        )


def stopped_for_three_hours(path: Path, schedule_id: str) -> None:
    database = Database(path)
    try:
        with database.transaction(write=True) as session:
            schedule = session.get_one(Schedule, schedule_id)
            schedule.updated_at = utc_now() - timedelta(hours=3)
    finally:
        database.close()


def runs_of(client: TestClient, pipeline_id: str) -> list[dict[str, Any]]:
    response = client.get("/api/v1/runs", params={"pipeline_id": pipeline_id})
    assert response.status_code == 200, response.text
    items: list[dict[str, Any]] = response.json()["items"]
    return items


def handled(schedule_id: str) -> bool:
    with app.state.database.transaction() as session:
        return session.get_one(Schedule, schedule_id).last_handled_at is not None


def wait_for(condition: Any, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "condition not met in time"
        time.sleep(0.05)


def test_run_once_schedule_runs_one_missed_run_after_restart(metadata: Path):
    _, pipeline_id, schedule_id = scheduled_pipeline("run_once")
    stopped_for_three_hours(metadata, schedule_id)

    with TestClient(app) as client:
        wait_for(
            lambda: any(r["state"] == "succeeded" for r in runs_of(client, pipeline_id))
        )
        time.sleep(0.3)  # give a wrong catch-up loop time to start more runs
        recorded = runs_of(client, pipeline_id)

    # Three hourly runs were missed; run_once runs exactly one of them.
    assert [run["state"] for run in recorded] == ["succeeded"]


def test_skip_schedule_runs_nothing_after_restart_but_stays_scheduled(
    metadata: Path,
):
    path, pipeline_id, schedule_id = scheduled_pipeline("skip")
    stopped_for_three_hours(metadata, schedule_id)

    with TestClient(app) as client:
        wait_for(lambda: handled(schedule_id))
        recorded = runs_of(client, pipeline_id)
        listed = client.get(path).json()

    assert recorded == []
    assert listed["enabled"] is True
    assert listed["next_run_at"] is not None
