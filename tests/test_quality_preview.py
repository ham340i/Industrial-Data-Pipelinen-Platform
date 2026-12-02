# AI contribution: 50% or more AI-generated
"""A rules preview observes the bounded sample without running the pipeline."""

from typing import Any

import pytest

from tests.integration_support import READINGS_SCHEMA, Workbench, linear, node


def _rule(**changes: Any) -> dict[str, Any]:
    return {
        "id": "limit",
        "kind": "numeric_range",
        "column": "value",
        "maximum": 2,
        "on_failure": "fail",
        **changes,
    }


def _source(bench: Workbench, *, rows: int = 0) -> dict[str, Any]:
    if rows:
        resource = "inputs/sample.csv"
        (bench.root / resource).write_text(
            "name,value,active\n" + "example,9,true\n" * rows, encoding="utf-8"
        )
    else:
        resource = bench.write_csv()
    return node("source", "source.csv", {"resource_ref": resource, **READINGS_SCHEMA})


def _gate(*rules: dict[str, Any], id_: str = "quality") -> dict[str, Any]:
    return node(id_, "quality.rules", {"rules": list(rules)})


def test_quality_preview_returns_all_failing_sample_positions(bench: Workbench) -> None:
    definition = linear(
        _source(bench, rows=40),
        _gate(_rule(id="token=synthetic-private-rule")),
        node("sink", "sink.csv", {"resource_ref": "outputs/preview-only.csv"}),
    )
    bench.save(definition)
    response = bench.preview(definition, "quality", max_rows=25, max_cells=200)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["sample_row_count"] == len(body["rows"]) == 25
    assert body["truncated"] is True
    assert body["evaluated_node_ids"] == ["source", "quality"]
    assert body["quality_rules"] == [
        {
            "rule_id": "token=[REDACTED]",
            "column": "value",
            "on_failure": "fail",
            "row_indices": list(range(25)),
        }
    ]
    assert "synthetic-private-rule" not in response.text
    assert not (bench.root / "outputs" / "preview-only.csv").exists()
    assert bench.runs()["total"] == 0


def test_preview_reports_sample_only_for_the_selected_quality_block(
    bench: Workbench,
) -> None:
    definition = linear(_source(bench), _gate(_rule()))
    bench.save(definition)
    ordinary = bench.preview(definition, "source")
    assert ordinary.status_code == 200
    assert "quality_rules" not in ordinary.json()
    sample = bench.preview(definition, "quality", max_rows=3)
    assert sample.status_code == 200, sample.text
    assert sample.json()["quality_rules"][0]["row_indices"] == [1, 2]
    assert bench.runs()["total"] == 0


@pytest.mark.parametrize("blocked", ["quality.row_count", "quality.rules"])
def test_a_quality_ancestor_keeps_the_existing_unsupported_diagnostic(
    bench: Workbench, blocked: str
) -> None:
    upstream = (
        _gate(_rule(), id_="upstream")
        if blocked == "quality.rules"
        else node("upstream", blocked, {})
    )
    missing = node("source", "source.csv", {"resource_ref": "absent.csv"})
    definition = linear(missing, upstream, _gate(_rule()))
    bench.save(definition)
    response = bench.preview(definition, "quality")
    assert response.status_code == 422, response.text
    failure = response.json()["error"]
    assert failure["code"] == "preview_unsupported"
    assert failure["node_context"] == "upstream"


def test_invalid_rule_is_rejected_before_the_source_is_opened(bench: Workbench) -> None:
    source = node("source", "source.csv", {"resource_ref": "absent.csv"})
    definition = linear(source, _gate(_rule(minimum=10, maximum=2)))
    bench.save(definition)
    response = bench.preview(definition, "quality")
    assert response.status_code == 422, response.text
    failure = response.json()["error"]
    assert failure["code"] == "preview_invalid_graph"
    assert failure["node_context"] == "quality"
    assert failure["field"].startswith("rules.0")
    assert bench.runs()["total"] == 0


def test_rule_comparisons_share_the_preview_budget(bench: Workbench) -> None:
    source = _source(bench, rows=10)
    rules = [_rule(id=f"r{position}") for position in range(8)]
    definition = linear(source, _gate(*rules))
    bench.save(definition)
    response = bench.preview(definition, "quality", max_rows=10, max_cells=30)
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "preview_limit"
    assert bench.runs()["total"] == 0
