# AI contribution: 50% or more AI-generated
"""Decide what the background runner does with one schedule right now (#129).

Pure functions only: no threads, no database, no wall clock. The runner passes
in the current time, which lets tests fix "now" to any instant.

A schedule counts from the later of two moments: when the runner last handled
it, and when it was last created or changed. Counting from a change means
re-enabling a schedule, or giving it new timing, never reaches back into the
time it was disabled or had other timing, so that time is not "missed".
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from app.schedules.cron import CronExpression
from app.schedules.next_run import next_run

# Cron resolves to the minute. A run found due up to this long ago, inclusive,
# is on time (the runner just woke a little late); anything older was missed,
# for example because the API was stopped.
ON_TIME_GRACE = timedelta(seconds=60)
# next_run is strictly after its start, so start one tick before the window.
_TICK = timedelta(microseconds=1)

Action = Literal["wait", "run", "skip_missed", "never"]


@dataclass(frozen=True)
class Decision:
    """What to do now.

    ``due`` is the occurrence acted on for ``run`` and ``skip_missed``, the
    next future occurrence for ``wait``, and None for ``never``. ``missed`` is
    True when that occurrence is older than ``ON_TIME_GRACE``.
    """

    action: Action
    due: datetime | None
    missed: bool = False


def counted_from(last_handled_at: datetime | None, updated_at: datetime) -> datetime:
    """The instant after which occurrences still need handling, in UTC.

    Stored timestamps are naive UTC (see ``app.metadata.models.utc_now``).
    """
    marks = [updated_at] if last_handled_at is None else [updated_at, last_handled_at]
    return max(marks).replace(tzinfo=UTC)


def decide(
    cron: CronExpression,
    zone: ZoneInfo,
    policy: str,
    since: datetime,
    now: datetime,
) -> Decision:
    """Run an on-time occurrence, or apply the missed-run policy.

    An occurrence within ``ON_TIME_GRACE`` of ``now`` always runs, even when
    older ones were missed: restarting at 12:00:30 after a morning offline
    still runs the 12:00 report. Otherwise the policy applies to the oldest
    missed occurrence.

    Several missed occurrences collapse into one decision: the runner records
    ``now`` as handled, so the next call looks only at future occurrences.
    ``run_once`` therefore runs once however many were missed.

    Raises:
        ValueError: ``since`` or ``now`` has no time zone, or ``policy`` is
            not ``skip`` or ``run_once``.
    """
    if now.tzinfo is None:
        raise ValueError("now must include a time zone")
    if policy not in ("skip", "run_once"):
        raise ValueError(f"unknown missed-run policy: {policy!r}")
    due = next_run(cron, zone, since)
    if due is None:
        return Decision("never", None)
    if due > now:
        return Decision("wait", due)
    window_start = max(since, now - ON_TIME_GRACE - _TICK)
    on_time = next_run(cron, zone, window_start)
    if on_time is not None and on_time <= now:
        return Decision("run", on_time)
    if policy == "skip":
        return Decision("skip_missed", due, missed=True)
    return Decision("run", due, missed=True)
