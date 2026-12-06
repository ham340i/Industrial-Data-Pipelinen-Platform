# AI contribution: 50% or more AI-generated
"""Run stored cron schedules in the background (#129).

Replaces the Release 1 in-memory interval timer (#29). Schedules are read from
the database on every pass, so they survive an API restart.

**One dispatcher thread** sleeps until the earliest next occurrence across all
enabled schedules, at most ``MAX_SLEEP_SECONDS``, and is woken early when the
schedule API changes something. Each pass (``tick``) applies the missed-run
policy from ``app.schedules.due`` and starts due runs on worker threads, so a
slow pipeline never delays another pipeline's schedule.

**At most once.** An occurrence is marked handled in the database before its
run starts. If the process dies mid-run, startup recovery closes the run as
interrupted (#27) and the occurrence is not run again.

**No overlap.** At most one worker per pipeline. A second occurrence for a
pipeline whose run is still going, or a pipeline held by a manual run, is
skipped and logged rather than queued (see ``app.schedules.execution``).

**Shutdown** follows the Release 1 timer's rules: signal every worker, wait
with one shared deadline, and report unfinished workers instead of pretending
they stopped. Python cannot interrupt a block mid-call, so the caller keeps the
database open when ``stop`` raises.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from fastapi import Request
from sqlalchemy import select, update

from app.execution import Cancellation, Executor
from app.metadata.database import Database
from app.metadata.models import Schedule
from app.schedules.cron import CronError, parse_cron
from app.schedules.due import Decision, counted_from, decide
from app.schedules.execution import PipelineBusy, run_latest
from app.schedules.next_run import UnknownTimeZone, time_zone

logger = logging.getLogger(__name__)

# Also bounds how long a change made outside the API takes to be noticed.
MAX_SLEEP_SECONDS = 60.0


class Clock(Protocol):
    def now(self) -> datetime:
        """The current time, with a time zone."""
        ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


class ScheduleShutdownTimedOut(Exception):
    def __init__(self, pipeline_ids: tuple[str, ...]) -> None:
        self.pipeline_ids = pipeline_ids
        super().__init__("Scheduled runs did not stop before the shutdown deadline.")


@dataclass(frozen=True)
class _Due:
    """One enabled schedule as read at the start of a pass."""

    schedule_id: str
    pipeline_id: str
    cron_expression: str
    time_zone: str
    policy: str
    since: datetime


@dataclass
class _Worker:
    schedule_id: str
    run_id: str
    token: Cancellation = field(default_factory=Cancellation)
    thread: threading.Thread | None = None

    def is_alive(self) -> bool:
        return self.thread is not None and self.thread.is_alive()


class ScheduleRunner:
    """Owns the dispatcher thread and at most one worker per pipeline."""

    def __init__(
        self,
        db: Database,
        executor: Executor,
        *,
        clock: Clock | None = None,
        workspace_root: Path | None = None,
    ) -> None:
        self._db = db
        self._executor = executor
        self._clock = clock or SystemClock()
        self._workspace_root = workspace_root
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stopping = False
        self._dispatcher: threading.Thread | None = None
        self._workers: dict[str, _Worker] = {}
        # Warn once per schedule, not on every pass, about timing we can't read.
        self._unreadable: set[str] = set()

    # Lifecycle -------------------------------------------------------------

    def start(self) -> None:
        """Start the dispatcher; its first pass runs immediately."""
        with self._lock:
            if self._dispatcher is not None:
                raise RuntimeError("The schedule runner is already started.")
            thread = threading.Thread(
                target=self._loop, name="schedule-runner", daemon=True
            )
            thread.start()
            self._dispatcher = thread

    def wake(self) -> None:
        """Re-read schedules now, after one was created or changed."""
        self._wake.set()

    def stop(self, *, join_timeout: float = 30.0) -> None:
        """Stop dispatching, cancel runs in flight, and wait for them.

        Raises:
            ScheduleShutdownTimedOut: a run was still finishing at the deadline.
                The caller must keep the database open; calling ``stop`` again
                waits again.
        """
        with self._lock:
            self._stopping = True
            dispatcher = self._dispatcher
            workers = list(self._workers.items())
        self._wake.set()
        for _, worker in workers:
            worker.token.cancel()
        deadline = time.monotonic() + max(0.0, join_timeout)
        threads = [dispatcher] if dispatcher is not None else []
        threads += [w.thread for _, w in workers if w.thread is not None]
        for thread in threads:
            thread.join(timeout=max(0.0, deadline - time.monotonic()))
        unfinished = tuple(pid for pid, worker in workers if worker.is_alive())
        if dispatcher is not None and dispatcher.is_alive():
            unfinished += ("schedule-runner",)
        if unfinished:
            raise ScheduleShutdownTimedOut(unfinished)

    def wait_idle(self, timeout: float) -> bool:
        """Wait until no scheduled run is in flight; False on timeout."""
        deadline = time.monotonic() + timeout
        while True:
            with self._lock:
                alive = [
                    w.thread
                    for w in self._workers.values()
                    if w.thread is not None and w.thread.is_alive()
                ]
            if not alive:
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            alive[0].join(timeout=remaining)

    def running_pipelines(self) -> frozenset[str]:
        with self._lock:
            return frozenset(p for p, w in self._workers.items() if w.is_alive())

    # Dispatching -----------------------------------------------------------

    def _loop(self) -> None:
        try:
            self._log_loaded()
        except Exception as exc:
            logger.error("Could not list schedules at startup (%s)", type(exc).__name__)
        while True:
            # Cleared before the pass: a wake() during the pass is kept and
            # ends the following wait at once instead of being lost.
            self._wake.clear()
            with self._lock:
                if self._stopping:
                    return
            try:
                delay = self.tick()
            except Exception as exc:
                # A database error must not end scheduling; try again later.
                logger.error("Schedule pass failed (%s)", type(exc).__name__)
                delay = MAX_SLEEP_SECONDS
            self._wake.wait(delay)

    def _log_loaded(self) -> None:
        """Say which schedules resumed and when each runs next."""
        now = self._clock.now()
        loaded = self._enabled()
        logger.info("Schedule runner started with %d enabled schedule(s)", len(loaded))
        for due in loaded:
            decision = self._decide(due, now)
            if decision is not None and decision.action == "wait":
                logger.info(
                    "Schedule %s for pipeline %s: next run at %s",
                    due.schedule_id,
                    due.pipeline_id,
                    decision.due,
                )

    def tick(self) -> float:
        """Handle every due schedule once; return seconds until the next one."""
        now = self._clock.now()
        sleep = MAX_SLEEP_SECONDS
        for due in self._enabled():
            decision = self._decide(due, now)
            if decision is None or decision.action == "never":
                continue
            if decision.action == "wait":
                assert decision.due is not None
                sleep = min(sleep, (decision.due - now).total_seconds())
                continue
            self._mark_handled(due.schedule_id, now)
            if decision.action == "skip_missed":
                logger.info(
                    "Schedule %s missed its run due at %s; skipped by policy",
                    due.schedule_id,
                    decision.due,
                )
                continue
            self._launch(due, decision)
        return max(0.0, sleep)

    def _enabled(self) -> list[_Due]:
        with self._db.transaction() as session:
            rows = session.scalars(
                select(Schedule)
                .where(Schedule.enabled.is_(True))
                .order_by(Schedule.created_at, Schedule.id)
            ).all()
            return [
                _Due(
                    row.id,
                    row.pipeline_id,
                    row.cron_expression,
                    row.time_zone,
                    row.missed_run_policy,
                    counted_from(row.last_handled_at, row.updated_at),
                )
                for row in rows
            ]

    def _decide(self, due: _Due, now: datetime) -> Decision | None:
        try:
            cron = parse_cron(due.cron_expression)
            zone = time_zone(due.time_zone)
        except (CronError, UnknownTimeZone):
            if due.schedule_id not in self._unreadable:
                self._unreadable.add(due.schedule_id)
                logger.warning(
                    "Schedule %s timing cannot be read; it will not run",
                    due.schedule_id,
                )
            return None
        self._unreadable.discard(due.schedule_id)
        return decide(cron, zone, due.policy, due.since, now)

    def _mark_handled(self, schedule_id: str, now: datetime) -> None:
        stored = now.astimezone(UTC).replace(tzinfo=None)
        with self._db.transaction(write=True) as session:
            session.execute(
                update(Schedule)
                .where(Schedule.id == schedule_id)
                .values(last_handled_at=stored)
            )

    # Workers ---------------------------------------------------------------

    def _launch(self, due: _Due, decision: Decision) -> None:
        worker = _Worker(due.schedule_id, str(uuid4()))
        with self._lock:
            if self._stopping:
                return
            current = self._workers.get(due.pipeline_id)
            if current is not None and current.is_alive():
                logger.warning(
                    "Schedule %s skipped its run due at %s: run %s of pipeline "
                    "%s is still in progress",
                    due.schedule_id,
                    decision.due,
                    current.run_id,
                    due.pipeline_id,
                )
                return
            worker.thread = threading.Thread(
                target=self._work,
                args=(worker, due.pipeline_id),
                name=f"schedule-{due.pipeline_id}",
                daemon=True,
            )
            # Published only once started, while the lock keeps _work's own
            # cleanup from running before publication.
            worker.thread.start()
            self._workers[due.pipeline_id] = worker
        late = " (missed, run once by policy)" if decision.missed else ""
        logger.info(
            "Schedule %s started run %s for pipeline %s, due at %s%s",
            due.schedule_id,
            worker.run_id,
            due.pipeline_id,
            decision.due,
            late,
        )

    def _work(self, worker: _Worker, pipeline_id: str) -> None:
        try:
            outcome = run_latest(
                self._db,
                self._executor,
                pipeline_id,
                run_id=worker.run_id,
                cancellation=worker.token,
                workspace_root=self._workspace_root,
            )
            log = logger.info if outcome.state == "succeeded" else logger.warning
            log(
                "Scheduled run %s for schedule %s finished: %s",
                worker.run_id,
                worker.schedule_id,
                outcome.state,
            )
        except PipelineBusy:
            logger.warning(
                "Schedule %s skipped run %s: pipeline %s is busy with another run",
                worker.schedule_id,
                worker.run_id,
                pipeline_id,
            )
        except Exception as exc:
            # The schedule keeps running. Log the type only: exception text
            # can carry paths or credentials (#32).
            logger.error(
                "Scheduled run %s for schedule %s failed (%s)",
                worker.run_id,
                worker.schedule_id,
                type(exc).__name__,
            )
        finally:
            with self._lock:
                if self._workers.get(pipeline_id) is worker:
                    del self._workers[pipeline_id]


def schedule_runner(request: Request) -> ScheduleRunner | None:
    """The app's runner, or None while the API is starting or stopping."""
    runner: ScheduleRunner | None = getattr(request.app.state, "schedule_runner", None)
    return runner
