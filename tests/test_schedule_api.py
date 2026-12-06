# AI contribution: 50% or more AI-generated
"""Schedule API over real SQLite metadata, and its migration (#152)."""

from collections.abc import Iterator
from datetime import UTC, datetime
import logging
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

from alembic import command
from fastapi.testclient import TestClient
from httpx import Response
import pytest
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.main import app
from app.metadata.database import Database
from app.metadata.migrate import check, migration_config, upgrade
from app.metadata.models import Run, Schedule
from app.schedules.api import clock
from tests.integration_support import Workbench, linear, node

DAILY = {"cron_expression": "30 2 * * *", "time_zone": "America/Toronto"}


@pytest.fixture(autouse=True)
def before_spring_change() -> Iterator[None]:
    app.dependency_overrides[clock] = lambda: datetime(2026, 3, 7, 8, tzinfo=UTC)
    yield
    app.dependency_overrides.pop(clock)


@pytest.fixture
def pipeline_id(bench: Workbench) -> str:
    source = node("source", "source.csv", {"resource_ref": bench.write_csv()})
    sink = node("sink", "sink.csv", {"resource_ref": "result.csv"})
    return bench.save(linear(source, sink))


@pytest.fixture
def url(bench: Workbench, pipeline_id: str) -> str:
    return f"{bench.pipelines}/{pipeline_id}/schedules"


def create(client: TestClient, url: str, **changes: Any) -> Response:
    return cast(Response, client.post(url, json={**DAILY, **changes}))


def error_code(response: Response) -> str:
    return str(response.json()["error"]["code"])


def test_create_returns_the_exact_next_run_across_the_clock_change(
    client: TestClient, url: str, pipeline_id: str
):
    response = create(client, url)

    assert response.status_code == 201
    body = response.json()
    assert body["pipeline_id"] == pipeline_id
    assert body["enabled"] is True
    assert body["missed_run_policy"] == "skip"
    assert body["next_run_at"] == "2026-03-08T07:30:00Z"
    assert body["next_run_local"] == "2026-03-08T03:30:00-04:00"
    assert body["problem"] is None


def test_schedules_survive_an_api_restart(client: TestClient, url: str):
    created = create(client, url, missed_run_policy="run_once").json()

    with TestClient(app) as restarted:
        assert restarted.get(f"{url}/{created['id']}").json() == created


def test_creating_a_schedule_does_not_run_it_before_its_time(
    client: TestClient, url: str
):
    # The runner (#129) is woken by the create, but the first run is at the
    # next whole minute, never at creation.
    create(client, url, cron_expression="* * * * *")

    with cast(Database, app.state.database).transaction() as session:
        assert session.scalars(select(Run)).all() == []


def test_list_is_ordered_paginated_and_scoped_to_the_pipeline(
    client: TestClient, bench: Workbench, url: str
):
    ids = [
        create(client, url, cron_expression=f"{minute} 0 * * *").json()["id"]
        for minute in range(3)
    ]
    other = bench.save(linear(node("only", "trigger.manual")))
    create(client, f"{bench.pipelines}/{other}/schedules")

    page = client.get(url, params={"offset": 1, "limit": 1}).json()
    assert page["total"] == 3
    assert [item["id"] for item in page["items"]] == ids[1:2]
    assert len(client.get(url).json()["items"]) == 3


def test_update_changes_only_the_supplied_fields(client: TestClient, url: str):
    created = create(client, url).json()

    response = client.patch(
        f"{url}/{created['id']}", json={"cron_expression": "0 6 * * mon"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["cron_expression"] == "0 6 * * MON"
    assert body["time_zone"] == "America/Toronto"
    assert body["next_run_at"] == "2026-03-09T10:00:00Z"


def test_disable_clears_the_next_run_and_enable_restores_it(
    client: TestClient, url: str
):
    created = create(client, url).json()
    item = f"{url}/{created['id']}"

    disabled = client.patch(item, json={"enabled": False}).json()
    assert disabled["enabled"] is False
    assert disabled["next_run_at"] is None
    assert disabled["next_run_local"] is None

    enabled = client.patch(item, json={"enabled": True}).json()
    assert enabled["next_run_at"] == created["next_run_at"]


def test_an_update_without_a_real_change_keeps_the_timestamp(
    client: TestClient, url: str
):
    created = create(client, url).json()
    item = f"{url}/{created['id']}"

    same = client.patch(item, json={"time_zone": "America/Toronto"}).json()
    assert same["updated_at"] == created["updated_at"]
    moved = client.patch(item, json={"time_zone": "UTC"}).json()
    assert moved["updated_at"] > created["updated_at"]


@pytest.mark.parametrize(
    "changes,code,message",
    [
        ({"cron_expression": "61 * * * *"}, "invalid_cron_expression", "outside 0-59"),
        ({"cron_expression": "daily"}, "invalid_cron_expression", "five fields"),
        ({"cron_expression": "0 0 30 2 *"}, "cron_never_runs", "never matches"),
        ({"time_zone": "Mars/Base"}, "unknown_time_zone", "IANA name"),
        ({"time_zone": "../../etc/passwd"}, "unknown_time_zone", "IANA name"),
    ],
)
def test_unusable_timing_is_refused_on_create_and_update(
    client: TestClient, url: str, changes: dict[str, str], code: str, message: str
):
    existing = create(client, url, cron_expression="0 9 * * *").json()

    for response in (
        create(client, url, **changes),
        client.patch(f"{url}/{existing['id']}", json=changes),
    ):
        assert response.status_code == 422
        assert error_code(response) == code
        assert message in response.json()["error"]["message"]
    assert client.get(url).json()["items"] == [existing]


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"cron_expression": "* * * * *"},
        {**DAILY, "enabled": "yes"},
        {**DAILY, "enabled": 1},
        {**DAILY, "missed_run_policy": "run_all"},
        {**DAILY, "cron_expression": ""},
        {**DAILY, "cron_expression": "1" * 256},
        {**DAILY, "next_run_at": "2030-01-01T00:00:00Z"},
    ],
)
def test_malformed_create_requests_get_a_schedule_message(
    client: TestClient, url: str, payload: dict[str, Any]
):
    response = client.post(url, json=payload)

    assert response.status_code == 422
    assert error_code(response) == "validation_error"
    assert "Invalid schedule request" in response.json()["error"]["message"]


@pytest.mark.parametrize(
    "payload", [{}, {"enabled": None}, {"pipeline_id": "other"}, {"enabled": "false"}]
)
def test_malformed_updates_change_nothing(
    client: TestClient, url: str, payload: dict[str, Any]
):
    created = create(client, url).json()

    response = client.patch(f"{url}/{created['id']}", json=payload)

    assert response.status_code == 422
    assert client.get(f"{url}/{created['id']}").json() == created


def test_duplicate_timing_conflicts_even_when_spelled_differently(
    client: TestClient, url: str
):
    first = create(client, url, cron_expression="0 6 * * mon").json()
    assert first["cron_expression"] == "0 6 * * MON"

    duplicate = create(client, url, cron_expression=" 0  6 * * Mon ")
    assert duplicate.status_code == 409
    assert error_code(duplicate) == "schedule_conflict"

    second = create(client, url).json()
    moved = client.patch(
        f"{url}/{second['id']}", json={"cron_expression": "0 6 * * MON"}
    )
    assert moved.status_code == 409
    assert client.get(f"{url}/{second['id']}").json() == second


def test_equivalent_timing_conflicts_and_keeps_the_typed_text(
    client: TestClient, url: str
):
    first = create(client, url, cron_expression="0 9 * * MON-FRI").json()
    assert first["cron_expression"] == "0 9 * * MON-FRI"

    duplicate = create(client, url, cron_expression="0 9 * * 1-5")
    assert duplicate.status_code == 409
    assert error_code(duplicate) == "schedule_conflict"
    # The same wall-clock time in another zone is a different moment.
    other = create(client, url, cron_expression="0 9 * * 1-5", time_zone="UTC")
    assert other.status_code == 201

    moved = client.patch(
        f"{url}/{other.json()['id']}", json={"time_zone": "America/Toronto"}
    )
    assert moved.status_code == 409
    assert client.get(url).json()["items"] == [first, other.json()]


def test_a_schedule_may_be_respelled_without_conflicting_with_itself(
    client: TestClient, url: str
):
    created = create(client, url, cron_expression="0 9 * * 1-5").json()

    response = client.patch(
        f"{url}/{created['id']}", json={"cron_expression": "0 9 * * MON-FRI"}
    )

    assert response.status_code == 200
    assert response.json()["cron_expression"] == "0 9 * * MON-FRI"


def test_equivalent_timing_is_allowed_on_another_pipeline(
    client: TestClient, bench: Workbench, url: str
):
    create(client, url, cron_expression="0 9 * * 1-5")
    sibling = bench.save(linear(node("only", "trigger.manual")))

    response = create(
        client,
        f"{bench.pipelines}/{sibling}/schedules",
        cron_expression="0 9 * * MON-FRI",
    )

    assert response.status_code == 201


@pytest.mark.parametrize(
    "stored,problem",
    [("0 0 31 2 *", "never_runs"), ("not cron", "timing_unavailable")],
)
def test_unusable_stored_expressions_are_reported_without_blocking_others(
    client: TestClient,
    url: str,
    caplog: pytest.LogCaptureFixture,
    stored: str,
    problem: str,
):
    """Create refuses these, but a row can predate a rule or be edited directly."""
    created = create(client, url).json()
    with cast(Database, app.state.database).transaction(write=True) as session:
        schedule = session.get(Schedule, created["id"])
        assert schedule is not None
        schedule.cron_expression = stored

    with caplog.at_level(logging.WARNING):
        body = client.get(f"{url}/{created['id']}").json()
    assert body["problem"] == problem
    assert body["next_run_at"] is None
    assert created["id"] in caplog.text

    assert create(client, url, cron_expression="0 9 * * *").status_code == 201
    disabled = client.patch(f"{url}/{created['id']}", json={"enabled": False})
    assert disabled.json()["problem"] is None


def test_api_documentation_describes_the_missed_run_policy(client: TestClient):
    schemas = client.get("/openapi.json").json()["components"]["schemas"]
    for name in ("ScheduleCreate", "ScheduleUpdate", "ScheduleResponse"):
        field = schemas[name]["properties"]["missed_run_policy"]
        assert "run once however many were missed" in field["description"]


def test_schedules_are_not_reachable_through_another_project_or_pipeline(
    client: TestClient, bench: Workbench, url: str, pipeline_id: str
):
    created = create(client, url).json()
    sibling = bench.save(linear(node("only", "trigger.manual")))
    foreign = client.post("/api/v1/projects", json={"name": "Foreign"}).json()["id"]

    through_sibling = f"{bench.pipelines}/{sibling}/schedules/{created['id']}"
    through_project = (
        f"/api/v1/projects/{foreign}/pipelines/{pipeline_id}/schedules/{created['id']}"
    )
    for path, code in (
        (through_sibling, "schedule_not_found"),
        (through_project, "pipeline_not_found"),
    ):
        for response in (client.get(path), client.patch(path, json={"enabled": False})):
            assert response.status_code == 404
            assert error_code(response) == code
    assert client.get(f"{url}/{created['id']}").json()["enabled"] is True


def test_missing_resources_are_structured_404s(
    client: TestClient, bench: Workbench, url: str
):
    unknown = uuid4()
    assert error_code(client.get(f"{url}/{unknown}")) == "schedule_not_found"
    missing_pipeline = create(client, f"{bench.pipelines}/{unknown}/schedules")
    assert error_code(missing_pipeline) == "pipeline_not_found"
    missing_project = create(client, url.replace(bench.project_id, str(unknown)))
    assert error_code(missing_project) == "project_not_found"


def test_unreadable_stored_timing_is_reported_and_can_be_disabled(
    client: TestClient, url: str, caplog: pytest.LogCaptureFixture
):
    """A database can arrive from a host whose time zone data had more names."""
    created = create(client, url).json()
    healthy = create(client, url, cron_expression="0 9 * * *").json()
    with cast(Database, app.state.database).transaction(write=True) as session:
        schedule = session.get(Schedule, created["id"])
        assert schedule is not None
        schedule.time_zone = "Mars/Base"
    item = f"{url}/{created['id']}"

    with caplog.at_level(logging.WARNING):
        listed = client.get(url).json()["items"]
    assert [entry["problem"] for entry in listed] == ["timing_unavailable", None]
    assert listed[0]["next_run_at"] is None
    assert listed[1] == healthy
    assert created["id"] in caplog.text

    policy = client.patch(item, json={"missed_run_policy": "run_once"})
    assert policy.status_code == 200
    assert client.patch(item, json={"enabled": False}).json()["problem"] is None
    refused = client.patch(item, json={"enabled": True})
    assert error_code(refused) == "unknown_time_zone"


def migrate(database: Database, operation: str, revision: str) -> None:
    config = migration_config()
    with database.engine.begin() as connection:
        config.attributes["connection"] = connection
        getattr(command, operation)(config, revision)


@pytest.fixture
def populated(tmp_path: Path) -> Iterator[Database]:
    """A 0006 database that already holds a project and a pipeline."""
    database = Database(tmp_path / "populated.sqlite3")
    migrate(database, "upgrade", "0006")
    now = datetime(2026, 1, 1)
    with database.engine.begin() as connection:
        connection.execute(
            text("INSERT INTO projects (id, name, created_at) VALUES ('p', 'P', :now)"),
            {"now": now},
        )
        connection.execute(
            text(
                "INSERT INTO pipelines (id, project_id, name, created_at) "
                "VALUES ('l', 'p', 'L', :now)"
            ),
            {"now": now},
        )
    yield database
    database.close()


def insert_schedule(database: Database, **changes: Any) -> None:
    values = {
        "id": str(uuid4()),
        "pipeline_id": "l",
        "cron_expression": "0 6 * * *",
        "time_zone": "UTC",
        "enabled": True,
        "missed_run_policy": "skip",
        "now": datetime(2026, 1, 1),
        **changes,
    }
    with database.engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO schedules (id, pipeline_id, cron_expression, "
                "time_zone, enabled, missed_run_policy, created_at, updated_at) "
                "VALUES (:id, :pipeline_id, :cron_expression, :time_zone, "
                ":enabled, :missed_run_policy, :now, :now)"
            ),
            values,
        )


def test_migration_upgrades_and_downgrades_without_touching_pipelines(
    populated: Database,
):
    upgrade(populated)
    check(populated)
    insert_schedule(populated)

    migrate(populated, "downgrade", "0006")
    tables = inspect(populated.engine).get_table_names()
    assert "schedules" not in tables
    assert "run_quality_results" in tables
    with populated.engine.begin() as connection:
        assert connection.scalar(text("SELECT name FROM pipelines")) == "L"

    upgrade(populated)
    check(populated)
    with populated.engine.begin() as connection:
        assert connection.scalar(text("SELECT count(*) FROM schedules")) == 0


def test_last_handled_migration_keeps_existing_schedules(populated: Database):
    """0008 (#129) adds an empty column and removes it without losing rows."""
    migrate(populated, "upgrade", "0007")
    insert_schedule(populated)

    upgrade(populated)
    check(populated)
    with populated.engine.begin() as connection:
        handled = connection.scalar(text("SELECT last_handled_at FROM schedules"))
    assert handled is None

    migrate(populated, "downgrade", "0007")
    columns = {c["name"] for c in inspect(populated.engine).get_columns("schedules")}
    assert "last_handled_at" not in columns
    with populated.engine.begin() as connection:
        assert connection.scalar(text("SELECT count(*) FROM schedules")) == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"missed_run_policy": "run_all"},
        {"cron_expression": "  "},
        {"enabled": 2},
        {"pipeline_id": "missing"},
        {"time_zone": None},
        {},  # the same pipeline, expression and zone as the stored row
    ],
)
def test_database_refuses_invalid_and_duplicate_schedules(
    populated: Database, changes: dict[str, Any]
):
    upgrade(populated)
    insert_schedule(populated)

    with pytest.raises(IntegrityError):
        insert_schedule(populated, **changes)


def test_a_pipeline_with_a_schedule_cannot_be_deleted(populated: Database):
    upgrade(populated)
    insert_schedule(populated)

    with populated.engine.begin() as connection:
        statement = text("DELETE FROM pipelines")
        with pytest.raises(IntegrityError):
            connection.execute(statement)
