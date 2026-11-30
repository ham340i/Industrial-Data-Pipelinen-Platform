# AI contribution: 50% or more AI-generated
"""Cron parsing and next-run times, including daylight-saving changes (#152)."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.schedules.cron import CronError, parse_cron
from app.schedules.next_run import UnknownTimeZone, next_run, time_zone


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def upcoming(expression: str, zone: str, after: str, count: int) -> list[str]:
    cron, found, moment = parse_cron(expression), [], utc(after)
    for _ in range(count):
        due = next_run(cron, time_zone(zone), moment)
        assert due is not None
        found.append(due.strftime("%Y-%m-%dT%H:%M"))
        moment = due
    return found


def test_fields_accept_lists_ranges_steps_and_names():
    cron = parse_cron("  0,30 8-10 */10  jan-mar mon-fri/2 ")

    assert cron.text == "0,30 8-10 */10 JAN-MAR MON-FRI/2"
    assert cron.minutes == {0, 30}
    assert cron.hours == {8, 9, 10}
    assert cron.days == {1, 11, 21, 31}
    assert cron.months == {1, 2, 3}
    assert cron.weekdays == {1, 3, 5}


def test_seven_and_zero_both_mean_sunday():
    assert parse_cron("0 0 * * 7").weekdays == parse_cron("0 0 * * SUN").weekdays
    assert parse_cron("0 0 * * 5-7").weekdays == {5, 6, 0}


@pytest.mark.parametrize(
    "expression,message",
    [
        ("", "has 0"),
        ("* * * *", "has 4"),
        ("0 0 * * * *", "has 6"),
        ("@daily", "has 1"),
        ("60 * * * *", "Minute value 60 is outside 0-59"),
        ("0 24 * * *", "Hour value 24 is outside 0-23"),
        ("0 0 0 * *", "Day of month value 0 is outside 1-31"),
        ("0 0 * 13 *", "Month value 13 is outside 1-12"),
        ("0 0 * * 8", "Day of week value 8 is outside 0-7"),
        ("0 0 * * FRI-MON", "backwards. Use FRI-SAT,SUN-MON instead"),
        ("0 0 * FOO *", "Month value 'FOO' is not supported"),
        ("-1 * * * *", "Minute value '' is not supported"),
        ("1,,2 * * * *", "Minute value '' is not supported"),
        ("*/0 * * * *", "step '0' must be 1 or more"),
        ("*/ * * * *", "step '' must be 1 or more"),
        ("5/15 * * * *", "needs \\* or a range"),
        ("٥ * * * *", "is not supported"),  # Arabic-Indic digit five
        ("0 0 L * *", "Day of month value 'L' is not supported"),
        ("0 0 * * 1#2", "Day of week value '1#2' is not supported"),
        ("0," * 200 + "0 * * * *", "at most 255"),
    ],
)
def test_invalid_expressions_name_the_problem(expression: str, message: str):
    with pytest.raises(CronError, match=message):
        parse_cron(expression)


def test_restricted_day_fields_match_when_either_matches():
    either = parse_cron("0 0 13 * FRI")
    assert either.matches_date(date(2026, 11, 13))  # Friday the 13th
    assert either.matches_date(date(2026, 11, 20))  # another Friday
    assert either.matches_date(date(2026, 12, 13))  # Sunday the 13th
    assert not either.matches_date(date(2026, 12, 14))


def test_a_day_field_starting_with_a_star_restricts_the_other_one():
    both = parse_cron("0 0 */2 * MON")
    assert both.matches_date(date(2026, 11, 9))  # Monday, odd day
    assert not both.matches_date(date(2026, 11, 2))  # Monday, even day
    assert not both.matches_date(date(2026, 11, 11))  # odd day, Wednesday


@pytest.mark.parametrize(
    "expression,both_days,only_one",
    [
        ("0 0 13 * */2", date(2026, 12, 13), [date(2026, 11, 13), date(2026, 12, 15)]),
        ("0 0 */2 * 1", date(2026, 11, 9), [date(2026, 11, 2), date(2026, 11, 11)]),
    ],
)
def test_a_stepped_star_is_unrestricted_so_both_day_fields_must_match(
    expression: str, both_days: date, only_one: list[date]
):
    cron = parse_cron(expression)
    assert cron.matches_date(both_days)
    assert not any(cron.matches_date(day) for day in only_one)


@pytest.mark.parametrize(
    "index,backwards,parts,values",
    [
        (4, "FRI-SUN", "FRI-SAT,SUN", {5, 6, 0}),
        (4, "SAT-MON", "SAT,SUN-MON", {6, 0, 1}),
        (4, "5-1", "5-6,0-1", {5, 6, 0, 1}),
        (4, "7-2", "0-2", {0, 1, 2}),
        (4, "7-0", "0", {0}),
        (1, "22-2", "22-23,0-2", {22, 23, 0, 1, 2}),
        (3, "NOV-JAN", "NOV-DEC,JAN", {11, 12, 1}),
    ],
)
def test_backwards_ranges_suggest_parts_that_mean_the_same(
    index: int, backwards: str, parts: str, values: set[int]
):
    fields = ["0", "0", "*", "*", "*"]
    fields[index] = backwards
    with pytest.raises(CronError, match=f"Use {parts} instead"):
        parse_cron(" ".join(fields))

    fields[index] = parts
    cron = parse_cron(" ".join(fields))
    assert (cron.minutes, cron.hours, cron.days, cron.months, cron.weekdays)[
        index
    ] == values


def test_a_backwards_range_with_a_step_gets_no_suggestion():
    with pytest.raises(CronError, match="runs backwards\\.$"):
        parse_cron("0 0 * * FRI-MON/2")


@pytest.mark.parametrize(
    "left,right",
    [
        ("0 9 * * 1-5", "0 9 * * MON-FRI"),
        ("0 9 * * 1-5", "0 9 * * FRI,MON,TUE-THU,MON"),
        ("*/15 * * * *", "0,15,30,45 0-23 1-31 JAN-DEC 0-6"),
        ("0 0 * * 0", "0 0 * * 7"),
        ("0 0 1-31 * MON", "0 0 * * *"),
        ("0 0 */2 * *", "0 0 1-31/2 * *"),
    ],
)
def test_equivalent_expressions_have_equal_timing(left: str, right: str):
    assert parse_cron(left).timing == parse_cron(right).timing


@pytest.mark.parametrize(
    "left,right",
    [
        ("0 9 * * 1-5", "0 9 * * 1-6"),
        ("0 0 13 * FRI", "0 0 * * FRI"),
        # Same numbers, but */2 makes both fields match instead of either.
        ("0 0 */2 * MON", "0 0 1-31/2 * MON"),
    ],
)
def test_different_expressions_have_different_timing(left: str, right: str):
    assert parse_cron(left).timing != parse_cron(right).timing


def test_next_run_is_strictly_after_the_given_moment():
    cron, zone = parse_cron("0 6 * * *"), ZoneInfo("UTC")
    assert next_run(cron, zone, utc("2026-12-01T05:59:59.999999")) == utc(
        "2026-12-01T06:00"
    )
    assert next_run(cron, zone, utc("2026-12-01T06:00")) == utc("2026-12-02T06:00")


def test_next_run_uses_the_local_date_of_the_zone():
    # 18:29 UTC is 23:59 in Kolkata, so the next local day starts at 18:30 UTC.
    assert upcoming("0 0 * * *", "Asia/Kolkata", "2026-12-01T18:29", 1) == [
        "2026-12-01T18:30"
    ]


def test_year_end_and_short_months_are_crossed():
    assert upcoming("0 0 31 * *", "UTC", "2026-12-31T00:00", 3) == [
        "2027-01-31T00:00",
        "2027-03-31T00:00",
        "2027-05-31T00:00",
    ]


def test_leap_day_is_found_across_the_2100_gap():
    assert upcoming("0 0 29 2 *", "UTC", "2096-03-01T00:00", 1) == ["2104-02-29T00:00"]


@pytest.mark.parametrize("expression", ["0 0 31 2 *", "0 0 31 4,6,9,11 *"])
def test_dates_that_never_exist_have_no_next_run(expression: str):
    cron = parse_cron(expression)
    assert next_run(cron, ZoneInfo("UTC"), utc("2026-01-01T00:00")) is None


def test_skipped_local_time_runs_once_shifted_forward():
    # Toronto, 8 March 2026: 02:00 EST jumps to 03:00 EDT.
    assert upcoming("30 2 * * *", "America/Toronto", "2026-03-07T08:00", 2) == [
        "2026-03-08T07:30",  # 03:30 EDT
        "2026-03-09T06:30",  # 02:30 EDT
    ]


def test_shifted_times_stay_in_order_and_do_not_repeat():
    assert upcoming("0,30 2,3 * * *", "America/Toronto", "2026-03-08T06:59", 3) == [
        "2026-03-08T07:00",
        "2026-03-08T07:30",
        "2026-03-09T06:00",
    ]


def test_repeated_local_time_runs_once_for_a_fixed_hour():
    # Toronto, 1 November 2026: 01:30 happens as EDT, then again as EST.
    assert upcoming("30 1 * * *", "America/Toronto", "2026-11-01T04:00", 2) == [
        "2026-11-01T05:30",
        "2026-11-02T06:30",
    ]


def test_every_hour_schedules_run_through_the_repeated_hour():
    assert upcoming("30 * * * *", "America/Toronto", "2026-11-01T05:00", 3) == [
        "2026-11-01T05:30",
        "2026-11-01T06:30",
        "2026-11-01T07:30",
    ]


@pytest.mark.parametrize("start", ["2026-03-08T00:00", "2026-11-01T00:00"])
def test_twenty_minute_rhythm_matches_real_time_across_both_changes(start: str):
    expected = [
        (utc(start) + timedelta(minutes=20 * step)).strftime("%Y-%m-%dT%H:%M")
        for step in range(1, 73)
    ]
    assert upcoming("*/20 * * * *", "America/Toronto", start, 72) == expected


def test_midnight_skipped_by_the_clock_change_still_runs_that_day():
    # Cairo, 26 April 2024: 00:00 jumps to 01:00.
    assert upcoming("0 0 * * *", "Africa/Cairo", "2024-04-25T00:00", 2) == [
        "2024-04-25T22:00",
        "2024-04-26T21:00",
    ]


def test_a_shift_past_midnight_is_found_from_the_new_local_day():
    # Nuuk, 30 March 2024: 23:00 jumps to 00:00 on 31 March (01:00 UTC).
    assert upcoming("30 23 * * *", "America/Nuuk", "2024-03-31T01:15", 2) == [
        "2024-03-31T01:30",
        "2024-04-01T00:30",
    ]


def test_half_hour_clock_change_shifts_by_half_an_hour():
    # Lord Howe Island, 4 October 2026: 02:00 (+10:30) jumps to 02:30 (+11:00).
    assert upcoming("10 2 * * *", "Australia/Lord_Howe", "2026-10-03T14:00", 1) == [
        "2026-10-03T15:40"
    ]


def test_a_whole_skipped_calendar_day_runs_on_the_following_day():
    # Samoa skipped 30 December 2011 entirely.
    assert upcoming("0 12 30 12 *", "Pacific/Apia", "2011-12-29T00:00", 1) == [
        "2011-12-30T22:00"
    ]


def test_a_moment_without_a_time_zone_is_refused():
    cron, zone = parse_cron("* * * * *"), ZoneInfo("UTC")
    with pytest.raises(ValueError, match="must include a time zone"):
        next_run(cron, zone, datetime(2026, 1, 1))


@pytest.mark.parametrize(
    "name",
    ["", "Mars/Base", "america/toronto", "EST5", "../etc/passwd", "/UTC", "Factory"],
)
def test_unknown_and_path_like_time_zones_are_refused(name: str):
    with pytest.raises(UnknownTimeZone):
        time_zone(name)
