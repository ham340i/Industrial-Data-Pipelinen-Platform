# AI contribution: 50% or more AI-generated
"""Background schedule runner: policies, no-overlap, failures, shutdown (#129).

Replaces the Release 1 timer tests (#29). Time comes from a fake clock and
passes are driven with ``tick()``, so no test waits for a real minute.
"""

import logging
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import select

from app.blocks.base import Block
from app.blocks.context import BlockContext
from app.blocks.contracts import BlockConfig, ControlSignal, PortValues
from app.blocks.registry import BlockRegistry
from app.execution import Executor
from app.metadata.database import Database
from app.metadata.migrate import upgrade
from app.metadata.models import PipelineRevision, Run, Schedule
from app.schedules.runner import (
    MAX_SLEEP_SECONDS,
    ScheduleRunner,
    ScheduleShutdownTimedOut,
)
from app.workspace_storage import pipeline_storage
from tests.run_support import SIGNAL, chain, descriptor, executor, seed_revision

LOGGER = "app.schedules.runner"
# The schedule was created just after 09:00; "* * * * *" is next due at 09:01.
CREATED = datetime(2026, 12, 7, 9, 0, 30)
DUE = datetime(2026, 12, 7, 9, 1, tzinfo=UTC)
ON_TIME = datetime(2026, 12, 7, 9, 1, 5, tzinfo=UTC)
NEXT_MINUTE = datetime(2026, 12, 7, 9, 2, 5, tzinfo=UTC)


class FakeClock:
    def __init__(self, now: datetime) -> None:
        self.at = now

    def now(self) -> datetime:
        return self.at


class GatedTrigger(Block[BlockConfig]):
    """Holds its run until the test releases it."""

    config_model = BlockConfig
    descriptor = descriptor("test.gated", "trigger", outputs=SIGNAL)

    def __init__(self) -> None:
        self.started = threading.Event()
        self.release = threading.Event()

    def _execute(
        self, config: BlockConfig, inputs: PortValues, context: BlockContext
    ) -> PortValues:
        self.started.set()
        assert self.release.wait(timeout=5)
        return {"signal": (ControlSignal(),)}


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Database]:
    database = Database(tmp_path / "runner.sqlite3")
    upgrade(database)
    yield database
    database.close()


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(ON_TIME)


def gated_executor(trigger: GatedTrigger) -> Executor:
    registry = BlockRegistry()
    registry.register(trigger)
    return Executor(registry)


def pipeline_with_schedule(
    db: Database,
    definition: dict[str, object] | None = None,
    *,
    cron: str = "* * * * *",
    policy: str = "skip",
    enabled: bool = True,
    last_handled: datetime | None = None,
) -> tuple[str, str]:
    """Seed a pipeline and one schedule; returns (pipeline ID, schedule ID)."""
    revision_id = seed_revision(db, definition or chain("test.trigger"))
    with db.transaction(write=True) as session:
        pipeline_id = session.get_one(PipelineRevision, revision_id).pipeline_id
        schedule = Schedule(
            pipeline_id=pipeline_id,
            cron_expression=cron,
            time_zone="UTC",
            enabled=enabled,
            missed_run_policy=policy,
            created_at=CREATED,
            updated_at=CREATED,
            last_handled_at=last_handled,
        )
        session.add(schedule)
        session.flush()
        return pipeline_id, schedule.id


def runs(db: Database) -> list[Run]:
    with db.transaction() as session:
        return list(session.scalars(select(Run).order_by(Run.created_at)))


def last_handled(db: Database, schedule_id: str) -> datetime | None:
    with db.transaction() as session:
        return session.get_one(Schedule, schedule_id).last_handled_at


def finish(runner: ScheduleRunner) -> None:
    assert runner.wait_idle(timeout=5)


# Running on time and choosing what to run ---------------------------------


def test_runs_a_due_schedule_and_records_it_as_handled(db: Database, clock: FakeClock):
    _, schedule_id = pipeline_with_schedule(db)
    runner = ScheduleRunner(db, executor(), clock=clock)

    runner.tick()
    finish(runner)

    assert [run.state for run in runs(db)] == ["succeeded"]
    assert last_handled(db, schedule_id) == ON_TIME.replace(tzinfo=None)


def test_does_not_run_the_same_occurrence_twice(db: Database, clock: FakeClock):
    pipeline_with_schedule(db)
    runner = ScheduleRunner(db, executor(), clock=clock)

    runner.tick()
    finish(runner)
    runner.tick()  # same instant again: 09:01 is already handled
    finish(runner)

    assert len(runs(db)) == 1


def test_tick_returns_the_seconds_until_the_next_occurrence(
    db: Database, clock: FakeClock
):
    pipeline_with_schedule(db, cron="0 10 * * *")
    clock.at = datetime(2026, 12, 7, 9, 59, 30, tzinfo=UTC)
    runner = ScheduleRunner(db, executor(), clock=clock)

    assert runner.tick() == 30.0
    clock.at = datetime(2026, 12, 7, 9, 30, tzinfo=UTC)
    assert runner.tick() == MAX_SLEEP_SECONDS  # capped so outside edits are seen


def test_runs_the_latest_saved_revision(db: Database, clock: FakeClock):
    pipeline_id, _ = pipeline_with_schedule(db)
    with db.transaction(write=True) as session:
        newer = PipelineRevision(
            pipeline_id=pipeline_id, revision=2, definition=chain("test.trigger")
        )
        session.add(newer)
        session.flush()
        newer_id = newer.id
    runner = ScheduleRunner(db, executor(), clock=clock)

    runner.tick()
    finish(runner)

    assert [run.pipeline_revision_id for run in runs(db)] == [newer_id]


def test_ignores_disabled_schedules(db: Database, clock: FakeClock):
    _, schedule_id = pipeline_with_schedule(db, enabled=False)
    runner = ScheduleRunner(db, executor(), clock=clock)

    runner.tick()
    finish(runner)

    assert runs(db) == []
    assert last_handled(db, schedule_id) is None


def test_unreadable_timing_is_skipped_and_warned_once(
    db: Database, clock: FakeClock, caplog: pytest.LogCaptureFixture
):
    _, schedule_id = pipeline_with_schedule(db)
    with db.transaction(write=True) as session:
        session.get_one(Schedule, schedule_id).time_zone = "Mars/Olympus_Mons"
    runner = ScheduleRunner(db, executor(), clock=clock)

    with caplog.at_level(logging.WARNING, logger=LOGGER):
        runner.tick()
        runner.tick()

    assert runs(db) == []
    warnings = [r for r in caplog.records if "cannot be read" in r.getMessage()]
    assert len(warnings) == 1


# Missed runs after a restart -------------------------------------------------


def test_skip_policy_skips_runs_missed_while_stopped(
    db: Database, clock: FakeClock, caplog: pytest.LogCaptureFixture
):
    _, schedule_id = pipeline_with_schedule(db, cron="0 * * * *", policy="skip")
    # Restarted at 15:20: 10:00 to 15:00 were all missed, none is on time.
    clock.at = datetime(2026, 12, 7, 15, 20, tzinfo=UTC)
    runner = ScheduleRunner(db, executor(), clock=clock)

    with caplog.at_level(logging.INFO, logger=LOGGER):
        runner.tick()
    finish(runner)

    assert runs(db) == []
    assert "skipped by policy" in caplog.text
    assert last_handled(db, schedule_id) == clock.at.replace(tzinfo=None)


def test_run_once_policy_runs_one_missed_run_then_resumes_on_time(
    db: Database, clock: FakeClock
):
    pipeline_with_schedule(db, policy="run_once")
    clock.at = datetime(2026, 12, 7, 15, 0, 20, tzinfo=UTC)  # 360 runs missed
    runner = ScheduleRunner(db, executor(), clock=clock)

    runner.tick()
    finish(runner)
    runner.tick()  # nothing more is due at the same instant
    finish(runner)
    assert len(runs(db)) == 1

    clock.at = datetime(2026, 12, 7, 15, 1, 2, tzinfo=UTC)
    runner.tick()
    finish(runner)
    assert len(runs(db)) == 2


# No overlap ------------------------------------------------------------------


def test_skips_an_occurrence_while_the_previous_run_is_still_going(
    db: Database, clock: FakeClock, caplog: pytest.LogCaptureFixture
):
    trigger = GatedTrigger()
    pipeline_with_schedule(db, chain("test.gated"))
    runner = ScheduleRunner(db, gated_executor(trigger), clock=clock)
    try:
        runner.tick()
        assert trigger.started.wait(timeout=5)
        clock.at = NEXT_MINUTE
        with caplog.at_level(logging.WARNING, logger=LOGGER):
            runner.tick()
        assert "still in progress" in caplog.text
    finally:
        trigger.release.set()
    finish(runner)

    assert [run.state for run in runs(db)] == ["succeeded"]


def test_skips_while_a_manual_run_holds_the_pipeline(
    db: Database, clock: FakeClock, caplog: pytest.LogCaptureFixture
):
    pipeline_id, schedule_id = pipeline_with_schedule(db)
    runner = ScheduleRunner(db, executor(), clock=clock)

    # The execute endpoint holds this same lock for the length of a manual run.
    with pipeline_storage(pipeline_id, wait=True):
        with caplog.at_level(logging.WARNING, logger=LOGGER):
            runner.tick()
            finish(runner)

    assert runs(db) == []
    assert "is busy with another run" in caplog.text
    assert last_handled(db, schedule_id) is not None  # skipped, not retried


def test_different_pipelines_run_at_the_same_time(db: Database, clock: FakeClock):
    trigger = GatedTrigger()
    first, _ = pipeline_with_schedule(db, chain("test.gated"))
    second, _ = pipeline_with_schedule(db, chain("test.gated"))
    runner = ScheduleRunner(db, gated_executor(trigger), clock=clock)
    try:
        runner.tick()
        deadline = time.monotonic() + 5
        while len(runner.running_pipelines()) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert runner.running_pipelines() == {first, second}
    finally:
        trigger.release.set()
    finish(runner)

    assert len(runs(db)) == 2


# Failures keep the schedule ----------------------------------------------------


def test_a_failed_run_is_logged_with_its_run_id_and_the_schedule_continues(
    db: Database, clock: FakeClock, caplog: pytest.LogCaptureFixture
):
    pipeline_with_schedule(db, chain("test.source", "test.fail"))
    runner = ScheduleRunner(db, executor(), clock=clock)

    with caplog.at_level(logging.INFO, logger=LOGGER):
        runner.tick()
        finish(runner)
        clock.at = NEXT_MINUTE
        runner.tick()
        finish(runner)

    recorded = runs(db)
    assert [run.state for run in recorded] == ["failed", "failed"]
    for run in recorded:
        assert f"Scheduled run {run.id} for schedule" in caplog.text


def test_an_unexpected_error_is_logged_by_type_and_the_next_run_still_starts(
    db: Database,
    clock: FakeClock,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
):
    pipeline_with_schedule(db)
    runner = ScheduleRunner(db, executor(), clock=clock)

    def broken(*args: object, **kwargs: object) -> None:
        raise RuntimeError("open /home/operator/plant.db password=SYNTHETIC")

    with caplog.at_level(logging.INFO, logger=LOGGER):
        with monkeypatch.context() as patched:
            patched.setattr("app.schedules.runner.run_latest", broken)
            runner.tick()
            finish(runner)
        clock.at = NEXT_MINUTE
        runner.tick()
        finish(runner)

    failure = next(r for r in caplog.records if r.levelno == logging.ERROR)
    assert "RuntimeError" in failure.getMessage()
    assert "SYNTHETIC" not in caplog.text and "/home/operator" not in caplog.text
    assert failure.exc_info is None
    assert [run.state for run in runs(db)] == ["succeeded"]


def test_a_database_error_during_a_pass_does_not_end_the_dispatcher(
    db: Database, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
):
    runner = ScheduleRunner(db, executor(), clock=clock)
    passes = threading.Semaphore(0)

    def failing_tick() -> float:
        passes.release()
        raise OSError("disk unavailable")

    monkeypatch.setattr(runner, "tick", failing_tick)
    runner.start()
    try:
        assert passes.acquire(timeout=5)
        runner.wake()
        assert passes.acquire(timeout=5)  # a second pass after the error
    finally:
        runner.stop(join_timeout=5)


# Dispatcher lifecycle and shutdown ---------------------------------------------


def test_wake_starts_a_pass_without_waiting_for_the_sleep(
    db: Database, clock: FakeClock
):
    runner = ScheduleRunner(db, executor(), clock=clock)
    runner.start()
    try:
        time.sleep(0.1)  # let the first pass finish and the 60 s sleep begin
        pipeline_with_schedule(db)
        runner.wake()
        deadline = time.monotonic() + 5
        while not runs(db) and time.monotonic() < deadline:
            time.sleep(0.02)
        finish(runner)
        assert [run.state for run in runs(db)] == ["succeeded"]
    finally:
        runner.stop(join_timeout=5)


def test_start_twice_is_refused(db: Database):
    runner = ScheduleRunner(db, executor())
    runner.start()
    try:
        with pytest.raises(RuntimeError, match="already started"):
            runner.start()
    finally:
        runner.stop(join_timeout=5)


def test_stop_while_sleeping_returns_promptly(db: Database):
    runner = ScheduleRunner(db, executor())
    runner.start()

    started = time.monotonic()
    runner.stop(join_timeout=5)

    assert time.monotonic() - started < 2.0
    assert not any(t.name == "schedule-runner" for t in threading.enumerate())


def test_stop_reports_an_unfinished_run_then_drains_on_retry(
    db: Database, clock: FakeClock
):
    trigger = GatedTrigger()
    pipeline_id, _ = pipeline_with_schedule(db, chain("test.gated"))
    runner = ScheduleRunner(db, gated_executor(trigger), clock=clock)
    runner.tick()
    assert trigger.started.wait(timeout=5)

    try:
        with pytest.raises(ScheduleShutdownTimedOut) as error:
            runner.stop(join_timeout=0)
        assert error.value.pipeline_ids == (pipeline_id,)
    finally:
        trigger.release.set()
    runner.stop(join_timeout=5)

    # Only now may the caller close the database; the run was recorded.
    assert [run.state for run in runs(db)] == ["succeeded"]


def test_no_run_starts_after_stop(db: Database, clock: FakeClock):
    pipeline_with_schedule(db)
    runner = ScheduleRunner(db, executor(), clock=clock)
    runner.stop(join_timeout=1)

    runner.tick()
    finish(runner)

    assert runs(db) == []
