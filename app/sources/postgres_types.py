# AI contribution: 50% or more AI-generated
"""Conservative PostgreSQL result metadata and lossless SDK scalar conversion."""

import math
from datetime import date, time
from decimal import Decimal
from uuid import UUID

from app.blocks.contracts import Column, DataSchema, Scalar
from app.blocks.errors import BlockError
from app.blocks.tabular import DType

INTEGER_OIDS = {20, 21, 23}
FLOAT_OIDS = {700, 701}
TEXT_OIDS = {18, 19, 25, 1042, 1043}
TEMPORAL_OIDS = {1082, 1083, 1114, 1184, 1266}
NUMERIC_OID = 1700
UUID_OID = 2950
BOOL_OID = 16


def column_error(name: str, *, value: bool = False) -> BlockError:
    """Identify a public result column, never a rejected cell or diagnostic."""
    return BlockError(
        "postgres_value_error" if value else "postgres_unsupported_type",
        f"Column {name!r} has an unsupported {'value' if value else 'type'}. "
        "Cast this column to text in the SELECT.",
        field=name,
    )


def result_schema(columns: list[tuple[str, int]]) -> DataSchema:
    """Map wire OIDs even for empty/all-NULL results; refuse ambiguous columns."""
    names = [name for name, _ in columns]
    if (
        not names
        or len(names) > 128
        or len(set(names)) != len(names)
        or any(
            not name.strip()
            or len(name) > 128
            or any(not ch.isprintable() for ch in name)
            for name in names
        )
    ):
        raise BlockError(
            "postgres_columns",
            "Return 1–128 uniquely named columns; use nonblank aliases "
            "of at most 128 printable characters.",
        )
    mapped = []
    for name, oid in columns:
        kind: DType
        if oid in INTEGER_OIDS:
            kind = "integer"
        elif oid in FLOAT_OIDS:
            kind = "number"
        elif oid == BOOL_OID:
            kind = "boolean"
        elif oid in TEXT_OIDS | TEMPORAL_OIDS | {NUMERIC_OID, UUID_OID}:
            kind = "string"
        else:
            raise column_error(name)
        mapped.append(Column(name=name, dtype=kind, nullable=True))
    return DataSchema(columns=tuple(mapped))


def scalar(value: object, name: str, oid: int) -> Scalar:
    """Preserve NUMERIC precision and temporal offsets without Float64 casts."""
    if value is None:
        return None
    if oid == BOOL_OID and type(value) is bool:
        return value
    if oid in INTEGER_OIDS and type(value) is int and -(2**63) <= value < 2**63:
        return value
    if oid in FLOAT_OIDS and type(value) is float and math.isfinite(value):
        return value
    if oid in TEXT_OIDS and isinstance(value, str):
        return value
    if oid == NUMERIC_OID and isinstance(value, Decimal) and value.is_finite():
        return str(value)
    if oid in TEMPORAL_OIDS and isinstance(value, (date, time)):
        return value.isoformat()
    if oid == UUID_OID and isinstance(value, UUID):
        return str(value)
    raise column_error(name, value=True)
