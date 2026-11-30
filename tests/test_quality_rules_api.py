# AI contribution: 50% or more AI-generated
"""Run real source → rule gate → sink graphs through FastAPI and SQLite."""

from typing import Any

import pytest
from sqlalchemy import select

from app.main import app
from app.metadata.models import RunQualityResult
from tests.integration_support import (
    READINGS_SCHEMA,
    Workbench,
    block_states,
    linear,
    node,
)


def _rules(mode: str) -> list[dict[str, Any]]:
    return [
        {
            "id": "range",
            "kind": "numeric_range",
            "column": "value",
            "minimum": 1,
            "maximum": 3,
            "on_failure": mode,
        },
        {
            "id": "pattern",
            "kind": "pattern",
            "column": "name",
            "pattern": "^a",
            "on_failure": "warn",
        },
        {
            "id": "unique",
            "kind": "uniqueness",
            "column": "name",
            "on_failure": "fail",
        },
    ]


def _pipeline(rules: list[dict[str, Any]], source: str) -> dict[str, Any]:
    return linear(
        node("source", "source.csv", {"resource_ref": source, **READINGS_SCHEMA}),
        node("quality", "quality.rules", {"rules": rules}),
        node("sink", "sink.csv", {"resource_ref": "outputs/quality.csv"}),
    )


@pytest.mark.parametrize(
    "mode,run_state,quality_state,sink_state,range_state",
    [
        ("warn", "succeeded", "completed", "completed", "warning"),
        ("fail", "failed", "failed", "skipped", "fail"),
    ],
)
def test_execute_records_each_rule_and_enforces_disposition(
    bench: Workbench,
    mode: str,
    run_state: str,
    quality_state: str,
    sink_state: str,
    range_state: str,
) -> None:
    detail = bench.run_pipeline(_pipeline(_rules(mode), bench.write_csv()))
    assert detail["state"] == run_state
    assert block_states(detail) == {
        "source": "completed",
        "quality": quality_state,
        "sink": sink_state,
    }
    assert (bench.root / "outputs" / "quality.csv").exists() == (mode == "warn")
    if mode == "fail":
        assert detail["error"]["code"] == "quality_failed"
    (event,) = [
        event for event in detail["events"] if event["message"].endswith(" quality")
    ]
    assert event["level"] == "warning"
    with app.state.database.transaction() as session:
        results = session.scalars(
            select(RunQualityResult)
            .where(RunQualityResult.run_id == detail["id"])
            .order_by(RunQualityResult.position)
        ).all()
        assert [
            (
                r.node_id,
                r.rule_id,
                r.kind,
                r.column_name,
                r.on_failure,
                r.status,
                r.passed_count,
                r.failed_count,
                r.row_indices,
            )
            for r in results
        ] == [
            (
                "quality",
                "range",
                "numeric_range",
                "value",
                mode,
                range_state,
                2,
                2,
                [1, 3],
            ),
            (
                "quality",
                "pattern",
                "pattern",
                "name",
                "warn",
                "warning",
                1,
                3,
                [1, 2, 3],
            ),
            ("quality", "unique", "uniqueness", "name", "fail", "pass", 4, 0, []),
        ]


@pytest.mark.parametrize("bad_rule", [{"pattern": "["}, {"minimum": 9, "maximum": 2}])
def test_invalid_rule_is_rejected_by_graph_validation_before_reading_source(
    bench: Workbench, bad_rule: dict[str, Any]
) -> None:
    rules = _rules("fail")
    rule_position = 1 if "pattern" in bad_rule else 0
    rules[rule_position].update(bad_rule)
    definition = _pipeline(rules, "inputs/not-created.csv")
    response = bench.validate(definition)
    assert response.status_code == 200
    assert response.json()["valid"] is False
    (diagnostic,) = response.json()["diagnostics"]
    assert diagnostic["node_id"] == "quality"
    assert diagnostic["code"] == "invalid_config"
    assert diagnostic["field"].startswith(f"rules.{rule_position}.")
    rejected = bench.execute(bench.save(definition))
    assert rejected.status_code == 422, rejected.text
    assert bench.runs()["total"] == 0
