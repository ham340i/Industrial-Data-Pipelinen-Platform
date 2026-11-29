# AI contribution: 50% or more AI-generated
"""Column-level quality gates with bounded structural evidence (#125)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from typing import Annotated, Literal

import polars as pl
from pydantic import Field, FiniteFloat, field_validator, model_validator

from app.blocks.base import Block
from app.blocks.context import BlockContext
from app.blocks.contracts import (
    BlockConfig,
    Column,
    NonBlank,
    PortValues,
    PreviewLimits,
    QualityPreviewRule,
    Table,
)
from app.blocks.errors import BlockError, QualityDiagnostic
from app.blocks.frames import Frame, FrameValues
from app.blocks.quality import descriptor, matches_type, report, status
from app.blocks.tabular import checked_names


class ColumnRule(BlockConfig):
    id: NonBlank = Field(max_length=128)
    column: NonBlank
    on_failure: Literal["warn", "fail"]


def _check_bounds[T: (int | float, str)](minimum: T | None, maximum: T | None) -> None:
    if minimum is None and maximum is None:
        raise ValueError("Supply at least one range bound.")
    if minimum is not None and maximum is not None and minimum > maximum:
        raise ValueError("Maximum must be at least minimum.")


class NumericRange(ColumnRule):
    kind: Literal["numeric_range"]
    minimum: int | FiniteFloat | None = None
    maximum: int | FiniteFloat | None = None

    @model_validator(mode="after")
    def ordered_bounds(self) -> NumericRange:
        _check_bounds(self.minimum, self.maximum)
        return self


def _iso_date(value: str) -> date | None:
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.isoformat() == value else None


class DateRange(ColumnRule):
    kind: Literal["date_range"]
    minimum: str | None = None
    maximum: str | None = None

    @field_validator("minimum", "maximum")
    @classmethod
    def calendar_date(cls, value: str | None) -> str | None:
        if value is not None and _iso_date(value) is None:
            raise ValueError("Use a calendar date in YYYY-MM-DD format.")
        return value

    @model_validator(mode="after")
    def ordered_bounds(self) -> DateRange:
        _check_bounds(self.minimum, self.maximum)
        return self


class Pattern(ColumnRule):
    kind: Literal["pattern"]
    pattern: str

    @field_validator("pattern")
    @classmethod
    def valid_regex(cls, value: str) -> str:
        try:
            pl.Series(values=[""]).str.contains(value, strict=True)
        except pl.exceptions.PolarsError:
            raise ValueError("Use a valid Polars regular expression.") from None
        return value


class AllowedValues(ColumnRule):
    kind: Literal["allowed_values"]
    values: list[str | int | FiniteFloat | bool | None]


class Uniqueness(ColumnRule):
    kind: Literal["uniqueness"]


type Rule = Annotated[
    NumericRange | DateRange | Pattern | AllowedValues | Uniqueness,
    Field(discriminator="kind"),
]


class QualityRulesConfig(BlockConfig):
    rules: list[Rule] = Field(min_length=1)

    @field_validator("rules")
    @classmethod
    def unique_rule_ids(cls, rules: list[Rule]) -> list[Rule]:
        checked_names([rule.id for rule in rules])
        return rules


def _check_column(rule: Rule, column: Column) -> None:
    if isinstance(rule, NumericRange) and column.dtype not in ("integer", "number"):
        raise BlockError(
            "invalid_rule_column", "Numeric ranges require a numeric column."
        )
    if isinstance(rule, (DateRange, Pattern)) and column.dtype != "string":
        raise BlockError(
            "invalid_rule_column", "Dates and patterns require a string column."
        )
    if isinstance(rule, AllowedValues) and any(
        value is not None and not matches_type(value, column) for value in rule.values
    ):
        raise BlockError(
            "invalid_rule_values", "Allowed values must match the column type."
        )


def _in_range[T: (int | float, str)](
    value: T | None, minimum: T | None, maximum: T | None
) -> bool:
    return (
        value is not None
        and (minimum is None or minimum <= value)
        and (maximum is None or value <= maximum)
    )


def _in_date_range(value: str | None, rule: DateRange) -> bool:
    # Canonical ISO calendar dates sort in chronological order.
    return (
        value is not None
        and _iso_date(value) is not None
        and _in_range(value, rule.minimum, rule.maximum)
    )


def _passing_rows(rule: Rule, series: pl.Series) -> Iterable[bool]:
    match rule:
        case NumericRange():
            return (_in_range(value, rule.minimum, rule.maximum) for value in series)
        case DateRange():
            return (_in_date_range(value, rule) for value in series)
        case Pattern():
            return series.str.contains(rule.pattern, strict=True).fill_null(False)
        case AllowedValues():
            allowed = set(rule.values)
            return (value in allowed for value in series)
        case Uniqueness():
            return ~series.is_duplicated() & series.is_not_null()


def _failing_rows(
    rule: Rule, series: pl.Series, context: BlockContext, retain: int
) -> tuple[int, tuple[int, ...]]:
    context.check_cancelled()
    failed = 0
    samples: list[int] = []
    for position, passed in enumerate(_passing_rows(rule, series)):
        if position % 4096 == 0:
            context.check_cancelled()
        if not passed:
            failed += 1
            if len(samples) < retain:
                samples.append(position)
    return failed, tuple(samples)


def _evaluate(
    rule: Rule, series: pl.Series, context: BlockContext
) -> QualityDiagnostic:
    failed, samples = _failing_rows(rule, series, context, retain=20)
    return QualityDiagnostic(
        code=rule.kind,
        status=status(failed == 0, rule.on_failure == "fail"),
        column=rule.column,
        observed=failed,
        row_indices=samples,
        rule_id=rule.id,
        on_failure=rule.on_failure,
        passed_count=len(series) - failed,
        failed_count=failed,
    )


def _check_columns(config: QualityRulesConfig, frame: Frame) -> None:
    columns = {column.name: column for column in frame.data_schema.columns}
    for position, rule in enumerate(config.rules):
        field = f"rules.{position}"
        if rule.column not in columns:
            raise BlockError(
                "missing_column", "A rule column is missing.", field=f"{field}.column"
            )
        try:
            _check_column(rule, columns[rule.column])
        except BlockError as exc:
            raise BlockError(
                exc.failure.code, exc.failure.reason, field=field
            ) from None


class QualityRules(Block[QualityRulesConfig]):
    config_model = QualityRulesConfig
    descriptor = descriptor("quality.rules", "Quality Rules").model_copy(
        update={"supports_preview": True, "preview_reason": None}
    )
    frame_native = True

    def _check_rules(
        self, config: QualityRulesConfig, frame: Frame, context: BlockContext
    ) -> None:
        _check_columns(config, frame)
        diagnostics = tuple(
            _evaluate(rule, frame.data.get_column(rule.column), context)
            for rule in config.rules
        )
        report(self.descriptor, context, diagnostics)

    def _preview(
        self,
        config: QualityRulesConfig,
        inputs: PortValues,
        context: BlockContext,
        limits: PreviewLimits,
    ) -> PortValues:
        table = inputs["table"][0]
        assert isinstance(table, Table)
        self._check_preview_size(inputs, limits)
        if len(config.rules) * len(table.rows) > limits.max_cells:
            raise BlockError(
                "preview_limit", "Rule comparisons exceed the preview budget."
            )
        frame = Frame.from_table(table)
        _check_columns(config, frame)
        results = []
        for rule in config.rules:
            _, positions = _failing_rows(
                rule,
                frame.data.get_column(rule.column),
                context,
                retain=len(table.rows),
            )
            results.append(
                QualityPreviewRule(
                    rule_id=rule.id,
                    column=rule.column,
                    on_failure=rule.on_failure,
                    row_indices=positions,
                )
            )
        if context.observe_quality_preview is not None:
            context.observe_quality_preview(tuple(results))
        return {"table": (table,)}

    def _execute_frames(
        self, config: QualityRulesConfig, inputs: FrameValues, context: BlockContext
    ) -> FrameValues:
        frame = inputs["table"][0]
        assert isinstance(frame, Frame)
        self._check_rules(config, frame, context)
        return {"table": (frame,)}

    def _execute(
        self, config: QualityRulesConfig, inputs: PortValues, context: BlockContext
    ) -> PortValues:
        table = inputs["table"][0]
        assert isinstance(table, Table)
        self._check_rules(config, Frame.from_table(table), context)
        return {"table": (table,)}
