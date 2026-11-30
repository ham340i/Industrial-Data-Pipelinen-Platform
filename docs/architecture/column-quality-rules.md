# Column quality rules (#125)

The `quality.rules` block checks one input table against an ordered list of
rules. The existing executor validates the configuration before opening the
input. The block checks the actual column types at runtime, records every rule
result and returns the original table when no fail-level rule is violated.
Existing graph dependency handling skips downstream nodes after a failure.

Numeric and calendar ranges are inclusive. Calendar values use ISO dates in
string columns because the table schema has no native date type. Patterns use
Polars' regular-expression dialect and search for a match. Allowed values use
the column's declared type. Every occurrence of a repeated value fails a
uniqueness rule. Null counts as a failure unless it is explicitly allowed by
an allowed-values rule. Empty inputs produce zero passes and zero failures.

Run evidence stores each rule's identifier, disposition, counts and the first
20 zero-based failing row positions. The positions refer to the input of this
block. Cell values, rule patterns and allowed values stay out of run evidence.
SQLite stores results in the same transaction as the terminal run state. The
existing event and failure records still communicate the block outcome. Issue
#141 owns the report endpoint and run page. Issue #142 owns builder authoring.

## Alternatives

- Separate blocks for each predicate would require several nodes to evaluate
  rules over the same table and would split their results across nodes.
- Encoding results in log messages would lose typed data and could truncate
  counts or row positions. Persisting whole rows could retain sensitive cells.
- Copying the table into a new output would add overhead to a validation gate.
  The frame-native path forwards the existing table.

## Verification

Test inclusive limits, day validity, precise integers, pattern matching,
typed membership, duplicate groups, nulls, empty input and the sample cap.
Through the API, validate invalid configurations before starting a run and
exercise both outcomes using a real source, gate and sink. Inspect committed
evidence for both outcomes and check that a failed node skips its sink.
