# AI contribution: 50% or more AI-generated
"""Validated five-field cron expressions (#152).

Fields are minute, hour, day of month, month and day of week. Each accepts
``*``, numbers, ranges, steps on ``*`` or a range, comma lists, and English
three-letter month and weekday names. Seconds, years, macros and the vendor
extensions ``L``, ``W``, ``#`` and ``?`` are refused rather than guessed at.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import re

MAX_LENGTH = 255
_NUMBER = re.compile(r"[0-9]{1,3}")
_MONTHS = tuple("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split())
_WEEKDAYS = tuple("SUN MON TUE WED THU FRI SAT".split())


class CronError(ValueError):
    """The expression is not usable; the message is safe to show to the user."""


@dataclass(frozen=True)
class _Field:
    label: str
    low: int
    high: int
    names: tuple[str, ...] = ()

    def number(self, token: str) -> int:
        if token in self.names:
            return self.names.index(token) + self.low
        if not _NUMBER.fullmatch(token):
            raise CronError(f"{self.label} value '{token}' is not supported.")
        value = int(token)
        if not self.low <= value <= self.high:
            raise CronError(
                f"{self.label} value {value} is outside {self.low}-{self.high}."
            )
        return value

    def part(self, text: str) -> range:
        """One comma-separated item, such as ``5``, ``1-5``, ``*`` or ``*/15``."""
        body, slash, step_text = text.partition("/")
        first, dash, last = body.partition("-")
        if body == "*":
            low, high = self.low, self.high
        elif dash:
            low, high = self.number(first), self.number(last)
        else:
            low = high = self.number(body)
        if low > high:
            hint = "" if slash else f" Use {self.split(first, last)} instead."
            raise CronError(f"{self.label} range '{body}' runs backwards.{hint}")
        if not slash:
            return range(low, high + 1)
        if body != "*" and not dash:
            raise CronError(f"{self.label} step '{text}' needs * or a range before /.")
        if not _NUMBER.fullmatch(step_text) or int(step_text) == 0:
            raise CronError(f"{self.label} step '{step_text}' must be 1 or more.")
        return range(low, high + 1, int(step_text))

    def split(self, first: str, last: str) -> str:
        """A backwards range as two forward parts: FRI-SUN is FRI-SAT,SUN."""
        # Day of week also accepts 7; names stop at Saturday.
        top = self.low + len(self.names) - 1 if self.names else self.high
        if self.number(first) > top:
            first = str(self.low)  # 7 is Sunday, the first day
            return f"{first}-{last}" if first != last else first
        named = first in self.names
        end = self.names[-1] if named else str(top)
        start = self.names[0] if named else str(self.low)
        head = first if self.number(first) == top else f"{first}-{end}"
        tail = last if self.number(last) == self.low else f"{start}-{last}"
        return f"{head},{tail}"

    def values(self, text: str) -> frozenset[int]:
        return frozenset(value for item in text.split(",") for value in self.part(item))


_FIELDS = (
    _Field("Minute", 0, 59),
    _Field("Hour", 0, 23),
    _Field("Day of month", 1, 31),
    _Field("Month", 1, 12, _MONTHS),
    _Field("Day of week", 0, 7, _WEEKDAYS),
)


@dataclass(frozen=True)
class CronExpression:
    text: str
    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]
    either_day: bool

    @property
    def every_hour(self) -> bool:
        return len(self.hours) == 24

    @property
    def timing(self) -> tuple[object, ...]:
        """Equal for expressions that mean the same, however they are written."""
        days, weekdays, either = self.days, self.weekdays, self.either_day
        if either and (len(days) == 31 or len(weekdays) == 7):
            # One of them always matches, so both fields mean every day.
            days, weekdays, either = frozenset(range(1, 32)), frozenset(range(7)), False
        return self.minutes, self.hours, self.months, days, weekdays, either

    def matches_date(self, day: date) -> bool:
        """Standard cron: two restricted day fields match when either one does.

        As in Vixie cron, a field that starts with ``*`` is not restricted for
        this choice, even with a step such as ``*/2``; then both must match.
        """
        if day.month not in self.months:
            return False
        in_month = day.day in self.days
        in_week = day.isoweekday() % 7 in self.weekdays
        return in_month or in_week if self.either_day else in_month and in_week


def parse_cron(text: str) -> CronExpression:
    if len(text) > MAX_LENGTH:
        raise CronError(f"Use at most {MAX_LENGTH} characters.")
    parts = text.upper().split()
    if len(parts) != len(_FIELDS):
        raise CronError(
            "Use five fields: minute, hour, day of month, month and day of week. "
            f"This expression has {len(parts)}."
        )
    minutes, hours, days, months, weekdays = (
        field.values(part) for field, part in zip(_FIELDS, parts, strict=True)
    )
    return CronExpression(
        text=" ".join(parts),
        minutes=minutes,
        hours=hours,
        days=days,
        months=months,
        weekdays=frozenset(value % 7 for value in weekdays),  # 7 is also Sunday
        either_day=not parts[2].startswith("*") and not parts[4].startswith("*"),
    )
