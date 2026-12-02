# AI contribution: 50% or more AI-generated
"""Quality evidence read back through the run API after a real execution."""

from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from app.config import settings
from tests.integration_support import READINGS_SCHEMA, Workbench, linear, node


def rule(id_: str, mode: str, column: str = "value") -> dict[str, Any]:
    return {
        "id": id_,
        "kind": "numeric_range",
        "column": column,
        "minimum": 1,
        "maximum": 3,
        "on_failure": mode,
    }


def read_report(bench: Workbench, detail: dict[str, Any]) -> dict[str, Any]:
    response = bench.client.get(f"/api/v1/runs/{detail['id']}/quality")
    assert response.status_code == 200, response.text
    report = response.json()
    assert {
        key: report[key]
        for key in ("schema_version", "run_id", "project_id", "pipeline_id")
    } == {
        "schema_version": 1,
        "run_id": detail["id"],
        "project_id": detail["project_id"],
        "pipeline_id": detail["pipeline_id"],
    }
    return dict(report)


@pytest.mark.parametrize(
    "mode,run_state,status,count",
    [("warn", "succeeded", "warning", 3), ("fail", "failed", "fail", 2)],
)
def test_run_quality_returns_ordered_results(
    bench: Workbench, mode: str, run_state: str, status: str, count: int
) -> None:
    source = node(
        "source", "source.csv", {"resource_ref": bench.write_csv(), **READINGS_SCHEMA}
    )
    first = [
        rule("z-range", mode),
        {"id": "a-names", "column": "name", "kind": "uniqueness", "on_failure": "fail"},
    ]
    detail = bench.run_pipeline(
        linear(
            source,
            node("z-gate", "quality.rules", {"rules": first}),
            node("a-gate", "quality.rules", {"rules": [rule("later", "warn")]}),
        )
    )
    assert detail["state"] == run_state
    results = read_report(bench, detail)["results"]
    assert len(results) == count
    assert results[0] == {
        "node_id": "z-gate",
        "node_position": 1,
        "position": 0,
        "rule_id": "z-range",
        "kind": "numeric_range",
        "column_name": "value",
        "on_failure": mode,
        "status": status,
        "passed_count": 2,
        "failed_count": 2,
        "row_indices": [1, 3],
    }
    assert [(r["node_id"], r["rule_id"], r["status"]) for r in results[1:]] == (
        [("z-gate", "a-names", "pass"), ("a-gate", "later", "warning")]
        if mode == "warn"
        else [("z-gate", "a-names", "pass")]
    )


def test_report_caps_samples_and_redacts_display_labels(bench: Workbench) -> None:
    column = "password=synthetic-column"
    rule_id = "token=synthetic-rule"
    resource = "inputs/private-labels.csv"
    (bench.root / resource).write_text(column + "\n" + "999\n" * 25, encoding="utf-8")
    source = node(
        "source",
        "source.csv",
        {
            "resource_ref": resource,
            "columns": [column],
            "types": ["integer"],
            "nullable": [False],
        },
    )
    detail = bench.run_pipeline(
        linear(
            source,
            node(
                "quality", "quality.rules", {"rules": [rule(rule_id, "warn", column)]}
            ),
        )
    )
    (result,) = read_report(bench, detail)["results"]
    assert result["rule_id"] == "token=[REDACTED]"
    assert result["column_name"] == "password=[REDACTED]"
    assert result["passed_count"] == 0 and result["failed_count"] == 25
    assert result["row_indices"] == list(range(20))
    assert "999" not in str(result)


def test_reports_empty_for_runs_without_rule_evidence(bench: Workbench) -> None:
    detail = bench.run_pipeline(linear(node("trigger", "trigger.manual")))
    assert read_report(bench, detail)["results"] == []


def test_unknown_run_uses_the_standard_error_envelope(bench: Workbench) -> None:
    run = str(uuid4())
    response = bench.client.get(f"/api/v1/runs/{run}/quality")
    detail = bench.client.get(f"/api/v1/runs/{run}")
    assert response.status_code == detail.status_code == 404
    assert response.json()["error"]["code"] == detail.json()["error"]["code"]


def test_quality_uses_run_workspace_visibility(
    bench: Workbench, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    detail = bench.run_pipeline(linear(node("trigger", "trigger.manual")))
    run_url = f"/api/v1/runs/{detail['id']}"
    assert bench.client.get(run_url + "/quality").status_code == 200
    other_workspace = tmp_path / "other-workspace"
    other_workspace.mkdir()
    monkeypatch.setattr(settings, "workspace_root", other_workspace)
    assert bench.client.get(run_url).status_code == 404
    assert bench.client.get(run_url + "/quality").status_code == 404
