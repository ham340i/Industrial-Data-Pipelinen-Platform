# AI contribution: 50% or more AI-generated
"""Structured output queries: shape, then checks against the artifact schema (#149).

A client describes a query as parts (columns, filters, grouping, aggregates,
sort). Nothing here accepts SQL text. Pydantic checks only the shape and
bounds; every rule that depends on another field or on the artifact's columns
lives in :func:`check_query`, so each refusal can name the exact field the
user must change. Executing the checked plan is #128.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    ValidationError,
)

from app.artifacts.query import MAX_CELLS, MAX_COLUMNS, MAX_LIMIT, MAX_OFFSET
from app.blocks.contracts import Column, DataSchema, Scalar

MAX_FILTERS = 20
MAX_GROUP_BY = 20
MAX_AGGREGATES = 20
MAX_SORT = 10
MAX_STRING_VALUE = 10_000

Name = Annotated[str, Field(min_length=1, max_length=128)]
Value = (
    StrictBool
    | StrictInt
    | StrictFloat
    | Annotated[StrictStr, Field(max_length=MAX_STRING_VALUE)]
)
Operator = Literal["eq", "ne", "lt", "le", "gt", "ge", "is_null", "is_not_null"]
Function = Literal["count", "sum", "mean", "min", "max"]
DType = Literal["string", "integer", "number", "boolean"]

NULL_OPERATORS = frozenset({"is_null", "is_not_null"})
NUMERIC = frozenset({"integer", "number"})
INT64_MIN, INT64_MAX = -(2**63), 2**63 - 1


class QueryFieldError(ValueError):
    """A refusal that names the request field to change, e.g. ``filters[0].value``.

    Both parts are fixed text or request paths built from model field names and
    list indexes. Neither ever contains a submitted value.
    """

    def __init__(self, field: str, message: str) -> None:
        super().__init__(f"{field}: {message}")
        self.field, self.message = field, message


class _Part(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class QueryFilter(_Part):
    column: Name
    operator: Operator = "eq"
    value: Value | None = None


class QueryAggregate(_Part):
    column: Name
    function: Function
    output_name: Name


class QuerySort(_Part):
    column: Name
    direction: Literal["asc", "desc"] = "asc"


class StructuredQuery(_Part):
    """The complete public query description; there is no SQL field."""

    columns: list[Name] = Field(default_factory=list, max_length=MAX_COLUMNS)
    filters: list[QueryFilter] = Field(default_factory=list, max_length=MAX_FILTERS)
    group_by: list[Name] = Field(default_factory=list, max_length=MAX_GROUP_BY)
    aggregates: list[QueryAggregate] = Field(
        default_factory=list, max_length=MAX_AGGREGATES
    )
    sort: list[QuerySort] = Field(default_factory=list, max_length=MAX_SORT)
    offset: int = Field(default=0, ge=0, le=MAX_OFFSET)
    limit: int = Field(default=100, ge=1, le=MAX_LIMIT)


@dataclass(frozen=True)
class OutputColumn:
    name: str
    dtype: DType


@dataclass(frozen=True)
class CheckedFilter:
    column: str
    operator: Operator
    value: Scalar


@dataclass(frozen=True)
class CheckedQuery:
    """What #128 executes: names known to exist and literals of the right type."""

    query: StructuredQuery
    output: tuple[OutputColumn, ...]
    filters: tuple[CheckedFilter, ...]
    grouped: bool


_FIELD_NAMES = frozenset(
    name
    for model in (StructuredQuery, QueryFilter, QueryAggregate, QuerySort)
    for name in model.model_fields
)


def parse_query(payload: object) -> StructuredQuery:
    """Validate the request shape, reporting the first problem by field path."""
    try:
        return StructuredQuery.model_validate(payload)
    except ValidationError as exc:
        first = exc.errors(include_url=False, include_input=False)[0]
        raise _shape_error(first["loc"], first["type"], first["msg"]) from None


def _shape_error(
    loc: tuple[int | str, ...], kind: str, message: str
) -> QueryFieldError:
    if kind == "extra_forbidden":
        # The last element is the submitted key itself, so it is never echoed.
        return QueryFieldError(
            _path(loc[:-1]) or "query",
            "Unknown field. Queries are built from columns, filters, group_by, "
            "aggregates, sort, offset and limit; SQL text is not accepted.",
        )
    if kind == "model_type":
        return QueryFieldError(_path(loc) or "query", "Send a JSON object.")
    if loc and loc[-1] == "value":
        message = "Use a string, integer, finite number, boolean or null."
    return QueryFieldError(_path(loc) or "query", message)


def _path(loc: tuple[int | str, ...]) -> str:
    """``("filters", 0, "value", "str")`` -> ``filters[0].value``.

    Union branch labels such as ``str`` are not request fields and are dropped.
    """
    text = ""
    for part in loc:
        if isinstance(part, int):
            text += f"[{part}]"
        elif part in _FIELD_NAMES:
            text += f".{part}" if text else part
    return text


def check_query(schema: DataSchema, query: StructuredQuery) -> CheckedQuery:
    """Check every name, operator and value against the artifact schema."""
    columns = {column.name: column for column in schema.columns}
    _unique(query.columns, "columns")
    for index, name in enumerate(query.columns):
        _known(columns, name, f"columns[{index}]")
    filters = tuple(
        _checked_filter(columns, item, f"filters[{index}]")
        for index, item in enumerate(query.filters)
    )
    grouped = bool(query.group_by or query.aggregates)
    if grouped:
        output = _grouped_output(columns, query)
    else:
        selected = query.columns or list(columns)
        output = tuple(OutputColumn(n, columns[n].dtype) for n in selected)
    if not output:
        raise QueryFieldError("columns", "The artifact has no queryable columns.")
    _check_sort(columns, query, {column.name for column in output}, grouped)
    if len(output) * (query.limit + 1) > MAX_CELLS:
        raise QueryFieldError(
            "limit",
            "Too many cells requested; lower the limit or select fewer columns.",
        )
    return CheckedQuery(query=query, output=output, filters=filters, grouped=grouped)


def _known(columns: dict[str, Column], name: str, field: str) -> Column:
    column = columns.get(name)
    if column is None:
        raise QueryFieldError(field, "This column is not in the artifact schema.")
    return column


def _unique(names: list[str], field: str) -> None:
    seen: set[str] = set()
    for index, name in enumerate(names):
        if name in seen:
            raise QueryFieldError(f"{field}[{index}]", "This name is repeated.")
        seen.add(name)


def _checked_filter(
    columns: dict[str, Column], item: QueryFilter, field: str
) -> CheckedFilter:
    column = _known(columns, item.column, f"{field}.column")
    if item.operator in NULL_OPERATORS:
        if item.value is not None:
            raise QueryFieldError(
                f"{field}.value", "Null checks take no value; leave it out."
            )
        return CheckedFilter(item.column, item.operator, None)
    if item.value is None:
        raise QueryFieldError(
            f"{field}.value",
            "This operator needs a value. Use is_null or is_not_null to match nulls.",
        )
    if column.dtype == "boolean" and item.operator not in ("eq", "ne"):
        raise QueryFieldError(
            f"{field}.operator", "Boolean columns support eq and ne only."
        )
    return CheckedFilter(
        item.column, item.operator, _literal(column, item.value, f"{field}.value")
    )


def _literal(column: Column, value: Scalar, field: str) -> Scalar:
    """Accept only values the column's type compares exactly, as Filter does."""
    kind = type(value)
    if column.dtype == "string" and kind is str:
        return value
    if column.dtype == "boolean" and kind is bool:
        return value
    if column.dtype == "integer" and kind is int:
        assert isinstance(value, int)
        if INT64_MIN <= value <= INT64_MAX:
            return value
        raise QueryFieldError(field, "Integer is outside the 64-bit range.")
    if column.dtype == "number" and kind in (int, float):
        assert isinstance(value, (int, float))
        if kind is float and not math.isfinite(value):
            raise QueryFieldError(field, "Numbers must be finite.")
        if kind is int and int(float(value)) != value:
            raise QueryFieldError(
                field, "Integer cannot be compared exactly with a 64-bit float."
            )
        return value
    raise QueryFieldError(field, f"Value must match the {column.dtype} column type.")


def _grouped_output(
    columns: dict[str, Column], query: StructuredQuery
) -> tuple[OutputColumn, ...]:
    if query.columns:
        raise QueryFieldError(
            "columns",
            "A grouped query returns its group_by columns and aggregates; "
            "leave columns empty.",
        )
    _unique(query.group_by, "group_by")
    output = [
        OutputColumn(name, _known(columns, name, f"group_by[{index}]").dtype)
        for index, name in enumerate(query.group_by)
    ]
    taken = set(query.group_by)
    for index, item in enumerate(query.aggregates):
        field = f"aggregates[{index}]"
        source = _known(columns, item.column, f"{field}.column")
        if item.function in ("sum", "mean") and source.dtype not in NUMERIC:
            raise QueryFieldError(
                f"{field}.function", "sum and mean need an integer or number column."
            )
        if item.output_name in taken:
            raise QueryFieldError(
                f"{field}.output_name",
                "This name is already used by a group_by column or another aggregate.",
            )
        taken.add(item.output_name)
        output.append(OutputColumn(item.output_name, _aggregate_dtype(source, item)))
    return tuple(output)


def _aggregate_dtype(source: Column, item: QueryAggregate) -> DType:
    # Same result types as the Aggregate block, so outputs read the same way.
    if item.function == "count":
        return "integer"
    if item.function == "mean":
        return "number"
    return source.dtype


def _check_sort(
    columns: dict[str, Column],
    query: StructuredQuery,
    output: set[str],
    grouped: bool,
) -> None:
    keys = [item.column for item in query.sort]
    _unique(keys, "sort")
    for index, name in enumerate(keys):
        field = f"sort[{index}].column"
        if grouped and name not in output:
            raise QueryFieldError(
                field, "A grouped query sorts by a group_by column or aggregate name."
            )
        if not grouped:
            _known(columns, name, field)
