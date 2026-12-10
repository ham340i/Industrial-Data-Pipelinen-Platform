# AI contribution: 50% or more AI-generated
"""Compare two runs of one pipeline block by block (#127).

Pure functions only: no database and no HTTP. The API loads both runs and
passes in their summaries and block results, which lets tests build any case
directly, including blocks that never ran.

Blocks are matched by node ID and block type, not by position. A node keeps
its ID when blocks are inserted before it, so its position can change between
revisions while it is still the same step. A node whose block type changed is
a different step, so it is reported as one block removed and one added, never
as a slower or faster version of the old one.
"""

from __future__ import annotations

from collections.abc import Sequence

from app.schemas.runs import (
    BlockComparison,
    ComparedBlock,
    RunBlockDetail,
    RunComparison,
    RunSummary,
)


class RunsNotComparable(ValueError):
    """The two runs belong to different pipelines."""


def change(before: int | None, after: int | None) -> int | None:
    """``after - before``, or None when either value is unknown.

    0 is a measured value (an empty table, an instant block), so only None
    means unknown.
    """
    if before is None or after is None:
        return None
    return after - before


def measurements(block: RunBlockDetail) -> ComparedBlock:
    return ComparedBlock(
        position=block.position,
        block_id=block.block_id,
        block_version=block.block_version,
        state=block.state,
        duration_ms=block.duration_ms,
        rows_in=block.rows_in,
        rows_out=block.rows_out,
    )


def compare_block(
    node_id: str, a: RunBlockDetail | None, b: RunBlockDetail | None
) -> BlockComparison:
    """One row of the comparison; at least one of ``a`` and ``b`` is set."""
    if a is not None and b is not None:
        return BlockComparison(
            node_id=node_id,
            presence="both",
            a=measurements(a),
            b=measurements(b),
            duration_change_ms=change(a.duration_ms, b.duration_ms),
            rows_in_change=change(a.rows_in, b.rows_in),
            rows_out_change=change(a.rows_out, b.rows_out),
            state_changed=a.state != b.state,
        )
    return BlockComparison(
        node_id=node_id,
        presence="added" if a is None else "removed",
        a=None if a is None else measurements(a),
        b=None if b is None else measurements(b),
        duration_change_ms=None,
        rows_in_change=None,
        rows_out_change=None,
        state_changed=False,
    )


def compare_blocks(
    a: Sequence[RunBlockDetail], b: Sequence[RunBlockDetail]
) -> list[BlockComparison]:
    """Match blocks across two runs.

    Order: blocks in run B, in B's order (shared and added), then blocks only
    in run A, in A's order. B is the run being explained, so its pipeline
    order comes first; removed steps follow because they no longer have a
    place in it.
    """
    in_a = {(block.node_id, block.block_id): block for block in a}
    in_b = {(block.node_id, block.block_id) for block in b}
    rows = [
        compare_block(block.node_id, in_a.get((block.node_id, block.block_id)), block)
        for block in sorted(b, key=lambda item: item.position)
    ]
    rows.extend(
        compare_block(block.node_id, block, None)
        for block in sorted(a, key=lambda item: item.position)
        if (block.node_id, block.block_id) not in in_b
    )
    return rows


def compare_runs(
    a: RunSummary,
    a_blocks: Sequence[RunBlockDetail],
    b: RunSummary,
    b_blocks: Sequence[RunBlockDetail],
) -> RunComparison:
    """Compare run B against run A; every change is B minus A.

    The same run may be passed twice: every change is then 0 or unknown.

    Raises:
        RunsNotComparable: the runs belong to different pipelines.
    """
    if a.pipeline_id != b.pipeline_id:
        raise RunsNotComparable(f"{a.id} and {b.id} belong to different pipelines")
    return RunComparison(
        pipeline_id=a.pipeline_id,
        a=a,
        b=b,
        duration_change_ms=change(a.duration_ms, b.duration_ms),
        row_count_change=change(a.row_count, b.row_count),
        blocks=compare_blocks(a_blocks, b_blocks),
    )
