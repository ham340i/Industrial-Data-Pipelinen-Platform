# AI contribution: 50% or more AI-generated
"""Missed-run policy and baseline decisions for the schedule runner (#129)."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.schedules.cron import parse_cron
from app.schedules.due import ON_TIME_GRACE, Decision, counted_from, decide

UTC_ZONE = ZoneInfo("UTC")
TORONTO = ZoneInfo("America/Toronto")
HOURLY = parse_cron("0 * * * *")
SINCE = datetime(2026, 12, 7, 9, 0, 30, tzinfo=UTC)  # just after a 09:00 run


def at(hour: int, minute: int = 0, second: int = 0, day: int = 7) -> datetime:
    return datetime(2026, 12, day, hour, minute, second, tzinfo=UTC)


@pytest.mark.parametrize("policy", ["skip", "run_once"])
def test_waits_for_the_next_occurrence_when_nothing_is_due(policy: str):
    decision = decide(HOURLY, UTC_ZONE, policy, SINCE, at(9, 30))

    assert decision == Decision("wait", at(10))


@pytest.mark.parametrize("policy", ["skip", "run_once"])
def test_runs_an_occurrence_found_within_the_grace_period(policy: str):
    # The runner woke 59 seconds late, which is still on time for both policies.
    decision = decide(HOURLY, UTC_ZONE, policy, SINCE, at(10, 0, 59))

    assert decision == Decision("run", at(10), missed=False)


def test_grace_boundary_is_on_time_and_one_second_more_is_missed():
    on_time = decide(HOURLY, UTC_ZONE, "skip", SINCE, at(10) + ON_TIME_GRACE)
    late = decide(
        HOURLY, UTC_ZONE, "skip", SINCE, at(10) + ON_TIME_GRACE + timedelta(seconds=1)
    )

    assert on_time.action == "run"
    assert late == Decision("skip_missed", at(10), missed=True)


def test_skip_policy_skips_an_occurrence_missed_while_stopped():
    decision = decide(HOURLY, UTC_ZONE, "skip", SINCE, at(13, 20))

    assert decision == Decision("skip_missed", at(10), missed=True)


def test_run_once_policy_runs_one_missed_occurrence_however_many_were_missed():
    # Stopped from 09:00:30 until two days later: dozens of hourly runs missed.
    decision = decide(HOURLY, UTC_ZONE, "run_once", SINCE, at(13, 20, day=9))

    assert decision == Decision("run", at(10), missed=True)
    # After handling, the runner counts from "now", so only the future is left.
    after = decide(HOURLY, UTC_ZONE, "run_once", at(13, 20, day=9), at(13, 20, day=9))
    assert after == Decision("wait", at(14, day=9))


@pytest.mark.parametrize("policy", ["skip", "run_once"])
def test_an_on_time_occurrence_runs_even_when_older_ones_were_missed(policy: str):
    # Found in author review: down since 09:00:30, restarted at 12:00:30. The
    # 10:00 and 11:00 runs were missed, but 12:00 is on time and must run.
    decision = decide(HOURLY, UTC_ZONE, policy, SINCE, at(12, 0, 30))

    assert decision == Decision("run", at(12), missed=False)


def test_never_runs_when_no_date_matches():
    february_31 = parse_cron("0 0 31 2 *")

    decision = decide(february_31, UTC_ZONE, "run_once", SINCE, at(10))

    assert decision == Decision("never", None)


def test_skipped_local_time_still_runs_shifted_forward_after_restart():
    # 02:30 does not exist in Toronto on 8 March 2026; ADR-0007 runs it at 03:30.
    daily = parse_cron("30 2 * * *")
    since = datetime(2026, 3, 7, 12, 0, tzinfo=UTC)
    due = datetime(2026, 3, 8, 7, 30, tzinfo=UTC)  # 03:30 EDT

    decision = decide(daily, TORONTO, "run_once", since, due + timedelta(seconds=5))

    assert decision == Decision("run", due, missed=False)


def test_counts_from_last_handled_when_it_is_the_later_mark():
    updated = datetime(2026, 12, 1, 8, 0)
    handled = datetime(2026, 12, 7, 9, 0, 30)

    assert counted_from(handled, updated) == SINCE


def test_counts_from_a_later_change_so_disabled_time_is_not_missed():
    # Handled on the 1st, disabled, then re-enabled (updated) on the 7th.
    handled = datetime(2026, 12, 1, 9, 0, 30)
    updated = datetime(2026, 12, 7, 9, 0, 30)

    since = counted_from(handled, updated)
    decision = decide(HOURLY, UTC_ZONE, "run_once", since, at(9, 30))

    assert since == SINCE
    assert decision.action == "wait"


def test_counts_from_creation_when_never_handled():
    created = datetime(2026, 12, 7, 9, 0, 30)

    assert counted_from(None, created) == SINCE


def test_refuses_a_naive_current_time():
    with pytest.raises(ValueError, match="time zone"):
        decide(HOURLY, UTC_ZONE, "skip", SINCE, datetime(2026, 12, 7, 10))


@pytest.mark.parametrize("policy", ["", "always", "RUN_ONCE"])
def test_refuses_an_unknown_policy(policy: str):
    with pytest.raises(ValueError, match="missed-run policy"):
        decide(HOURLY, UTC_ZONE, policy, SINCE, at(10))
