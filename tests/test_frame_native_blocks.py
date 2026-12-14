# AI contribution: 50% or more AI-generated
"""Frame-native execution matches the Table path exactly (#121).

Every frame-native block is run both ways on the same inputs: results, error
codes and lifecycle events must be identical. The executor test proves the
row-by-row Table conversions are skipped between frame-native nodes.
"""

from pathlib import Path
from typing import Any, ClassVar

import polars as pl
import pytest

from app.blocks.base import Block
from app.blocks.context import BlockContext, BlockEvent
from app.blocks.contracts import (
    BlockConfig,
    BlockDescriptor,
    Column,
    DataSchema,
    Port,
    PortValues,
    Table,
)
from app.blocks.errors import BlockError
from app.blocks.frames import Frame, FrameValues, to_frames, to_tables
from app.blocks.registry import BlockRegistry
from app.blocks.quality import NullCheck
from app.blocks.relational import Aggregate, Join
from app.blocks.transforms import (
    Cast,
    DerivedColumn,
    Filter,
    RenameColumns,
    SelectColumns,
    Sort,
)
from app.execution import Executor
from app.pipelines.models import Edge, Node, PipelineDefinition, PortReference

SCHEMA = DataSchema(
    columns=(
        Column(name="id", dtype="integer"),
        Column(name="name", dtype="string", nullable=True),
        Column(name="reading", dtype="number", nullable=True),
        Column(name="ok", dtype="boolean"),
    )
)
ROWS = (
    {"id": 1, "name": "pump A", "reading": 12.5, "ok": True},
    {"id": 2, "name": None, "reading": -3.0, "ok": False},
    {"id": 3, "name": "vanne é", "reading": None, "ok": True},
    {"id": 4, "name": "", "reading": 0.0, "ok": False},
)


def table(rows: tuple[dict[str, Any], ...] = ROWS) -> Table:
    return Table(data_schema=SCHEMA, rows=rows)


def context(events: list[BlockEvent] | None = None) -> BlockContext:
    sink = events.append if events is not None else None
    return BlockContext(run_id="frames", node_id="node", log_sink=sink)


def both_paths(block: Block[Any], config: dict[str, Any], source: Table) -> Table:
    """Run once per path, assert equal outputs and events, return the result."""
    table_events: list[BlockEvent] = []
    frame_events: list[BlockEvent] = []
    by_table = block.run(config, {"table": (source,)}, context(table_events))
    by_frame = block.run_frames(
        config, to_frames({"table": (source,)}), context(frame_events)
    )
    assert to_tables(by_frame) == by_table
    assert [e.event for e in frame_events] == [e.event for e in table_events]
    result = by_table["table"][0]
    assert isinstance(result, Table)
    return result


CASES = [
    (SelectColumns(), {"columns": ["reading", "id"]}),
    (SelectColumns(), {"columns": ["name"]}),
    (RenameColumns(), {"columns": ["name"], "names": ["label"]}),
    (RenameColumns(), {"columns": ["id", "ok"], "names": ["ok", "id"]}),
    (Filter(), {"column": "reading", "operator": "gt", "value_text": "0"}),
    (Filter(), {"column": "name", "operator": "is_null"}),
    (Filter(), {"column": "name", "operator": "eq", "value_text": "vanne é"}),
    (Filter(), {"column": "ok", "operator": "ne", "value_text": "true"}),
    (Cast(), {"column": "id", "dtype": "string"}),
    (Cast(), {"column": "reading", "dtype": "integer", "on_error": "null"}),
    (Cast(), {"column": "ok", "dtype": "integer"}),
    (DerivedColumn(), {"name": "scaled", "expression": 'col("reading") * 2'}),
    (DerivedColumn(), {"name": "id", "expression": 'col("reading") * 2'}),
    (Sort(), {"columns": [{"column": "reading"}]}),
    (
        Sort(),
        {"columns": [{"column": "name", "descending": True, "nulls_last": False}]},
    ),
    (
        Sort(),
        {"columns": [{"column": "ok"}, {"column": "reading", "descending": True}]},
    ),
    (
        Aggregate(),
        {"operations": [{"column": "id", "function": "count", "output_name": "n"}]},
    ),
    (
        Aggregate(),
        {
            "group_by": ["ok"],
            "operations": [
                {"column": "reading", "function": "mean", "output_name": "avg"},
                {"column": "id", "function": "sum", "output_name": "total"},
                {"column": "name", "function": "max", "output_name": "last"},
                {"column": "id", "function": "count", "output_name": "rows"},
            ],
        },
    ),
]


@pytest.mark.parametrize("block,config", CASES)
def test_frame_path_matches_table_path(block: Block[Any], config: dict[str, Any]):
    both_paths(block, config, table())


@pytest.mark.parametrize("block,config", CASES)
def test_frame_path_matches_on_empty_input(block: Block[Any], config: dict[str, Any]):
    result = both_paths(block, config, table(()))
    # An aggregate without grouping still returns its one summary row.
    ungrouped = isinstance(block, Aggregate) and not config.get("group_by")
    assert len(result.rows) == (1 if ungrouped else 0)


def test_known_outputs():
    kept = both_paths(
        Filter(), {"column": "reading", "operator": "gt", "value_text": "0"}, table()
    )
    assert [row["id"] for row in kept.rows] == [1]
    renamed = both_paths(
        RenameColumns(), {"columns": ["id", "ok"], "names": ["ok", "id"]}, table()
    )
    assert [c.name for c in renamed.data_schema.columns] == [
        "ok",
        "name",
        "reading",
        "id",
    ]
    assert renamed.rows[0]["ok"] == 1


@pytest.mark.parametrize(
    "block,config,code",
    [
        (SelectColumns(), {"columns": ["missing"]}, "missing_column"),
        (RenameColumns(), {"columns": ["id"], "names": ["name"]}, "duplicate_column"),
        (
            Filter(),
            {"column": "id", "operator": "eq", "value_text": "x"},
            "invalid_filter",
        ),
        (
            Filter(),
            {"column": "ok", "operator": "lt", "value_text": "true"},
            "invalid_filter",
        ),
        (
            DerivedColumn(),
            {"name": "result", "expression": 'col("missing") + 1'},
            "invalid_expression",
        ),
        (SelectColumns(), {"columns": []}, "invalid_config"),
        (Cast(), {"column": "name", "dtype": "integer"}, "cast_failed"),
        (Sort(), {"columns": [{"column": "missing"}]}, "missing_column"),
        (
            Aggregate(),
            {"operations": [{"column": "name", "function": "sum", "output_name": "s"}]},
            "invalid_aggregate",
        ),
        (
            Aggregate(),
            {
                "group_by": ["id"],
                "operations": [
                    {"column": "ok", "function": "count", "output_name": "id"}
                ],
            },
            "duplicate_column",
        ),
    ],
)
def test_errors_and_failure_events_match(
    block: Block[Any], config: dict[str, Any], code: str
):
    events: dict[str, list[BlockEvent]] = {"table": [], "frame": []}
    tables: PortValues = {"table": (table(),)}
    frames = to_frames(tables)
    table_context, frame_context = context(events["table"]), context(events["frame"])
    with pytest.raises(BlockError) as by_table:
        block.run(config, tables, table_context)
    with pytest.raises(BlockError) as by_frame:
        block.run_frames(config, frames, frame_context)
    assert by_table.value.failure.code == by_frame.value.failure.code == code
    assert by_frame.value.failure.node_id == "node"
    assert [e.error_code for e in events["frame"]] == [
        e.error_code for e in events["table"]
    ]


def frame(data: pl.DataFrame, schema: DataSchema = SCHEMA) -> FrameValues:
    return {"table": (Frame(data, schema),)}


def valid_data() -> pl.DataFrame:
    return Frame.from_table(table()).data


@pytest.mark.parametrize(
    "data",
    [
        valid_data().with_columns(pl.col("id").cast(pl.Int32)),
        valid_data().with_columns(pl.lit(None, dtype=pl.Int64).alias("id")),
        valid_data().with_columns(pl.lit(float("nan")).alias("reading")),
        valid_data().with_columns(pl.lit(float("inf")).alias("reading")),
        valid_data().select("name", "id", "reading", "ok"),
    ],
    ids=["wrong dtype", "null in non-nullable", "nan", "infinity", "column order"],
)
def test_invalid_input_frames_are_rejected(data: pl.DataFrame):
    block, inputs, ctx = SelectColumns(), frame(data), context()
    with pytest.raises(BlockError) as error:
        block.run_frames({"columns": ["id"]}, inputs, ctx)
    assert error.value.failure.code == "invalid_inputs"


def test_wrong_input_cardinality_and_payload():
    block, ctx = SelectColumns(), context()
    with pytest.raises(BlockError, match="cardinality"):
        block.run_frames({"columns": ["id"]}, {"table": ()}, ctx)
    # A Table where a Frame is required must be rejected at the boundary.
    wrong: Any = {"table": (table(),)}
    with pytest.raises(BlockError) as error:
        block.run_frames({"columns": ["id"]}, wrong, ctx)
    assert error.value.failure.code == "invalid_inputs"


class BadOutput(SelectColumns):
    """Claims one schema and returns data that breaks it."""

    def _execute_frames(
        self, config: Any, inputs: FrameValues, context: BlockContext
    ) -> FrameValues:
        data = pl.DataFrame({"id": [1, None]}, schema={"id": pl.Int64})
        return frame(data, DataSchema(columns=(Column(name="id", dtype="integer"),)))


def test_invalid_output_frames_are_rejected():
    block, inputs, ctx = BadOutput(), to_frames({"table": (table(),)}), context()
    with pytest.raises(BlockError) as error:
        block.run_frames({"columns": ["id"]}, inputs, ctx)
    assert error.value.failure.code == "invalid_outputs"


class MutatingSelect(SelectColumns):
    def _execute_frames(
        self, config: Any, inputs: FrameValues, context: BlockContext
    ) -> FrameValues:
        source = inputs["table"][0]
        assert isinstance(source, Frame)
        source.data.insert_column(0, pl.Series("extra", [0] * source.data.height))
        return super()._execute_frames(config, inputs, context)


def test_blocks_cannot_mutate_caller_frames():
    inputs = to_frames({"table": (table(),)})
    MutatingSelect().run_frames({"columns": ["id"]}, inputs, context())
    original = inputs["table"][0]
    assert isinstance(original, Frame)
    assert original.data.columns == ["id", "name", "reading", "ok"]


def test_blocks_that_are_not_frame_native_use_the_table_path():
    config = {"columns": ["id"]}
    by_frame = NullCheck().run_frames(
        config, to_frames({"table": (table(),)}), context()
    )
    assert to_tables(by_frame) == NullCheck().run(
        config, {"table": (table(),)}, context()
    )


class HookedSelect(SelectColumns):
    calls: ClassVar[list[str]] = []

    def before_execute(
        self, config: Any, inputs: PortValues, context: BlockContext
    ) -> None:
        self.calls.append("before")


def test_lifecycle_hooks_keep_the_table_path():
    HookedSelect.calls.clear()
    HookedSelect().run_frames(
        {"columns": ["id"]}, to_frames({"table": (table(),)}), context()
    )
    assert HookedSelect.calls == ["before"]


class Readings(Block[BlockConfig]):
    config_model = BlockConfig
    descriptor = BlockDescriptor(
        block_id="test.readings",
        version="1",
        block_type="source",
        name="Readings",
        category="test",
        outputs=(Port(name="table", data_schema=SCHEMA),),
    )

    def _execute(
        self, config: BlockConfig, inputs: PortValues, context: BlockContext
    ) -> PortValues:
        return {"table": (table(),)}


def chain() -> PipelineDefinition:
    nodes = [
        Node(id="source", block_id="test.readings", block_version="1"),
        Node(
            id="select",
            block_id="transform.select",
            block_version="1.0.0",
            config={"columns": ["id", "reading"]},
        ),
        Node(
            id="rename",
            block_id="transform.rename",
            block_version="1.0.0",
            config={"columns": ["reading"], "names": ["value"]},
        ),
        Node(
            id="filter",
            block_id="transform.filter",
            block_version="1.0.0",
            config={"column": "value", "operator": "ge", "value_text": "0"},
        ),
        Node(
            id="derived",
            block_id="transform.derived_column",
            block_version="1.0.0",
            config={"name": "scaled", "expression": 'col("value") * 2'},
        ),
    ]
    names = [n.id for n in nodes]
    edges = [
        Edge(
            id=f"{a}-{b}",
            source=PortReference(node_id=a, port="table"),
            target=PortReference(node_id=b, port="table"),
        )
        for a, b in zip(names, names[1:], strict=False)
    ]
    return PipelineDefinition(nodes=tuple(nodes), edges=tuple(edges))


def test_executor_skips_table_conversion_between_frame_native_nodes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    registry = BlockRegistry()
    for block in (
        Readings(),
        SelectColumns(),
        RenameColumns(),
        Filter(),
        DerivedColumn(),
    ):
        registry.register(block)
    conversions: list[int] = []
    original = Frame.to_table

    def counting(self: Frame) -> Table:
        conversions.append(self.data.height)
        return original(self)

    monkeypatch.setattr(Frame, "to_table", counting)
    result = Executor(registry).execute(chain(), workspace_root=tmp_path)
    assert result.failures == {}
    assert conversions == []
    output = result.outputs["derived"]["table"][0]
    assert isinstance(output, Frame)
    assert output.data.to_dicts() == [
        {"id": 1, "value": 12.5, "scaled": 25.0},
        {"id": 4, "value": 0.0, "scaled": 0.0},
    ]


def test_sort_matches_release_1_row_order():
    result = both_paths(
        Sort(),
        {"columns": [{"column": "reading", "descending": True, "nulls_last": False}]},
        table(),
    )
    assert [row["id"] for row in result.rows] == [3, 1, 4, 2]


def test_aggregate_count_keeps_the_declared_integer_type():
    inputs = to_frames({"table": (table(),)})
    config = {"operations": [{"column": "id", "function": "count", "output_name": "n"}]}
    output = Aggregate().run_frames(config, inputs, context())["table"][0]
    assert isinstance(output, Frame)
    assert output.data.schema["n"] == pl.Int64
    assert output.data.to_dicts() == [{"n": 4}]


BIG = DataSchema(
    columns=(Column(name="g", dtype="string"), Column(name="v", dtype="integer"))
)


def test_integer_sum_overflow_is_detected_exactly_on_both_paths():
    near = 2**63 - 1
    rows: tuple[dict[str, Any], ...] = (
        {"g": "a", "v": near},
        {"g": "a", "v": 1},
        {"g": "b", "v": near},
    )
    source = Table(data_schema=BIG, rows=rows)
    tables: PortValues = {"table": (source,)}
    frames = to_frames(tables)
    config = {
        "group_by": ["g"],
        "operations": [{"column": "v", "function": "sum", "output_name": "s"}],
    }
    ctx = context()
    with pytest.raises(BlockError) as by_table:
        Aggregate().run(config, tables, ctx)
    with pytest.raises(BlockError) as by_frame:
        Aggregate().run_frames(config, frames, ctx)
    assert by_table.value.failure.code == by_frame.value.failure.code
    assert by_frame.value.failure.code == "aggregate_overflow"
    # Group "b" alone sits exactly on the limit and must not be reported.
    only_b = Table(data_schema=BIG, rows=rows[2:])
    assert both_paths(Aggregate(), config, only_b).rows == ({"g": "b", "s": near},)


LEFT = DataSchema(
    columns=(
        Column(name="k", dtype="integer", nullable=True),
        Column(name="region", dtype="string"),
    )
)
RIGHT = DataSchema(
    columns=(
        Column(name="k", dtype="integer", nullable=True),
        Column(name="amount", dtype="number"),
    )
)


def join_inputs(right_keys: tuple[int | None, ...] = (1, 2, 4)) -> PortValues:
    left = Table(
        data_schema=LEFT,
        rows=(
            {"k": 1, "region": "east"},
            {"k": 2, "region": "west"},
            {"k": None, "region": "none"},
            {"k": 3, "region": "south"},
        ),
    )
    right = Table(
        data_schema=RIGHT,
        rows=tuple({"k": k, "amount": float(i)} for i, k in enumerate(right_keys)),
    )
    return {"left": (left,), "right": (right,)}


@pytest.mark.parametrize("how", ["inner", "left", "outer"])
@pytest.mark.parametrize("cardinality", ["many_to_many", "one_to_one"])
def test_join_paths_match(how: str, cardinality: str):
    config = {
        "left_on": ["k"],
        "right_on": ["k"],
        "how": how,
        "cardinality": cardinality,
    }
    tables = join_inputs()
    by_table = Join().run(config, tables, context())
    by_frame = Join().run_frames(config, to_frames(tables), context())
    assert to_tables(by_frame) == by_table


@pytest.mark.parametrize(
    "cardinality,right_keys",
    [
        ("one_to_one", (1, 1)),
        ("many_to_one", (2, 2, 4)),
        ("one_to_one", (None, None, 1)),
    ],
)
def test_join_cardinality_checks_match(
    cardinality: str, right_keys: tuple[int | None, ...]
):
    config = {"left_on": ["k"], "right_on": ["k"], "cardinality": cardinality}
    tables = join_inputs(right_keys)
    frames = to_frames(tables)
    ctx = context()
    if None in right_keys and right_keys.count(1) == 1:
        # Null keys never count as duplicates.
        assert to_tables(Join().run_frames(config, frames, ctx)) == Join().run(
            config, tables, ctx
        )
        return
    with pytest.raises(BlockError) as by_table:
        Join().run(config, tables, ctx)
    with pytest.raises(BlockError) as by_frame:
        Join().run_frames(config, frames, ctx)
    assert by_table.value.failure.code == by_frame.value.failure.code
    assert by_frame.value.failure.code == "invalid_cardinality"
