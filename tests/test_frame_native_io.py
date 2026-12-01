# AI contribution: 50% or more AI-generated
"""File sources and sinks give the same results on the frame path (#133).

Sources are read once per path and compared; sinks write the same input
through both paths to separate files whose contents and Arrow schemas must
match. The executor test proves a source-to-sink chain never builds Tables.
"""

import json
from pathlib import Path
from typing import Any

import polars as pl
import pyarrow.parquet as pq
import pytest

from app.blocks.base import Block
from app.blocks.context import BlockContext
from app.blocks.contracts import Column, DataSchema, PortValues, Table
from app.blocks.errors import BlockError
from app.blocks.file_sinks import CsvSink, ParquetSink
from app.blocks.files import CsvSource, JsonSource, ParquetSource
from app.blocks.frames import Frame, to_frames, to_tables
from app.blocks.registry import BlockRegistry
from app.blocks.transforms import Filter, SelectColumns
from app.execution import Executor
from app.pipelines.models import Edge, Node, PipelineDefinition, PortReference

CSV = "id,name,reading,ok\n1,pump A,12.5,true\n2,NULL,-3.0,false\n3,vanne é,NULL,true\n"
DECLARED = {
    "columns": ["id", "name", "reading", "ok"],
    "types": ["integer", "string", "number", "boolean"],
    "nullable": [False, True, True, False],
}


def context(root: Path) -> BlockContext:
    return BlockContext(run_id="io", node_id="node", workspace_root=root)


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    (tmp_path / "data.csv").write_text(CSV, encoding="utf-8")
    rows = [
        {"id": 1, "name": "pump A", "reading": 12.5},
        {"id": 2, "name": None, "reading": -3.0},
    ]
    (tmp_path / "rows.json").write_text(json.dumps(rows), encoding="utf-8")
    pl.DataFrame(
        {"id": [1, 2], "reading": [0.5, None]},
        schema={"id": pl.Int64, "reading": pl.Float64},
    ).write_parquet(tmp_path / "data.parquet")
    return tmp_path


def read_both(block: Block[Any], config: dict[str, Any], root: Path) -> Table:
    by_table = block.run(config, {}, context(root))
    by_frame = block.run_frames(config, {}, context(root))
    assert to_tables(by_frame) == by_table
    result = by_table["table"][0]
    assert isinstance(result, Table)
    return result


@pytest.mark.parametrize(
    "block,config",
    [
        (CsvSource(), {"resource_ref": "data.csv"}),
        (CsvSource(), {"resource_ref": "data.csv", **DECLARED}),
        (JsonSource(), {"resource_ref": "rows.json"}),
        (ParquetSource(), {"resource_ref": "data.parquet"}),
    ],
)
def test_sources_match_on_both_paths(
    block: Block[Any], config: dict[str, Any], workspace: Path
):
    assert read_both(block, config, workspace).rows


def test_declared_csv_schema_and_values(workspace: Path):
    result = read_both(CsvSource(), {"resource_ref": "data.csv", **DECLARED}, workspace)
    assert [c.dtype for c in result.data_schema.columns] == DECLARED["types"]
    assert result.rows[1] == {"id": 2, "name": None, "reading": -3.0, "ok": False}


@pytest.mark.parametrize(
    "config,files,code",
    [
        ({"resource_ref": "missing.csv"}, {}, "file_unavailable"),
        (
            {"resource_ref": "data.csv", **DECLARED, "columns": ["a", "b", "c", "d"]},
            {},
            "schema_mismatch",
        ),
        ({"resource_ref": "data.csv", "max_rows": 2}, {}, "table_limit"),
        (
            {"resource_ref": "bad.csv", **DECLARED},
            {"bad.csv": "id,name,reading,ok\nx,a,1.0,true\n"},
            "cast_failed",
        ),
    ],
)
def test_source_errors_match(
    config: dict[str, Any], files: dict[str, str], code: str, workspace: Path
):
    for name, text in files.items():
        (workspace / name).write_text(text, encoding="utf-8")
    ctx = context(workspace)
    with pytest.raises(BlockError) as by_table:
        CsvSource().run(config, {}, ctx)
    with pytest.raises(BlockError) as by_frame:
        CsvSource().run_frames(config, {}, ctx)
    assert by_table.value.failure.code == by_frame.value.failure.code == code


SCHEMA = DataSchema(
    columns=(
        Column(name="id", dtype="integer"),
        Column(name="name", dtype="string", nullable=True),
        Column(name="reading", dtype="number", nullable=True),
        Column(name="ok", dtype="boolean"),
    )
)
ROWS: tuple[dict[str, Any], ...] = (
    {"id": 1, "name": "pump A", "reading": 12.5, "ok": True},
    {"id": 2, "name": None, "reading": None, "ok": False},
    {"id": 3, "name": "vanne é", "reading": 0.0, "ok": True},
)


def write_both(
    block: Block[Any], suffix: str, root: Path, rows: tuple[dict[str, Any], ...] = ROWS
) -> tuple[Path, Path, PortValues]:
    tables: PortValues = {"table": (Table(data_schema=SCHEMA, rows=rows),)}
    frames = to_frames(tables)
    ctx = context(root)
    by_table = block.run({"resource_ref": f"out/t{suffix}"}, tables, ctx)
    by_frame = block.run_frames({"resource_ref": f"out/f{suffix}"}, frames, ctx)
    artifact_t, artifact_f = by_table["artifact"][0], to_tables(by_frame)["artifact"][0]
    assert isinstance(artifact_t, Table)
    assert isinstance(artifact_f, Table)
    assert artifact_t.rows[0]["row_count"] == artifact_f.rows[0]["row_count"]
    assert artifact_t.rows[0]["schema_json"] == artifact_f.rows[0]["schema_json"]
    return root / f"out/t{suffix}", root / f"out/f{suffix}", by_table


def test_csv_sink_writes_identical_files(tmp_path: Path):
    by_table, by_frame, _ = write_both(CsvSink(), ".csv", tmp_path)
    assert by_frame.read_bytes() == by_table.read_bytes()
    assert "NULL" in by_frame.read_text(encoding="utf-8")


def test_parquet_sink_writes_identical_tables_and_schemas(tmp_path: Path):
    by_table, by_frame, _ = write_both(ParquetSink(), ".parquet", tmp_path)
    expected, actual = pq.read_table(by_table), pq.read_table(by_frame)
    assert actual.schema.equals(expected.schema)
    assert actual.equals(expected)
    assert [f.nullable for f in actual.schema] == [False, True, True, False]


def test_parquet_sink_handles_empty_input(tmp_path: Path):
    by_table, by_frame, _ = write_both(ParquetSink(), ".parquet", tmp_path, ())
    assert pq.read_table(by_frame).equals(pq.read_table(by_table))


@pytest.mark.parametrize(
    "block,config,code",
    [
        (CsvSink(), {"null_value": "pump A"}, "ambiguous_null"),
        (CsvSink(), {"resource_ref": "exists.csv"}, "output_exists"),
        (ParquetSink(), {"resource_ref": "exists.parquet"}, "output_exists"),
    ],
)
def test_sink_errors_match(
    block: Block[Any], config: dict[str, Any], code: str, tmp_path: Path
):
    for name in ("exists.csv", "exists.parquet"):
        (tmp_path / name).write_bytes(b"previous")
    settings = {"resource_ref": "new.csv", **config}
    tables: PortValues = {"table": (Table(data_schema=SCHEMA, rows=ROWS),)}
    frames, ctx = to_frames(tables), context(tmp_path)
    with pytest.raises(BlockError) as by_table:
        block.run(settings, tables, ctx)
    with pytest.raises(BlockError) as by_frame:
        block.run_frames(settings, frames, ctx)
    assert by_table.value.failure.code == by_frame.value.failure.code == code
    assert (tmp_path / "exists.csv").read_bytes() == b"previous"
    assert not (tmp_path / "new.csv").exists()


def chain() -> PipelineDefinition:
    nodes = (
        Node(
            id="source",
            block_id="source.csv",
            block_version="1.0.0",
            config={"resource_ref": "data.csv", **DECLARED},
        ),
        Node(
            id="select",
            block_id="transform.select",
            block_version="1.0.0",
            config={"columns": ["id", "reading"]},
        ),
        Node(
            id="filter",
            block_id="transform.filter",
            block_version="1.0.0",
            config={"column": "reading", "operator": "is_not_null"},
        ),
        Node(
            id="sink",
            block_id="sink.parquet",
            block_version="1.0.0",
            config={"resource_ref": "out/result.parquet"},
        ),
    )
    pairs = [("source", "select"), ("select", "filter"), ("filter", "sink")]
    edges = tuple(
        Edge(
            id=f"{a}-{b}",
            source=PortReference(node_id=a, port="table"),
            target=PortReference(node_id=b, port="table"),
        )
        for a, b in pairs
    )
    return PipelineDefinition(nodes=nodes, edges=edges)


def test_source_to_sink_chain_never_builds_tables(
    monkeypatch: pytest.MonkeyPatch, workspace: Path
):
    registry = BlockRegistry()
    for block in (CsvSource(), SelectColumns(), Filter(), ParquetSink()):
        registry.register(block)
    conversions: list[int] = []
    original = Frame.to_table

    def counting(self: Frame) -> Table:
        conversions.append(self.data.height)
        return original(self)

    monkeypatch.setattr(Frame, "to_table", counting)
    result = Executor(registry).execute(chain(), workspace_root=workspace)
    assert result.failures == {}
    assert conversions == []
    written = pq.read_table(workspace / "out/result.parquet").to_pylist()
    assert written == [{"id": 1, "reading": 12.5}, {"id": 2, "reading": -3.0}]
