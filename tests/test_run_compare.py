# AI contribution: 50% or more AI-generated
"""Block-by-block run comparison logic, on hand-built fixtures (#127)."""

from datetime import UTC, datetime
from typing import Any

import pytest

from app.runs.compare import RunsNotComparable, change, compare_blocks, compare_runs
from app.schemas.runs import RunBlockDetail, RunFailure, RunSummary

PIPELINE = "pipeline-1"


def run(run_id: str, **fields: Any) -> RunSummary:
    values: dict[str, Any] = {
        "id": run_id,
        "project_id": "project-1",
        "pipeline_id": PIPELINE,
        "pipeline_revision_id": "revision-1",
        "revision": 1,
        "state": "succeeded",
        "created_at": datetime(2026, 12, 1, tzinfo=UTC),
        "started_at": None,
        "ended_at": None,
        "duration_ms": 100,
        "row_count": 10,
        "error": None,
    }
    return RunSummary(**(values | fields))


def block(node_id: str, position: int, **fields: Any) -> RunBlockDetail:
    values: dict[str, Any] = {
        "position": position,
        "node_id": node_id,
        "block_id": "test.double",
        "block_version": "1",
        "state": "completed",
        "started_at": None,
        "ended_at": None,
        "duration_ms": 10,
        "rows_in": 10,
        "rows_out": 10,
        "error": None,
    }
    return RunBlockDetail(**(values | fields))


@pytest.mark.parametrize(
    "before,after,expected",
    [(10, 25, 15), (25, 10, -15), (0, 5, 5), (5, 0, -5), (7, 7, 0)],
)
def test_change_is_after_minus_before(before: int, after: int, expected: int):
    assert change(before, after) == expected


@pytest.mark.parametrize("before,after", [(None, 5), (5, None), (None, None)])
def test_change_is_unknown_when_either_value_is_unknown(
    before: int | None, after: int | None
):
    assert change(before, after) is None


def test_shared_block_reports_each_change_from_a_to_b():
    a = [block("n1", 0, duration_ms=40, rows_in=100, rows_out=100)]
    b = [block("n1", 0, duration_ms=90, rows_in=100, rows_out=60)]

    [row] = compare_blocks(a, b)

    assert row.presence == "both"
    assert (row.duration_change_ms, row.rows_in_change, row.rows_out_change) == (
        50,
        0,
        -40,
    )
    assert row.state_changed is False
    assert row.a is not None and row.b is not None
    assert (row.a.duration_ms, row.b.duration_ms) == (40, 90)


def test_block_that_started_failing_is_flagged_as_a_state_change():
    a = [block("n1", 0)]
    b = [
        block(
            "n1",
            0,
            state="failed",
            rows_out=None,
            error=RunFailure(code="source_unreadable", reason="x"),
        )
    ]

    [row] = compare_blocks(a, b)

    assert row.state_changed is True
    assert row.b is not None and row.b.state == "failed"
    # A failed block produced no output, so the change is unknown, not -10.
    assert row.rows_out_change is None


def test_blocks_are_matched_by_node_id_when_their_position_moves():
    a = [block("source", 0, block_id="test.source"), block("sink", 1)]
    b = [
        block("source", 0, block_id="test.source"),
        block("filter", 1, block_id="test.filter"),
        block("sink", 2),
    ]

    rows = compare_blocks(a, b)

    assert [(r.node_id, r.presence) for r in rows] == [
        ("source", "both"),
        ("filter", "added"),
        ("sink", "both"),
    ]
    sink = rows[2]
    assert sink.a is not None and sink.b is not None
    assert (sink.a.position, sink.b.position) == (1, 2)


def test_removed_blocks_follow_run_b_order_with_null_b_side():
    a = [block("n0", 0), block("gone-1", 1), block("n2", 2), block("gone-2", 3)]
    b = [block("n2", 0), block("n0", 1)]

    rows = compare_blocks(a, b)

    assert [(r.node_id, r.presence) for r in rows] == [
        ("n2", "both"),
        ("n0", "both"),
        ("gone-1", "removed"),
        ("gone-2", "removed"),
    ]
    removed = rows[2]
    assert removed.b is None and removed.a is not None
    assert (
        removed.duration_change_ms,
        removed.rows_in_change,
        removed.rows_out_change,
        removed.state_changed,
    ) == (None, None, None, False)


def test_added_block_has_null_a_side_and_no_changes():
    [row] = compare_blocks([], [block("new", 0, duration_ms=5)])

    assert (row.presence, row.a) == ("added", None)
    assert row.b is not None and row.b.duration_ms == 5
    assert row.duration_change_ms is None


def test_a_node_whose_block_type_changed_is_removed_and_added_not_compared():
    a = [block("n1", 0, block_id="test.sink", duration_ms=1)]
    b = [block("n1", 0, block_id="test.double", duration_ms=500)]

    rows = compare_blocks(a, b)

    assert [(r.node_id, r.presence) for r in rows] == [
        ("n1", "added"),
        ("n1", "removed"),
    ]
    assert all(r.duration_change_ms is None for r in rows)


def test_block_that_never_ran_has_unknown_changes():
    """A block skipped after an upstream failure has no duration or rows."""
    a = [block("n2", 2)]
    b = [block("n2", 2, state="skipped", duration_ms=None, rows_in=None, rows_out=None)]

    [row] = compare_blocks(a, b)

    assert row.state_changed is True
    assert (row.duration_change_ms, row.rows_in_change, row.rows_out_change) == (
        None,
        None,
        None,
    )


def test_no_blocks_in_either_run_gives_an_empty_comparison():
    assert compare_blocks([], []) == []


def test_runs_report_total_duration_and_row_changes():
    result = compare_runs(
        run("a", duration_ms=1000, row_count=500),
        [block("n1", 0)],
        run("b", duration_ms=1600, row_count=450),
        [block("n1", 0)],
    )

    assert result.pipeline_id == PIPELINE
    assert (result.a.id, result.b.id) == ("a", "b")
    assert (result.duration_change_ms, result.row_count_change) == (600, -50)
    assert len(result.blocks) == 1


def test_a_run_still_in_progress_has_unknown_totals():
    result = compare_runs(
        run("a"), [], run("b", state="running", duration_ms=None, row_count=None), []
    )

    assert (result.duration_change_ms, result.row_count_change) == (None, None)


def test_same_run_twice_shows_no_change():
    summary = run("a")
    blocks = [block("n0", 0), block("n1", 1, state="failed", rows_out=None)]

    result = compare_runs(summary, blocks, summary, blocks)

    assert (result.duration_change_ms, result.row_count_change) == (0, 0)
    assert all(r.presence == "both" and not r.state_changed for r in result.blocks)
    assert [r.duration_change_ms for r in result.blocks] == [0, 0]
    assert [r.rows_out_change for r in result.blocks] == [0, None]


def test_runs_of_different_pipelines_are_refused():
    with pytest.raises(RunsNotComparable, match="different pipelines"):
        compare_runs(run("a"), [], run("b", pipeline_id="pipeline-2"), [])
