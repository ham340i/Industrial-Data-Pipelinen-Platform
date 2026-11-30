# AI contribution: 50% or more AI-generated
"""Hand-worked column-rule results, including boundaries and empty tables."""

from collections.abc import Sequence
from typing import Any

import pytest

from app.blocks.context import BlockContext, BlockEvent
from app.blocks.contracts import Column, DataSchema, Scalar, Table
from app.blocks.errors import BlockError, QualityDiagnostic
from app.blocks.frames import Frame
from app.blocks.quality_rules import QualityRules
from app.blocks.tabular import DType


def evaluate(dtype: DType, cells: Sequence[Scalar], **rule: Any) -> QualityDiagnostic:
    table = Table(
        data_schema=DataSchema(
            columns=(Column(name="reading", dtype=dtype, nullable=True),)
        ),
        rows=tuple({"reading": value} for value in cells),
    )
    events: list[BlockEvent] = []
    context = BlockContext("run", "quality", log_sink=events.append)
    config = {"rules": [{"id": "r", "column": "reading", "on_failure": "warn", **rule}]}
    result = QualityRules().run_frames(
        config, {"table": (Frame.from_table(table),)}, context
    )
    actual = result["table"][0]
    assert isinstance(actual, Frame) and actual.to_table() == table
    (diagnostic,) = next(
        event.diagnostics for event in events if event.event == "quality"
    )
    return diagnostic


def assert_counts(
    result: QualityDiagnostic, passes: int, failures: int, sampled: tuple[int, ...]
) -> None:
    assert result.status == ("warning" if failures else "pass")
    assert result.rule_id == "r" and result.on_failure == "warn"
    assert (result.passed_count, result.failed_count) == (passes, failures)
    assert result.row_indices == sampled


PRECISE = 2**53 + 1


@pytest.mark.parametrize(
    "dtype,rule,passing,failing",
    [
        (
            "integer",
            {"kind": "numeric_range", "minimum": PRECISE, "maximum": PRECISE + 1},
            [PRECISE, PRECISE + 1],
            [PRECISE - 1, PRECISE + 2],
        ),
        (
            "number",
            {"kind": "numeric_range", "maximum": -0.5},
            [-9.25, -0.5],
            [-0.49, 0.0],
        ),
        (
            "string",
            {"kind": "date_range", "minimum": "2024-02-28", "maximum": "2024-03-01"},
            ["2024-02-28", "2024-02-29", "2024-03-01"],
            ["2024-02-27", "2024-03-02", "2023-02-29", "20240229"],
        ),
        (
            "string",
            {"kind": "pattern", "pattern": "[0-9]{2}"},
            ["25 rpm", "x33y"],
            ["", "rpm 5"],
        ),
        (
            "boolean",
            {"kind": "allowed_values", "values": [False, None]},
            [False, None],
            [True],
        ),
        (
            "integer",
            {"kind": "uniqueness"},
            [0, PRECISE - 1, PRECISE],
            [PRECISE, PRECISE, None],
        ),
    ],
)
def test_each_rule_pass_fail_and_empty(
    dtype: DType, rule: dict[str, Any], passing: list[Scalar], failing: list[Scalar]
) -> None:
    assert_counts(evaluate(dtype, [], **rule), 0, 0, ())
    assert_counts(evaluate(dtype, passing, **rule), len(passing), 0, ())
    assert_counts(
        evaluate(dtype, failing, **rule), 0, len(failing), tuple(range(len(failing)))
    )


def test_uniqueness_reports_every_occurrence_with_input_positions() -> None:
    result = evaluate(
        "string", ["first", "repeated", "other", "repeated"], kind="uniqueness"
    )
    assert_counts(result, 2, 2, (1, 3))


def test_samples_stop_at_twenty_but_counts_cover_the_whole_input() -> None:
    result = evaluate(
        "string", ["pass"] + ["private sample"] * 25, kind="pattern", pattern="^pass$"
    )
    assert_counts(result, 1, 25, tuple(range(1, 21)))
    assert "private sample" not in result.model_dump_json()


@pytest.mark.parametrize(
    "changes",
    [
        {"kind": "pattern", "pattern": "["},
        {"kind": "numeric_range", "minimum": 10, "maximum": 9},
        {"kind": "numeric_range", "minimum": True},
        {"kind": "numeric_range"},
        {"kind": "date_range", "minimum": "2025-02-29"},
        {"kind": "date_range", "minimum": "2026-02-01", "maximum": "2026-01-31"},
        {"kind": "allowed_values", "values": ["x"], "on_failure": "maybe"},
        {"kind": "uniqueness", "irrelevant": True},
    ],
)
def test_invalid_rule_config(changes: dict[str, Any]) -> None:
    with pytest.raises(BlockError) as error:
        QualityRules().validate_config(
            {
                "rules": [
                    {"id": "test", "column": "reading", "on_failure": "warn", **changes}
                ]
            }
        )
    assert error.value.failure.code == "invalid_config"


def test_duplicate_rule_identifiers_are_invalid() -> None:
    rule = {
        "id": "duplicate",
        "column": "reading",
        "kind": "uniqueness",
        "on_failure": "fail",
    }
    with pytest.raises(BlockError) as error:
        QualityRules().validate_config({"rules": [rule, rule]})
    assert error.value.failure.field == "rules"


def test_invalid_column_type_is_distinct_from_a_failed_rule() -> None:
    with pytest.raises(BlockError) as error:
        evaluate("integer", [1], kind="allowed_values", values=[True])
    assert error.value.failure.code == "invalid_rule_values"
    assert error.value.failure.field == "rules.0"


def test_table_and_frame_execution_produce_the_same_result() -> None:
    table = Table(
        data_schema=DataSchema(columns=(Column(name="reading", dtype="integer"),)),
        rows=({"reading": 2}, {"reading": 2}),
    )
    events: list[BlockEvent] = []
    result = QualityRules().run(
        {
            "rules": [
                {
                    "id": "r",
                    "column": "reading",
                    "kind": "uniqueness",
                    "on_failure": "warn",
                }
            ]
        },
        {"table": (table,)},
        BlockContext("run", "quality", log_sink=events.append),
    )
    assert result == {"table": (table,)}
    (diagnostic,) = next(
        event.diagnostics for event in events if event.event == "quality"
    )
    assert diagnostic == evaluate("integer", [2, 2], kind="uniqueness")
