# AI contribution: 50% or more AI-generated
"""Structured output query model and schema checks (#149)."""

from typing import Any

import pytest

from app.artifacts.query import MAX_LIMIT
from app.artifacts.structured import (
    MAX_FILTERS,
    QueryFieldError,
    StructuredQuery,
    check_query,
    parse_query,
)
from app.blocks.contracts import Column, DataSchema

SCHEMA = DataSchema(
    columns=(
        Column(name="site", dtype="string"),
        Column(name="reading", dtype="integer", nullable=True),
        Column(name="ratio", dtype="number", nullable=True),
        Column(name="ok", dtype="boolean"),
    )
)


def check(payload: dict[str, Any]) -> Any:
    return check_query(SCHEMA, parse_query(payload))


def refusal(payload: object, schema: DataSchema = SCHEMA) -> QueryFieldError:
    with pytest.raises(QueryFieldError) as caught:
        check_query(schema, parse_query(payload))
    return caught.value


# Valid queries


def test_empty_query_selects_every_column_in_schema_order():
    checked = check({})
    assert [(c.name, c.dtype) for c in checked.output] == [
        ("site", "string"),
        ("reading", "integer"),
        ("ratio", "number"),
        ("ok", "boolean"),
    ]
    assert not checked.grouped
    assert (checked.query.offset, checked.query.limit) == (0, 100)


def test_projection_filters_and_sort_by_an_unselected_column():
    checked = check(
        {
            "columns": ["reading", "site"],
            "filters": [
                {"column": "reading", "operator": "gt", "value": 10},
                {"column": "ratio", "operator": "le", "value": 0.5},
                {"column": "ok", "operator": "ne", "value": False},
                {"column": "site", "value": "A"},
                {"column": "ratio", "operator": "is_not_null"},
            ],
            "sort": [{"column": "ratio", "direction": "desc"}],
        }
    )
    assert [c.name for c in checked.output] == ["reading", "site"]
    assert [(f.column, f.operator, f.value) for f in checked.filters] == [
        ("reading", "gt", 10),
        ("ratio", "le", 0.5),
        ("ok", "ne", False),
        ("site", "eq", "A"),
        ("ratio", "is_not_null", None),
    ]


def test_grouped_output_is_group_columns_then_aggregates_with_result_types():
    checked = check(
        {
            "group_by": ["site"],
            "aggregates": [
                {"column": "reading", "function": "count", "output_name": "n"},
                {"column": "reading", "function": "sum", "output_name": "total"},
                {"column": "reading", "function": "mean", "output_name": "avg"},
                {"column": "ratio", "function": "max", "output_name": "peak"},
                {"column": "site", "function": "min", "output_name": "first"},
            ],
            "sort": [{"column": "total", "direction": "desc"}, {"column": "site"}],
        }
    )
    assert checked.grouped
    assert [(c.name, c.dtype) for c in checked.output] == [
        ("site", "string"),
        ("n", "integer"),
        ("total", "integer"),
        ("avg", "number"),
        ("peak", "number"),
        ("first", "string"),
    ]


def test_whole_table_aggregate_without_group_by():
    checked = check(
        {"aggregates": [{"column": "ok", "function": "count", "output_name": "rows"}]}
    )
    assert checked.grouped
    assert [c.name for c in checked.output] == ["rows"]


def test_group_by_alone_returns_distinct_groups():
    assert [c.name for c in check({"group_by": ["site", "ok"]}).output] == [
        "site",
        "ok",
    ]


@pytest.mark.parametrize("value", [3, 2.5, -(2**53)])
def test_number_columns_accept_exact_integers_and_finite_floats(value: float):
    assert check({"filters": [{"column": "ratio", "operator": "lt", "value": value}]})


def test_integer_bounds_are_inclusive():
    for value in (-(2**63), 2**63 - 1):
        filters = [{"column": "reading", "operator": "ge", "value": value}]
        assert check({"filters": filters}).filters[0].value == value


def test_cell_limit_boundary_is_inclusive():
    wide = DataSchema(
        columns=tuple(Column(name=f"c{i}", dtype="integer") for i in range(100))
    )
    assert check_query(wide, parse_query({"limit": 500}))
    one = DataSchema(columns=(Column(name="c", dtype="integer"),))
    assert check_query(one, parse_query({"limit": MAX_LIMIT}))


# Refusals name the field to change


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"columns": ["missing"]}, "columns[0]"),
        ({"columns": ["site", "site"]}, "columns[1]"),
        ({"filters": [{"column": "missing", "value": 1}]}, "filters[0].column"),
        ({"group_by": ["site", "missing"]}, "group_by[1]"),
        ({"group_by": ["site", "site"]}, "group_by[1]"),
        (
            {"aggregates": [{"column": "x", "function": "max", "output_name": "m"}]},
            "aggregates[0].column",
        ),
        ({"sort": [{"column": "missing"}]}, "sort[0].column"),
        ({"sort": [{"column": "site"}, {"column": "site"}]}, "sort[1]"),
    ],
)
def test_unknown_and_repeated_names(payload: dict[str, Any], field: str):
    assert refusal(payload).field == field


@pytest.mark.parametrize(
    ("column", "operator", "value", "field"),
    [
        ("reading", "eq", "10", "filters[0].value"),
        ("reading", "eq", 1.0, "filters[0].value"),
        ("reading", "eq", True, "filters[0].value"),
        ("reading", "eq", 2**63, "filters[0].value"),
        ("reading", "eq", -(2**63) - 1, "filters[0].value"),
        ("ratio", "eq", "0.5", "filters[0].value"),
        ("ratio", "eq", True, "filters[0].value"),
        ("ratio", "eq", 2**53 + 1, "filters[0].value"),
        ("site", "eq", 5, "filters[0].value"),
        ("ok", "eq", "true", "filters[0].value"),
        ("ok", "eq", 1, "filters[0].value"),
        ("ok", "gt", True, "filters[0].operator"),
        ("reading", "gt", None, "filters[0].value"),
        ("reading", "is_null", 1, "filters[0].value"),
    ],
)
def test_wrong_value_types_and_operator_value_pairs(
    column: str, operator: str, value: object, field: str
):
    payload = {"filters": [{"column": column, "operator": operator, "value": value}]}
    assert refusal(payload).field == field


def test_null_value_is_refused_for_comparison_with_a_hint():
    error = refusal({"filters": [{"column": "site", "operator": "eq"}]})
    assert error.field == "filters[0].value"
    assert "is_null" in error.message


@pytest.mark.parametrize("function", ["sum", "mean"])
@pytest.mark.parametrize("column", ["site", "ok"])
def test_sum_and_mean_need_a_numeric_column(function: str, column: str):
    aggregate = {"column": column, "function": function, "output_name": "x"}
    assert refusal({"aggregates": [aggregate]}).field == "aggregates[0].function"


def test_aggregate_name_cannot_reuse_a_group_by_column():
    payload = {
        "group_by": ["site"],
        "aggregates": [{"column": "reading", "function": "max", "output_name": "site"}],
    }
    assert refusal(payload).field == "aggregates[0].output_name"


def test_aggregate_names_must_be_unique():
    payload = {
        "aggregates": [
            {"column": "reading", "function": "count", "output_name": "n"},
            {"column": "reading", "function": "max", "output_name": "n"},
        ],
    }
    assert refusal(payload).field == "aggregates[1].output_name"


def test_grouped_query_refuses_a_separate_projection():
    payload = {"columns": ["site"], "group_by": ["site"]}
    assert refusal(payload).field == "columns"


def test_grouped_query_sorts_only_by_output_columns():
    payload = {
        "group_by": ["site"],
        "aggregates": [{"column": "reading", "function": "sum", "output_name": "t"}],
        "sort": [{"column": "reading"}],
    }
    assert refusal(payload).field == "sort[0].column"


def test_cell_limit_counts_the_look_ahead_row():
    # 101 columns * (495 + 1) = 50,096 cells fits; * (496 + 1) = 50,197 does not.
    wide = DataSchema(
        columns=tuple(Column(name=f"c{i}", dtype="integer") for i in range(101))
    )
    assert check_query(wide, parse_query({"limit": 495}))
    assert refusal({"limit": 496}, wide).field == "limit"


def test_schema_without_columns_is_refused():
    assert refusal({}, DataSchema(columns=())).field == "columns"


# Shape errors from the model are mapped to field paths


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"limit": 0}, "limit"),
        ({"limit": MAX_LIMIT + 1}, "limit"),
        ({"offset": -1}, "offset"),
        ({"columns": [""]}, "columns[0]"),
        ({"columns": ["x" * 129]}, "columns[0]"),
        (
            {"filters": [{"column": "site", "operator": "like", "value": "a"}]},
            "filters[0].operator",
        ),
        ({"filters": [{"column": "site", "value": [1]}]}, "filters[0].value"),
        ({"filters": [{"column": "site", "value": "x" * 10_001}]}, "filters[0].value"),
        ({"sort": [{"column": "site", "direction": "up"}]}, "sort[0].direction"),
        (
            {
                "aggregates": [
                    {"column": "site", "function": "median", "output_name": "m"}
                ]
            },
            "aggregates[0].function",
        ),
        (
            {"filters": [{"column": "site", "value": "a"}] * (MAX_FILTERS + 1)},
            "filters",
        ),
        ({"filters": "site = 1"}, "filters"),
    ],
)
def test_shape_errors_name_the_field(payload: dict[str, Any], field: str):
    assert refusal(payload).field == field


def test_infinite_or_nan_float_values_are_refused():
    # JSON cannot carry them, but Python callers can; the model refuses both.
    for value in (float("inf"), float("nan")):
        payload = {"filters": [{"column": "ratio", "value": value}]}
        assert refusal(payload).field == "filters[0].value"


def test_sql_text_and_unknown_keys_are_refused_without_echoing_the_key():
    error = refusal({"sql": "DROP TABLE x"})
    assert error.field == "query"
    assert "sql" not in error.field and "DROP" not in error.message
    nested = refusal({"filters": [{"column": "site", "value": "a", "raw'--": 1}]})
    assert nested.field == "filters[0]"
    assert "raw" not in nested.message
    # A field name valid elsewhere is still unknown here; report the parent.
    misplaced = refusal({"filters": [{"column": "site", "value": "a", "limit": 1}]})
    assert misplaced.field == "filters[0]"


def test_non_object_body_is_refused():
    assert refusal(["site"]).field == "query"


def test_values_never_appear_in_messages():
    secret = "private-value-149"
    payloads = [
        {"filters": [{"column": "reading", "value": secret}]},
        {"columns": [secret]},
        {"filters": [{"column": "site", "operator": "is_null", "value": secret}]},
    ]
    for payload in payloads:
        error = refusal(payload)
        assert secret not in error.field + error.message


def test_model_has_no_sql_field():
    assert not {"sql", "query", "where", "expression"} & set(
        StructuredQuery.model_fields
    )
