# Data-quality blocks

Issue #25 adds four version `1.0.0` entries to `/api/v1/blocks`. Each takes one
`table` input and returns one `table` output. Put quality nodes upstream of
every sink they must guard. See [design and coverage](architecture/data-quality.md).

| ID | Display name | Configuration |
| --- | --- | --- |
| `transform.null_handling` | Null Handling | `policy`: `fill` or `drop`; `columns`: unique names, empty means all; `fill_values`: explicit non-null scalar per selected column for fill |
| `quality.schema_validation` | Validate Schema | `columns`: nonempty list of `{name,dtype,nullable}`; `allow_extra_columns=false`; `required=true` |
| `quality.null_check` | Null Check | `columns`: unique names, empty means all; `max_nulls=0` per selected column; `required=true` |
| `quality.row_count` | Row Count | `min_rows=0`, optional `max_rows`; inclusive boundaries; `required=true` |

Schema Validation and Validate Schema refer to the same implementation, not two
catalog entries. Types are exactly `string`, `integer`, `number`, `boolean`.
No string-to-number, boolean-to-integer, integer-to-number schema widening, or
other silent conversion occurs. Schema Validation checks exact declared types
and nullability even for empty tables. Different nullability declarations report
`nullability_mismatch` with `expected_nullable` and `actual_nullable`, even when
current rows contain no nulls. Non-null expectations also inspect actual values.
Extra columns fail unless allowed;
column order is retained and does not affect validation. None of the validators
changes data or rewrites its schema.

Null Handling drops a row if **any** selected column is null. Fill replaces only
null values and preserves non-null values, order and duplicate rows. Fill requires
exactly one correctly typed value per selected column. Selected columns become
non-nullable, including empty output; unselected columns keep their original
schema. Overflow or Float64 precision loss is rejected by the shared platform
adapter. Zero, false and empty strings are values, not nulls.

Passing validations report `pass`. A violated required check raises
`quality_failed`, fails the node/run, and prevents downstream sinks from running.
With explicit `required=false`, the violation reports `warning`, passes the
unchanged table through and permits those sinks. Invalid configuration, missing
Null Check/Null Handling columns, invalid input, and cancellation remain errors
even in optional mode. An unrelated graph branch may publish independently;
these checks do not provide a transaction over the entire graph.

Every run emits a `quality` BlockEvent before its normal successful/failed
lifecycle outcome. Required failures also carry `BlockFailure.diagnostics` so
enforcement and diagnostics do not depend on a working logger. Codes, counts,
thresholds, column/type names and at most 20 zero-based row indices are included;
row values and fill values are excluded. Counts include all offending rows, not
only the reported indices. Scans count every match but retain at most 20 indices
throughout the scan, rather than collecting all indices before truncation.
Row Count uses no row samples. Schema mismatch output
is structural; review it before passing sensitive column names to external logs.

For example, `{"max_nulls":1}` passes a column with one null and fails one with
two. `{"min_rows":1,"max_rows":2}` admits exactly one or two rows and rejects
zero or three. `{"policy":"fill","columns":["reading"],"fill_values":{"reading":0}}`
requires an integer or number reading column; it does not coerce a string column.

The four blocks listed above do not support preview. Inspect their structured
events and failures from a synthetic local run:

```sh
python scripts/demo_data_quality.py
python -m pytest tests/test_quality.py tests/test_quality_execution.py -q
```

UI/E2E integration remains planned for Iteration 4. Executor PR #70 merged into
`main` on October 25, 2026 as `00d2c91` (UTC).
[PR #71](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/pull/71)
received MarcElHaddad1's approval and merged on October 31 as `35ed771`;
[issue #25](https://github.com/ham340i/Industrial-Data-Pipelinen-Platform/issues/25)
is closed as completed. See [verification](testing/issue-25-data-quality.md)
for the November 2 current-main recheck. Stakeholder acceptance remains unverified.

## Column quality rules (#125)

`quality.rules@1.0.0` accepts a `rules` array. Each rule needs a unique `id`,
the input `column`, the `kind` and `on_failure` set to `warn` or `fail`.
Add Quality Rules in the builder and use its rule-specific fields, or add the
block to a pipeline definition through the API and validate the definition
before running it.

| Kind | Rule settings |
| --- | --- |
| `numeric_range` | Inclusive `minimum`, `maximum`, or both on an integer or number column |
| `date_range` | Inclusive ISO calendar dates as `minimum`, `maximum`, or both on a string column |
| `pattern` | `pattern` as a Polars regular expression on a string column. Use anchors to require a whole-cell match |
| `allowed_values` | `values` containing permitted values of the column's type. Include `null` to permit it |
| `uniqueness` | No extra settings. Every occurrence of a duplicate fails |

An empty table records zero passing and zero failing rows. A null fails a rule
unless its allowed-values list includes null. All configured rules run even
when one fails. Warn-level failures leave the table available to downstream
nodes. A fail-level violation marks the quality node and run failed and skips
dependent nodes.

Each outcome records both counts and up to 20 failing row positions in input
order, starting at zero. The [design note](architecture/column-quality-rules.md)
describes persistence and redaction. The [run quality
report](frontend/run-monitoring.md#quality-report) displays the stored
results. Select the rules block and choose **Preview selected node** to
evaluate the current draft against a bounded input sample. Its failing
positions refer to the numbered rows in that sample. Preview is available
when the upstream path supports sampling. See the [builder design](architecture/quality-rule-authoring.md).
