# AI contribution: 50% or more AI-generated
"""#146 small CI smoke, independent oracle and execution-path isolation."""

from pathlib import Path
import sys
from typing import Any

import pytest

from app.blocks.frames import Frame
from app.execution import ExecutionLimits, Executor
from experiments.workloads.compare_paths import (
    path_argument,
    row_argument,
    supervise,
    summary,
)
from experiments.workloads.execution_paths import (
    definition,
    expected_rows,
    registry_for,
    source_data,
    verify_output,
)


@pytest.mark.parametrize("rows", [-1, 2_000_001, True, 3.5])
def test_rejects_unbounded_or_invalid_row_counts(rows: Any):
    with pytest.raises(ValueError):
        definition(rows)
    with pytest.raises(ValueError):
        source_data(rows)


def test_unknown_path_is_rejected():
    with pytest.raises(ValueError):
        registry_for("lazy")


def test_fixture_and_oracle_cover_nulls_unicode_and_filter_boundaries():
    data = source_data(120)
    assert data["value"][0] is None
    assert data["label"][0] is None
    assert "vanne é" in data["label"].to_list()
    rows = list(expected_rows(120))
    assert rows[0] == (50, 0, "vanne é")
    assert all(value >= 0 and identity % 11 for identity, value, _ in rows)


@pytest.mark.parametrize("rows", [0, 1000])
def test_paths_match_values_schema_and_events_without_native_table_conversion(
    rows: int,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    original = Frame.to_table
    conversions = []

    def counted(self: Frame) -> Any:
        conversions.append(self.data.height)
        return original(self)

    monkeypatch.setattr(Frame, "to_table", counted)
    outputs = []
    events = []
    for path in ("table", "frame_native"):
        conversions.clear()
        result = Executor(
            registry_for(path), ExecutionLimits(max_rows=20000, max_cells=100000)
        ).execute(
            definition(rows),
            workspace_root=tmp_path,
        )
        assert result.state == "completed", result.failures
        if path == "frame_native":
            assert conversions == []
        else:
            assert conversions
        outputs.append(verify_output(tmp_path / "result.parquet", rows))
        events.append([(e.node_id, e.event, e.error_code) for e in result.block_events])
    assert outputs[0] == outputs[1]
    assert events[0] == events[1]


@pytest.mark.skipif(
    sys.platform != "linux", reason="Linux process peak RSS measurement"
)
@pytest.mark.parametrize("path", ["table", "frame_native"])
def test_small_measurement_smoke_runs_real_chain(path: str):
    result = supervise(1000, path)
    assert result["status"] == "succeeded"
    assert result["correctness"] == "passed"
    assert result["output_rows"] == len(list(expected_rows(1000)))
    assert result["execution_seconds"] > 0
    assert result["execution_peak_rss_mib"] > 0
    assert result["os_child_peak_rss_mib"] > 0


def test_failed_trials_do_not_produce_success_metrics():
    result = summary([{"input_rows": 2_000_000, "path": "table", "status": "timeout"}])
    assert result["2000000/table"]["succeeded"] == 0
    assert result["2000000/table"]["metrics"] == {}
    assert result["2000000/table"]["failures"] == ["timeout"]


@pytest.mark.parametrize("value", ["1000", "--help", -1, True, 2_000_001])
def test_subprocess_size_rejects_nonallowlisted_values(value: Any):
    with pytest.raises(ValueError):
        row_argument(value)


@pytest.mark.parametrize("value", ["--help", "table --rows 2000000", "lazy", ""])
def test_subprocess_path_rejects_nonallowlisted_values(value: str):
    with pytest.raises(ValueError):
        path_argument(value)
