# AI contribution: 50% or more AI-generated
"""Release 2 Table-fallback/frame-native chain measurement worker (#146)."""

from __future__ import annotations

import argparse
from collections.abc import Iterator
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from time import perf_counter
from typing import Any, ClassVar

import polars as pl
from pydantic import Field

from app.blocks.base import Block
from app.blocks.context import BlockContext
from app.blocks.contracts import BlockConfig, Column, DataSchema, Port, PortValues
from app.blocks.errors import BlockError
from app.blocks.frames import Frame, FrameValues
from app.blocks.registry import BlockRegistry
from app.blocks.tabular import TABLE_PORT, descriptor_values
from app.blocks.contracts import BlockDescriptor
from app.blocks.transforms import Filter, RenameColumns, SelectColumns
from app.execution import ExecutionLimits, Executor
from app.pipelines.models import PipelineDefinition
from experiments.workloads.benchmark import edge, node, peak_rss_mib

SIZES = (50_000, 150_000, 2_000_000)
PATHS = ("table", "frame_native")
SCHEMA = DataSchema(
    columns=(
        Column(name="id", dtype="integer"),
        Column(name="value", dtype="integer", nullable=True),
        Column(name="label", dtype="string", nullable=True),
        Column(name="unused", dtype="integer"),
    )
)


class SourceConfig(BlockConfig):
    rows: int = Field(ge=0, le=2_000_000)


def source_data(rows: int) -> pl.DataFrame:
    """Deterministic typed columnar fixture; no Python row-list allocation."""
    if type(rows) is not int or not 0 <= rows <= 2_000_000:
        raise ValueError("Rows must be an integer between zero and two million")
    return pl.DataFrame({"id": pl.int_range(0, rows, eager=True)}).with_columns(
        pl.when(pl.col("id") % 11 == 0)
        .then(None)
        .otherwise(pl.col("id") % 101 - 50)
        .cast(pl.Int64)
        .alias("value"),
        pl.when(pl.col("id") % 13 == 0)
        .then(None)
        .otherwise(
            pl.when(pl.col("id") % 2 == 0)
            .then(pl.lit("vanne é"))
            .otherwise(pl.lit("pump"))
        )
        .alias("label"),
        (pl.col("id") * 2).alias("unused"),
    )


class FixtureSource(Block[SourceConfig]):
    """Same bounded fixture source on both paths; not a production file source."""

    config_model = SourceConfig
    frame_native: ClassVar[bool] = True
    descriptor = BlockDescriptor(
        **descriptor_values("benchmark.fixture", "Benchmark fixture", "source"),
        outputs=(Port(name="table", data_schema=SCHEMA),),
    )

    def _execute(
        self, config: SourceConfig, inputs: PortValues, context: BlockContext
    ) -> PortValues:
        raise BlockError("execution_failed", "Benchmark source requires frames.")

    def _execute_frames(
        self, config: SourceConfig, inputs: FrameValues, context: BlockContext
    ) -> FrameValues:
        return {"table": (Frame(source_data(config.rows), SCHEMA),)}


class FixtureSink(Block[BlockConfig]):
    """Same Parquet writer on both paths, outside production artifact governance."""

    config_model = BlockConfig
    frame_native: ClassVar[bool] = True
    descriptor = BlockDescriptor(
        **descriptor_values("benchmark.parquet", "Benchmark Parquet", "sink"),
        inputs=(TABLE_PORT,),
    )

    def _execute(
        self, config: BlockConfig, inputs: PortValues, context: BlockContext
    ) -> PortValues:
        raise BlockError("execution_failed", "Benchmark sink requires frames.")

    def _execute_frames(
        self, config: BlockConfig, inputs: FrameValues, context: BlockContext
    ) -> FrameValues:
        value = inputs["table"][0]
        if not isinstance(value, Frame) or context.workspace_root is None:
            raise BlockError(
                "invalid_inputs", "Benchmark sink requires a workspace frame."
            )
        value.data.write_parquet(
            context.workspace_root / "result.parquet", row_group_size=65536
        )
        return {}


class TableSelect(SelectColumns):
    frame_native: ClassVar[bool] = False


class TableRename(RenameColumns):
    frame_native: ClassVar[bool] = False


class TableFilter(Filter):
    frame_native: ClassVar[bool] = False


def registry_for(path: str) -> BlockRegistry:
    if path not in PATHS:
        raise ValueError("Unknown execution path")
    registry = BlockRegistry()
    transforms = (
        (TableSelect(), TableRename(), TableFilter())
        if path == "table"
        else (SelectColumns(), RenameColumns(), Filter())
    )
    for block in (FixtureSource(), *transforms, FixtureSink()):
        registry.register(block)
    return registry


def definition(rows: int) -> PipelineDefinition:
    if type(rows) is not int or not 0 <= rows <= 2_000_000:
        raise ValueError("Rows must be an integer between zero and two million")
    names = ("source", "select", "rename", "filter", "sink")
    nodes = [
        node("source", "benchmark.fixture", {"rows": rows}),
        node("select", "transform.select", {"columns": ["id", "value", "label"]}),
        node(
            "rename", "transform.rename", {"columns": ["value"], "names": ["reading"]}
        ),
        node(
            "filter",
            "transform.filter",
            {"column": "reading", "operator": "ge", "value_text": "0"},
        ),
        node("sink", "benchmark.parquet", {}),
    ]
    return PipelineDefinition.from_json(
        json.dumps(
            {
                "schema_version": 1,
                "nodes": nodes,
                "edges": [edge(a, b) for a, b in zip(names, names[1:], strict=False)],
            }
        )
    )


def expected_rows(rows: int) -> Iterator[tuple[int, int, str | None]]:
    """Independent scalar oracle; intentionally does not call Polars."""
    for identity in range(rows):
        reading = identity % 101 - 50
        if identity % 11 != 0 and reading >= 0:
            label = (
                None
                if identity % 13 == 0
                else ("vanne é" if identity % 2 == 0 else "pump")
            )
            yield (identity, reading, label)


def verify_output(file: Path, rows: int) -> dict[str, Any]:
    import pyarrow as pa
    import pyarrow.parquet as pq

    stored = pq.ParquetFile(file)
    schema = stored.schema_arrow
    if (
        schema.names != ["id", "reading", "label"]
        or schema.field("id").type != pa.int64()
        or schema.field("reading").type != pa.int64()
        or not (
            pa.types.is_string(schema.field("label").type)
            or pa.types.is_large_string(schema.field("label").type)
        )
    ):
        raise AssertionError("Output schema changed")
    expected = iter(expected_rows(rows))
    digest = hashlib.sha256()
    count = 0
    for batch in stored.iter_batches(batch_size=65536):
        for row in batch.to_pylist():
            actual = (row["id"], row["reading"], row["label"])
            if actual != next(expected, None):
                raise AssertionError("Output values/order differ from scalar oracle")
            digest.update((json.dumps(actual, ensure_ascii=False) + "\n").encode())
            count += 1
    if next(expected, None) is not None or stored.metadata.num_rows != count:
        raise AssertionError("Output row count differs from scalar oracle")
    return {
        "output_rows": count,
        "output_sha256": digest.hexdigest(),
        "output_schema": str(schema),
        "correctness": "passed",
    }


def trial(rows: int, path: str) -> dict[str, Any]:
    graph = definition(rows)
    registry = registry_for(path)
    # Explicit benchmark-only retention allowance; production defaults stay intact.
    limits = ExecutionLimits(max_rows=max(1, rows * 12), max_cells=max(1, rows * 48))
    with tempfile.TemporaryDirectory(prefix="lps-path-benchmark-") as directory:
        started = perf_counter()
        result = Executor(registry, limits).execute(
            graph, workspace_root=Path(directory)
        )
        elapsed = perf_counter() - started
        execution_rss = peak_rss_mib()
        if result.state != "completed" or result.failures:
            raise AssertionError(f"Pipeline failed: {result.failures}")
        verified = verify_output(Path(directory) / "result.parquet", rows)
        return {
            "input_rows": rows,
            "path": path,
            "status": "succeeded",
            "execution_seconds": elapsed,
            "execution_peak_rss_mib": execution_rss,
            "worker_peak_rss_mib": peak_rss_mib(),
            "input_rows_per_second": rows / elapsed,
            "graph_sha256": hashlib.sha256(graph.to_json().encode()).hexdigest(),
            "limits": limits.model_dump(),
            "events": [(e.node_id, e.event, e.error_code) for e in result.block_events],
            **verified,
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, choices=(1000, *SIZES), required=True)
    parser.add_argument("--path", choices=PATHS, required=True)
    args = parser.parse_args()
    if sys.platform != "linux":
        parser.error("Measure peak RSS in the documented Linux container")
    started = perf_counter()
    try:
        result = trial(args.rows, args.path)
    except Exception as exc:
        result = {
            "input_rows": args.rows,
            "path": args.path,
            "status": "failed",
            "error_type": type(exc).__name__,
            "worker_seconds": perf_counter() - started,
            "worker_peak_rss_mib": peak_rss_mib(),
        }
        print(json.dumps(result))
        raise SystemExit(1) from None
    print(json.dumps(result))


if __name__ == "__main__":
    main()
