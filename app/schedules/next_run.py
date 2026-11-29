# AI contribution: 50% or more AI-generated
"""Next run of a cron expression in an IANA time zone (#152).

Cron fields describe local wall-clock time, so daylight-saving changes need a
rule. A local time skipped by a clock jump runs shifted forward by the jump
(02:30 runs at 03:30), so a daily schedule never loses a day. A local time
that happens twice runs once, at the first occurrence, unless the schedule
covers every hour; those keep their real-time rhythm through both.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo, available_timezones

from app.schedules.cron import CronExpression

# 29 February on a stepped weekday can be 40 years away across 2100.
HORIZON_DAYS = 41 * 366
# Host-dependent aliases: the same name would mean another zone elsewhere.
_HOST_ZONES = {"localtime", "Factory"}


class UnknownTimeZone(ValueError):
    """The name is not an IANA time zone available to this process."""


@lru_cache(maxsize=1)
def known_time_zones() -> frozenset[str]:
    return frozenset(available_timezones() - _HOST_ZONES)


def time_zone(name: str) -> ZoneInfo:
    # Checked against the list first: ZoneInfo turns a name into a file path.
    if name not in known_time_zones():
        raise UnknownTimeZone(name)
    return ZoneInfo(name)


def _instants(cron: CronExpression, day: date, zone: ZoneInfo) -> set[datetime]:
    """Every UTC instant at which ``cron`` is due on this local date."""
    if not cron.matches_date(day):
        return set()
    due = set()
    for hour in cron.hours:
        for minute in cron.minutes:
            local = datetime(day.year, day.month, day.day, hour, minute, tzinfo=zone)
            # In a gap, fold=0 uses the old offset, which shifts it forward.
            first = local.astimezone(UTC)
            due.add(first)
            second = local.replace(fold=1).astimezone(UTC)
            # Later only when the time repeats; earlier means it was skipped.
            if cron.every_hour and second > first:
                due.add(second)
    return due


def next_run(cron: CronExpression, zone: ZoneInfo, after: datetime) -> datetime | None:
    """First due UTC instant strictly after ``after``; None if it never comes."""
    if after.tzinfo is None:
        raise ValueError("after must include a time zone")
    # A clock jump can move a run past midnight, so start one local day back.
    start = after.astimezone(zone).date() - timedelta(days=1)
    for offset in range(HORIZON_DAYS):
        day = start + timedelta(days=offset)
        due = {instant for instant in _instants(cron, day, zone) if instant > after}
        if due:
            return min(due)
    return None
